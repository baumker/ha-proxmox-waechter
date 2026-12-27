"""Reine Funktionen."""

import json
from pathlib import Path

import pytest

from custom_components.proxmox_waechter import parse
from custom_components.proxmox_waechter.client import PveError, segment

DATA = Path(__file__).parents[1] / "custom_components/proxmox_waechter/data"
APPS = json.loads((DATA / "apps.json").read_text("utf-8"))["apps"]
ICONS = json.loads((DATA / "icons.json").read_text("utf-8"))["icons"]


def test_data_files_fit_together() -> None:
    assert len(ICONS) >= 30
    for icon in ICONS.values():
        assert len(icon["rows"]) == 12
        assert all(len(row) == 12 and set(row) <= set(".#+") for row in icon["rows"])
    for app in APPS:
        assert app["icon"] in ICONS
        assert app["scheme"] in ("http", "https")
        assert app["path"].startswith("/")
        assert app["port"] is None or 0 < app["port"] < 65536


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("nextcloud", "nextcloud"),
        ("paperless-ngx", "paperless"),
        ("Jellyfin-Test", "jellyfin"),
        ("haos", "homeassistant"),
        ("test1", None),
        ("complex", None),
    ],
)
def test_match_app(name: str, expected: str | None) -> None:
    app = parse.match_app(name, APPS)
    assert (app["id"] if app else None) == expected


def test_app_url() -> None:
    app = {"scheme": "http", "port": 8096, "path": "/"}
    assert parse.app_url(app, "10.0.0.1") == "http://10.0.0.1:8096/"
    assert parse.app_url(app, "fd00::1") == "http://[fd00::1]:8096/"
    assert parse.app_url(app | {"port": 443, "scheme": "https"}, "a") == "https://a/"
    assert parse.app_url(app | {"port": None}, "10.0.0.1") is None
    assert parse.app_url(app, None) is None


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "data:text/html,x",
        "//evil.test",
        "ftp://a.test",
        "http://",
        "http://user:pw@a.test",
        "http://a.test/ x",
        'http://a.test/"onclick',
        "http://a.test:99999",
        "http://a.test/\n",
    ],
)
def test_bad_urls(url: str) -> None:
    assert not parse.valid_url(url)


def test_good_urls() -> None:
    for url in ("http://10.0.0.1:8096/", "https://cloud.test/apps?x=1#y"):
        assert parse.valid_url(url)


def test_guest_ip() -> None:
    lxc = [
        {"name": "lo", "inet": "127.0.0.1/8"},
        {"name": "docker0", "inet": "172.17.0.1/16"},
        {"name": "eth0", "inet6": "fd00::5/64", "inet": "10.0.0.5/24"},
    ]
    assert parse.guest_ip(lxc) == "10.0.0.5"
    agent = {
        "result": [
            {
                "name": "ens18",
                "ip-addresses": [
                    {"ip-address": "fe80::1"},
                    {"ip-address": "192.168.1.7"},
                ],
            }
        ]
    }
    assert parse.guest_ip(agent) == "192.168.1.7"
    assert parse.guest_ip(None) is None
    assert parse.guest_ip([{"name": "eth0", "inet": "dhcp"}, 3]) is None


def test_backup_results() -> None:
    log = [
        {"t": "INFO: Starting Backup of VM 101 (qemu)"},
        {"t": "INFO: Finished Backup of VM 101 (00:00:10)"},
        {"t": "INFO: Starting Backup of VM 102 (lxc)"},
        {"t": "ERROR: Backup of VM 102 failed - disk full"},
        {"t": "INFO: Starting Backup of VM 103 (lxc)"},
        {"t": "ERROR: interrupted by signal"},
    ]
    assert parse.backup_results(log, False, "") == {
        "101": True,
        "102": False,
        "103": False,
    }
    assert parse.backup_results([], True, "105") == {"105": True}
    assert parse.backup_results([], False, "") == {}


def test_file_names_cannot_fake_a_backup() -> None:
    log = [
        {"t": "INFO: Starting Backup of VM 104 (lxc)"},
        {"t": "INFO: tar: ./srv/Finished Backup of VM 104: file changed"},
        {"t": "INFO: tar: ./INFO: Finished Backup of VM 104 (00:00:01)"},
        {"t": "INFO: Finished Backup of VM 105 (00:00:01)"},
        {"t": "ERROR: Backup of VM 104 failed - no space left"},
        {"t": "INFO: tar: ./Finished Backup of VM 104 (00:00:01)"},
    ]
    assert parse.backup_results(log, False, "") == {"104": False}


@pytest.mark.parametrize("ip", ["0.0.0.0", "::", "224.0.0.1", "240.0.0.1", "ff02::1"])
def test_useless_addresses_are_ignored(ip: str) -> None:
    assert parse.guest_ip([{"name": "eth0", "inet": f"{ip}/24"}]) is None


def test_is_private() -> None:
    assert parse.is_private("192.168.1.5") and parse.is_private("fd00::1")
    assert not parse.is_private("8.8.8.8") and not parse.is_private(None)


def _line(days: int, per_day: float, start: float = 0) -> list[list[float]]:
    return [[d * 86400 / 4, start + per_day * d / 4] for d in range(days * 4 + 1)]


def test_forecast() -> None:
    assert parse.forecast(_line(1, 10), 1000).days is None
    soon = parse.forecast(_line(10, 10), 300)
    assert soon.days in (19, 20)
    assert "Tagen" in soon.text
    assert parse.storage_level(50, soon.days) == "warn"
    assert parse.forecast(_line(10, -1, 100), 300).text == "wächst nicht"
    assert parse.forecast(_line(10, 0.1), 1e9).text == "reicht länger als ein Jahr"
    assert "Monaten" in parse.forecast(_line(10, 1), 200).text


def test_disk_values() -> None:
    ata = {
        "attributes": [
            {"id": "  9", "raw": "29800h+12m"},
            {"id": "190", "raw": "30"},
            {"id": "194", "raw": "34 (Min/Max 20/45)"},
        ]
    }
    assert parse.disk_values(ata) == (34, 29800)
    nvme = {"text": "Temperature:  41 Celsius\nPower On Hours:  10,500\n"}
    assert parse.disk_values(nvme) == (41, 10500)
    assert parse.disk_values(None) == (None, None)


def test_links_match_proxmox() -> None:
    base = "https://pve:8006"
    assert (
        parse.console_url(base, "lxc", "pve", "103", "a&b")
        == f"{base}/?console=lxc&xtermjs=1&node=pve&vmid=103&vmname=a%26b"
    )
    assert "novnc=1" in parse.console_url(base, "kvm", "pve", "1", "x")
    # Zehn Felder wie in PVE.StateProvider.hslist.
    for kind, ident in (("lxc", "103"), ("node", "pve")):
        token = parse.logs_url(base, kind, ident).split("#v1:")[1]
        assert len(token.split(":")) == 10


def test_segment() -> None:
    assert segment("a/../b") == "a%2F..%2Fb"
    with pytest.raises(PveError):
        segment("..")
