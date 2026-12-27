"""App-Updates und bekannte Sicherheitslücken, beides nur auf Wunsch.

Ist beides ausgeschaltet, gibt es dieses Objekt gar nicht, und es geht keine
Abfrage hinaus. Sonst gilt:

- Im Heimnetz wird nur die Version gelesen, ohne Anmeldung und ohne Cookies.
- Ins Internet geht nur der Name des Projekts, nie die installierte Version.
- Jede Antwort ist fremd: begrenzte Größe, keine Weiterleitungen, und nur was
  wie eine Version aussieht, kommt weiter.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import re
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import aiohttp
from homeassistant.const import __version__ as HA_VERSION
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from yarl import URL

from .advisories import (
    NOW,
    SOON,
    UNCLEAR,
    Advisory,
    Finding,
    findings,
    parse_advisories,
    parse_version,
)
from .const import LOGGER

GITHUB = "https://api.github.com/repos/{}/releases"
OSV = "https://api.osv.dev/v1/query"
KEV = (
    "https://raw.githubusercontent.com/cisagov/kev-data/develop/"
    "known_exploited_vulnerabilities.json"
)

# Ohne eigenen Namen schickt Home Assistant hier seine Version mit.
AGENT = {"User-Agent": "ha-proxmox-waechter"}
EVERY_DAY = 24 * 3600
RETRY = 3600
LOCAL_TIMEOUT = 8
WEB_TIMEOUT = 20
LOCAL_BYTES = 64 * 1024
WEB_BYTES = 16 * 1024 * 1024
OSV_PAGES = 5
VERSION = re.compile(r"^[vV]?\d[0-9A-Za-z.+_-]{0,39}$")
# Was nur Admins sehen; der Link nennt die Version im Klartext.
SECRET = ("version", "latest", "notes_url", "cves")
CVE = re.compile(r"^CVE-\d{4}-\d{4,10}$")


@dataclass(frozen=True)
class Source:
    """Woher eine App ihre Version hat und wo ihr Projekt liegt."""

    repo: str
    path: str | None = None
    key: tuple[str, ...] = ("version",)
    port: int | None = None
    # Integration in Home Assistant, die eine passende Update-Entität anlegt.
    platform: str | None = None
    # Neue Hauptversionen nur nacheinander, deshalb zuerst die eigene Reihe.
    stepwise: bool = False


SOURCES: dict[str, Source] = {
    "homeassistant": Source("home-assistant/core"),
    "immich": Source("immich-app/immich", "/api/server/version", (), platform="immich"),
    "nextcloud": Source(
        "nextcloud/server",
        "/status.php",
        ("versionstring",),
        platform="nextcloud",
        stepwise=True,
    ),
    "ollama": Source("ollama/ollama", "/api/version", port=11434),
    "paperless": Source("paperless-ngx/paperless-ngx", platform="paperless_ngx"),
    "adguard": Source("AdguardTeam/AdGuardHome", platform="adguard"),
    "vaultwarden": Source("dani-garcia/vaultwarden", "/api/version", ()),
    "jellyfin": Source("jellyfin/jellyfin", "/System/Info/Public"),
    "openwebui": Source("open-webui/open-webui", "/api/version"),
    "audiobookshelf": Source("advplyr/audiobookshelf", "/status", ("serverversion",)),
    "mealie": Source("mealie-recipes/mealie", "/api/app/about"),
    "seerr": Source("seerr-team/seerr", "/api/v1/status"),
    "grafana": Source("grafana/grafana", "/api/health"),
    "prometheus": Source(
        "prometheus/prometheus", "/api/v1/status/buildinfo", ("data", "version")
    ),
    "gitea": Source("go-gitea/gitea", "/api/v1/version"),
}
NAMES = {
    "paperless": "Paperless-ngx",
    "adguard": "AdGuard Home",
    "immich": "Immich",
    "nextcloud": "Nextcloud",
}


@dataclass(frozen=True)
class Target:
    """Ein Gast, dessen App bekannt ist oder eben nicht."""

    guest: str
    app: dict[str, Any] | None
    running: bool
    ip: str | None = None
    url: str | None = None


@dataclass(frozen=True)
class Release:
    """Eine veröffentlichte Version; `tag` fehlt, wenn sie aus HA stammt."""

    version: str
    tag: str | None = None


@dataclass
class Seen:
    """Was zuletzt über die App eines Gasts bekannt war."""

    app: str
    version: str
    offered: Release | None = None


class Unreachable(Exception):
    """Ein Dienst im Internet antwortet nicht."""


def clean_version(value: Any) -> str | None:
    """Nur was wirklich eine Version ist, ohne das führende v."""
    text = value.strip() if isinstance(value, str) else ""
    if not VERSION.match(text) or parse_version(text) is None:
        return None
    return text.lstrip("vV")


def read_version(data: Any, key: tuple[str, ...]) -> str | None:
    """Die Version aus der Antwort einer App."""
    for part in key:
        if not isinstance(data, dict):
            return None
        data = {str(k).lower(): v for k, v in data.items()}.get(part)
    if isinstance(data, dict):  # Immich: {"major": 3, "minor": 2, "patch": 1}
        parts = [data.get(name) for name in ("major", "minor", "patch")]
        if not all(type(part) is int for part in parts):
            return None
        data = ".".join(str(part) for part in parts)
    return clean_version(data)


def pick_release(data: Any, installed: str | None, stepwise: bool) -> Release | None:
    """Die passende neueste Version aus der Antwort von GitHub."""
    found = []
    for item in data if isinstance(data, list) else [data]:
        if not isinstance(item, dict) or item.get("draft") or item.get("prerelease"):
            continue
        version = clean_version(item.get("tag_name"))
        parsed = parse_version(version)
        if version and parsed and parsed.final:
            found.append((parsed, Release(version, item["tag_name"].strip())))
    if not found:
        return None

    def newest(pairs: Iterable[tuple[Any, Release]]) -> tuple[Any, Release] | None:
        best = None
        for pair in pairs:
            if best is None or best[0] < pair[0]:
                best = pair
        return best

    mine = parse_version(installed)
    if stepwise and mine:
        major = mine.numbers[0]
        same = newest(p for p in found if p[0].numbers[0] == major)
        if same and mine < same[0]:
            return same[1]
        higher = [p for p in found if p[0].numbers[0] > major]
        if higher:
            step = min(p[0].numbers[0] for p in higher)
            return newest(p for p in higher if p[0].numbers[0] == step)[1]  # type: ignore[index]
    return newest(found)[1]  # type: ignore[index]


def is_newer(latest: str | None, installed: str | None) -> bool | None:
    """Ob ein Update bereitsteht; None, wenn eine Seite fehlt."""
    new, old = parse_version(latest), parse_version(installed)
    return None if new is None or old is None else old < new


def plural(count: int, one: str, many: str) -> str:
    """Zahl mit passendem Wort."""
    return f"{count} {one if count == 1 else many}"


class AppWatch:
    """Liest Versionen, gleicht sie ab und baut das Feld `apps`."""

    def __init__(self, hass: HomeAssistant, updates: bool, security: bool) -> None:
        self._hass = hass
        self._updates = updates
        self._security = security
        # Eigene Zertifikate sind im Heimnetz normal, und es geht nichts
        # Geheimes hin. Im Internet wird immer geprüft.
        self._local = async_create_clientsession(
            hass, verify_ssl=False, cookie_jar=aiohttp.DummyCookieJar()
        )
        self._web = async_create_clientsession(
            hass, cookie_jar=aiohttp.DummyCookieJar()
        )
        self._targets: dict[str, Target] = {}
        self._seen: dict[str, Seen] = {}
        self._releases: dict[str, Any] = {}
        self._advisories: dict[str, list[Advisory]] = {}
        self._exploited: frozenset[str] | None = None
        self._due: dict[str, float] = {}
        self._read_at: dict[str, float] = {}
        self._errors: dict[str, str] = {}
        self._wanted: set[str] = set()
        # Fertig ausgewertet, denn der Snapshot entsteht viel öfter als das hier.
        self._entries: dict[str, dict[str, Any]] = {}
        self._done = False

    # --- Abfragen ---------------------------------------------------------

    async def refresh(self, targets: list[Target]) -> None:
        """Versionen neu lesen und nachladen, was im Internet fällig ist."""
        self._targets = {target.guest: target for target in targets}
        await asyncio.gather(*(self._read_installed(t) for t in targets))
        self._seen = {
            guest: seen
            for guest, seen in self._seen.items()
            if (target := self._targets.get(guest))
            and target.app
            and target.app["id"] == seen.app
        }
        self._errors = {}
        self._wanted = set()
        self._evaluate()
        if self._updates:
            await self._each(
                "GitHub",
                {
                    SOURCES[seen.app].repo
                    for seen in self._seen.values()
                    if seen.offered is None
                },
                self._read_releases,
            )
        if self._security:
            repos = {SOURCES[seen.app].repo for seen in self._seen.values()}
            await self._each("Die Lücken-Datenbank OSV", repos, self._read_advisories)
            if any(
                finding.urgency != UNCLEAR
                for seen in self._seen.values()
                for finding in self._findings(seen, None) or []
            ):
                await self._each("Die CISA-Liste", {"kev"}, self._read_exploited)
        self._evaluate()
        self._done = True

    def _evaluate(self) -> None:
        self._entries = {
            guest: self._entry(target) for guest, target in self._targets.items()
        }

    async def _read_installed(self, target: Target) -> None:
        if target.app is None or not (source := SOURCES.get(target.app["id"])):
            return
        app = target.app["id"]
        if app == "homeassistant":
            version, offered = self._own_version(), None
        else:
            version, offered = self._from_entity(source.platform)
        if version is None and target.running and source.path:
            for base in self._bases(target, source):
                version = read_version(await self._ask(base, source.path), source.key)
                if version:
                    break
        if version:
            self._seen[target.guest] = Seen(app, version, offered)

    def _own_version(self) -> str | None:
        """Die eigene Version, solange klar ist, welcher Gast gemeint ist."""
        same = [
            t
            for t in self._targets.values()
            if t.app and t.app["id"] == "homeassistant"
        ]
        return clean_version(HA_VERSION) if len(same) == 1 else None

    def _from_entity(self, platform: str | None) -> tuple[str | None, Release | None]:
        """Version aus einer vorhandenen Update-Entität, wenn sie eindeutig ist."""
        if platform is None:
            return None, None
        found = [
            entity.entity_id
            for entity in er.async_get(self._hass).entities.values()
            if entity.platform == platform
            and entity.domain == "update"
            and not entity.disabled_by
        ]
        same_app = sum(
            bool(t.app and (s := SOURCES.get(t.app["id"])) and s.platform == platform)
            for t in self._targets.values()
        )
        state = self._hass.states.get(found[0]) if len(found) == 1 else None
        if state is None or same_app != 1:
            return None, None
        installed = clean_version(state.attributes.get("installed_version"))
        latest = clean_version(state.attributes.get("latest_version"))
        return installed, Release(latest) if installed and latest else None

    @staticmethod
    def _bases(target: Target, source: Source) -> list[URL]:
        """Wo gefragt wird: zuerst die Adresse des Nutzers, dann der Standard."""
        bases = []
        # Ein eigener Port heißt: Die Webadresse gehört zu etwas anderem.
        if target.url and source.port is None:
            bases.append(URL(target.url).origin())
        port = source.port or (target.app or {}).get("port")
        try:
            address = ipaddress.ip_address(target.ip or "")
        except ValueError:
            address = None
        # Die Adresse meldet der Container selbst, sie darf nur im Heimnetz sein.
        if (
            address
            and port
            and address.is_private
            and not (
                address.is_loopback or address.is_unspecified or address.is_link_local
            )
        ):
            scheme = "http" if source.port else (target.app or {}).get("scheme", "http")
            base = URL.build(scheme=scheme, host=str(address), port=port)
            if base not in bases:
                bases.append(base)
        return bases

    async def _body(self, response: aiohttp.ClientResponse, limit: int) -> Any:
        """Antwort als JSON lesen, höchstens `limit` Byte."""
        body = bytearray()
        async for chunk in response.content.iter_chunked(64 * 1024):
            body += chunk
            if len(body) > limit:
                raise ValueError("Antwort zu groß")
        if len(body) <= LOCAL_BYTES:
            return json.loads(body)
        return await self._hass.async_add_executor_job(json.loads, bytes(body))

    async def _ask(self, base: URL, path: str) -> Any:
        """Eine App im Heimnetz nach ihrer Version fragen."""
        try:
            async with self._local.get(
                base.join(URL(path)),
                timeout=aiohttp.ClientTimeout(total=LOCAL_TIMEOUT),
                allow_redirects=False,
            ) as response:
                if response.status != 200:
                    return None
                return await self._body(response, LOCAL_BYTES)
        except (aiohttp.ClientError, TimeoutError, ValueError, RecursionError) as err:
            LOGGER.debug("Keine Version von %s: %s", base, err)
            return None

    async def _fetch(self, url: str, payload: dict[str, Any] | None = None) -> Any:
        """Einen der drei Dienste im Internet abfragen."""
        try:
            async with self._web.request(
                "GET" if payload is None else "POST",
                url,
                json=payload,
                headers=AGENT,
                timeout=aiohttp.ClientTimeout(total=WEB_TIMEOUT),
                allow_redirects=False,
            ) as response:
                if response.status != 200:
                    raise ValueError(f"Status {response.status}")
                return await self._body(response, WEB_BYTES)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise Unreachable(str(err) or "Zeitüberschreitung") from err

    async def _each(
        self, label: str, repos: set[str], read: Callable[[str], Any]
    ) -> None:
        """Fällige Abfragen nacheinander; antwortet der Dienst nicht, reicht eine."""
        for repo in sorted(repos):
            key = f"{label}/{repo}"
            self._wanted.add(key)
            if time.monotonic() < self._due.get(key, 0):
                if key not in self._read_at:
                    self._errors[label] = f"{label} antwortet nicht"
                continue
            self._due[key] = time.monotonic() + RETRY
            try:
                await read(repo)
            except Unreachable as err:
                LOGGER.debug("%s nicht erreichbar: %s", label, err)
                self._errors[label] = f"{label} antwortet nicht"
                return
            except (ValueError, RecursionError) as err:
                LOGGER.debug("%s zu %s: %s", label, repo, err)
                self._errors[label] = f"{label} antwortet nicht wie erwartet"
                continue
            self._due[key] = time.monotonic() + EVERY_DAY
            self._read_at[key] = time.time()

    async def _read_releases(self, repo: str) -> None:
        stepwise = any(s.repo == repo and s.stepwise for s in SOURCES.values())
        tail = "?per_page=50" if stepwise else "/latest"
        data = await self._fetch(GITHUB.format(repo) + tail)
        if pick_release(data, None, False) is None:
            raise ValueError("keine Version gefunden")
        # Nur behalten, was gebraucht wird, nicht die langen Beschreibungen.
        keep = ("tag_name", "draft", "prerelease")
        self._releases[repo] = [
            {key: item.get(key) for key in keep}
            for item in (data if isinstance(data, list) else [data])
            if isinstance(item, dict)
        ]

    async def _read_advisories(self, repo: str) -> None:
        # OSV unterscheidet Groß- und Kleinschreibung und führt alles klein.
        name = f"github.com/{repo.lower()}"
        query: dict[str, Any] = {"package": {"ecosystem": "GIT", "name": name}}
        found: list[Advisory] = []
        for _ in range(OSV_PAGES):
            data = await self._fetch(OSV, query)
            if not isinstance(data, dict):
                raise ValueError("keine Liste")
            entries = data.get("vulns", [])
            if not isinstance(entries, list):
                raise ValueError("keine Liste")
            found += await self._hass.async_add_executor_job(
                parse_advisories, entries, repo
            )
            if not (token := data.get("next_page_token")):
                self._advisories[repo] = found
                return
            query["page_token"] = token
        raise ValueError("zu viele Seiten")

    async def _read_exploited(self, _key: str) -> None:
        data = await self._fetch(KEV)
        entries = data.get("vulnerabilities") if isinstance(data, dict) else None
        if not isinstance(entries, list) or not entries:
            raise ValueError("keine Liste")
        self._exploited = frozenset(
            name
            for entry in entries
            if isinstance(entry, dict) and CVE.match(name := str(entry.get("cveID")))
        )

    # --- Auswertung -------------------------------------------------------

    def _latest(self, seen: Seen) -> Release | None:
        if not self._updates:
            return None
        source = SOURCES[seen.app]
        if seen.offered:
            return seen.offered
        if (data := self._releases.get(source.repo)) is None:
            return None
        return pick_release(data, seen.version, source.stepwise)

    def _findings(self, seen: Seen, latest: Release | None) -> list[Finding] | None:
        """None heißt: nicht geprüft."""
        if not self._security:
            return None
        advisories = self._advisories.get(SOURCES[seen.app].repo)
        # Gar kein Eintrag kann auch heißen, dass OSV das Projekt nicht kennt.
        if not advisories:
            return None
        return findings(
            advisories,
            seen.version,
            latest.version if latest else None,
            self._exploited or frozenset(),
        )

    def _missing(self, target: Target) -> str:
        """Warum es zu einem Gast keine Version gibt."""
        if target.app is None:
            return "App nicht erkannt"
        source = SOURCES.get(target.app["id"])
        if source is None:
            return "meldet keine Version"
        if not target.running:
            return "gestoppt, Version noch nicht gelesen"
        if source.path is None and source.platform:
            name = NAMES[target.app["id"]]
            return f"Version nur über die Integration „{name}“ in Home Assistant"
        return "meldet keine Version"

    def _entry(self, target: Target) -> dict[str, Any]:
        """Alles zu einem Gast außer Name und Icon."""
        seen = self._seen.get(target.guest)
        entry: dict[str, Any] = {
            "guest": target.guest,
            "level": "off",
            "state": self._missing(target),
            "version": None,
            "latest": None,
            "update": None,
            "notes_url": None,
            "summary": None,
            "cves": None,
        }
        if seen is None:
            return entry
        latest = self._latest(seen)
        update = is_newer(latest.version, seen.version) if latest else None
        found = self._findings(seen, latest)
        entry |= {
            "version": seen.version,
            "latest": latest.version if latest else None,
            "update": update,
        }
        if update and latest:
            base = f"https://github.com/{SOURCES[seen.app].repo}/releases"
            entry["notes_url"] = (
                f"{base}/tag/{quote(latest.tag, safe='')}" if latest.tag else base
            )
        if found is not None:
            entry["cves"] = [finding.card for finding in found]
            entry["summary"] = _summary(found)
        entry["level"], entry["state"] = self._verdict(seen, update, found)
        return entry

    def _verdict(
        self, seen: Seen, update: bool | None, found: list[Finding] | None
    ) -> tuple[str, str]:
        serious = [f for f in found or [] if f.urgency in (NOW, SOON)]
        if serious:
            now = [f for f in serious if f.urgency == NOW]
            level = "fail" if now else "warn"
            word = "Sofort" if now else "Bald"
            # Entscheidend ist, ob das Update gegen die dringendsten hilft.
            if update and all(f.solved is not False for f in now or serious):
                return level, f"{word} updaten"
            if update:
                return level, "Schwere Lücke, Update behebt sie noch nicht"
            if update is False:
                return level, "Schwere Lücke, noch kein Update"
            if all((f.card["fix"] or "").startswith("behoben") for f in now or serious):
                return level, f"{word} updaten"
            return level, f"{word} handeln, schwere Lücke"
        if update:
            return "upd", "Update verfügbar"
        parts, complete = [], True
        if self._updates:
            complete = update is False
            parts.append("aktuell" if complete else "neueste Version unbekannt")
        if self._security:
            if found is None:
                complete = False
                unread = SOURCES[seen.app].repo not in self._advisories
                parts.append(
                    "Lücken nicht geprüft" if unread else "keine Einträge zu Lücken"
                )
            elif unclear := sum(f.urgency == UNCLEAR for f in found):
                complete = False
                text = plural(unclear, "Eintrag", "Einträge")
                parts.append(f"{text} zu Lücken unklar, bitte selbst prüfen")
            elif found and self._exploited is None:
                complete = False
                parts.append("leichte Lücken, Abgleich mit CISA fehlt")
            elif found:
                parts.append("nur leichte Lücken bekannt")
            else:
                parts.append("keine bekannten Lücken")
        return "ok" if complete else "off", ", ".join(parts)

    def problem(self, guest: str) -> tuple[str, str, str] | None:
        """Schwere Lücke als Problem des Gasts: Stufe, Code, Text."""
        entry = self._entries.get(guest)
        if entry is None or entry["level"] not in ("fail", "warn"):
            return None
        text = entry["state"]
        if text.endswith("updaten"):
            text = f"Sicherheitslücke, {text[0].lower()}{text[1:]}"
        return entry["level"], "vulnerability", text

    def snapshot(
        self, guests: list[dict[str, Any]], iso: Callable[[float | None], str | None]
    ) -> dict[str, Any]:
        """Das Feld `apps`, siehe SCHNITTSTELLE.md."""
        if not self._done:
            return {"checked": None, "error": None, "items": []}
        items = []
        for guest in guests:
            if entry := self._entries.get(guest["id"]):
                items.append({**entry, "name": guest["name"], "icon": guest["icon"]})
        order = ("fail", "warn", "upd", "ok", "off")
        items.sort(key=lambda item: (order.index(item["level"]), item["name"].lower()))
        return {
            # Der älteste Stand zählt, sonst sähe Altes frisch geprüft aus.
            "checked": iso(
                min(
                    (at for key, at in self._read_at.items() if key in self._wanted),
                    default=None,
                )
            ),
            "error": ". ".join(self._errors.values()) or None,
            "items": items,
        }


def _summary(found: list[Finding]) -> str | None:
    known = [f for f in found if f.urgency != UNCLEAR]
    heavy = sum(f.urgency in (NOW, SOON) for f in known)
    unclear = len(found) - len(known)
    parts = []
    if known:
        text = plural(len(known), "Lücke", "Lücken")
        parts.append(
            f"{text}, {heavy} davon schwer" if 0 < heavy < len(known) else text
        )
    if unclear:
        parts.append(
            f"{unclear} unklar"
            if known
            else plural(unclear, "Eintrag unklar", "Einträge unklar")
        )
    return ", ".join(parts) or None


def update_message(apps: dict[str, Any]) -> str | None:
    """Die Zeile für die Übersicht oben."""
    count = sum(bool(item["update"]) for item in apps["items"])
    return f"{plural(count, 'App-Update', 'App-Updates')} verfügbar" if count else None


def for_user(apps: dict[str, Any] | None) -> dict[str, Any] | None:
    """Für Nicht-Admins: ohne Versionen und ohne die einzelnen Lücken."""
    if apps is None:
        return None
    return {**apps, "items": [item | dict.fromkeys(SECRET) for item in apps["items"]]}
