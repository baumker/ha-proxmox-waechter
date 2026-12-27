"""Bekannte Sicherheitslücken auswerten: Versionen, Bereiche, Dringlichkeit.

Hier wird nur gerechnet. Die Einträge stammen aus der Datenbank OSV und sind
fremde Daten: Was sich nicht eindeutig lesen lässt, gilt als unklar.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from itertools import zip_longest
from typing import Any

NUMBERS = re.compile(r"^[vV]?(\d{1,6}(?:\.\d{1,6}){0,5})(.{0,40})$")
PRE = re.compile(
    r"^[-._]?(?:rc|alpha|beta|a|b|dev|pre|preview|nightly|canary)[-._]?\d*\b", re.I
)
SUFFIX = re.compile(r"^[-+][0-9A-Za-z.+-]+$")
ADVISORY_ID = re.compile(r"^[A-Za-z][A-Za-z0-9]{1,15}(?:-[A-Za-z0-9]{1,20}){1,5}$")
# Diese Quellen nennen Commits statt Versionen.
COMMITS = ("REFERENCES_COMMIT", "REFERENCES_TAG")
MAX_TITLE = 200

NOW, SOON, NOTE, UNCLEAR = "now", "soon", "note", "unclear"
ORDER = (NOW, SOON, NOTE, UNCLEAR)
LABELS = {
    NOW: ("fail", "sofort"),
    SOON: ("warn", "bald"),
    NOTE: ("info", "Hinweis"),
    UNCLEAR: ("off", "unklar"),
}


@dataclass(frozen=True)
class Version:
    """Eine vergleichbare Versionsnummer."""

    numbers: tuple[int, ...]
    final: bool = True

    def __lt__(self, other: Version) -> bool:
        for mine, theirs in zip_longest(self.numbers, other.numbers, fillvalue=0):
            if mine != theirs:
                return mine < theirs
        return not self.final and other.final

    def same(self, other: Version) -> bool:
        """Gleich, auch wenn eine Seite Nullen am Ende weglässt."""
        return not self < other and not other < self

    @property
    def zero(self) -> bool:
        """„0“ steht in OSV für „von Anfang an“ oder „unbekannt“."""
        return not any(self.numbers)


def parse_version(value: Any) -> Version | None:
    """Version lesen; Commits und Freitext ergeben None."""
    match = NUMBERS.match(value.strip()) if isinstance(value, str) else None
    if match is None:
        return None
    rest = match[2]
    pre = bool(PRE.match(rest))
    if rest and not pre and not SUFFIX.match(rest):
        return None
    return Version(tuple(int(part) for part in match[1].split(".")), not pre)


@dataclass(frozen=True)
class Span:
    """Betroffene Versionen von `start` bis zu einer Grenze."""

    start: Version
    end: Version | None = None
    text: str = ""
    inclusive: bool = False

    def contains(self, version: Version) -> bool:
        """Ob eine Version in diesem Bereich liegt."""
        if version < self.start:
            return False
        if self.end is None:
            return True
        return version < self.end or (self.inclusive and version.same(self.end))


@dataclass(frozen=True)
class Advisory:
    """Ein Eintrag, so weit wie nötig vorbereitet."""

    id: str
    names: frozenset[str]
    title: str | None
    urgency: str
    text: str
    spans: tuple[Span, ...] = ()
    tags: tuple[Version, ...] = field(default=(), repr=False)
    # Die Korrektur ist als Commit bekannt, die Tag-Liste also abgeschlossen.
    closed: bool = False
    # Keine Quelle war vollständig lesbar.
    partial: bool = False

    def affects(self, version: Version) -> bool | None:
        """True, False oder None, wenn der Eintrag es nicht hergibt."""
        if any(span.contains(version) for span in self.spans):
            return True
        if self.spans and not self.partial:
            return False
        if any(tag.same(version) for tag in self.tags):
            return True
        return False if self.tags and self.closed else None

    def fix(self, version: Version) -> str | None:
        """Ab wann die Lücke behoben ist, sonst bis wohin sie bekannt ist."""
        hits = [span for span in self.spans if span.contains(version)]
        fixed = [
            span
            for span in self.spans
            if span.end is not None
            and not span.inclusive
            and version < span.end
            and not any(other.contains(span.end) for other in self.spans)
        ]
        if fixed:
            best = fixed[0]
            for span in fixed[1:]:
                if span.end < best.end:  # type: ignore[operator]
                    best = span
            return f"behoben ab {best.text}"
        known = [span for span in hits if span.inclusive]
        return f"betroffen bis {known[0].text}" if known else None


def _spans(events: Any) -> tuple[list[Span], bool]:
    """Bereiche aus einer Ereignisliste, und ob alles davon lesbar war."""
    result: list[Span] = []
    readable = isinstance(events, list)
    start: Version | None = None
    for event in events if isinstance(events, list) else []:
        if not isinstance(event, dict):
            readable = False
            continue
        if "introduced" in event:
            start = parse_version(event["introduced"])
            readable &= start is not None
        for key in ("fixed", "last_affected"):
            if key not in event or start is None:
                continue
            end = parse_version(event[key])
            if end is not None and not end.zero:
                text = str(event[key]).strip().lstrip("vV")
                result.append(Span(start, end, text, key == "last_affected"))
            else:
                readable = False
            start = None
    if start is not None and not start.zero:
        result.append(Span(start))
    elif start is not None:
        readable = False
    return result, readable


def _same_repo(url: Any, repo: str) -> bool:
    text = str(url or "").lower().removesuffix("/").removesuffix(".git")
    return text == f"https://github.com/{repo.lower()}"


def _metrics(vector: str) -> dict[str, str]:
    return dict(part.split(":", 1) for part in vector.split("/") if ":" in part)


def _vectors(entry: dict[str, Any]) -> list[dict[str, str]]:
    scores = entry.get("severity")
    affected = entry.get("affected")
    for item in affected if isinstance(affected, list) else []:
        if not scores and isinstance(item, dict):
            scores = item.get("severity")
    return [
        _metrics(score["score"])
        for score in (scores if isinstance(scores, list) else [])
        if isinstance(score, dict)
        and str(score.get("type")) in ("CVSS_V3", "CVSS_V4")
        and isinstance(score.get("score"), str)
    ]


def _damage(metrics: dict[str, str]) -> tuple[str, str, str]:
    """Schaden für Vertraulichkeit, Echtheit und Verfügbarkeit."""
    return tuple(  # type: ignore[return-value]
        metrics.get(f"V{key}", metrics.get(key, "N")) for key in "CIA"
    )


def urgency(metrics: dict[str, str]) -> str:
    """Wie schnell man handeln sollte, aus der CVSS-Bewertung abgeleitet."""
    reading, writing, _ = damage = _damage(metrics)
    # E:A heißt in CVSS 4: Angriffe sind bekannt.
    if metrics.get("E") == "A":
        return NOW
    open_door = (
        metrics.get("AV") == "N"
        and metrics.get("PR") == "N"
        and metrics.get("UI") == "N"
        and metrics.get("AC") == "L"
        and metrics.get("AT", "N") == "N"
    )
    if open_door and "H" in (reading, writing):
        return NOW
    return SOON if "H" in damage else NOTE


def describe(metrics: dict[str, str]) -> str:
    """Die Bewertung als deutscher Satz."""
    who = {
        "N": "Angreifer ohne Anmeldung können",
        "L": "Angemeldete Nutzer können",
        "H": "Nutzer mit Admin-Rechten können",
    }.get(metrics.get("PR", ""), "Angreifer können")
    where = {
        "N": " über das Netz",
        "A": " aus demselben Netz",
        "L": " mit Zugriff auf das System",
        "P": " mit Zugriff auf das Gerät",
    }.get(metrics.get("AV", ""), "")
    reading, writing, stopping = _damage(metrics)
    effects = [
        text
        for level, many, some in (
            (reading, "Daten auslesen", "einzelne Daten auslesen"),
            (writing, "Daten verändern", "einzelne Daten verändern"),
            (stopping, "die App lahmlegen", "die App stören"),
        )
        for text in ({"H": many, "L": some}.get(level),)
        if text
    ]
    if (reading, writing, stopping) == ("H", "H", "H"):
        effects = ["die App weitgehend übernehmen"]
    if not effects:
        effects = ["Schaden anrichten"]
    what = ", ".join(effects[:-1])
    what = f"{what} und {effects[-1]}" if what else effects[-1]
    text = f"{who}{where} {what}."
    if metrics.get("UI", "N") != "N":
        text += " Dafür muss jemand mithelfen, etwa einen Link öffnen."
    if metrics.get("E") == "A":
        text += " Wird schon ausgenutzt."
    return text


def _title(value: Any) -> str | None:
    text = " ".join(str(value or "").split())
    text = "".join(char for char in text if char.isprintable())
    return text if len(text) <= MAX_TITLE else f"{text[: MAX_TITLE - 1].rstrip()}…"


def parse_advisory(entry: Any, repo: str) -> Advisory | None:
    """Einen OSV-Eintrag vorbereiten; None, wenn er dieses Repo nicht betrifft."""
    if not isinstance(entry, dict) or entry.get("withdrawn"):
        return None
    name = str(entry.get("id") or "")
    if not ADVISORY_ID.match(name):
        return None
    strong: list[Span] = []
    weak: list[Span] = []
    tags: list[Version] = []
    concerned = closed = False
    strong_whole: dict[str, bool] = {}
    weak_whole: dict[str, bool] = {}
    affected = entry.get("affected")
    for item in affected if isinstance(affected, list) else []:
        if not isinstance(item, dict):
            continue
        ranges = item.get("ranges")
        ranges = (
            [r for r in ranges if isinstance(r, dict)]
            if isinstance(ranges, list)
            else []
        )
        ours = [r for r in ranges if _same_repo(r.get("repo"), repo)]
        if not ours:
            continue
        concerned = True
        # Die Tag-Liste gilt für alle Repos des Eintrags gemeinsam.
        if len(ours) == len(ranges) and isinstance(item.get("versions"), list):
            tags += [v for tag in item["versions"] if (v := parse_version(tag))]
        for found in ours:
            commits = found.get("events")
            closed |= isinstance(commits, list) and any(
                isinstance(event, dict) and "fixed" in event for event in commits
            )
            details = found.get("database_specific")
            events = (
                details.get("extracted_events") if isinstance(details, dict) else None
            )
            for event in events if isinstance(events, list) else []:
                if not isinstance(event, dict):
                    continue
                source = event.get("source")
                sources = source if isinstance(source, list) else [source]
                if all(one in COMMITS for one in sources):
                    continue
                target = weak if sources == ["DESCRIPTION"] else strong
                spans, readable = _spans(event.get("range"))
                target += spans
                whole = weak_whole if target is weak else strong_whole
                origin = str(sources)
                whole[origin] = readable and whole.get(origin, True)
    if not concerned:
        return None
    vectors = _vectors(entry)
    best = min(vectors, key=lambda m: ORDER.index(urgency(m)), default=None)
    aliases = entry.get("aliases")
    return Advisory(
        id=name,
        names=frozenset(
            {name, *(str(a) for a in (aliases if isinstance(aliases, list) else []))}
        ),
        title=_title(entry.get("summary") or entry.get("details")) or None,
        urgency=NOTE if best is None else urgency(best),
        text="Schwere noch nicht bewertet." if best is None else describe(best),
        spans=tuple(strong or weak),
        tags=tuple(tags),
        closed=closed,
        # Die Quellen beschreiben dieselbe Lücke, eine ganz lesbare genügt.
        # Es zählen nur die, deren Bereiche oben auch verwendet werden.
        partial=not any((strong_whole if strong else weak_whole).values()),
    )


def parse_advisories(entries: list[Any], repo: str) -> list[Advisory]:
    """Alle brauchbaren Einträge eines Projekts."""
    return [found for entry in entries if (found := parse_advisory(entry, repo))]


@dataclass
class Finding:
    """Eine Lücke, die die installierte Version betrifft oder betreffen könnte."""

    advisory: Advisory
    urgency: str
    solved: bool | None
    card: dict[str, Any]


def findings(
    advisories: list[Advisory],
    installed: str,
    latest: str | None,
    exploited: frozenset[str],
) -> list[Finding]:
    """Alle Treffer für eine Version, die dringendsten zuerst."""
    version, newest = parse_version(installed), parse_version(latest)
    if version is None:
        return []
    result = []
    for advisory in advisories:
        hit = advisory.affects(version)
        if hit is False:
            continue
        text, level = advisory.text, advisory.urgency
        if hit is None:
            level = UNCLEAR
        elif advisory.names & exploited:
            level = NOW
            if "ausgenutzt" not in text:
                text += " Wird schon ausgenutzt."
        color, label = LABELS[level]
        solved = None
        if hit and newest is not None and version < newest:
            still = advisory.affects(newest)
            solved = None if still is None else not still
        result.append(
            Finding(
                advisory,
                level,
                solved,
                {
                    "id": advisory.id,
                    "level": color,
                    "label": label,
                    "text": text,
                    "title": advisory.title,
                    "fix": advisory.fix(version)
                    if hit
                    else "Version im Eintrag nicht lesbar",
                    "url": f"https://osv.dev/vulnerability/{advisory.id}",
                },
            )
        )
    result.sort(key=lambda f: f.advisory.id, reverse=True)
    result.sort(key=lambda f: ORDER.index(f.urgency))
    return result
