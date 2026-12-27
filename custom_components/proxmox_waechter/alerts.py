"""Meldet Störungen aufs Handy, über die Companion-App von Home Assistant.

Je Handy gibt es höchstens eine Nachricht. Sie nennt alle offenen Störungen und
auf Wunsch auch Hinweise, also Warnungen, Updates und leichte Lücken. Sie
klingelt nur bei einer neuen und verschwindet, wenn alles behoben ist.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store

from .appwatch import plural
from .client import PveError, segment
from .const import (
    CONF_NOTIFY_DEVICES,
    CONF_NOTIFY_PATH,
    CONF_NOTIFY_WARNINGS,
    DOMAIN,
    LOGGER,
    NOTIFY_LINES,
    NOTIFY_TICKS,
)
from .coordinator import WaechterCoordinator

OFFLINE = "offline"
# Reihenfolge in der Nachricht; „fail“ ist eine Störung, der Rest ein Hinweis.
LEVELS = (OFFLINE, "fail", "warn", "upd", "info")
STOP_TASKS = {"vzstop", "vzshutdown", "vzsuspend", "qmstop", "qmshutdown", "qmsuspend"}


def notify_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    """Was schon gemeldet ist, damit ein Neustart nichts wiederholt."""
    return Store(hass, 1, f"{DOMAIN}.{entry_id}.notify", private=True)


class WaechterNotifier:
    """Vergleicht einmal je Minute die Störungen mit dem, was gemeldet ist."""

    def __init__(self, hass: HomeAssistant, coordinator: WaechterCoordinator) -> None:
        self.hass = hass
        self.coordinator = coordinator
        entry = coordinator.config_entry
        self._devices: list[str] = entry.options.get(CONF_NOTIFY_DEVICES, [])
        self._warnings: bool = entry.options.get(CONF_NOTIFY_WARNINGS, False)
        self._path: str | None = entry.options.get(CONF_NOTIFY_PATH)
        self._tag = f"{DOMAIN}-{entry.entry_id}"
        self._store = notify_store(hass, entry.entry_id)
        # Bestätigte Störungen: Schlüssel und Text.
        self._active: dict[str, str] = {}
        # Seit wie vielen Runden sich eine Störung anders zeigt als gemerkt.
        self._changing: dict[str, int] = {}
        # Container und VMs, die laufen sollten, weil sie zuletzt liefen.
        self._expected: set[str] = set()
        # Je Handy die Schlüssel, die seine Nachricht gerade nennt.
        self._shown: dict[str, list[str]] = {}
        self._busy = asyncio.Lock()

    async def load(self) -> None:
        """Gemerkten Stand einlesen."""
        data = await self._store.async_load() or {}
        self._active = data.get("active", {})
        self._expected = set(data.get("expected", []))
        self._shown = data.get("shown", {})

    def _data(self) -> dict[str, Any]:
        return {
            "active": self._active,
            "expected": sorted(self._expected),
            "shown": self._shown,
        }

    async def tick(self, _now: datetime | None = None) -> None:
        """Eine Runde: vergleichen, melden, merken."""
        if self._busy.locked():
            return
        async with self._busy:
            before = repr(self._data())
            await self._follow()
            for device in self._devices:
                await self._inform(device)
            if repr(self._data()) != before:
                await self._store.async_save(self._data())

    # --- Was ist gestört? -------------------------------------------------

    def _problems(self, snapshot: dict[str, Any]) -> dict[str, str]:
        """Alle Störungen dieses Augenblicks."""
        found = {}
        for message in snapshot["messages"]:
            level = message["level"]
            if message["code"] == "vulnerability":
                continue  # Die Übersicht nennt nur Eiliges, siehe _app_problems.
            if level != "fail" and not (level in ("warn", "upd") and self._warnings):
                continue
            # Zahlen im Text ändern sich, der Teil vor dem Doppelpunkt nicht.
            subject = message["guest"] or message["text"].partition(":")[0]
            found[f"{level}/{message['code']}/{subject}"] = message["text"]
        present = set()
        for guest in snapshot["guests"]:
            number = guest["id"]
            present.add(number)
            if guest["status"] == "running":
                self._expected.add(number)
            elif (
                guest["status"] == "stopped"
                and number in self._expected
                and not guest["hidden"]
                # Backup, Umzug oder Rollback halten einen Gast selbst an.
                and not guest["lock"]
            ):
                found[f"fail/stopped/{number}"] = f"{guest['name']}: läuft nicht mehr"
        if present:
            self._expected &= present
        return found | self._app_problems(snapshot)

    def _app_problems(self, snapshot: dict[str, Any]) -> dict[str, str]:
        """Lücken und App-Updates, je Gast höchstens ein Eintrag."""
        if (apps := snapshot["apps"]) is None:
            return {}
        items = {item["guest"]: item for item in apps["items"]}
        known = {key.rpartition("/")[2]: key for key in self._active if "/app/" in key}
        found = {}
        for guest in snapshot["guests"]:
            number = guest["id"]
            if guest["hidden"]:
                continue
            item = items.get(number)
            level = item["level"] if item and guest["status"] == "running" else None
            old = known.get(number)
            unknown = level is None or item["version"] is None or apps["error"]
            if level not in ("fail", "warn") and unknown:
                # Nichts Neues bekannt, zum Beispiel kurz nach einem Neustart.
                # Das ist keine Entwarnung, sonst klingelt es später erneut.
                if old and (old.startswith("fail") or self._warnings):
                    found[old] = self._active[old]
                    continue
            light = sum(cve["level"] == "info" for cve in (item and item["cves"]) or [])
            if level in ("ok", "off") and light:
                level = "info"
            if level != "fail" and not (
                level in ("warn", "upd", "info") and self._warnings
            ):
                continue
            text = item["state"]
            hint = "leichte Lücke bekannt" if light == 1 else "leichte Lücken bekannt"
            if level == "info":
                text = hint
            elif level == "upd" and light:
                text = f"{text}, {hint}"
            elif text.endswith("updaten"):
                text = f"Sicherheitslücke, {text[0].lower()}{text[1:]}"
            found[f"{level}/app/{number}"] = f"{guest['name']}: {text}"
        return found

    async def _follow(self) -> None:
        """Störungen erst übernehmen oder streichen, wenn sie Bestand haben."""
        snapshot = self.coordinator.current()
        if snapshot["online"]:
            found = self._problems(snapshot)
            keys = set(found) | set(self._active) | set(self._changing)
        else:
            # Ohne Proxmox ist über alles andere nichts Neues bekannt.
            found = {OFFLINE: "Proxmox antwortet nicht"}
            keys = {OFFLINE}
        for key in sorted(keys):
            if (key in found) == (key in self._active):
                self._changing.pop(key, None)
                if key in found:
                    self._active[key] = found[key]
                continue
            self._changing[key] = self._changing.get(key, 0) + 1
            if self._changing[key] < NOTIFY_TICKS:
                continue
            del self._changing[key]
            if key not in found:
                del self._active[key]
            elif key.startswith("fail/stopped/") and await self._on_purpose(
                key.rpartition("/")[2], snapshot
            ):
                self._expected.discard(key.rpartition("/")[2])
            else:
                self._active[key] = found[key]

    async def _on_purpose(self, number: str, snapshot: dict[str, Any]) -> bool:
        """Ob jemand den Gast über Proxmox angehalten hat, statt dass er ausfiel."""
        node = next(g["node"] for g in snapshot["guests"] if g["id"] == number)
        try:
            tasks = await self.coordinator.client.get(
                f"nodes/{segment(node)}/tasks",
                {"vmid": number, "source": "all", "limit": 10},
            )
        except PveError as err:
            LOGGER.debug("Aufgaben von %s nicht lesbar: %s", number, err)
            return False
        # Eine geöffnete Konsole sagt nichts darüber, warum er steht.
        relevant = [
            task
            for task in tasks or []
            if isinstance(task, dict)
            and str(task.get("type", "")).startswith(("vz", "qm"))
        ]
        if not relevant:
            return False
        last = max(relevant, key=lambda task: task.get("starttime") or 0)
        return last["type"] in STOP_TASKS

    # --- Aufs Handy -------------------------------------------------------

    async def _inform(self, device: str) -> None:
        """Die Nachricht auf einem Handy auf den aktuellen Stand bringen."""
        shown = self._shown.get(device)
        if shown is None:
            if not await self._send(
                device,
                "Hier melde ich mich, wenn etwas ausfällt.",
                "Proxmox Waechter",
                {"tag": f"{self._tag}-hello"},
            ):
                return
            shown = self._shown[device] = []
        keys = sorted(
            self._active, key=lambda key: (LEVELS.index(key.partition("/")[0]), key)
        )
        if set(keys) == set(shown):
            return
        if not keys:
            sent = await self._send(
                device, "clear_notification", None, {"tag": self._tag}
            )
        else:
            fresh = [key for key in keys if key not in shown]
            # Neues zuerst, denn zugeklappt zeigt das Handy nur den Anfang.
            lines = [self._active[k] for k in fresh]
            lines += [self._active[k] for k in keys if k not in fresh]
            if len(lines) > NOTIFY_LINES:
                rest = len(lines) - NOTIFY_LINES + 1
                lines = [*lines[: NOTIFY_LINES - 1], f"und {rest} weitere"]
            failed = sum(key.startswith((OFFLINE, "fail")) for key in keys)
            counts = [
                plural(count, one, many)
                for count, one, many in (
                    (failed, "Störung", "Störungen"),
                    (len(keys) - failed, "Hinweis", "Hinweise"),
                )
                if count
            ]
            title = f"Proxmox: {', '.join(counts)}"
            data: dict[str, Any] = {"tag": self._tag}
            if fresh:
                # Ohne beides wartet Android, bis der Bildschirm angeht.
                data |= {"ttl": 0, "priority": "high"}
            else:
                # Nur etwas behoben: Text tauschen, ohne zu klingeln.
                data |= {"alert_once": True, "push": {"interruption-level": "passive"}}
            sent = await self._send(device, "\n".join(lines), title, data)
        if sent:
            self._shown[device] = keys

    async def _send(
        self, device: str, message: str, title: str | None, data: dict[str, Any]
    ) -> bool:
        """Eine Nachricht senden; bei False versucht es die nächste Runde erneut."""
        service = self._service(device)
        if service is None:
            LOGGER.debug("Handy %s ist nicht (mehr) angemeldet", device)
            return False
        data = {"channel": "Proxmox Waechter", "group": DOMAIN, **data}
        if self._path:
            data["clickAction"] = data["url"] = self._path
        content: dict[str, Any] = {"message": message, "data": data}
        if title:
            content["title"] = title
        try:
            await self.hass.services.async_call(
                "notify", service, content, blocking=True
            )
        except HomeAssistantError as err:
            LOGGER.warning("Nachricht an %s fehlgeschlagen: %s", service, err)
            return False
        return True

    def _service(self, device: str) -> str | None:
        """Der Dienst eines Handys; er folgt auch einer Umbenennung."""
        if "mobile_app" not in self.hass.config.components:
            return None
        from homeassistant.components.mobile_app import util

        webhook = util.webhook_id_from_device_id(self.hass, device)
        return util.get_notify_service(self.hass, webhook) if webhook else None
