"""Reine Funktionen: Proxmox-Antworten lesen und bewerten."""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, urlsplit

from .const import FAIL_PERCENT, WARN_DAYS_LEFT, WARN_PERCENT

VIRTUAL_NIC = re.compile(r"^(lo|docker|br-|veth|virbr|cni|flannel|tailscale|wg|tun)")
# Genau die Zeilen aus PVE/VZDump.pm. Im selben Protokoll stehen auch Ausgaben
# von tar mit Dateinamen aus dem Container, die ähnlich aussehen könnten.
STARTED = re.compile(r"^INFO: Starting Backup of VM (\d+) \((?:lxc|qemu)\)$")
FINISHED = re.compile(r"^INFO: Finished Backup of VM (\d+) \(\d+:\d\d:\d\d\)$")
FAILED = re.compile(r"^ERROR: Backup of VM (\d+) failed - ")


def number(value: Any) -> float | None:
    """Eine Zahl oder None, nie eine Ausnahme."""
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except TypeError, ValueError:
        return None
    return result if result == result and abs(result) != float("inf") else None


def percent(used: Any, total: Any) -> float | None:
    """Anteil in Prozent, auf eine Stelle gerundet."""
    part, whole = number(used), number(total)
    if part is None or not whole or whole < 0:
        return None
    return round(min(max(part / whole * 100, 0), 100), 1)


def fill_level(value: float | None) -> str:
    """Ampel für einen Füllstand."""
    if value is None or value < WARN_PERCENT:
        return "ok"
    return "fail" if value >= FAIL_PERCENT else "warn"


def worst(*levels: str) -> str:
    """Die schlechteste von mehreren Ampelstufen."""
    order = {"ok": 0, "off": 0, "warn": 1, "fail": 2}
    return max(levels, key=lambda level: order[level])


def rate(now: Any, before: Any, seconds: float) -> float | None:
    """Byte pro Sekunde aus zwei Zählerständen; nach einem Neustart None."""
    new, old = number(now), number(before)
    if new is None or old is None or seconds <= 0 or new < old:
        return None
    return round((new - old) / seconds)


def guest_ip(data: Any) -> str | None:
    """Die Adresse eines Gasts: IPv4 zuerst, sonst eine echte IPv6."""
    if isinstance(data, dict):  # Guest Agent einer VM
        data = data.get("result")
    found: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    for nic in data if isinstance(data, list) else []:
        if not isinstance(nic, dict) or VIRTUAL_NIC.match(str(nic.get("name", ""))):
            continue
        raw = [nic.get("inet"), nic.get("inet6")]
        raw += [
            item.get("ip-address")
            for item in nic.get("ip-addresses") or []
            if isinstance(item, dict)
        ]
        for value in raw:
            try:
                address = ipaddress.ip_address(str(value or "").split("/")[0])
            except ValueError:
                continue
            if not (
                address.is_loopback
                or address.is_link_local
                or address.is_unspecified
                or address.is_multicast
                or address.is_reserved
            ):
                found.append(address)
    found.sort(key=lambda address: address.version)
    return str(found[0]) if found else None


def is_private(ip: str | None) -> bool:
    """Ob eine Adresse im Heimnetz liegt."""
    try:
        return ipaddress.ip_address(ip or "").is_private
    except ValueError:
        return False


def backup_results(log: Any, task_ok: bool, vmid: str) -> dict[str, bool]:
    """Je Gast, ob seine Sicherung in diesem Lauf gelungen ist.

    Ein begonnener Gast ohne Abschluss zählt als gescheitert, das ist ein
    abgebrochener Lauf. Nennt das Protokoll niemanden, bleibt das Urteil der
    Aufgabe, sofern sie nur einem Gast galt.
    """
    result: dict[str, bool] = {}
    current = None
    for line in log if isinstance(log, list) else []:
        text = str(line.get("t", "")).rstrip() if isinstance(line, dict) else ""
        if match := STARTED.match(text):
            current = match[1]
            result[current] = False
        elif (match := FINISHED.match(text)) and match[1] == current:
            result[current] = True
        elif (match := FAILED.match(text)) and match[1] == current:
            result[current] = False
    if not result and vmid.isdigit():
        result[vmid] = task_ok
    return result


@dataclass(slots=True)
class Forecast:
    """Wann ein Speicher voll ist."""

    days: int | None
    text: str


def forecast(samples: list[list[float]], total: float) -> Forecast:
    """Ausgleichsgerade durch die Messpunkte [Zeit, Byte] der letzten Wochen."""
    if len(samples) < 6 or samples[-1][0] - samples[0][0] < 3 * 86400:
        return Forecast(None, "Prognose braucht noch Daten")
    count = len(samples)
    mean_x = sum(point[0] for point in samples) / count
    mean_y = sum(point[1] for point in samples) / count
    spread = sum((point[0] - mean_x) ** 2 for point in samples)
    slope = sum((x - mean_x) * (y - mean_y) for x, y in samples) / spread
    if slope <= 0:
        return Forecast(None, "wächst nicht")
    days = int((total - samples[-1][1]) / slope / 86400)
    if days > 365:
        return Forecast(None, "reicht länger als ein Jahr")
    if days < 1:
        return Forecast(0, "voll in weniger als einem Tag")
    if days < 60:
        return Forecast(days, f"voll in etwa {days} {'Tag' if days == 1 else 'Tagen'}")
    return Forecast(days, f"voll in etwa {round(days / 30.4)} Monaten")


def storage_level(filled: float | None, days: int | None) -> str:
    """Ampel eines Speichers aus Füllstand und Prognose."""
    soon = "warn" if days is not None and days < WARN_DAYS_LEFT else "ok"
    return worst(fill_level(filled), soon)


def disk_values(smart: Any) -> tuple[int | None, int | None]:
    """Temperatur und Betriebsstunden aus den SMART-Daten."""
    if not isinstance(smart, dict):
        return None, None
    temperature = hours = None
    for item in smart.get("attributes") or []:
        if not isinstance(item, dict):
            continue
        first = re.match(r"\s*(\d+)", str(item.get("raw", "")))
        if first is None:
            continue
        match str(item.get("id", "")).strip():
            case "194":
                temperature = int(first[1])
            case "190" if temperature is None:
                temperature = int(first[1])
            case "9":
                hours = int(first[1])
    text = str(smart.get("text") or "")
    if temperature is None and (
        match := re.search(
            r"^(?:Current Drive )?Temperature:\s+(\d+)", text, re.MULTILINE
        )
    ):
        temperature = int(match[1])
    if hours is None and (
        match := re.search(r"^Power On Hours:\s+([\d.,]+)", text, re.MULTILINE)
    ):
        hours = int(re.sub(r"\D", "", match[1]))
    return temperature, hours


def disk_health(value: Any) -> tuple[str, str]:
    """Ampel und Text für den SMART-Zustand."""
    health = str(value or "").upper()
    if health in ("PASSED", "OK"):
        return "ok", "gesund"
    if health in ("", "UNKNOWN"):
        return "ok", "unbekannt"
    return "fail", "defekt"


def update_packages(data: Any) -> list[dict[str, str | None]]:
    """Ausstehende Pakete, nach Name sortiert."""
    return sorted(
        (
            {
                "name": str(item["Package"]),
                "from": str(item["OldVersion"]) if item.get("OldVersion") else None,
                "to": str(item.get("Version") or ""),
                "title": str(item["Title"])[:200] if item.get("Title") else None,
            }
            for item in (data if isinstance(data, list) else [])
            if isinstance(item, dict) and item.get("Package")
        ),
        key=lambda item: item["name"],
    )


def slug(name: str) -> str:
    """Einen Container-Namen auf Kleinbuchstaben, Ziffern und Bindestriche bringen."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def match_app(name: str, apps: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Die bekannte App zu einem Container-Namen; der längste Treffer gewinnt."""
    haystack = f"-{slug(name)}-"
    best: tuple[int, dict[str, Any]] | None = None
    for app in apps:
        for word in app["match"]:
            needle = slug(word)
            if (
                needle
                and f"-{needle}-" in haystack
                and (best is None or len(needle) > best[0])
            ):
                best = (len(needle), app)
    return best[1] if best else None


def app_url(app: dict[str, Any], ip: str | None) -> str | None:
    """Web-Adresse aus IP und üblichem Port."""
    if not ip or not app.get("port"):
        return None
    host = f"[{ip}]" if ":" in ip else ip
    scheme, port = app["scheme"], int(app["port"])
    suffix = "" if (scheme, port) in (("http", 80), ("https", 443)) else f":{port}"
    return f"{scheme}://{host}{suffix}{app.get('path') or '/'}"


def valid_url(value: str) -> bool:
    """Nur vollständige http(s)-Adressen ohne Zugangsdaten."""
    if any(ord(char) < 33 or char in "\\<>\"'`" for char in value):
        return False
    try:
        parts = urlsplit(value)
        _ = parts.port
    except ValueError:
        return False
    return (
        parts.scheme in ("http", "https")
        and bool(parts.hostname)
        and parts.username is None
        and parts.password is None
    )


def console_url(base: str, kind: str, node: str, vmid: str = "", name: str = "") -> str:
    """Link zur Konsole, so wie ihn die Proxmox-Oberfläche selbst öffnet."""
    viewer = "novnc" if kind == "kvm" else "xtermjs"
    url = f"{base}/?console={kind}&{viewer}=1&node={quote(node, safe='')}"
    if vmid:
        url += f"&vmid={quote(vmid, safe='')}&vmname={quote(name, safe='')}"
    return url


def logs_url(base: str, kind: str, ident: str) -> str:
    """Link zum Systemlog eines Hosts oder zu den Aufgaben eines Gasts.

    Die Zahlen sind das Kürzelverzeichnis der Proxmox-Oberfläche
    (PVE.StateProvider): 4 = Aufgaben, 25 = Systemlog.
    """
    target = quote(f"{kind}/{ident}", safe="")
    tabs = "4:25::::::" if kind == "node" else "4:::::4:4:"
    return f"{base}/#v1:0:={target}:{tabs}"
