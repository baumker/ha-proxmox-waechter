"""App-Updates und Sicherheitslücken."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.proxmox_waechter import advisories as adv
from custom_components.proxmox_waechter.appwatch import (
    KEV,
    OSV,
    SOURCES,
    Release,
    pick_release,
    read_version,
    urgent_message,
)
from custom_components.proxmox_waechter.const import DOMAIN

from .conftest import DATA
from .fake_pve import FakePve, guest

BASE = "custom_components.proxmox_waechter"
HUB = "https://api.github.com/repos"
LOW = "CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:U/C:L/I:N/A:N"
HIGH = "CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:U/C:H/I:H/A:H"
OPEN = "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:N/A:N"


def vuln(
    name: str,
    repo: str,
    *spans: dict[str, str],
    vector: str = HIGH,
    source: str = "AFFECTED_FIELD",
    **extra: Any,
) -> dict[str, Any]:
    events = [
        {"source": source, "range": [{key: value} for key, value in span.items()]}
        for span in spans
    ]
    return {
        "id": name,
        "summary": f"Titel {name}",
        "severity": [{"type": "CVSS_V3", "score": vector}],
        "affected": [
            {
                "ranges": [
                    {
                        "type": "GIT",
                        "repo": f"https://github.com/{repo}",
                        "events": [{"introduced": "0"}],
                        "database_specific": {"extracted_events": events},
                    }
                ]
            }
        ],
    } | extra


@pytest.fixture
def server(pve: FakePve) -> FakePve:
    """Drei Container mit bekannten Apps."""
    pve.resources = [r for r in pve.resources if r["type"] not in ("lxc", "qemu")] + [
        guest(100, "ollama"),
        guest(103, "nextcloud"),
        guest(106, "immich"),
    ]
    return pve


def answer(mock: Any, vulns: dict[str, list] | None = None, kev: Any = None) -> None:
    """Apps, GitHub, OSV und CISA nachstellen."""
    mock.get("http://192.168.1.100:11434/api/version", json={"version": "0.34.1"})
    mock.get("https://192.168.1.103/status.php", json={"versionstring": "33.0.10"})
    mock.get(
        "http://192.168.1.106:2283/api/server/version",
        json={"major": 3, "minor": 4, "patch": 0},
    )
    mock.get(f"{HUB}/ollama/ollama/releases/latest", json={"tag_name": "v0.35.0"})
    mock.get(f"{HUB}/immich-app/immich/releases/latest", json={"tag_name": "v3.4.0"})
    tags = ["v35.0.3", "v34.0.6", "v33.0.12rc1", "v33.0.11"]
    mock.get(
        f"{HUB}/nextcloud/server/releases?per_page=50",
        json=[{"tag_name": t, "prerelease": "rc" in t} for t in tags],
    )

    async def osv(method: str, url: Any, data: Any) -> Any:
        from pytest_homeassistant_custom_component.test_util.aiohttp import (
            AiohttpClientMockResponse,
        )

        name = data["package"]["name"].removeprefix("github.com/")
        old = vuln("CVE-2001-1", name, {"introduced": "0", "fixed": "0.0.1"})
        found = (vulns or {}).get(name, [old])
        return AiohttpClientMockResponse(method, url, json={"vulns": found})

    mock.post(OSV, side_effect=osv)
    mock.get(KEV, json=kev or {"vulnerabilities": [{"cveID": "CVE-2020-1111"}]})


async def start(hass: HomeAssistant, pve: FakePve, **options: Any) -> MockConfigEntry:
    async def answers(_self: Any, _url: str) -> bool:
        return True

    config = MockConfigEntry(domain=DOMAIN, data=DATA, options=options)
    config.add_to_hass(hass)
    with (
        patch(f"{BASE}.build_client", return_value=pve),
        patch(f"{BASE}.coordinator.WaechterCoordinator._answers", answers),
    ):
        assert await hass.config_entries.async_setup(config.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        config.runtime_data._due.clear()
        await config.runtime_data.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
    return config


def hosts(mock: Any) -> set[str]:
    return {call[1].host for call in mock.mock_calls}


def items(entry: MockConfigEntry) -> dict[str, dict[str, Any]]:
    return {i["guest"]: i for i in entry.runtime_data.current()["apps"]["items"]}


def test_one_line_for_all_urgent_apps() -> None:
    def line(count: int, stopped: set[str] = frozenset()) -> str | None:
        items = [
            {"guest": str(n), "name": f"App{n}", "level": "fail"} for n in range(count)
        ]
        items.append({"guest": "9", "name": "Bald", "level": "warn"})
        return urgent_message({"items": items}, stopped)

    end = ": Sicherheitslücke, sofort handeln"
    assert line(0) is None and line(1, {"0"}) is None
    assert line(1) == f"App0{end}"
    assert line(3) == f"App0, App1 und App2{end}"
    assert line(5) == f"App0, App1 und 3 weitere{end}"


# --- Schalter -------------------------------------------------------------


@pytest.mark.parametrize("options", [{}, {"app_updates": False, "app_security": False}])
async def test_off_sends_nothing(
    hass: HomeAssistant, server: FakePve, aioclient_mock: Any, options: dict
) -> None:
    """Ausgeschaltet: keine Abfrage ins Internet und keine an die Apps."""
    answer(aioclient_mock)
    with patch(f"{BASE}.coordinator.AppWatch") as watch:
        entry = await start(hass, server, **options)
    watch.assert_not_called()
    assert aioclient_mock.mock_calls == []
    assert entry.runtime_data.current()["apps"] is None


async def test_turning_off_stops(
    hass: HomeAssistant, server: FakePve, aioclient_mock: Any
) -> None:
    answer(aioclient_mock)
    entry = await start(hass, server, app_updates=True, app_security=True)
    assert aioclient_mock.mock_calls
    aioclient_mock.mock_calls.clear()
    with (
        patch(f"{BASE}.build_client", return_value=server),
        patch(f"{BASE}.coordinator.WaechterCoordinator._answers", return_value=True),
    ):
        hass.config_entries.async_update_entry(entry, options={})
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert aioclient_mock.mock_calls == []
    assert entry.runtime_data.current()["apps"] is None


async def test_only_updates(
    hass: HomeAssistant, server: FakePve, aioclient_mock: Any
) -> None:
    answer(aioclient_mock)
    entry = await start(hass, server, app_updates=True)
    local = {"192.168.1.100", "192.168.1.103", "192.168.1.106"}
    assert hosts(aioclient_mock) == local | {"api.github.com"}
    apps = items(entry)
    assert apps["100"]["level"] == "upd" and apps["100"]["latest"] == "0.35.0"
    assert apps["100"]["notes_url"] == (
        "https://github.com/ollama/ollama/releases/tag/v0.35.0"
    )
    assert apps["103"]["latest"] == "33.0.11"
    assert apps["106"]["level"] == "ok" and apps["106"]["state"] == "aktuell"
    assert all(i["cves"] is None and i["summary"] is None for i in apps.values())
    snapshot = entry.runtime_data.current()
    assert snapshot["apps"]["checked"] and snapshot["apps"]["error"] is None
    # App-Updates stehen nur auf der eigenen Karte.
    assert not [m for m in snapshot["messages"] if "App" in m["text"]]


async def test_only_security(
    hass: HomeAssistant, server: FakePve, aioclient_mock: Any
) -> None:
    answer(
        aioclient_mock,
        {
            "ollama/ollama": [
                vuln(
                    "CVE-2026-1000",
                    "ollama/ollama",
                    {"introduced": "0.14.3", "fixed": "0.35.0"},
                    vector=OPEN,
                )
            ]
        },
    )
    entry = await start(hass, server, app_security=True)
    assert "api.github.com" not in hosts(aioclient_mock)
    sent = str([call[2] for call in aioclient_mock.mock_calls])
    assert "0.34.1" not in sent and "33.0.10" not in sent
    apps = items(entry)
    assert all(i["latest"] is None and i["update"] is None for i in apps.values())
    assert apps["100"]["level"] == "fail"
    assert apps["100"]["state"] == "Sofort updaten"
    assert apps["100"]["cves"][0]["fix"] == "behoben ab 0.35.0"
    assert apps["106"]["cves"] == []
    assert apps["106"]["state"] == "keine bekannten Lücken"


async def test_both(hass: HomeAssistant, server: FakePve, aioclient_mock: Any) -> None:
    answer(
        aioclient_mock,
        {
            "ollama/ollama": [
                vuln(
                    "CVE-2026-1000",
                    "ollama/ollama",
                    {"introduced": "0", "fixed": "0.35.0"},
                    vector=LOW,
                ),
            ],
            "nextcloud/server": [
                vuln(
                    "CVE-2026-2000",
                    "nextcloud/server",
                    {"introduced": "0", "fixed": "33.0.11"},
                )
            ],
        },
        {"vulnerabilities": [{"cveID": "CVE-2026-1000"}]},
    )
    entry = await start(hass, server, app_updates=True, app_security=True)
    snapshot = entry.runtime_data.current()
    assert [i["guest"] for i in snapshot["apps"]["items"]] == ["100", "103", "106"]
    ollama, cloud, _ = snapshot["apps"]["items"]
    # Leicht bewertet, aber laut CISA ausgenutzt.
    assert (ollama["level"], ollama["state"]) == ("fail", "Sofort updaten")
    assert ollama["cves"][0]["label"] == "sofort"
    assert (cloud["level"], cloud["state"]) == ("warn", "Bald updaten")
    # Oben nur, was eilt, und bei den Instanzen gar nichts davon.
    (note,) = [m for m in snapshot["messages"] if "lücke" in m["text"]]
    assert note["text"] == "ollama: Sicherheitslücke, sofort handeln"
    assert (note["level"], note["code"]) == ("fail", "vulnerability")
    assert not [g for g in snapshot["guests"] if "lücke" in g["state"]]
    for_guest = entry.runtime_data.current(admin=False)["apps"]["items"]
    for key in ("version", "latest", "notes_url", "cves"):
        assert all(item[key] is None for item in for_guest)
    assert "0.34.1" not in str(entry.runtime_data.current(admin=False))
    assert for_guest[0]["state"] == "Sofort updaten"


async def test_internet_once_a_day(
    hass: HomeAssistant, server: FakePve, aioclient_mock: Any
) -> None:
    answer(aioclient_mock)
    entry = await start(hass, server, app_updates=True, app_security=True)
    aioclient_mock.mock_calls.clear()
    await entry.runtime_data._read_apps()
    assert all(host.startswith("192.168.") for host in hosts(aioclient_mock))


# --- Fehler ---------------------------------------------------------------


async def test_failure_is_never_all_clear(
    hass: HomeAssistant, server: FakePve, aioclient_mock: Any
) -> None:
    aioclient_mock.get(
        "http://192.168.1.100:11434/api/version", json={"version": "0.34.1"}
    )
    aioclient_mock.get("https://192.168.1.103/status.php", status=400)
    aioclient_mock.get("http://192.168.1.106:2283/api/server/version", exc=TimeoutError)
    aioclient_mock.get(f"{HUB}/ollama/ollama/releases/latest", status=403)
    aioclient_mock.post(OSV, exc=TimeoutError)
    entry = await start(hass, server, app_updates=True, app_security=True)
    apps = entry.runtime_data.current()["apps"]
    assert "GitHub" in apps["error"] and "OSV" in apps["error"]
    assert apps["checked"] is None
    found = items(entry)
    assert found["100"]["level"] == "off" and found["100"]["cves"] is None
    assert found["100"]["state"] == "neueste Version unbekannt, Lücken nicht geprüft"
    assert found["103"]["state"] == "meldet keine Version"


async def test_huge_answer_is_dropped(
    hass: HomeAssistant, server: FakePve, aioclient_mock: Any
) -> None:
    aioclient_mock.get(
        "http://192.168.1.100:11434/api/version",
        json={"version": "0.34.1", "x": "a" * 70000},
    )
    aioclient_mock.get("https://192.168.1.103/status.php", text="<html>")
    aioclient_mock.get("http://192.168.1.106:2283/api/server/version", text="[" * 60000)
    entry = await start(hass, server, app_updates=True)
    assert {i["level"] for i in items(entry).values()} == {"off"}
    assert "api.github.com" not in hosts(aioclient_mock)


async def test_public_and_hidden_are_not_asked(
    hass: HomeAssistant, server: FakePve, aioclient_mock: Any
) -> None:
    answer(aioclient_mock)
    entry = await start(hass, server, app_updates=True)
    coordinator = entry.runtime_data
    await coordinator.configure("106", {"hidden": True})
    coordinator._ips["100"] = "8.8.8.8"
    aioclient_mock.mock_calls.clear()
    await coordinator._read_apps()
    coordinator.push()
    assert hosts(aioclient_mock) == {"192.168.1.103"}
    assert set(items(entry)) == {"100", "103"}


async def test_own_address_first(
    hass: HomeAssistant, server: FakePve, aioclient_mock: Any
) -> None:
    answer(aioclient_mock)
    aioclient_mock.get(
        "https://cloud.test/status.php", json={"versionstring": "34.0.1"}
    )
    entry = await start(hass, server, app_updates=True)
    await entry.runtime_data.configure("103", {"url": "https://cloud.test/apps/x"})
    await entry.runtime_data._read_apps()
    entry.runtime_data.push()
    assert items(entry)["103"]["version"] == "34.0.1"
    assert items(entry)["103"]["latest"] == "34.0.6"


async def test_paperless_from_home_assistant(
    hass: HomeAssistant, server: FakePve, aioclient_mock: Any
) -> None:
    server.resources.append(guest(104, "paperless-ngx"))
    answer(aioclient_mock)
    entry = await start(hass, server, app_updates=True)
    assert "Integration „Paperless-ngx“" in items(entry)["104"]["state"]
    entity = er.async_get(hass).async_get_or_create("update", "paperless_ngx", "x")
    hass.states.async_set(
        entity.entity_id,
        "on",
        {"installed_version": "2.20.14", "latest_version": "2.20.15"},
    )
    aioclient_mock.mock_calls.clear()
    await entry.runtime_data._read_apps()
    entry.runtime_data.push()
    assert items(entry)["104"]["state"] == "Update verfügbar"
    assert "api.github.com" not in hosts(aioclient_mock)


async def test_agent_hides_version(
    hass: HomeAssistant, server: FakePve, aioclient_mock: Any
) -> None:
    answer(aioclient_mock)
    await start(hass, server, app_updates=True, app_security=True)
    public = [c for c in aioclient_mock.mock_calls if "192.168" not in str(c[1])]
    assert public
    assert all(c[3] == {"User-Agent": "ha-proxmox-waechter"} for c in public)


async def test_adguard_is_asked_in_lower_case(
    hass: HomeAssistant, server: FakePve, aioclient_mock: Any
) -> None:
    server.resources.append(guest(105, "adguard"))
    repo = "adguardteam/adguardhome"
    span = {"introduced": "0", "fixed": "0.107.75"}
    answer(aioclient_mock, {repo: [vuln("CVE-2026-41448", repo, span, vector=OPEN)]})
    entity = er.async_get(hass).async_get_or_create("update", "adguard", "x")
    hass.states.async_set(entity.entity_id, "off", {"installed_version": "v0.107.70"})
    entry = await start(hass, server, app_security=True)
    assert items(entry)["105"]["cves"][0]["id"] == "CVE-2026-41448"


async def test_nothing_green_without_certainty(
    hass: HomeAssistant, server: FakePve, aioclient_mock: Any
) -> None:
    """Kein Eintrag, unklarer Eintrag, fehlende CISA-Liste: nie ok."""
    unclear = vuln(
        "CVE-2026-1", "ollama/ollama", {"introduced": "0", "last_affected": "0"}
    )
    light = vuln(
        "CVE-2026-2", "immich-app/immich", {"introduced": "0", "fixed": "9"}, vector=LOW
    )
    answer(
        aioclient_mock,
        {
            "nextcloud/server": [],
            "ollama/ollama": [unclear],
            "immich-app/immich": [light],
        },
    )
    aioclient_mock.get(KEV, status=500)
    aioclient_mock._mocks.insert(0, aioclient_mock._mocks.pop())
    entry = await start(hass, server, app_security=True)
    found = items(entry)
    assert {item["level"] for item in found.values()} == {"off"}
    assert found["103"]["cves"] is None
    assert found["103"]["state"] == "keine Einträge zu Lücken"
    assert found["100"]["state"].startswith("1 Eintrag zu Lücken unklar")
    assert found["106"]["state"] == "leichte Lücken, Abgleich mit CISA fehlt"
    assert "CISA" in entry.runtime_data.current()["apps"]["error"]


# --- Reine Logik ----------------------------------------------------------


def test_sources_match_app_list() -> None:
    import json
    from pathlib import Path

    path = Path("custom_components/proxmox_waechter/data/apps.json")
    known = {app["id"] for app in json.loads(path.read_text("utf-8"))["apps"]}
    assert set(SOURCES) <= known


@pytest.mark.parametrize(
    "text", ["4eb1003", "f0078ae", "", None, "abc", "1" * 40, "1.2 <b>", ["1"]]
)
def test_not_a_version(text: Any) -> None:
    assert adv.parse_version(text) is None


def test_version_order() -> None:
    parse = adv.parse_version
    assert parse("1.9") < parse("1.10") and parse("3.0.0rc1") < parse("3.0")
    assert parse("v2.0").same(parse("2.0.0")) and parse("1.0+dev").same(parse("1.0"))


def test_read_version() -> None:
    assert read_version("1.36.0", ()) == "1.36.0"
    assert read_version({"Version": "10.11.7"}, ("version",)) == "10.11.7"
    assert read_version({"major": True, "minor": 1, "patch": 1}, ()) is None
    assert read_version({"version": "1.0<script>"}, ("version",)) is None


def test_nextcloud_goes_step_by_step() -> None:
    data = [{"tag_name": f"v{v}"} for v in ("35.0.3", "34.0.6", "33.0.11")]
    assert pick_release(data, "33.0.10", True) == Release("33.0.11", "v33.0.11")
    assert pick_release(data, "33.0.11", True) == Release("34.0.6", "v34.0.6")
    assert pick_release(data, "35.0.3", True) == Release("35.0.3", "v35.0.3")


def check(entry: dict, version: str, latest: str | None = None) -> list[adv.Finding]:
    found = adv.parse_advisories([entry], "a/b")
    return adv.findings(found, version, latest, frozenset())


def test_ranges() -> None:
    entry = vuln(
        "CVE-2026-1",
        "a/b",
        {"introduced": "0", "fixed": "33.0.11"},
        {"introduced": "34.0.0", "fixed": "34.0.6"},
    )
    assert check(entry, "33.0.10")[0].card["fix"] == "behoben ab 33.0.11"
    assert check(entry, "34.0.1")[0].card["fix"] == "behoben ab 34.0.6"
    assert not check(entry, "33.0.11") and not check(entry, "34.0.6")
    until = vuln("CVE-2026-2", "a/b", {"introduced": "1.0", "last_affected": "1.5"})
    assert check(until, "1.5")[0].card["fix"] == "betroffen bis 1.5"
    assert not check(until, "1.5.1")


def test_foreign_repo_and_withdrawn() -> None:
    span = {"introduced": "0", "fixed": "9.0"}
    assert not check(vuln("CVE-2026-1", "a/app", span), "1.0")
    assert not check(vuln("CVE-2026-1", "a/b", span, withdrawn="2026"), "1.0")
    assert not check(vuln("<img>", "a/b", span), "1.0")
    assert not adv.parse_advisories([None, 1, {}, {"id": "CVE-2026-1"}], "a/b")


def test_unreadable_is_unclear() -> None:
    entry = vuln("CVE-2026-1", "a/b", {"introduced": "0", "last_affected": "0"})
    found = check(entry, "2.0")
    assert found[0].urgency == adv.UNCLEAR and found[0].card["label"] == "unklar"
    commit = vuln("CVE-2026-1", "a/b", {"introduced": "0", "fixed": "4eb1003"})
    commit["affected"][0]["versions"] = ["v1.0", "v1.1"]
    assert check(commit, "1.1")[0].urgency == adv.SOON
    assert check(commit, "2.0")[0].urgency == adv.UNCLEAR
    commit["affected"][0]["ranges"][0]["events"].append({"fixed": "4eb1003"})
    assert not check(commit, "2.0")


def test_partly_unreadable_is_unclear() -> None:
    entry = vuln(
        "CVE-2026-1",
        "a/b",
        {"introduced": "0", "fixed": "1.0"},
        {"introduced": "2.0", "fixed": "4eb1003"},
    )
    assert check(entry, "0.9")[0].urgency == adv.SOON
    assert check(entry, "2.1")[0].urgency == adv.UNCLEAR
    # Eine zweite Quelle, die ganz lesbar ist, klärt es (wie CVE-2023-41896).
    details = entry["affected"][0]["ranges"][0]["database_specific"]
    span = [{"introduced": "0"}, {"fixed": "2.1"}]
    details["extracted_events"].append({"source": "CPE_RANGE", "range": span})
    assert not check(entry, "2.1")


def test_unused_description_settles_nothing() -> None:
    entry = vuln(
        "CVE-2026-1",
        "a/b",
        {"introduced": "0", "fixed": "1.0"},
        {"introduced": "2.0", "fixed": "4eb1003"},
    )
    details = entry["affected"][0]["ranges"][0]["database_specific"]
    span = [{"introduced": "2.0"}, {"fixed": "2.5"}]
    details["extracted_events"].append({"source": "DESCRIPTION", "range": span})
    assert check(entry, "2.1")[0].urgency == adv.UNCLEAR


def test_update_that_does_not_help() -> None:
    entry = vuln("CVE-2026-1", "a/b", {"introduced": "0", "last_affected": "3.0"})
    assert check(entry, "1.0", "2.0")[0].solved is False
    assert check(entry, "1.0", "3.1")[0].solved is True


@pytest.mark.parametrize(
    ("vector", "expected"),
    [
        (OPEN, adv.NOW),
        (HIGH, adv.SOON),
        (LOW, adv.NOTE),
        ("CVSS:4.0/AV:N/AC:L/AT:N/PR:N/UI:N/VC:N/VI:L/VA:N/E:A", adv.NOW),
        ("CVSS:4.0/AV:N/AC:L/AT:P/PR:N/UI:N/VC:H/VI:H/VA:H", adv.SOON),
        ("CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:N/A:H", adv.SOON),
    ],
)
def test_urgency(vector: str, expected: str) -> None:
    metrics = dict(part.split(":") for part in vector.split("/")[1:])
    assert adv.urgency(metrics) == expected


def test_german_text() -> None:
    metrics = dict(p.split(":") for p in "AV:N/PR:N/UI:R/C:H/I:L/A:N".split("/"))
    assert adv.describe(metrics) == (
        "Angreifer ohne Anmeldung können über das Netz Daten auslesen und einzelne "
        "Daten verändern. Dafür muss jemand mithelfen, etwa einen Link öffnen."
    )
