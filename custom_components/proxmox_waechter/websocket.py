"""WebSocket-Befehle der Karte."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .const import DOMAIN
from .coordinator import WaechterCoordinator

GUEST_ID = vol.All(str, vol.Match(r"^[0-9]{1,9}$"))
TEXT = vol.Any(None, str)


def signal(entry_id: str) -> str:
    """Das Signal, mit dem ein Eintrag neue Daten ankündigt."""
    return f"{DOMAIN}_{entry_id}"


@callback
def async_register(hass: HomeAssistant) -> None:
    """Alle Befehle anmelden."""
    for command in (ws_subscribe, ws_icons, ws_image, ws_update, ws_accept):
        websocket_api.async_register_command(hass, command)


def _coordinator(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> WaechterCoordinator | None:
    """Den gemeinten Eintrag finden, ohne Angabe den ersten geladenen."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is ConfigEntryState.LOADED and msg.get("entry_id") in (
            None,
            entry.entry_id,
        ):
            return entry.runtime_data
    connection.send_error(
        msg["id"], websocket_api.ERR_NOT_FOUND, "Proxmox Waechter ist nicht geladen"
    )
    return None


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/subscribe",
        vol.Optional("entry_id"): str,
    }
)
@callback
def ws_subscribe(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Snapshot sofort und nach jeder Änderung senden."""
    if (coordinator := _coordinator(hass, connection, msg)) is None:
        return
    entry = coordinator.config_entry

    @callback
    def send() -> None:
        # Der Coordinator wird bei jedem Senden frisch geholt. So überlebt das
        # Abo ein Neuladen des Eintrags, etwa nach geänderten Optionen.
        if entry.state is ConfigEntryState.LOADED:
            connection.send_message(
                websocket_api.event_message(
                    msg["id"], entry.runtime_data.current(connection.user.is_admin)
                )
            )

    connection.subscriptions[msg["id"]] = async_dispatcher_connect(
        hass, signal(entry.entry_id), send
    )
    connection.send_result(msg["id"])
    send()


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/icons"})
@callback
def ws_icons(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Die mitgelieferten Pixel-Icons."""
    connection.send_result(msg["id"], {"icons": hass.data[DOMAIN]["icons"]})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/image",
        vol.Required("guest"): GUEST_ID,
        vol.Optional("entry_id"): str,
    }
)
@callback
def ws_image(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Ein eigenes Bild; im Snapshot steht nur sein Prüfwert."""
    if (coordinator := _coordinator(hass, connection, msg)) is None:
        return
    image = coordinator.image(msg["guest"], connection.user.is_admin)
    connection.send_result(msg["id"], {"image": image})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/guest/update",
        vol.Required("guest"): GUEST_ID,
        vol.Optional("entry_id"): str,
        vol.Optional("name"): TEXT,
        vol.Optional("url"): TEXT,
        vol.Optional("icon"): TEXT,
        vol.Optional("image"): TEXT,
        vol.Optional("check"): bool,
        vol.Optional("hidden"): bool,
        vol.Optional("backup_check"): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_update(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Einen Gast einrichten oder ändern."""
    if (coordinator := _coordinator(hass, connection, msg)) is None:
        return
    changes = {
        key: value
        for key, value in msg.items()
        if key not in ("id", "type", "guest", "entry_id")
    }
    try:
        found = await coordinator.configure(msg["guest"], changes)
    except HomeAssistantError as err:
        connection.send_error(msg["id"], websocket_api.ERR_INVALID_FORMAT, str(err))
        return
    if not found:
        connection.send_error(
            msg["id"], websocket_api.ERR_NOT_FOUND, "Diesen Container gibt es nicht"
        )
        return
    connection.send_result(msg["id"], {})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/guest/accept",
        vol.Required("guests"): vol.All([GUEST_ID], vol.Length(min=1, max=1000)),
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_accept(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Vorschläge für mehrere Gäste übernehmen."""
    if (coordinator := _coordinator(hass, connection, msg)) is None:
        return
    await coordinator.accept(msg["guests"])
    connection.send_result(msg["id"], {})
