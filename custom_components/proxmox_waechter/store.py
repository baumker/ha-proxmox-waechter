"""Einstellungen je Gast und Messpunkte je Speicher."""

from __future__ import annotations

import base64
import binascii
import struct
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store

from .const import (
    DOMAIN,
    MAX_IMAGE_BYTES,
    MAX_IMAGE_SIDE,
    MAX_NAME,
    MAX_URL,
)
from .parse import valid_url

IMAGE_PREFIX = "data:image/png;base64,"
SAMPLE_EVERY = 6 * 3600
SAMPLE_KEEP = 21 * 86400
SAVE_DELAY = 10


class InvalidSetting(HomeAssistantError):
    """Eine Eingabe aus der Karte ist nicht erlaubt."""


def check_image(value: str) -> str:
    """Nur kleine PNG-Bilder; alles andere, auch SVG, wird abgelehnt."""
    if len(value) > len(IMAGE_PREFIX) + MAX_IMAGE_BYTES * 4 // 3 + 4:
        raise InvalidSetting("Das Bild ist zu groß, höchstens 40 KB")
    if not value.startswith(IMAGE_PREFIX):
        raise InvalidSetting("Das Bild muss ein PNG sein")
    try:
        raw = base64.b64decode(value.removeprefix(IMAGE_PREFIX), validate=True)
    except (binascii.Error, ValueError) as err:
        raise InvalidSetting("Das Bild ist beschädigt") from err
    if len(raw) > MAX_IMAGE_BYTES:
        raise InvalidSetting("Das Bild ist zu groß, höchstens 40 KB")
    if len(raw) < 24 or raw[:8] != b"\x89PNG\r\n\x1a\n" or raw[12:16] != b"IHDR":
        raise InvalidSetting("Das Bild muss ein PNG sein")
    width, height = struct.unpack(">II", raw[16:24])
    if not (0 < width <= MAX_IMAGE_SIDE and 0 < height <= MAX_IMAGE_SIDE):
        raise InvalidSetting("Das Bild darf höchstens 256 x 256 Punkte haben")
    return value


def clean_settings(changes: dict[str, Any], icons: dict[str, Any]) -> dict[str, Any]:
    """Eingaben prüfen und säubern."""
    result: dict[str, Any] = {}
    for key, value in changes.items():
        if key in ("check", "hidden", "backup_check"):
            result[key] = bool(value)
            continue
        text = str(value or "").strip()
        if not text:
            result[key] = None
        elif key == "name":
            if len(text) > MAX_NAME or not text.isprintable():
                raise InvalidSetting("Der Name darf höchstens 64 Zeichen haben")
            result[key] = text
        elif key == "url":
            if len(text) > MAX_URL or not valid_url(text):
                raise InvalidSetting(
                    "Die Web-Adresse muss mit http:// oder https:// beginnen "
                    "und darf keine Zugangsdaten enthalten"
                )
            result[key] = text
        elif key == "icon":
            if text not in icons:
                raise InvalidSetting("Dieses Icon gibt es nicht")
            result[key] = text
        elif key == "image":
            result[key] = check_image(text)
    return result


class WaechterStore:
    """Was dauerhaft gespeichert wird."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self._store: Store[dict[str, Any]] = Store(
            hass, 1, f"{DOMAIN}.{entry_id}", private=True
        )
        self.guests: dict[str, dict[str, Any]] = {}
        self.samples: dict[str, dict[str, Any]] = {}

    async def load(self) -> None:
        """Gespeicherten Stand einlesen."""
        data = await self._store.async_load() or {}
        self.guests = data.get("guests", {})
        self.samples = data.get("samples", {})

    async def remove(self) -> None:
        """Alles löschen, wenn die Integration entfernt wird."""
        await self._store.async_remove()

    def _data(self) -> dict[str, Any]:
        return {"guests": self.guests, "samples": self.samples}

    async def save_now(self) -> None:
        """Sofort schreiben."""
        await self._store.async_save(self._data())

    def confirmed(self, guest: str) -> dict[str, Any] | None:
        """Einstellungen eines bestätigten Gasts, sonst None."""
        saved = self.guests.get(guest)
        return saved if saved and saved.get("confirmed") else None

    async def update(self, guest: str, changes: dict[str, Any], kind: str) -> None:
        """Einstellungen ändern und den Gast damit bestätigen."""
        # Eine neu vergebene Nummer fängt leer an, sonst käme zum Beispiel das
        # Bild des gelöschten Containers stillschweigend zurück.
        saved = dict(self.confirmed(guest) or {})
        saved.update(changes, confirmed=True, type=kind)
        self.guests[guest] = saved
        await self.save_now()

    def mark_gone(self, guest: str) -> None:
        """Einen gelöschten Gast vormerken: Kommt die Nummer wieder, wird gefragt."""
        if saved := self.confirmed(guest):
            saved["confirmed"] = False
            saved["gone"] = True
            self._store.async_delay_save(self._data, SAVE_DELAY)

    def sample(self, storage: str, now: float, used: float, total: float) -> None:
        """Alle sechs Stunden einen Messpunkt ablegen."""
        entry = self.samples.get(storage)
        # ZFS meldet die Gesamtgröße leicht schwankend, das ist kein Umbau.
        if entry is None or abs(entry["total"] - total) > entry["total"] * 0.05:
            entry = self.samples[storage] = {"total": total, "points": []}
        points = entry["points"]
        if points and now - points[-1][0] < SAMPLE_EVERY:
            return
        points.append([now, used])
        entry["points"] = [p for p in points if now - p[0] <= SAMPLE_KEEP]
        self._store.async_delay_save(self._data, SAVE_DELAY)

    def points(self, storage: str) -> list[list[float]]:
        """Messpunkte eines Speichers."""
        return self.samples.get(storage, {}).get("points", [])
