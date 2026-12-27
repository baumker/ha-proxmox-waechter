"""Einrichtung und Optionen."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    SOURCE_REAUTH,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import callback
from homeassistant.helpers import selector

from . import build_client
from .client import (
    HOST,
    SECRET,
    TOKEN_ID,
    PveAuth,
    PveCertificate,
    PveError,
    PveForbidden,
    PveUnreachable,
    read_fingerprint,
)
from .const import (
    CONF_APP_SECURITY,
    CONF_APP_UPDATES,
    CONF_BACKUP_HOURS,
    CONF_ENERGY,
    CONF_FINGERPRINT,
    CONF_GPU_POWER,
    CONF_NOTIFY_DEVICES,
    CONF_NOTIFY_PATH,
    CONF_NOTIFY_WARNINGS,
    CONF_POWER,
    CONF_PVE_URL,
    CONF_READ_DISKS,
    CONF_SHARED_ENTRY,
    CONF_SOURCE,
    CONF_TOKEN_ID,
    CONF_TOKEN_SECRET,
    DEFAULT_BACKUP_HOURS,
    DEFAULT_PORT,
    DOMAIN,
    SHARED_DOMAIN,
    SOURCE_SHARED,
    SOURCE_TOKEN,
)
from .coordinator import WaechterConfigEntry
from .parse import valid_url

PASSWORD = selector.TextSelector(
    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
)

PHONES = selector.DeviceSelector(
    selector.DeviceSelectorConfig(
        filter=selector.DeviceFilterSelectorConfig(integration="mobile_app"),
        multiple=True,
    )
)


def _sensor(device_class: str) -> selector.EntitySelector:
    return selector.EntitySelector(
        selector.EntitySelectorConfig(domain="sensor", device_class=device_class)
    )


class WaechterConfigFlow(ConfigFlow, domain=DOMAIN):
    """Zugang zu Proxmox einrichten."""

    VERSION = 1

    def __init__(self) -> None:
        """Zwischenstand, während ein Zertifikat bestätigt wird."""
        self._pending: dict[str, Any] = {}
        self._fingerprint = ""

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: WaechterConfigEntry) -> WaechterOptions:
        """Optionen öffnen."""
        return WaechterOptions()

    async def _check(self, data: dict[str, Any]) -> str | None:
        """Zugang ausprobieren; liefert einen Fehlerschlüssel oder None."""
        try:
            found = await build_client(self.hass, data).get("cluster/resources")
        except PveAuth:
            return "invalid_auth"
        except PveCertificate:
            return "certificate"
        except PveUnreachable:
            return "cannot_connect"
        except PveForbidden:
            return "no_rights"
        except PveError:
            return "unknown"
        return None if found else "no_rights"

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Verbindung mitbenutzen oder eigenen Token eingeben."""
        if self._shared_entries():
            return self.async_show_menu(
                step_id="user", menu_options=[SOURCE_SHARED, SOURCE_TOKEN]
            )
        return await self.async_step_token()

    def _shared_entries(self) -> dict[str, str]:
        return {
            entry.entry_id: entry.title
            for entry in self.hass.config_entries.async_entries(SHARED_DOMAIN)
            if entry.state is ConfigEntryState.LOADED
        }

    async def async_step_shared(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Die Verbindung von Proxmox VE Custom verwenden."""
        entries = self._shared_entries()
        errors: dict[str, str] = {}
        if user_input is not None:
            chosen = user_input[CONF_SHARED_ENTRY]
            data = {CONF_SOURCE: SOURCE_SHARED, CONF_SHARED_ENTRY: chosen}
            await self.async_set_unique_id(f"shared_{chosen}")
            self._abort_if_unique_id_configured()
            if error := await self._check(data):
                errors["base"] = error
            else:
                return self.async_create_entry(
                    title=entries.get(chosen, "Proxmox"), data=data
                )
        return self.async_show_form(
            step_id="shared",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_SHARED_ENTRY, default=next(iter(entries), vol.UNDEFINED)
                    ): vol.In(entries)
                }
            ),
            errors=errors,
        )

    async def async_step_token(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Eigener API-Token."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {
                CONF_SOURCE: SOURCE_TOKEN,
                **user_input,
                CONF_HOST: user_input[CONF_HOST].strip().lower(),
                CONF_TOKEN_ID: user_input[CONF_TOKEN_ID].strip(),
                CONF_TOKEN_SECRET: user_input[CONF_TOKEN_SECRET].strip(),
            }
            if not HOST.match(data[CONF_HOST]):
                errors[CONF_HOST] = "invalid_host"
            if not TOKEN_ID.match(data[CONF_TOKEN_ID]):
                errors[CONF_TOKEN_ID] = "invalid_token_id"
            if not SECRET.match(data[CONF_TOKEN_SECRET]):
                errors[CONF_TOKEN_SECRET] = "invalid_secret"
            if not errors:
                await self.async_set_unique_id(f"{data[CONF_HOST]}:{data[CONF_PORT]}")
                self._abort_if_unique_id_configured()
                error = await self._check(data)
                if error == "certificate":
                    return await self._ask_certificate(data)
                if error:
                    errors["base"] = error
                else:
                    return self.async_create_entry(title=data[CONF_HOST], data=data)
        schema = vol.Schema(
            {
                vol.Required(CONF_HOST): str,
                vol.Required(CONF_PORT, default=DEFAULT_PORT): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=65535)
                ),
                vol.Required(CONF_TOKEN_ID): str,
                vol.Required(CONF_TOKEN_SECRET): PASSWORD,
            }
        )
        shown = {
            key: value
            for key, value in (user_input or {}).items()
            if key != CONF_TOKEN_SECRET
        }
        return self.async_show_form(
            step_id="token",
            data_schema=self.add_suggested_values_to_schema(schema, shown),
            errors=errors,
        )

    async def _ask_certificate(self, data: dict[str, Any]) -> ConfigFlowResult:
        """Den Fingerabdruck holen, der Token geht dabei nicht mit."""
        self._pending = data
        try:
            self._fingerprint = await read_fingerprint(data[CONF_HOST], data[CONF_PORT])
        except PveUnreachable:
            return self.async_abort(reason="cannot_connect")
        return await self.async_step_certificate()

    async def async_step_certificate(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ein selbst erstelltes Zertifikat vergleichen und bestätigen lassen."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {**self._pending, CONF_FINGERPRINT: self._fingerprint}
            if error := await self._check(data):
                errors["base"] = error
            elif self.source == SOURCE_REAUTH:
                return self.async_update_reload_and_abort(
                    self._get_reauth_entry(), data=data
                )
            else:
                return self.async_create_entry(title=data[CONF_HOST], data=data)
        shown = self._fingerprint.upper()
        return self.async_show_form(
            step_id="certificate",
            data_schema=vol.Schema({}),
            description_placeholders={
                "host": self._pending[CONF_HOST],
                "fingerprint": ":".join(
                    shown[i : i + 2] for i in range(0, len(shown), 2)
                ),
            },
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Der Token oder das Zertifikat wurde abgelehnt."""
        if await self._check(dict(entry_data)) == "certificate":
            return await self._ask_certificate(dict(entry_data))
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Neuen Token eingeben."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            updates = {key: value.strip() for key, value in user_input.items()}
            if not TOKEN_ID.match(updates[CONF_TOKEN_ID]):
                errors[CONF_TOKEN_ID] = "invalid_token_id"
            if not SECRET.match(updates[CONF_TOKEN_SECRET]):
                errors[CONF_TOKEN_SECRET] = "invalid_secret"
            if not errors:
                error = await self._check({**entry.data, **updates})
                if error == "certificate":
                    return await self._ask_certificate({**entry.data, **updates})
                if error:
                    errors["base"] = error
                else:
                    return self.async_update_reload_and_abort(
                        entry, data_updates=updates
                    )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_TOKEN_ID, default=entry.data.get(CONF_TOKEN_ID, "")
                    ): str,
                    vol.Required(CONF_TOKEN_SECRET): PASSWORD,
                }
            ),
            errors=errors,
        )


class WaechterOptions(OptionsFlowWithReload):
    """Strom, Festplatten, Backup-Grenze, Links, Apps und Nachrichten."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Alle Optionen auf einer Seite."""
        errors: dict[str, str] = {}
        if user_input is not None:
            url = str(user_input.get(CONF_PVE_URL) or "").strip().rstrip("/")
            if url and not valid_url(url):
                errors[CONF_PVE_URL] = "invalid_url"
            path = str(user_input.get(CONF_NOTIFY_PATH) or "").strip()
            # Nur Seiten von Home Assistant selbst, keine fremden Adressen.
            if path and (not path.startswith("/") or path.startswith("//")):
                errors[CONF_NOTIFY_PATH] = "invalid_path"
            if not errors:
                options = {**user_input, CONF_PVE_URL: url, CONF_NOTIFY_PATH: path}
                return self.async_create_entry(
                    data={k: v for k, v in options.items() if v not in (None, "", [])}
                )
        schema = vol.Schema(
            {
                vol.Optional(CONF_POWER): _sensor("power"),
                vol.Optional(CONF_ENERGY): _sensor("energy"),
                vol.Optional(CONF_GPU_POWER): _sensor("power"),
                vol.Required(CONF_READ_DISKS, default=True): bool,
                vol.Required(CONF_BACKUP_HOURS, default=DEFAULT_BACKUP_HOURS): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=2160)
                ),
                vol.Optional(CONF_PVE_URL): str,
                vol.Required(CONF_APP_UPDATES, default=False): bool,
                vol.Required(CONF_APP_SECURITY, default=False): bool,
                vol.Optional(CONF_NOTIFY_DEVICES): PHONES,
                vol.Required(CONF_NOTIFY_WARNINGS, default=False): bool,
                vol.Optional(CONF_NOTIFY_PATH): str,
            }
        )
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                schema, user_input or self.config_entry.options
            ),
            errors=errors,
        )
