"""Proxmox Waechter: Dashboard-Karte mit eigener, rein lesender Datenquelle."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.typing import ConfigType

from . import websocket
from .alerts import WaechterNotifier, notify_store
from .client import PveClient, SharedClient, TokenClient
from .const import (
    CARD_FILE,
    CONF_ENERGY,
    CONF_FINGERPRINT,
    CONF_GPU_POWER,
    CONF_NOTIFY_DEVICES,
    CONF_POWER,
    CONF_SHARED_ENTRY,
    CONF_SOURCE,
    CONF_TOKEN_ID,
    CONF_TOKEN_SECRET,
    DOMAIN,
    LOGGER,
    NOTIFY_INTERVAL,
    POWER_DELAY,
    SOURCE_SHARED,
)
from .coordinator import WaechterConfigEntry, WaechterCoordinator
from .store import WaechterStore

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
HERE = Path(__file__).parent


def _read_files() -> dict[str, Any]:
    card = HERE / "frontend" / CARD_FILE
    return {
        "icons": json.loads((HERE / "data/icons.json").read_text("utf-8"))["icons"],
        "apps": json.loads((HERE / "data/apps.json").read_text("utf-8"))["apps"],
        "card": hashlib.sha256(card.read_bytes()).hexdigest()[:12]
        if card.is_file()
        else None,
    }


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Karte ausliefern und Befehle anmelden, einmal für alle Einträge."""
    files = hass.data[DOMAIN] = await hass.async_add_executor_job(_read_files)
    websocket.async_register(hass)
    if files["card"]:
        url = f"/{DOMAIN}/{CARD_FILE}"
        await hass.http.async_register_static_paths(
            [StaticPathConfig(url, str(HERE / "frontend" / CARD_FILE), True)]
        )
        # Der Prüfwert in der Adresse sorgt nach einem Update für die neue Datei.
        add_extra_js_url(hass, f"{url}?v={files['card']}")
    else:
        LOGGER.error("Die Datei der Karte fehlt, bitte die Integration neu laden")
    return True


def build_client(hass: HomeAssistant, data: dict[str, Any]) -> PveClient:
    """Den gewählten Zugang herstellen."""
    if data[CONF_SOURCE] == SOURCE_SHARED:
        return SharedClient(hass, data[CONF_SHARED_ENTRY])
    return TokenClient(
        hass,
        data[CONF_HOST],
        data[CONF_PORT],
        data[CONF_TOKEN_ID],
        data[CONF_TOKEN_SECRET],
        data.get(CONF_FINGERPRINT),
    )


async def async_setup_entry(hass: HomeAssistant, entry: WaechterConfigEntry) -> bool:
    """Einen Proxmox-Zugang einrichten."""
    store = WaechterStore(hass, entry.entry_id)
    await store.load()
    files = hass.data[DOMAIN]
    coordinator = WaechterCoordinator(
        hass,
        entry,
        build_client(hass, dict(entry.data)),
        store,
        files["icons"],
        files["apps"],
    )
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    # Ohne Zuhörer fragt der Coordinator nicht weiter ab, und dann würden
    # Messpunkte und verschwundene Container fehlen, solange niemand schaut.
    @callback
    def announce() -> None:
        async_dispatcher_send(hass, websocket.signal(entry.entry_id))

    entry.async_on_unload(coordinator.async_add_listener(announce))

    watched = [
        entity
        for key in (CONF_POWER, CONF_ENERGY, CONF_GPU_POWER)
        if (entity := entry.options.get(key))
    ]
    if watched:
        # Manche Steckdosen melden jede Sekunde. Gesammelt geht höchstens alle
        # paar Sekunden eine Nachricht an die offenen Karten.
        waiting: list[CALLBACK_TYPE] = []

        @callback
        def send(_now: datetime) -> None:
            waiting.clear()
            coordinator.push()

        @callback
        def changed(_event: Event) -> None:
            if not waiting:
                waiting.append(async_call_later(hass, POWER_DELAY, send))

        @callback
        def cancel() -> None:
            for stop in waiting:
                stop()

        entry.async_on_unload(async_track_state_change_event(hass, watched, changed))
        entry.async_on_unload(cancel)

    if entry.options.get(CONF_NOTIFY_DEVICES):
        notifier = WaechterNotifier(hass, coordinator)
        await notifier.load()
        entry.async_on_unload(
            async_track_time_interval(
                hass, notifier.tick, NOTIFY_INTERVAL, cancel_on_shutdown=True
            )
        )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: WaechterConfigEntry) -> bool:
    """Beim Entladen den letzten Stand sichern."""
    await entry.runtime_data.store.save_now()
    return True


async def async_remove_entry(hass: HomeAssistant, entry: WaechterConfigEntry) -> None:
    """Gespeicherte Einstellungen mit dem Eintrag löschen."""
    await WaechterStore(hass, entry.entry_id).remove()
    await notify_store(hass, entry.entry_id).async_remove()
