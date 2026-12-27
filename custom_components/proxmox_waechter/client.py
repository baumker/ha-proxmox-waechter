"""Lesender Zugriff auf die Proxmox-API.

Es gibt zwei Wege: ein eigener API-Token, oder die Verbindung, die Proxmox VE
Custom schon offen hat. Beide können hier ausschließlich GET, damit diese
Integration auch bei einem zu mächtigen Zugang nichts verändern kann.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
from abc import ABC, abstractmethod
from typing import Any
from urllib.parse import quote, urlencode

import aiohttp
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util.ssl import get_default_no_verify_context

from .const import SHARED_DOMAIN

TIMEOUT = 30
TOKEN_ID = re.compile(r"^[^\s!:@/=]+@[A-Za-z][\w.-]*![A-Za-z][\w.-]*$")
SECRET = re.compile(r"^[A-Za-z0-9-]{8,128}$")
HOST = re.compile(r"^(?:[A-Za-z0-9._-]+|\[[0-9A-Fa-f:.]+\])$")


class PveError(Exception):
    """Proxmox hat nicht wie erwartet geantwortet."""


class PveUnreachable(PveError):
    """Proxmox ist nicht erreichbar."""


class PveCertificate(PveUnreachable):
    """Das Zertifikat wurde nicht akzeptiert."""


class PveAuth(PveError):
    """Die Zugangsdaten wurden abgelehnt."""


class PveForbidden(PveError):
    """Für diese Abfrage fehlt ein Recht."""


async def read_fingerprint(host: str, port: int) -> str:
    """SHA-256 des Zertifikats holen, ohne dabei Zugangsdaten zu senden."""
    writer = None
    try:
        async with asyncio.timeout(TIMEOUT):
            _, writer = await asyncio.open_connection(
                host.strip("[]"), port, ssl=get_default_no_verify_context()
            )
        certificate = writer.get_extra_info("ssl_object").getpeercert(binary_form=True)
    except (OSError, TimeoutError) as err:
        raise PveUnreachable("Proxmox nicht erreichbar") from err
    finally:
        if writer:
            writer.close()
    return hashlib.sha256(certificate).hexdigest()


def segment(value: str) -> str:
    """Einen Pfadteil so kodieren, dass er kein weiterer Pfad werden kann."""
    text = str(value)
    if text in ("", ".", ".."):
        raise PveError("Ungültiger Pfadteil")
    return quote(text, safe="")


def _raise_for(status: int) -> None:
    if status == 401:
        raise PveAuth("Zugangsdaten abgelehnt")
    if status == 403:
        raise PveForbidden("Recht fehlt")
    raise PveError(f"Proxmox antwortet mit Status {status}")


class PveClient(ABC):
    """Gemeinsame Schnittstelle beider Wege."""

    @property
    @abstractmethod
    def web_url(self) -> str:
        """Adresse der Proxmox-Oberfläche ohne Schrägstrich am Ende."""

    @abstractmethod
    async def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        """Eine Adresse unter /api2/json lesen und den Inhalt von `data` liefern."""


class TokenClient(PveClient):
    """Zugriff mit einem eigenen API-Token."""

    def __init__(
        self,
        hass: HomeAssistant,
        host: str,
        port: int,
        token_id: str,
        secret: str,
        fingerprint: str | None,
    ) -> None:
        self._session = async_get_clientsession(hass)
        # Ein selbst erstelltes Zertifikat gilt nur mit genau diesem
        # Fingerabdruck. aiohttp vergleicht ihn, bevor es den Token sendet.
        self._ssl: bool | aiohttp.Fingerprint = (
            aiohttp.Fingerprint(bytes.fromhex(fingerprint)) if fingerprint else True
        )
        self._base = f"https://{host}:{port}"
        self._headers = {"Authorization": f"PVEAPIToken={token_id}={secret}"}

    @property
    def web_url(self) -> str:
        return self._base

    async def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        try:
            async with self._session.get(
                f"{self._base}/api2/json/{path}",
                params=params,
                headers=self._headers,
                ssl=self._ssl,
                timeout=aiohttp.ClientTimeout(total=TIMEOUT),
                # Eine Weiterleitung könnte den Token an einen fremden Host tragen.
                allow_redirects=False,
            ) as response:
                if response.status != 200:
                    _raise_for(response.status)
                body = await response.json(content_type=None)
        except (aiohttp.ClientSSLError, aiohttp.ServerFingerprintMismatch) as err:
            raise PveCertificate("Zertifikat nicht akzeptiert") from err
        except (aiohttp.ClientError, TimeoutError) as err:
            raise PveUnreachable("Proxmox nicht erreichbar") from err
        except ValueError as err:
            raise PveError("Antwort ist kein JSON") from err
        return body.get("data") if isinstance(body, dict) else None


class SharedClient(PveClient):
    """Mitbenutzen der Verbindung von Proxmox VE Custom.

    Das greift auf Interna der anderen Integration zu und steht deshalb nur an
    dieser einen Stelle. Das Objekt wird jedes Mal frisch geholt, denn nach
    einem Neuladen der anderen Integration ist es ein neues.
    """

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self._hass = hass
        self._entry_id = entry_id
        self._web_url = ""

    def _api(self) -> Any:
        entry = self._hass.config_entries.async_get_entry(self._entry_id)
        if (
            entry is None
            or entry.domain != SHARED_DOMAIN
            or entry.state is not ConfigEntryState.LOADED
        ):
            raise PveUnreachable("Proxmox VE Custom ist nicht geladen")
        try:
            api = entry.runtime_data["proxmox_client"].get_api_client()
            self._web_url = str(api.base_url).removesuffix("/api2/json")
        except (AttributeError, KeyError, TypeError) as err:
            raise PveError(
                "Diese Version von Proxmox VE Custom wird nicht unterstützt"
            ) from err
        return api

    @property
    def web_url(self) -> str:
        if not self._web_url:
            self._api()
        return self._web_url

    async def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        api = self._api()
        if params:
            path = f"{path}?{urlencode(params)}"
        try:
            return await api.request("GET", path)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise PveUnreachable("Proxmox nicht erreichbar") from err
        except Exception as err:
            # Die Ausnahmen gehören der Bibliothek der anderen Integration.
            # Sie hier zu importieren hieße, sie auch ohne sie zu brauchen.
            names = {cls.__name__ for cls in type(err).__mro__}
            if "ProxmoxAuthError" in names:
                raise PveAuth("Zugangsdaten abgelehnt") from err
            if "ProxmoxConnectionError" in names:
                raise PveUnreachable("Proxmox nicht erreichbar") from err
            if "ProxmoxAPIError" in names:
                try:
                    _raise_for(int(getattr(err, "status", 0) or 0))
                except PveError as mapped:
                    raise mapped from err
            raise PveError("Unerwarteter Fehler von Proxmox VE Custom") from err
