"""Nachrichten aufs Handy."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.proxmox_waechter.alerts import WaechterNotifier, notify_store
from custom_components.proxmox_waechter.client import PveUnreachable
from custom_components.proxmox_waechter.const import NOTIFY_TICKS

from .fake_pve import GB, FakePve, guest

PHONE = "handy"


class Phone:
    """Merkt sich, was ankommt."""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.broken = False

    async def receive(self, call: ServiceCall) -> None:
        if self.broken:
            raise HomeAssistantError("kein Netz")
        self.calls.append(dict(call.data))

    def take(self) -> list[dict]:
        calls, self.calls = self.calls, []
        return calls


@pytest.fixture
def phone(hass: HomeAssistant):
    receiver = Phone()
    hass.services.async_register("notify", "mobile_app_test", receiver.receive)
    with patch.object(WaechterNotifier, "_service", return_value="mobile_app_test"):
        yield receiver


def options(hass: HomeAssistant, entry: MockConfigEntry, **extra) -> None:
    hass.config_entries.async_update_entry(
        entry, options={"notify_devices": [PHONE], **extra}
    )


async def start(hass: HomeAssistant, entry: MockConfigEntry, **extra):
    """Nur mit dem gescheiterten Backup von 104 als Störung."""
    options(hass, entry, **extra)
    notifier = WaechterNotifier(hass, entry.runtime_data)
    await notifier.load()
    return notifier


async def rounds(entry: MockConfigEntry, notifier, count: int = NOTIFY_TICKS) -> None:
    await entry.runtime_data.async_refresh()
    for _ in range(count):
        await notifier.tick()


async def test_one_message_for_all_faults(
    hass: HomeAssistant, entry: MockConfigEntry, pve: FakePve, phone: Phone
) -> None:
    notifier = await start(hass, entry, notify_path="/lovelace/proxmox")
    await rounds(entry, notifier, NOTIFY_TICKS - 1)
    assert [c["title"] for c in phone.take()] == ["👋 Proxmox Waechter"]
    await rounds(entry, notifier, 1)
    (first,) = phone.take()
    assert first["title"] == "🔴 Proxmox: 1 Störung"
    assert first["message"] == "💾 paperless-ngx: Backup fehlgeschlagen"
    assert first["data"]["channel"] == "Proxmox Störungen"
    assert first["data"]["importance"] == "high"
    assert first["data"]["notification_icon"] == "mdi:eye"
    assert first["data"]["priority"] == "high" and first["data"]["ttl"] == 0
    assert first["data"]["clickAction"] == "/lovelace/proxmox"
    await rounds(entry, notifier, 20)
    assert not phone.take()

    storage = pve.resources[-1]
    storage["disk"] = 97 * GB
    await rounds(entry, notifier)
    (second,) = phone.take()
    assert second["title"] == "🔴 Proxmox: 2 Störungen"
    assert second["message"].startswith("📊 Speicher local-lvm")
    assert second["data"]["tag"] == first["data"]["tag"]

    storage["disk"] = 50 * GB
    await rounds(entry, notifier)
    (third,) = phone.take()
    assert third["title"] == "🔴 Proxmox: 1 Störung"
    assert third["data"]["alert_once"] is True and "priority" not in third["data"]

    await entry.runtime_data.configure("104", {"backup_check": False})
    await rounds(entry, notifier)
    (last,) = phone.take()
    assert last["message"] == "clear_notification"
    assert last["data"]["tag"] == first["data"]["tag"]


async def test_warnings_only_when_wanted(
    hass: HomeAssistant, entry: MockConfigEntry, phone: Phone
) -> None:
    await rounds(entry, await start(hass, entry))
    assert "Updates" not in phone.take()[-1]["message"]
    await rounds(entry, await start(hass, entry, notify_warnings=True))
    warnings, updates = phone.take()
    assert warnings["title"] == "⚠️ Proxmox: 1 Warnung"
    assert warnings["message"] == "📊 immich: Disk zu 90 % voll"
    assert warnings["data"]["channel"] == "Proxmox Warnungen"
    assert warnings["data"]["importance"] == "default"
    assert updates["title"] == "⬆️ Proxmox: Updates verfügbar"
    assert updates["message"] == "🖥️ pve: 2 Updates verfügbar"
    assert updates["data"]["channel"] == "Proxmox Updates"
    assert updates["data"]["importance"] == "low"
    assert updates["data"]["priority"] == "high" and updates["data"]["ttl"] == 0
    assert updates["data"]["tag"] != warnings["data"]["tag"]


async def test_restart_repeats_nothing(
    hass: HomeAssistant, entry: MockConfigEntry, phone: Phone
) -> None:
    await rounds(entry, await start(hass, entry))
    assert len(phone.take()) == 2
    await rounds(entry, await start(hass, entry), 10)
    assert not phone.take()


async def test_failed_send_is_repeated(
    hass: HomeAssistant, entry: MockConfigEntry, phone: Phone
) -> None:
    notifier = await start(hass, entry)
    phone.broken = True
    await rounds(entry, notifier, 10)
    phone.broken = False
    await notifier.tick()
    assert [c["title"] for c in phone.take()] == [
        "👋 Proxmox Waechter",
        "🔴 Proxmox: 1 Störung",
    ]


async def test_offline(
    hass: HomeAssistant, entry: MockConfigEntry, pve: FakePve, phone: Phone
) -> None:
    notifier = await start(hass, entry)
    await rounds(entry, notifier)
    phone.take()
    pve.error = PveUnreachable("weg")
    await rounds(entry, notifier, NOTIFY_TICKS - 1)
    assert not phone.take()
    await rounds(entry, notifier, 1)
    (call,) = phone.take()
    assert call["message"].split("\n") == [
        "🔌 Proxmox antwortet nicht",
        "💾 paperless-ngx: Backup fehlgeschlagen",
    ]
    pve.error = None
    await rounds(entry, notifier)
    assert phone.take()[-1]["title"] == "🔴 Proxmox: 1 Störung"


def stop(pve: FakePve, **extra) -> dict:
    item = next(r for r in pve.resources if r.get("vmid") == 103)
    item.update(status="stopped", uptime=0, **extra)
    return item


async def test_crashed_guest(
    hass: HomeAssistant, entry: MockConfigEntry, pve: FakePve, phone: Phone
) -> None:
    notifier = await start(hass, entry)
    await rounds(entry, notifier)
    phone.take()
    pve.paths["nodes/pve/tasks"] = [
        {"type": "vzshutdown", "starttime": 1},
        {"type": "vzstart", "starttime": 2},
        {"type": "vncproxy", "starttime": 3},
    ]
    item = stop(pve)
    await rounds(entry, notifier)
    assert "⏹️ nextcloud: läuft nicht mehr" in phone.take()[-1]["message"]
    item["status"] = "running"
    await rounds(entry, notifier)
    assert "nextcloud" not in phone.take()[-1]["message"]


async def test_guest_stopped_on_purpose_or_by_backup(
    hass: HomeAssistant, entry: MockConfigEntry, pve: FakePve, phone: Phone
) -> None:
    notifier = await start(hass, entry)
    await rounds(entry, notifier)
    phone.take()
    item = stop(pve, lock="backup")
    await rounds(entry, notifier, 10)
    assert not phone.take()
    item["lock"] = None
    pve.paths["nodes/pve/tasks"] = [{"type": "vzshutdown", "starttime": 5}]
    await rounds(entry, notifier, 10)
    assert not phone.take()


async def test_deleted_guest_is_no_failure(
    hass: HomeAssistant, entry: MockConfigEntry, pve: FakePve, phone: Phone
) -> None:
    notifier = await start(hass, entry)
    await rounds(entry, notifier)
    phone.take()
    pve.resources = [r for r in pve.resources if r.get("vmid") != 103]
    await rounds(entry, notifier, 10)
    assert not phone.take()


async def test_many_problems_are_shortened(
    hass: HomeAssistant, entry: MockConfigEntry, pve: FakePve, phone: Phone
) -> None:
    pve.resources += [guest(n, f"app{n}", disk=9.8 * GB) for n in range(200, 212)]
    await rounds(entry, await start(hass, entry))
    lines = phone.take()[-1]["message"].split("\n")
    assert len(lines) == 8 and lines[-1] == "und 6 weitere"


async def test_real_companion_app(
    hass: HomeAssistant, entry: MockConfigEntry, aioclient_mock
) -> None:
    """Über das echte mobile_app: Gerät wählen, senden, bis zur Push-Adresse."""
    # mobile_app zieht große Pakete nach, die für die übrigen Tests unnötig sind.
    pytest.importorskip("homeassistant.components.mobile_app", exc_type=ImportError)
    aioclient_mock.post("https://push.test/", json={}, status=201)
    app = MockConfigEntry(
        domain="mobile_app",
        title="Pixel",
        data={
            "app_data": {"push_token": "t", "push_url": "https://push.test/"},
            "app_id": "io.test",
            "app_name": "HA",
            "app_version": "1",
            "device_id": "abc",
            "device_name": "Pixel",
            "manufacturer": "Google",
            "model": "Pixel",
            "os_name": "Android",
            "os_version": "16",
            "supports_encryption": False,
            "user_id": "u",
            "webhook_id": "hook",
        },
    )
    app.add_to_hass(hass)
    assert await async_setup_component(hass, "mobile_app", {})
    await hass.async_block_till_done()
    device = dr.async_entries_for_config_entry(dr.async_get(hass), app.entry_id)[0]
    hass.config_entries.async_update_entry(
        entry, options={"notify_devices": [device.id]}
    )
    notifier = WaechterNotifier(hass, entry.runtime_data)
    await rounds(entry, notifier)
    sent = [call[2] for call in aioclient_mock.mock_calls]
    assert [s["title"] for s in sent] == [
        "👋 Proxmox Waechter",
        "🔴 Proxmox: 1 Störung",
    ]


async def test_options_start_and_stop_it(
    hass: HomeAssistant, entry: MockConfigEntry, phone: Phone, freezer
) -> None:
    async def save(**chosen) -> dict:
        flow = await hass.config_entries.options.async_init(entry.entry_id)
        done = await hass.config_entries.options.async_configure(
            flow["flow_id"],
            {
                "read_disks": True,
                "backup_hours": 36,
                "notify_warnings": False,
                **chosen,
            },
        )
        await hass.async_block_till_done(wait_background_tasks=True)
        return done

    async def minute() -> None:
        freezer.tick(61)
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)

    for wrong in ("https://boese.test/", "//boese.test/", "lovelace"):
        refused = await save(notify_devices=[PHONE], notify_path=wrong)
        assert refused["errors"] == {"notify_path": "invalid_path"}
    await save(notify_devices=[PHONE])
    await minute()
    assert phone.take()[0]["title"] == "👋 Proxmox Waechter"
    await save(notify_devices=[])
    assert "notify_devices" not in entry.options
    for _ in range(8):
        await minute()
    assert not phone.take()


async def test_apps_in_their_own_channels(
    hass: HomeAssistant, entry: MockConfigEntry, phone: Phone
) -> None:
    apps = {"checked": "x", "error": None, "items": []}

    def item(number: str, level: str, version: str | None = "1.0", light=0) -> dict:
        states = {
            "fail": "Sofort updaten",
            "warn": "Bald updaten",
            "upd": "Update verfügbar",
        }
        return {
            "guest": number,
            "level": level,
            "state": states.get(level, "aktuell"),
            "version": version,
            "cves": [{"level": "info"}] * light,
        }

    def current() -> dict:
        return {**entry.runtime_data.data, "online": True, "apps": apps}

    async def told(notifier: WaechterNotifier) -> dict[str, tuple[str, list[str]]]:
        for _ in range(NOTIFY_TICKS):
            await notifier.tick()
        return {
            call["data"]["channel"].split()[1]: (
                call.get("title"),
                call["message"].split("\n"),
            )
            for call in phone.take()
        }

    apps["items"] = [
        item("103", "fail"),
        item("106", "warn"),
        item("104", "upd"),
        item("101", "ok", light=1),
    ]
    with patch.object(entry.runtime_data, "current", current):
        sent = await told(await start(hass, entry))
        assert sent["Sicherheit"] == (
            "🛡️ Proxmox: Lücken in 1 App",
            ["🔴 nextcloud: sofort updaten"],
        )
        assert "Updates" not in sent
        notifier = await start(hass, entry, notify_warnings=True)
        sent = await told(notifier)
        assert sent["Sicherheit"] == (
            "🛡️ Proxmox: Lücken in 3 Apps",
            [
                "🟠 immich: bald updaten",
                "🟡 haos: leichte Lücke",
                "🔴 nextcloud: sofort updaten",
            ],
        )
        assert "📦 paperless-ngx: Update verfügbar" in sent["Updates"][1]
        assert not any("Lücke" in line for line in sent["Warnungen"][1])

        # Nach einem Neustart ist erst nichts bekannt, das ist keine Entwarnung.
        everything = apps["items"]
        apps |= {"checked": None, "items": []}
        notifier = await start(hass, entry, notify_warnings=True)
        assert await told(notifier) == {}
        apps |= {"checked": "x", "error": "GitHub antwortet nicht"}
        apps["items"] = [*everything[:2], item("104", "off", None), everything[3]]
        assert await told(notifier) == {}

        # Dieselbe Version ohne lesbare Einträge ist auch keine Entwarnung.
        apps |= {"error": None}
        apps["items"] = [item("103", "off"), *everything[1:3], item("101", "off")]
        notifier = await start(hass, entry, notify_warnings=True)
        assert await told(notifier) == {}

        # Ein Update mit leichter Lücke steht nur unter Sicherheit.
        apps["items"] = [everything[0], item("104", "upd", light=2)]
        apps["items"].append(item("101", "off", "1.1"))
        await entry.runtime_data.configure("103", {"hidden": True})
        sent = await told(notifier)
        assert sent["Sicherheit"][1] == [
            "🟡 paperless-ngx: 2 leichte Lücken, Update verfügbar",
            # 106 fehlt in der Antwort, darüber ist nichts Neues bekannt.
            "🟠 immich: bald updaten",
        ]
        assert sent["Updates"][1] == ["🖥️ pve: 2 Updates verfügbar"]


async def test_old_store_is_no_problem(
    hass: HomeAssistant, entry: MockConfigEntry, phone: Phone
) -> None:
    store = notify_store(hass, entry.entry_id)
    await store.async_save({"active": {}, "expected": [], "shown": {PHONE: ["x"]}})
    await rounds(entry, await start(hass, entry))
    assert phone.take()[-1]["title"] == "🔴 Proxmox: 1 Störung"
