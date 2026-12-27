"""Zusammenspiel in Home Assistant."""

from __future__ import annotations

import base64
import struct
import zlib
from datetime import timedelta
from unittest.mock import MagicMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.proxmox_waechter import build_client
from custom_components.proxmox_waechter.client import (
    PveAuth,
    PveForbidden,
    PveUnreachable,
    SharedClient,
    TokenClient,
)
from custom_components.proxmox_waechter.const import DOMAIN

from .conftest import DATA
from .fake_pve import FakePve, guest


def png(width: int = 1, height: int = 1) -> str:
    def chunk(kind: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(kind + data)
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", crc)

    head = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    raw = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IEND", b"")
    return "data:image/png;base64," + base64.b64encode(raw).decode()


async def refresh(hass: HomeAssistant, entry: MockConfigEntry) -> dict:
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry.runtime_data.current()


def by_id(snapshot: dict, guest_id: str) -> dict:
    return next(g for g in snapshot["guests"] if g["id"] == guest_id)


async def call(client, **msg) -> dict:
    await client.send_json_auto_id(msg)
    return await client.receive_json()


async def test_snapshot(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    snapshot = await refresh(hass, entry)
    assert [g["id"] for g in snapshot["guests"]] == ["101", "103", "104", "106"]
    cloud = by_id(snapshot, "103")
    assert cloud["new"] is True
    assert cloud["ip"] == "192.168.1.103"
    assert cloud["suggestion"] == {
        "name": "Nextcloud",
        "icon": "wolke",
        "url": "https://192.168.1.103/",
        "url_ok": True,
    }
    assert by_id(snapshot, "104")["state"] == "Backup fehlgeschlagen"
    assert by_id(snapshot, "106")["level"] == "warn"
    assert by_id(snapshot, "101")["disk"] is None
    node = snapshot["nodes"][0]
    assert node["backup"]["ok"] == 3 and node["backup"]["total"] == 4
    assert len(node["cpu_history"]) == 48
    assert node["updates"] == 2
    assert [p["name"] for p in node["update_packages"]] == ["curl", "pve-manager"]
    assert node["update_packages"][0]["from"] is None
    assert node["updates_error"] is None and node["updates_checked"]
    assert snapshot["disks"][0]["wear"] == 4
    assert snapshot["disks"][0]["temperature"] == 41
    assert snapshot["power"] is None
    levels = [m["level"] for m in snapshot["messages"]]
    assert levels == sorted(levels, key=["fail", "warn", "ok"].index)
    assert snapshot["messages"][-1]["text"] == "1 VM und 3 Container laufen"


async def test_new_container_appears(
    hass: HomeAssistant, entry: MockConfigEntry, pve: FakePve
) -> None:
    pve.resources.append(guest(107, "jellyfin"))
    snapshot = await refresh(hass, entry)
    fresh = by_id(snapshot, "107")
    assert fresh["new"] and fresh["suggestion"]["url"] == "http://192.168.1.107:8096/"


async def test_accept_only_reachable_url(
    hass: HomeAssistant, entry: MockConfigEntry, web: dict, hass_ws_client
) -> None:
    web["http://192.168.1.104:8000/"] = False
    coordinator = entry.runtime_data
    for _ in range(2):
        coordinator._due.pop("web", None)
        await refresh(hass, entry)
    client = await hass_ws_client(hass)
    answer = await call(
        client, type=f"{DOMAIN}/guest/accept", guests=["101", "103", "104", "106"]
    )
    assert answer["success"]
    snapshot = coordinator.current()
    assert not any(g["new"] for g in snapshot["guests"])
    assert by_id(snapshot, "103")["name"] == "Nextcloud"
    assert by_id(snapshot, "103")["web"]["url"] == "https://192.168.1.103/"
    assert by_id(snapshot, "104")["web"]["url"] is None


async def test_deleted_number_asks_again(
    hass: HomeAssistant, entry: MockConfigEntry, pve: FakePve
) -> None:
    coordinator = entry.runtime_data
    await coordinator.configure("103", {"name": "Cloud", "url": "https://c.test/"})
    gone = [r for r in pve.resources if r.get("vmid") != 103]
    old, pve.resources = pve.resources, gone
    for _ in range(3):
        await refresh(hass, entry)
    pve.resources = old
    back = by_id(await refresh(hass, entry), "103")
    assert back["new"] and back["reused"]
    assert back["web"]["url"] is None
    assert back["suggestion"]["url"] == "https://c.test/"
    await coordinator.accept(["103"])
    assert by_id(coordinator.current(), "103")["new"]
    await coordinator.configure("103", {"name": "Neu"})
    fresh = by_id(coordinator.current(), "103")
    assert fresh["name"] == "Neu" and fresh["web"]["url"] is None
    assert not fresh["reused"]


async def test_rename_keeps_settings(
    hass: HomeAssistant, entry: MockConfigEntry, pve: FakePve
) -> None:
    await entry.runtime_data.configure("103", {"url": "https://c.test/"})
    pve.resources[1]["name"] = "wolke2"
    kept = by_id(await refresh(hass, entry), "103")
    assert kept["name"] == "wolke2" and kept["web"]["url"] == "https://c.test/"


async def test_empty_list_is_no_deletion(
    hass: HomeAssistant, entry: MockConfigEntry, pve: FakePve
) -> None:
    await entry.runtime_data.configure("103", {"url": "https://c.test/"})
    old, pve.resources = pve.resources, []
    for _ in range(4):
        snapshot = await refresh(hass, entry)
    assert snapshot["messages"][0]["code"] == "no_guests"
    pve.resources = old
    assert not by_id(await refresh(hass, entry), "103")["new"]


async def test_web_down_after_two_misses(
    hass: HomeAssistant, entry: MockConfigEntry, web: dict
) -> None:
    coordinator = entry.runtime_data
    await coordinator.configure("103", {"url": "https://c.test/"})
    snapshot = await refresh(hass, entry)
    assert by_id(snapshot, "103")["web"]["ok"] is True
    web["https://c.test/"] = False
    coordinator._due.pop("web")
    assert by_id(await refresh(hass, entry), "103")["level"] == "ok"
    coordinator._due.pop("web")
    down = by_id(await refresh(hass, entry), "103")
    assert down["level"] == "fail" and down["state"] == "Webseite antwortet nicht"


async def test_backup_can_be_ignored(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    await entry.runtime_data.configure("104", {"backup_check": False})
    assert by_id(entry.runtime_data.current(), "104")["level"] == "ok"


async def test_outage_keeps_last_values(
    hass: HomeAssistant, entry: MockConfigEntry, pve: FakePve
) -> None:
    pve.error = PveUnreachable("Proxmox nicht erreichbar")
    snapshot = await refresh(hass, entry)
    assert snapshot["online"] is False
    assert snapshot["error"] == "Proxmox nicht erreichbar"
    assert snapshot["guests"]


async def test_missing_rights_do_not_break(
    hass: HomeAssistant, entry: MockConfigEntry, pve: FakePve
) -> None:
    pve.forbidden = {"nodes/pve/tasks", "nodes/pve/disks/list", "nodes/pve/apt/update"}
    coordinator = entry.runtime_data
    coordinator._due.clear()
    snapshot = await refresh(hass, entry)
    node = snapshot["nodes"][0]
    assert snapshot["online"]
    assert node["updates"] is None and node["update_packages"] is None
    assert node["updates_error"]["code"] == "permission"


async def test_subscribe_and_icons(
    hass: HomeAssistant, entry: MockConfigEntry, hass_ws_client
) -> None:
    client = await hass_ws_client(hass)
    assert (await call(client, type=f"{DOMAIN}/subscribe"))["success"]
    assert (await client.receive_json())["event"]["version"] == 1
    await entry.runtime_data.configure("103", {"name": "Neu"})
    event = (await client.receive_json())["event"]
    assert by_id(event, "103")["name"] == "Neu"
    icons = (await call(client, type=f"{DOMAIN}/icons"))["result"]["icons"]
    assert "kiste" in icons


@pytest.mark.parametrize(
    "change",
    [
        {"url": "javascript:alert(1)"},
        {"icon": "../x"},
        {"name": "x" * 65},
        {"image": "https://evil.test/x.png"},
        {"image": "data:image/svg+xml;base64,PHN2Zz4="},
        {"image": "data:image/png;base64,PHN2Zz4="},
        {"image": png(5000, 5000)},
        {"image": "data:image/png;base64," + "A" * 200000},
    ],
)
async def test_bad_input_is_refused(
    hass: HomeAssistant, entry: MockConfigEntry, hass_ws_client, change: dict
) -> None:
    client = await hass_ws_client(hass)
    answer = await call(client, type=f"{DOMAIN}/guest/update", guest="103", **change)
    assert not answer["success"]
    assert by_id(entry.runtime_data.current(), "103")["new"]


async def test_good_image_and_unknown_guest(
    hass: HomeAssistant, entry: MockConfigEntry, hass_ws_client
) -> None:
    client = await hass_ws_client(hass)
    kind = f"{DOMAIN}/guest/update"
    assert (await call(client, type=kind, guest="103", image=png()))["success"]
    assert not (await call(client, type=kind, guest="999", name="x"))["success"]
    assert not (await call(client, type=kind, guest="1/../2", name="x"))["success"]


async def test_only_admins_may_change(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    hass_ws_client,
    hass_read_only_access_token: str,
) -> None:
    client = await hass_ws_client(hass, hass_read_only_access_token)
    for msg in (
        {"type": f"{DOMAIN}/guest/update", "guest": "103", "name": "x"},
        {"type": f"{DOMAIN}/guest/accept", "guests": ["103"]},
    ):
        answer = await call(client, **msg)
        assert answer["error"]["code"] == "unauthorized"


async def test_settings_survive_reload(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    await entry.runtime_data.configure("103", {"name": "Bleibt"})
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert by_id(entry.runtime_data.current(), "103")["name"] == "Bleibt"


async def test_subscription_survives_reload(
    hass: HomeAssistant, entry: MockConfigEntry, hass_ws_client
) -> None:
    client = await hass_ws_client(hass)
    assert (await call(client, type=f"{DOMAIN}/subscribe"))["success"]
    await client.receive_json()
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    await entry.runtime_data.configure("103", {"name": "Danach"})
    names = set()
    while "Danach" not in names:
        event = await client.receive_json(timeout=5)
        names.add(by_id(event["event"], "103")["name"])


async def test_power_from_options(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    hass.states.async_set("sensor.watt", "0.074", {"unit_of_measurement": "kW"})
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    done = await hass.config_entries.options.async_configure(
        flow["flow_id"],
        {"power_entity": "sensor.watt", "read_disks": False, "backup_hours": 48},
    )
    assert done["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done(wait_background_tasks=True)
    snapshot = entry.runtime_data.current()
    assert snapshot["power"]["watts"] == 74
    assert snapshot["disks"] == []
    hass.states.async_set("sensor.watt", "80", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    assert entry.runtime_data.current()["power"]["watts"] == 80


async def test_options_refuse_bad_url(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        flow["flow_id"],
        {"read_disks": True, "backup_hours": 36, "pve_url": "javascript:x"},
    )
    assert result["errors"] == {"pve_url": "invalid_url"}


async def test_polls_on_its_own(
    hass: HomeAssistant, entry: MockConfigEntry, pve: FakePve, freezer
) -> None:
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    pve.calls.clear()
    freezer.tick(timedelta(seconds=40))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert "cluster/resources" in pve.calls


FORM = {k: v for k, v in DATA.items() if k != "source"}


async def test_token_flow(hass: HomeAssistant, pve: FakePve) -> None:
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert flow["step_id"] == "token"
    configure = hass.config_entries.flow.async_configure
    bad = await configure(
        flow["flow_id"], FORM | {"host": "https://x", "token_id": "root"}
    )
    assert set(bad["errors"]) == {"host", "token_id"}
    where = "custom_components.proxmox_waechter"
    for error, key in (
        (PveAuth("x"), "invalid_auth"),
        (PveUnreachable("x"), "cannot_connect"),
        (PveForbidden("x"), "no_rights"),
    ):
        pve.error = error
        with patch(f"{where}.config_flow.build_client", return_value=pve):
            result = await configure(flow["flow_id"], FORM)
        assert result["errors"] == {"base": key}
    pve.error = None
    with (
        patch(f"{where}.config_flow.build_client", return_value=pve),
        patch(f"{where}.async_setup_entry", return_value=True),
    ):
        result = await configure(flow["flow_id"], FORM)
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_refused_token_asks_again(
    hass: HomeAssistant, entry: MockConfigEntry, pve: FakePve
) -> None:
    pve.error = PveAuth("Zugangsdaten abgelehnt")
    await refresh(hass, entry)
    flows = hass.config_entries.flow.async_progress()
    assert [f["context"]["source"] for f in flows] == ["reauth"]


async def test_token_client_reads_only(
    hass: HomeAssistant, aioclient_mock, caplog
) -> None:
    url = "https://pve.test:8006/api2/json/version"
    client = build_client(hass, DATA)
    assert isinstance(client, TokenClient)
    aioclient_mock.get(url, json={"data": {"version": "9"}})
    assert await client.get("version") == {"version": "9"}
    method, _, _, headers = aioclient_mock.mock_calls[0]
    assert method.upper() == "GET"
    assert headers["Authorization"] == "PVEAPIToken=ha@pve!karte=12345678-aaaa"
    for status, error in ((401, PveAuth), (403, PveForbidden)):
        aioclient_mock.clear_requests()
        aioclient_mock.get(url, status=status)
        with pytest.raises(error):
            await client.get("version")
    assert "12345678-aaaa" not in caplog.text


async def test_shared_connection(hass: HomeAssistant, pve: FakePve) -> None:
    calls = []

    class Api:
        base_url = "https://10.0.0.1:8006/api2/json"

        async def request(self, method: str, path: str):
            calls.append((method, path))
            return await pve.get(path)

    other = MockConfigEntry(domain="proxmoxve_custom", title="Mein PVE")
    other.add_to_hass(hass)
    client = SharedClient(hass, other.entry_id)
    with pytest.raises(PveUnreachable):
        await client.get("cluster/resources")
    holder = MagicMock()
    holder.get_api_client.return_value = Api()
    other.runtime_data = {"proxmox_client": holder}
    other.mock_state(hass, ConfigEntryState.LOADED)

    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert flow["type"] is FlowResultType.MENU
    configure = hass.config_entries.flow.async_configure
    form = await configure(flow["flow_id"], {"next_step_id": "shared"})
    with patch(
        "custom_components.proxmox_waechter.async_setup_entry", return_value=True
    ):
        done = await configure(form["flow_id"], {"shared_entry_id": other.entry_id})
    assert done["title"] == "Mein PVE"
    assert client.web_url == "https://10.0.0.1:8006"
    await client.get("nodes/pve/rrddata", {"timeframe": "day"})
    assert calls[-1] == ("GET", "nodes/pve/rrddata?timeframe=day")
    assert {method for method, _ in calls} == {"GET"}
