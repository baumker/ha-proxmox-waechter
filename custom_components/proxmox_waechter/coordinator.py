"""Fragt Proxmox ab und baut daraus den Snapshot für die Karte."""

from __future__ import annotations

import asyncio
import hashlib
import time
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .appwatch import AppWatch, Target, for_user, urgent_message
from .client import (
    PveAuth,
    PveCertificate,
    PveClient,
    PveError,
    PveForbidden,
    segment,
)
from .const import (
    CONF_APP_SECURITY,
    CONF_APP_UPDATES,
    CONF_BACKUP_HOURS,
    CONF_ENERGY,
    CONF_GPU_POWER,
    CONF_POWER,
    CONF_PVE_URL,
    CONF_READ_DISKS,
    CONF_SOURCE,
    DEFAULT_BACKUP_HOURS,
    DOMAIN,
    EVERY_ADDRESS,
    EVERY_APPS,
    EVERY_BACKUP,
    EVERY_DISKS,
    EVERY_HISTORY,
    EVERY_UPDATES,
    EVERY_WEB,
    FAIL_PERCENT,
    FALLBACK_ICON,
    GONE_AFTER,
    LOGGER,
    SOURCE_TOKEN,
    UPDATE_INTERVAL,
    WARN_PERCENT,
    WEB_FAILS,
)
from .parse import (
    app_url,
    backup_results,
    console_url,
    disk_health,
    disk_values,
    fill_level,
    forecast,
    guest_ip,
    is_private,
    logs_url,
    match_app,
    number,
    percent,
    rate,
    slug,
    storage_level,
    update_packages,
    worst,
)
from .store import WaechterStore, clean_settings

type WaechterConfigEntry = ConfigEntry[WaechterCoordinator]

BACKUP_TASKS = 30
BACKUP_LOG_LINES = 20000


class WaechterCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Schnelle Abfrage alle 30 Sekunden, alles Langsame im Hintergrund."""

    config_entry: WaechterConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: WaechterConfigEntry,
        client: PveClient,
        store: WaechterStore,
        icons: dict[str, Any],
        apps: list[dict[str, Any]],
    ) -> None:
        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
        self.client = client
        self.store = store
        self.icons = icons
        self.apps = apps

        # Eigene Sitzung für die Web-Prüfung, die sich keine Cookies merkt. Ohne
        # Zertifikatsprüfung, denn im Heimnetz sind eigene Zertifikate üblich
        # und es geht nur um die Frage, ob überhaupt jemand antwortet.
        self._web_session = async_create_clientsession(
            hass, verify_ssl=False, cookie_jar=aiohttp.DummyCookieJar()
        )

        # Ohne Zustimmung gibt es das Objekt nicht, also auch keine Abfrage.
        updates = bool(entry.options.get(CONF_APP_UPDATES))
        security = bool(entry.options.get(CONF_APP_SECURITY))
        self._watch = AppWatch(hass, updates, security) if updates or security else None

        self._resources: list[dict[str, Any]] = []
        self._read_at = 0.0
        self._counters: dict[str, tuple[float, Any, Any]] = {}
        self._rates: dict[str, tuple[float | None, float | None]] = {}
        self._missing: dict[str, int] = {}
        self._due: dict[str, float] = {}
        self._slow: asyncio.Task[None] | None = None

        self._ips: dict[str, str | None] = {}
        self._booted: dict[str, float] = {}
        self._web: dict[str, bool] = {}
        self._web_misses: dict[str, int] = {}
        self._history: dict[str, list[float]] = {}
        self._updates: dict[str, dict[str, Any]] = {}
        self._disks: dict[str, list[dict[str, Any]]] = {}
        self._logs: dict[str, dict[str, bool]] = {}
        self._backups: dict[str, dict[str, Any]] = {}
        self._runs: dict[str, dict[str, Any]] = {}
        self._backups_read = False

    # --- Schnelle Abfrage -------------------------------------------------

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            data = await self.client.get("cluster/resources")
        except (PveAuth, PveCertificate) as err:
            if self.config_entry.data.get(CONF_SOURCE) == SOURCE_TOKEN:
                raise ConfigEntryAuthFailed(str(err)) from err
            raise UpdateFailed(str(err)) from err
        except PveError as err:
            raise UpdateFailed(str(err)) from err
        if not isinstance(data, list):
            raise UpdateFailed("Proxmox hat keine Liste geliefert")

        now = time.time()
        self._resources = [item for item in data if isinstance(item, dict)]
        self._read_at = now
        self._follow_guests(now)
        for item in self._storages():
            used, total = number(item.get("disk")), number(item.get("maxdisk"))
            if used is not None and total:
                self.store.sample(self._storage_id(item), now, used, total)
        if self._slow is None or self._slow.done():
            self._slow = self.config_entry.async_create_background_task(
                self.hass, self._refresh_slow(), f"{DOMAIN}_slow"
            )
        return self.snapshot()

    def _guests(self) -> list[dict[str, Any]]:
        return sorted(
            (
                item
                for item in self._resources
                if item.get("type") in ("lxc", "qemu")
                and str(item.get("vmid", "")).isdigit()
                and item.get("node")
                and not item.get("template")
            ),
            key=lambda item: int(item["vmid"]),
        )

    def _nodes(self) -> list[dict[str, Any]]:
        return sorted(
            (i for i in self._resources if i.get("type") == "node" and i.get("node")),
            key=lambda item: str(item["node"]),
        )

    def _online(self) -> list[str]:
        return [str(n["node"]) for n in self._nodes() if n.get("status") == "online"]

    @staticmethod
    def _storage_id(item: dict[str, Any]) -> str:
        if item.get("shared"):
            return str(item.get("storage"))
        return f"{item.get('node')}/{item.get('storage')}"

    def _storages(self) -> list[dict[str, Any]]:
        """Jeder Speicher einmal, geteilte nicht je Knoten."""
        found: dict[str, dict[str, Any]] = {}
        for item in self._resources:
            if item.get("type") == "storage" and item.get("storage"):
                key = self._storage_id(item)
                if key not in found or found[key].get("status") != "available":
                    found[key] = item
        return [found[key] for key in sorted(found)]

    def _follow_guests(self, now: float) -> None:
        """Datenraten rechnen und merken, welche Gäste verschwunden sind."""
        present = set()
        for item in self._guests():
            guest = str(item["vmid"])
            present.add(guest)
            incoming, outgoing = item.get("netin"), item.get("netout")
            if before := self._counters.get(guest):
                seconds = now - before[0]
                self._rates[guest] = (
                    rate(incoming, before[1], seconds),
                    rate(outgoing, before[2], seconds),
                )
            self._counters[guest] = (now, incoming, outgoing)
            uptime = number(item.get("uptime")) or 0
            # Nach einem Neustart kann die Adresse eine andere sein.
            if uptime < self._booted.get(guest, 0):
                self._ips.pop(guest, None)
            self._booted[guest] = uptime
            saved = self.store.confirmed(guest)
            if saved and saved.get("type") not in (None, item["type"]):
                self.store.mark_gone(guest)
            self._missing.pop(guest, None)
        # Eine leere Liste heißt eher fehlendes Recht als alles gelöscht.
        if not present:
            return
        for guest in (set(self.store.guests) | set(self._counters)) - present:
            self._missing[guest] = self._missing.get(guest, 0) + 1
            if self._missing[guest] == GONE_AFTER:
                self.store.mark_gone(guest)
                for cache in (
                    self._counters,
                    self._rates,
                    self._ips,
                    self._booted,
                    self._backups,
                ):
                    cache.pop(guest, None)

    # --- Langsame Abfragen ------------------------------------------------

    async def _refresh_slow(self) -> None:
        """Alles, was fällig ist. Ein Fehler betrifft nur seinen Teil."""
        jobs: list[tuple[str, int, Callable[[], Awaitable[None]]]] = [
            ("address", EVERY_ADDRESS, self._read_addresses),
            ("web", EVERY_WEB, self._read_web),
            ("history", EVERY_HISTORY, self._read_history),
            ("backup", EVERY_BACKUP, self._read_backups),
            ("updates", EVERY_UPDATES, self._read_updates),
        ]
        if self.config_entry.options.get(CONF_READ_DISKS, True):
            jobs.append(("disks", EVERY_DISKS, self._read_disks))
        if self._watch:
            jobs.append(("apps", EVERY_APPS, self._read_apps))
        for key, every, job in jobs:
            now = time.monotonic()
            unknown = key == "address" and any(
                str(g["vmid"]) not in self._ips
                for g in self._guests()
                if g.get("status") == "running"
            )
            if not unknown and now < self._due.get(key, 0):
                continue
            self._due[key] = now + every
            try:
                await job()
            except PveForbidden:
                LOGGER.debug("Für %s fehlt ein Recht", key)
            except PveError as err:
                LOGGER.debug("Abfrage %s fehlgeschlagen: %s", key, err)
            except Exception:
                LOGGER.exception("Abfrage %s fehlgeschlagen", key)
            self.push()

    def push(self) -> None:
        """Den Snapshot mit neuen Teilergebnissen verteilen."""
        if self.data is not None:
            self.data = self.snapshot()
            self.async_update_listeners()

    async def _try(self, path: str, params: dict[str, Any] | None = None) -> Any:
        """Wie `get`, aber ohne den Rest der Schleife abzubrechen."""
        try:
            return await self.client.get(path, params)
        except PveError as err:
            LOGGER.debug("%s: %s", path, err)
            return None

    async def _read_addresses(self) -> None:
        for item in self._guests():
            guest = str(item["vmid"])
            if item.get("status") != "running":
                continue
            base = f"nodes/{segment(item['node'])}/{item['type']}/{guest}"
            tail = (
                "interfaces"
                if item["type"] == "lxc"
                else "agent/network-get-interfaces"
            )
            ip = guest_ip(await self._try(f"{base}/{tail}"))
            # Ein einzelner Fehlversuch löscht keine bekannte Adresse.
            self._ips[guest] = ip or self._ips.get(guest)

    async def _answers(self, url: str) -> bool:
        """Ob eine Webseite antwortet. Auch eine Anmeldeseite ist eine Antwort."""
        try:
            async with self._web_session.get(
                url,
                timeout=aiohttp.ClientTimeout(total=8),
                allow_redirects=False,
            ) as response:
                return response.status < 500
        except aiohttp.ClientError, TimeoutError, ValueError:
            return False

    async def _read_web(self) -> None:
        urls = set()
        for item in self._guests():
            if item.get("status") != "running":
                continue
            guest = str(item["vmid"])
            if saved := self.store.confirmed(guest):
                if saved.get("url") and saved.get("check", True):
                    urls.add(saved["url"])
            # Die Adresse meldet der Container selbst. Ungefragt wird deshalb nur
            # im Heimnetz nachgesehen, nie bei einer öffentlichen Adresse.
            elif (url := self._suggest(item)["url"]) and is_private(
                self._ips.get(guest)
            ):
                urls.add(url)
        ordered = sorted(urls)
        answers = await asyncio.gather(*(self._answers(url) for url in ordered))
        for url, answer in zip(ordered, answers, strict=True):
            misses = 0 if answer else self._web_misses.get(url, 0) + 1
            self._web_misses[url] = misses
            if answer or misses >= WEB_FAILS:
                self._web[url] = answer
        self._web = {url: ok for url, ok in self._web.items() if url in urls}
        self._web_misses = {u: n for u, n in self._web_misses.items() if u in urls}

    async def _read_apps(self) -> None:
        """App-Versionen, Updates und Lücken, nur wenn eingeschaltet."""
        if self._watch is None:
            return
        targets = []
        for item in self._guests():
            guest = str(item["vmid"])
            settings = self.store.confirmed(guest) or {}
            # Ausgeblendetes interessiert nicht und wird auch nicht gefragt.
            if settings.get("hidden"):
                continue
            targets.append(
                Target(
                    guest=guest,
                    app=match_app(str(item.get("name") or guest), self.apps),
                    running=item.get("status") == "running",
                    ip=self._ips.get(guest),
                    url=settings.get("url"),
                )
            )
        await self._watch.refresh(targets)

    async def _read_history(self) -> None:
        for node in self._online():
            data = await self._try(
                f"nodes/{segment(node)}/rrddata", {"timeframe": "day", "cf": "AVERAGE"}
            )
            values = [
                value * 100
                for point in data or []
                if isinstance(point, dict)
                and (value := number(point.get("cpu"))) is not None
            ]
            size = max(1, -(-len(values) // 48))
            self._history[node] = [
                round(sum(values[i : i + size]) / len(values[i : i + size]), 1)
                for i in range(0, len(values), size)
            ]

    async def _read_updates(self) -> None:
        """Ausstehende Pakete der Hosts, wie Proxmox sie zuletzt gefunden hat."""
        for node in self._online():
            packages = error = None
            try:
                data = await self.client.get(f"nodes/{segment(node)}/apt/update")
                packages = update_packages(data)
            except PveForbidden:
                # Ältere Versionen verlangen schon fürs Lesen ein Schreibrecht.
                error = {
                    "code": "permission",
                    "text": "Updates nicht lesbar: Dem Zugang fehlt Sys.Audit, "
                    "vor Proxmox 9.2.31 Sys.Modify",
                }
            except PveError as err:
                error = {"code": "error", "text": f"Updates nicht lesbar: {err}"}
            self._updates[node] = {
                "updates": None if packages is None else len(packages),
                "update_packages": packages,
                "updates_error": error,
                "updates_checked": self._iso(time.time()),
            }

    async def _read_disks(self) -> None:
        for node in self._online():
            base = f"nodes/{segment(node)}/disks"
            listed = await self._try(f"{base}/list")
            if not isinstance(listed, list):
                continue
            disks = []
            for disk in listed:
                if not isinstance(disk, dict) or not disk.get("devpath"):
                    continue
                smart = await self._try(f"{base}/smart", {"disk": disk["devpath"]})
                temperature, hours = disk_values(smart)
                level, health = disk_health(disk.get("health"))
                kind = str(disk.get("type") or "").lower()
                left = number(disk.get("wearout")) if kind in ("ssd", "nvme") else None
                wear = None if left is None else round(100 - left)
                if wear is not None:
                    level = worst(level, "warn" if wear >= 90 else "ok")
                disks.append(
                    {
                        "id": f"{node}{disk['devpath']}",
                        "name": str(disk.get("model") or disk["devpath"]).strip(),
                        "node": node,
                        "size": number(disk.get("size")),
                        "kind": kind or None,
                        "level": level,
                        "health": health,
                        "temperature": temperature,
                        "wear": wear,
                        "hours": hours,
                    }
                )
            self._disks[node] = disks

    async def _read_backups(self) -> None:
        """Ergebnisse je Gast aus den Protokollen der letzten Sicherungen.

        Die Dateien auf dem Speicher aufzulisten bräuchte Schreibrechte
        (VM.Backup), die Protokolle liest auch ein reiner Lesezugang.
        """
        results: dict[str, dict[str, Any]] = {}
        seen_logs: set[str] = set()
        answered = False
        for node in self._online():
            base = f"nodes/{segment(node)}/tasks"
            tasks = await self._try(
                base,
                {"typefilter": "vzdump", "source": "archive", "limit": BACKUP_TASKS},
            )
            if not isinstance(tasks, list):
                continue
            answered = True
            tasks = [t for t in tasks if isinstance(t, dict) and t.get("upid")]
            tasks.sort(key=lambda t: number(t.get("endtime")) or 0, reverse=True)
            for index, task in enumerate(tasks):
                upid = str(task["upid"])
                seen_logs.add(upid)
                ended = number(task.get("endtime"))
                if ended is None:
                    continue
                if upid not in self._logs:
                    log = await self._try(
                        f"{base}/{segment(upid)}/log", {"limit": BACKUP_LOG_LINES}
                    )
                    if log is None:
                        continue
                    self._logs[upid] = backup_results(
                        log, task.get("status") == "OK", str(task.get("id") or "")
                    )
                run = self._logs[upid]
                if index == 0:
                    self._runs[node] = {
                        "at": ended,
                        "ok": sum(run.values()),
                        "total": len(run),
                        "task_ok": task.get("status") == "OK",
                    }
                for guest, ok in run.items():
                    entry = results.setdefault(
                        guest, {"last": 0, "ok": None, "at": None}
                    )
                    if ended > entry["last"]:
                        entry["last"], entry["ok"] = ended, ok
                    if ok and ended > (entry["at"] or 0):
                        entry["at"] = ended
        if answered:
            self._backups = results
            self._logs = {u: r for u, r in self._logs.items() if u in seen_logs}
            # Ohne ein einziges Ergebnis fehlt eher das Recht oder der Plan.
            self._backups_read = bool(results)

    # --- Snapshot ---------------------------------------------------------

    def _suggest(self, item: dict[str, Any]) -> dict[str, Any]:
        """Vorschlag für einen noch nicht eingerichteten Gast."""
        guest = str(item["vmid"])
        pve_name = str(item.get("name") or guest)
        app = match_app(pve_name, self.apps)
        url = app_url(app, self._ips.get(guest)) if app else None
        name = pve_name
        if app and slug(pve_name) in {slug(word) for word in app["match"]}:
            name = app["name"]
        icon = app["icon"] if app else FALLBACK_ICON
        old = self.store.guests.get(guest, {})
        if old.get("gone"):
            name = old.get("name") or name
            url = old.get("url") or url
            icon = old.get("icon") or icon
        return {
            "name": name,
            "icon": icon,
            "url": url,
            "url_ok": self._web.get(url) if url else None,
        }

    async def accept(self, guests: list[str]) -> None:
        """Vorschläge übernehmen; eine Adresse nur, wenn sie geantwortet hat."""
        for item in self._guests():
            guest = str(item["vmid"])
            if guest not in guests or self.store.confirmed(guest):
                continue
            # Alte Einstellungen einer neu vergebenen Nummer nie ungesehen.
            if self.store.guests.get(guest, {}).get("gone"):
                continue
            offer = self._suggest(item)
            name = offer["name"] if offer["name"] != item.get("name") else None
            await self.store.update(
                guest,
                clean_settings(
                    {
                        "name": name,
                        "icon": offer["icon"],
                        "url": offer["url"] if offer["url_ok"] else None,
                    },
                    self.icons,
                ),
                item["type"],
            )
        self.push()

    async def configure(self, guest: str, changes: dict[str, Any]) -> bool:
        """Einstellungen eines vorhandenen Gasts ändern."""
        for item in self._guests():
            if str(item["vmid"]) == guest:
                break
        else:
            return False
        cleaned = clean_settings(changes, self.icons)
        await self.store.update(guest, cleaned, item["type"])
        if cleaned.get("url") or cleaned.get("check"):
            self._due.pop("web", None)
        if "url" in cleaned or "hidden" in cleaned:
            self._due.pop("apps", None)
        self.push()
        return True

    @staticmethod
    def _iso(stamp: float | None) -> str | None:
        if stamp is None:
            return None
        return dt_util.as_local(datetime.fromtimestamp(stamp, dt_util.UTC)).isoformat()

    def _backup_of(self, guest: str, new: bool, watched: bool) -> dict[str, Any]:
        limit = self.config_entry.options.get(CONF_BACKUP_HOURS, DEFAULT_BACKUP_HOURS)
        found = self._backups.get(guest)
        at = found["at"] if found else None
        age = max(0, round(time.time() - at)) if at else None
        level = "ok"
        if watched and self._backups_read:
            if found is None:
                level = "ok" if new else "warn"
            elif not found["ok"] or (age is not None and age > limit * 3600):
                level = "fail"
        return {
            "at": self._iso(at),
            "age": age,
            "ok": found["ok"] if found else None,
            "level": level,
        }

    def _guest(self, item: dict[str, Any], base: str) -> dict[str, Any]:
        guest, kind, node = str(item["vmid"]), str(item["type"]), str(item["node"])
        pve_name = str(item.get("name") or guest)
        saved = self.store.confirmed(guest)
        new = saved is None
        offer = self._suggest(item) if new else None
        settings = saved or {}
        running = item.get("status") == "running"
        watched = settings.get("backup_check", True)
        backup = self._backup_of(guest, new, watched)
        used = number(item.get("disk"))
        # Für VMs kennt Proxmox die Belegung im Gast nicht und meldet 0.
        disk = percent(used, item.get("maxdisk")) if used and running else None
        cpu = number(item.get("cpu"))
        incoming, outgoing = self._rates.get(guest, (None, None))
        url = settings.get("url")
        check = settings.get("check", True)
        web_ok = self._web.get(url) if url and check and running else None

        problems: list[tuple[str, str, str]] = []
        if backup["level"] == "fail":
            failed = backup["ok"] is False
            problems.append(
                (
                    "fail",
                    "backup_failed" if failed else "backup_old",
                    "Backup fehlgeschlagen" if failed else "Backup zu alt",
                )
            )
        elif backup["level"] == "warn":
            problems.append(("warn", "backup_missing", "kein Backup gefunden"))
        if web_ok is False:
            problems.append(("fail", "web_down", "Webseite antwortet nicht"))
        if fill_level(disk) != "ok":
            problems.append(
                (fill_level(disk), "disk_full", f"Disk zu {disk:.0f} % voll")
            )
        problems.sort(key=lambda problem: problem[0] != "fail")

        status = str(item.get("status") or "unknown")
        if status == "stopped":
            level, state = "off", "gestoppt"
        elif not running:
            level, state = "warn", "Zustand unbekannt"
        elif problems:
            level, state = problems[0][0], problems[0][2]
        else:
            level, state = "ok", "alles in Ordnung"

        return {
            "id": guest,
            "type": kind,
            "name": settings.get("name") or pve_name,
            "pve_name": pve_name,
            "node": node,
            "status": status,
            "lock": item.get("lock"),
            "level": level,
            "state": state,
            "new": new,
            "reused": bool(self.store.guests.get(guest, {}).get("gone")),
            "hidden": bool(settings.get("hidden")),
            "ip": self._ips.get(guest),
            "uptime": number(item.get("uptime")) if running else None,
            "cpu": round(cpu * 100, 1) if running and cpu is not None else None,
            "ram": percent(item.get("mem"), item.get("maxmem")) if running else None,
            "disk": disk,
            "net_in": incoming if running else None,
            "net_out": outgoing if running else None,
            "backup": backup,
            "backup_check": watched,
            "web": {"url": url, "check": check, "ok": web_ok},
            "icon": (offer or settings).get("icon") or FALLBACK_ICON,
            "image_id": image_id(settings.get("image")),
            "console_url": console_url(
                base, "kvm" if kind == "qemu" else "lxc", node, guest, pve_name
            ),
            "logs_url": logs_url(base, kind, guest),
            "suggestion": offer,
            "problems": problems,
        }

    def _node(self, item: dict[str, Any], base: str) -> dict[str, Any]:
        node = str(item["node"])
        online = item.get("status") == "online"
        disk = percent(item.get("disk"), item.get("maxdisk"))
        cpu = number(item.get("cpu"))
        run = self._runs.get(node)
        level, state = "ok", "alles in Ordnung"
        if not online:
            level, state = "fail", "nicht erreichbar"
        elif fill_level(disk) != "ok":
            level, state = fill_level(disk), f"Systemplatte zu {disk:.0f} % voll"
        backup = None
        if run:
            good = run["task_ok"] and run["ok"] == run["total"]
            backup = {
                "at": self._iso(run["at"]),
                "age": max(0, round(time.time() - run["at"])),
                "ok": run["ok"],
                "total": run["total"],
                "level": "ok" if good else "fail",
            }
        return {
            "id": node,
            "name": node,
            "level": level,
            "state": state,
            "uptime": number(item.get("uptime")) if online else None,
            "cpu": round(cpu * 100, 1) if online and cpu is not None else None,
            "ram": percent(item.get("mem"), item.get("maxmem")) if online else None,
            "disk": disk if online else None,
            "cpu_history": self._history.get(node, []),
            **self._updates.get(
                node,
                {
                    "updates": None,
                    "update_packages": None,
                    "updates_error": None,
                    "updates_checked": None,
                },
            ),
            "backup": backup,
            "console_url": console_url(base, "shell", node),
            "logs_url": logs_url(base, "node", node),
        }

    def _storage(self, item: dict[str, Any]) -> dict[str, Any]:
        key = self._storage_id(item)
        used, total = number(item.get("disk")), number(item.get("maxdisk"))
        filled = percent(used, total)
        available = item.get("status") == "available"
        outlook = forecast(self.store.points(key), total or 0)
        level, text = storage_level(filled, outlook.days), outlook.text
        if not available:
            level, text = "fail", "nicht verfügbar"
        elif filled is not None and filled >= FAIL_PERCENT:
            text = "fast voll"
        return {
            "id": key,
            "name": str(item["storage"]),
            "node": str(item.get("node") or ""),
            "used": used,
            "total": total,
            "percent": filled if available else None,
            "level": level,
            "days_left": outlook.days if available else None,
            "text": text,
        }

    def _power(self) -> dict[str, Any] | None:
        entity = self.config_entry.options.get(CONF_POWER)
        if not entity:
            return None

        def read(key: str, units: dict[str, float]) -> float | None:
            state = self.hass.states.get(self.config_entry.options.get(key) or "")
            value = number(state.state) if state else None
            if value is None:
                return None
            unit = str(state.attributes.get("unit_of_measurement") or "")
            return round(value * units.get(unit, 1), 2)

        watts = {"kW": 1000.0, "mW": 0.001}
        return {
            "entity": entity,
            "watts": read(CONF_POWER, watts),
            "today_kwh": read(CONF_ENERGY, {"Wh": 0.001, "MWh": 1000.0}),
            "gpu_watts": read(CONF_GPU_POWER, watts),
        }

    def snapshot(self) -> dict[str, Any]:
        """Der vollständige Stand für die Karte, siehe SCHNITTSTELLE.md."""
        options = self.config_entry.options
        base = str(options.get(CONF_PVE_URL) or self.client.web_url).rstrip("/")
        guests = [self._guest(item, base) for item in self._guests()]
        nodes = [self._node(item, base) for item in self._nodes()]
        storages = [self._storage(item) for item in self._storages()]
        disks = [disk for node in sorted(self._disks) for disk in self._disks[node]]

        messages: list[dict[str, Any]] = []

        def note(level: str, code: str, text: str, guest: str | None = None) -> None:
            messages.append(
                {"level": level, "code": code, "text": text, "guest": guest}
            )

        if not self._guests():
            note(
                "warn",
                "no_guests",
                "Keine Container sichtbar, dem Zugang fehlt vielleicht VM.Audit",
            )
        for node in nodes:
            if node["level"] != "ok":
                note(node["level"], "node", f"Host {node['name']}: {node['state']}")
            if node["updates"]:
                count = node["updates"]
                word = "Update" if count == 1 else "Updates"
                note("upd", "updates", f"{node['name']}: {count} {word} verfügbar")
        for guest in guests:
            problems = guest.pop("problems")
            if guest["hidden"] or guest["level"] == "off":
                continue
            for level, code, text in problems:
                note(level, code, f"{guest['name']}: {text}", guest["id"])
        for storage in storages:
            if storage["level"] != "ok":
                text = storage["text"]
                if storage["percent"] is not None and (
                    storage["days_left"] is None and storage["percent"] < FAIL_PERCENT
                ):
                    text = f"zu {storage['percent']:.0f} % voll"
                note(storage["level"], "storage", f"Speicher {storage['name']}: {text}")
        for disk in disks:
            if disk["level"] != "ok":
                text = "defekt" if disk["level"] == "fail" else "stark abgenutzt"
                note(disk["level"], "disk_health", f"Platte {disk['name']}: {text}")
        shown = [guest for guest in guests if not guest["hidden"]]
        apps = self._watch.snapshot(shown, self._iso) if self._watch else None
        # Alles andere zu Apps steht nur auf der eigenen Karte.
        stopped = {guest["id"] for guest in shown if guest["level"] == "off"}
        if apps and (text := urgent_message(apps, stopped)):
            note("fail", "vulnerability", text)
        messages.sort(key=lambda m: ("fail", "warn", "upd").index(m["level"]))
        messages.append(
            {
                "level": "ok",
                "code": "running",
                "text": _running_text(guests),
                "guest": None,
            }
        )
        return {
            "version": 1,
            "updated": self._iso(self._read_at or time.time()),
            "online": True,
            "error": None,
            "pve_url": base,
            "limits": {
                "backup_hours": options.get(CONF_BACKUP_HOURS, DEFAULT_BACKUP_HOURS),
                "warn_percent": WARN_PERCENT,
                "fail_percent": FAIL_PERCENT,
            },
            "messages": messages,
            "nodes": nodes,
            "guests": guests,
            "storages": storages,
            "disks": disks,
            "power": self._power(),
            "apps": apps,
        }

    def current(self, admin: bool = True) -> dict[str, Any]:
        """Letzter Snapshot, bei einer Störung als solcher gekennzeichnet.

        Wer kein Admin ist, bekommt nur, was die Karte ihm auch zeigt: keine
        ausgeblendeten Gäste, keine Vorschläge und keine Paketversionen.
        """
        result = dict(self.data or {})
        if not self.last_update_success:
            result["online"] = False
            result["error"] = str(self.last_exception or "Proxmox nicht erreichbar")
        if not admin:
            result["guests"] = [
                {**guest, "suggestion": None}
                for guest in result.get("guests", [])
                if not guest["hidden"]
            ]
            result["nodes"] = [
                {**node, "update_packages": None} for node in result.get("nodes", [])
            ]
            result["apps"] = for_user(result.get("apps"))
        return result

    def image(self, guest: str, admin: bool) -> str | None:
        """Das eigene Bild eines Gasts."""
        saved = self.store.confirmed(guest) or {}
        return saved.get("image") if admin or not saved.get("hidden") else None


def image_id(image: str | None) -> str | None:
    """Kurzer Prüfwert, an dem die Karte ein geändertes Bild erkennt."""
    return hashlib.sha256(image.encode()).hexdigest()[:16] if image else None


def _running_text(guests: list[dict[str, Any]]) -> str:
    running = [guest for guest in guests if guest["status"] == "running"]
    machines = sum(guest["type"] == "qemu" for guest in running)
    containers = len(running) - machines
    parts = []
    if machines:
        parts.append(f"{machines} {'VM' if machines == 1 else 'VMs'}")
    if containers or not machines:
        parts.append(f"{containers} Container")
    verb = "läuft" if len(running) == 1 else "laufen"
    return f"{' und '.join(parts)} {verb}"
