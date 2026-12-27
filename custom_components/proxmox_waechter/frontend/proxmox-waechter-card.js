/**
 * Proxmox-Waechter-Karte für Home Assistant.
 * Zeichnet den fertigen Snapshot der Integration "proxmox_waechter", siehe SCHNITTSTELLE.md.
 * Werte aus dem Snapshot landen nur über textContent/setAttribute im DOM, nie über innerHTML.
 */
const DOMAIN = "proxmox_waechter";
const SECTIONS = ["meldungen", "host", "updates", "instanzen", "strom", "speicher", "festplatten"];
/** Einzelkarten: Element proxmox-waechter-<id>-card, dazu die Texte für die Kartenauswahl. */
const SINGLE_CARDS = {
  meldungen: ["Meldungen", "Kopfzeile mit allen Warnungen und dem Knopf zu Proxmox", "Keine Meldungen."],
  host: ["Host", "Auslastung, Verlauf, Backup und Updates des Proxmox-Hosts", "Kein Proxmox-Host gefunden."],
  instanzen: ["Container und VMs", "Alle Container und VMs mit Web, Konsole und Logs", ""],
  strom: ["Strom", "Verbrauch des Servers, führt zum Energie-Dashboard", "Kein Stromsensor eingerichtet."],
  speicher: ["Speicher", "Füllstand der Speicher mit Prognose", "Keine Speicher gefunden."],
  festplatten: ["Festplatten", "Zustand, Temperatur und Verschleiß der Platten", "Keine Festplattenwerte vorhanden."],
  updates: ["Updates", "Updates von Proxmox und, wenn eingeschaltet, App-Updates und Sicherheitslücken", "Kein Proxmox-Host gefunden."],
};
const LINGER_MS = 5000;
const TAGS = { ok: "[ OK ]", warn: "[WARN]", fail: "[FAIL]", off: "[ -- ]", new: "[NEU ]", upd: "[UPD ]" };
const IMAGE_PREFIX = "data:image/png;base64,";
const IMAGE_SIZE = 96;
const ARROW = "\u00a0↗\uFE0E";
const SVG_NS = "http://www.w3.org/2000/svg";
const POWER_REFRESH_MS = 5 * 60 * 1000;

const CSS = `
:host { display: block; }
* { box-sizing: border-box; }
[hidden] { display: none !important; }
.card, dialog {
  --g: #4dff88; --y: #ffc247; --r: #ff8577; --b: #8fd8ff; --dim: #7fbf95; --hell: #e2ffeb; --text: #b9f5cb;
  --rand: #23753f; --knopf: #2f8f50; --flaeche: #07110a; --grund: #040805;
  font-family: "JetBrains Mono", "Cascadia Mono", ui-monospace, Menlo, Consolas, "DejaVu Sans Mono", monospace;
  font-size: 14px; line-height: 1.45; color: var(--text);
}
.card { display: block; container-type: inline-size; background: var(--grund); border: 0; border-radius: var(--ha-card-border-radius, 12px); box-shadow: none; }
.innen { padding: 22px 16px 26px; display: flex; flex-direction: column; gap: 26px; }
h2, h3, h4, p { margin: 0; font-weight: 700; }
p { font-weight: 400; }
h2 { font-size: 26px; line-height: 1.2; color: var(--g); text-shadow: 0 0 14px #1f9a4a; overflow-wrap: anywhere; }
h3 { font-size: 16px; color: var(--g); }
h4 { font-size: 16px; line-height: 1.3; color: var(--hell); overflow-wrap: anywhere; }
section { display: flex; flex-direction: column; gap: 10px; }
.titelkopf { display: flex; align-items: center; gap: 16px; min-width: 0; }
.titelkopf > div { min-width: 0; }
.marke-logo { flex: none; width: 64px; height: 64px; }
.cursor { display: inline-block; width: 14px; height: 25px; margin-left: 10px; vertical-align: -4px; background: var(--g); animation: blink 1.2s steps(1) infinite; }
@keyframes blink { 50% { opacity: 0; } }
@media (prefers-reduced-motion: reduce) { .cursor { animation: none; } }
.zeile { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px 14px; }
.kasten { border: 1px solid var(--rand); background: var(--flaeche); }
.innenabstand { padding: 16px 18px; }
.tag { flex: none; white-space: pre; font-weight: 700; }
.ok { color: var(--g); } .warn { color: var(--y); } .fail { color: var(--r); } .off { color: #9aa89f; } .new, .upd { color: var(--b); }
.dim { color: var(--dim); } .hell { color: var(--hell); } .klein { font-size: 13px; }
.meldungen { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 3px; }
.meldungen li { display: flex; gap: 8px; }
.meldungen .text { min-width: 0; overflow-wrap: anywhere; }
.meldungen li.ok .text { color: var(--text); }
.btn {
  display: inline-flex; align-items: center; justify-content: center; min-height: 44px; padding: 0 14px; margin: 0;
  border: 1px solid var(--knopf); border-radius: 0; background: transparent; color: var(--text);
  font: inherit; text-decoration: none; text-align: center; cursor: pointer; -webkit-tap-highlight-color: transparent;
}
.btn:hover { background: #12381f; color: #d6ffe3; }
.btn.stark { border-color: var(--g); background: #0d2b17; color: var(--g); font-weight: 700; }
.btn.voll { border-color: var(--g); background: var(--g); color: #04140a; font-weight: 700; }
.btn.voll:hover { background: #8dffb4; color: #04140a; }
.btn[aria-pressed="true"] { border-color: var(--g); background: #0d2b17; color: var(--g); }
.btn:disabled { opacity: .55; cursor: default; }
.btn.zahnrad { flex: none; width: 44px; padding: 0; font-size: 20px; }
:focus-visible { outline: 2px solid var(--hell); outline-offset: 2px; }
.balken { height: 1em; background: repeating-linear-gradient(90deg, #1f5232 0 2px, #0b2013 2px 4px); }
.balken i { display: block; height: 100%; background: currentColor; }
.host { display: flex; flex-direction: column; gap: 16px; }
.host + .host { border-top: 1px solid #143d22; }
.hostkopf { display: flex; flex-wrap: wrap; align-items: center; gap: 10px 14px; }
.hostkopf .info { flex: 1 1 160px; }
.hostname { font-size: 17px; }
.hostwerte { display: flex; flex-wrap: wrap; gap: 18px 36px; }
.hostbalken { flex: 1 1 280px; display: flex; flex-direction: column; justify-content: center; gap: 6px; }
.hostbalken div.reihe { display: grid; grid-template-columns: 42px minmax(0, 1fr) 52px; align-items: center; gap: 12px; }
.hostbalken strong, .messwert strong { color: var(--hell); white-space: pre; text-align: right; }
.verlauf { flex: 1 1 220px; min-width: 0; }
.verlauf svg { display: block; width: 100%; height: 48px; margin-top: 4px; }
.hostbackup { flex: 0 1 200px; }
.updates { border-top: 1px solid #143d22; padding-top: 6px; }
.updates.zeilig, .updates summary { display: flex; align-items: center; gap: 12px; min-height: 44px; }
.updates summary { cursor: pointer; list-style: none; }
.updates summary::-webkit-details-marker { display: none; }
.updates summary > span:nth-child(2) { flex: 1 1 auto; min-width: 0; }
.pfeil::before { content: "[+]"; }
.updates[open] .pfeil::before { content: "[-]"; }
.updates ul { list-style: none; margin: 4px 0 0; padding: 0; max-height: 340px; overflow: auto; display: flex; flex-direction: column; gap: 8px; }
.updates li { display: flex; flex-wrap: wrap; align-items: baseline; gap: 0 16px; overflow-wrap: anywhere; }
.updates li > * { min-width: 0; }
.titelzeile { flex: 1 1 100%; }
.app { padding: 14px 18px; display: flex; flex-direction: column; gap: 8px; }
.kasten > * + .app, .kasten > * + .sammel { border-top: 1px solid #143d22; }
.appkopf { display: flex; align-items: center; gap: 14px; }
.appkopf .name { flex: 1 1 auto; min-width: 0; overflow-wrap: anywhere; }
.sammel { padding: 12px 18px; display: flex; flex-direction: column; gap: 6px; }
.sammel > div { display: flex; gap: 10px; }
.sammel > div > span:last-child { min-width: 0; overflow-wrap: anywhere; }
.luecken summary { display: flex; align-items: center; justify-content: space-between; gap: 12px; min-height: 44px; cursor: pointer; list-style: none; }
.luecken summary::-webkit-details-marker { display: none; }
.luecken[open] .pfeil::before { content: "[-]"; }
.luecken ul { list-style: none; margin: 0; padding: 12px 14px; display: flex; flex-direction: column; gap: 12px; border: 1px solid #143d22; background: var(--grund); max-height: 420px; overflow: auto; }
.luecken li { display: flex; gap: 12px; }
.luecken li > div { min-width: 0; overflow-wrap: anywhere; }
.luecken a { color: inherit; }
.stufe { flex: none; width: 64px; }
.nurupdates { padding-top: 6px; padding-bottom: 10px; }
.nurupdates .updates { border-top: 0; padding-top: 0; }
.gast { padding: 12px 16px; display: flex; flex-wrap: wrap; align-items: center; gap: 12px 20px; }
.gast + .gast { border-top: 1px solid #143d22; }
.gast.neu { box-shadow: inset 0 0 0 1px var(--g); }
.gast.versteckt { opacity: .7; }
.kopf { flex: 1 1 290px; display: flex; align-items: center; gap: 14px; min-width: 0; }
.kopf .name { flex: 1 1 auto; min-width: 0; }
.logo { flex: none; width: 48px; height: 48px; border: 1px solid var(--knopf); display: grid; place-items: center; }
.logo svg, .logo img { width: 36px; height: 36px; object-fit: contain; display: block; }
.messwerte { flex: 0 1 290px; display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px; font-size: 13px; }
.messwert > div:first-child { display: flex; justify-content: space-between; }
.knoepfe { flex: 0 1 304px; display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
.knoepfe .btn { padding: 0 4px; }
.knoepfe .leer { display: block; }
.details { flex: 1 1 100%; display: flex; flex-wrap: wrap; gap: 2px 26px; font-size: 13px; }
.hinweis { flex: 1 1 100%; font-size: 13px; color: var(--y); }
.leerzeile { padding: 16px 18px; }
.neubox { padding: 12px 16px; border: 1px solid var(--g); background: var(--flaeche); }
.neubox > div { flex: 1 1 240px; }
a.klickbar { color: inherit; text-decoration: none; cursor: pointer; }
a.klickbar:hover { border-color: var(--g); background: #0a1a10; }
.strom { display: flex; flex-wrap: wrap; align-items: center; gap: 16px 36px; }
.gross { font-size: 26px; font-weight: 700; line-height: 1.2; }
.speicher { display: flex; flex-direction: column; gap: 12px; }
.platz { display: grid; grid-template-columns: auto minmax(110px, 180px) minmax(120px, 1fr) 48px minmax(0, 1.5fr); gap: 2px 16px; align-items: center; }
.platz > * { min-width: 0; overflow-wrap: anywhere; }
.platz .tag { overflow-wrap: normal; }
.platz .zahl { text-align: right; white-space: pre; }
table { width: 100%; border-collapse: collapse; }
th, td { text-align: left; padding: 6px 14px; font-weight: 400; overflow-wrap: anywhere; }
td.tag { font-weight: 700; }
td .marke { display: none; }
@container (max-width: 720px) {
  .innen { padding: 18px 10px 20px; gap: 22px; }
  h2 { font-size: 21px; }
  .cursor { width: 11px; height: 20px; }
  .titelkopf { gap: 12px; }
  .marke-logo { width: 48px; height: 48px; }
  .innenabstand { padding: 14px 12px; }
  .gast { padding: 14px 12px; }
  .kopf { gap: 10px; flex-basis: 100%; }
  .messwerte, .knoepfe { flex: 1 1 100%; }
  .hauptknopf { width: 100%; }
  .hostbackup { flex: 1 1 100%; }
  .platz { grid-template-columns: auto minmax(0, 1fr) 48px; }
  .platz .balken { grid-column: 1 / -1; }
  .platz .notiz { grid-column: 1 / -1; }
  .platz .balken { order: 1; } .platz .notiz { order: 2; }
  table, tbody { display: block; }
  thead { display: none; }
  tbody tr { display: flex; flex-wrap: wrap; gap: 2px 18px; padding: 8px 12px; }
  tbody tr + tr { border-top: 1px solid #143d22; }
  tbody th, tbody td { padding: 0; }
  tbody th { flex: 1 1 60%; }
  tbody td .marke { display: inline; }
}
@container (max-width: 560px) {
  .hostkopf .btn { flex: 1 1 40%; }
  .app, .sammel { padding-left: 12px; padding-right: 12px; }
  .appkopf { flex-wrap: wrap; gap: 10px; }
  .appkopf .name { flex: 1 1 120px; }
  .appkopf .btn { width: 100%; }
  .luecken ul { padding: 12px 10px; }
  .hostkopf .info { flex: 1 1 100%; }
}
/* Schmale Spalte: Ampel und Zahnrad in eine eigene Zeile, damit der Name Platz hat. */
@container (max-width: 345px) {
  .kopf { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; }
  .kopf .tag { grid-column: 1 / 3; }
  .kopf .zahnrad { grid-row: 1; grid-column: 3; }
  .kopf .logo { grid-row: 2; }
  .kopf .name { grid-row: 2; grid-column: 2 / -1; }
}
dialog {
  color-scheme: dark;
  width: min(900px, calc(100vw - 24px)); max-width: none; max-height: calc(100vh - 24px); max-height: calc(100dvh - 24px);
  margin: auto; padding: 0; border: 1px solid var(--g); background: var(--flaeche); overflow: auto; overscroll-behavior: contain;
}
dialog::backdrop { background: rgba(0, 0, 0, .75); }
form { margin: 0; }
.dkopf { padding: 18px 20px 0; }
.dkopf h3 { outline: none; font-size: 19px; overflow-wrap: anywhere; }
.dinhalt { padding: 18px 20px; display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 320px), 1fr)); gap: 22px 36px; }
.spalte { display: flex; flex-direction: column; gap: 16px; min-width: 0; }
.feld { display: flex; flex-direction: column; gap: 6px; }
.feld label, .titel { color: var(--hell); }
input[type="text"] { font: inherit; font-size: 16px; width: 100%; height: 46px; padding: 0 14px; border: 1px solid var(--knopf); border-radius: 0; background: var(--grund); color: var(--hell); }
input[aria-invalid="true"] { border-color: var(--r); }
.haken { display: flex; align-items: center; gap: 12px; min-height: 44px; color: var(--hell); cursor: pointer; }
.haken input { flex: none; width: 20px; height: 20px; margin: 0; accent-color: var(--g); }
.icons { display: grid; grid-template-columns: repeat(auto-fill, minmax(52px, 1fr)); gap: 8px; }
.icons button { aspect-ratio: 1; min-width: 0; padding: 0; display: grid; place-items: center; border: 1px solid var(--rand); border-radius: 0; background: transparent; cursor: pointer; }
.icons button:hover { background: #12381f; }
.icons button[aria-pressed="true"] { border: 2px solid var(--g); background: #0d2b17; }
.icons svg { width: 34px; height: 34px; display: block; }
.bild { display: flex; flex-wrap: wrap; align-items: center; gap: 10px 14px; }
.dfuss { position: sticky; bottom: 0; padding: 12px 20px; display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 10px 12px; background: var(--flaeche); border-top: 1px solid #143d22; }
.dfuss .meldung { flex: 1 1 100%; }
@media (max-width: 480px) { .dfuss .btn { flex: 1 1 0; } .dkopf, .dinhalt, .dfuss { padding-left: 14px; padding-right: 14px; } }
`;

/* ---------- Hilfen ---------- */

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : String(value));
  }
  node.append(...children.flat().filter((c) => c !== null && c !== undefined && c !== false));
  return node;
}

function svg(tag, attrs, ...children) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, String(value));
  node.append(...children);
  return node;
}

const isNum = (v) => typeof v === "number" && Number.isFinite(v);
const levelOf = (v) => (["ok", "warn", "fail", "off", "upd"].includes(v) ? v : "off");
const num = (v, digits = 0) => v.toLocaleString("de-DE", { minimumFractionDigits: 0, maximumFractionDigits: digits });
const percent = (v) => (isNum(v) ? `${Math.round(v)} %` : "–");
const unit = (v, one, many) => `${num(v)} ${v === 1 ? one : many}`;

function scaled(value, units) {
  if (!isNum(value)) return "–";
  let v = Math.max(0, value);
  let i = 0;
  while (v >= 999.5 && i < units.length - 1) {
    v /= 1000;
    i += 1;
  }
  return `${num(v, v < 10 && i > 1 ? 1 : 0)} ${units[i]}`;
}
const bytes = (v) => scaled(v, ["B", "kB", "MB", "GB", "TB", "PB"]);
const rate = (v) => scaled(v, ["B/s", "kB/s", "MB/s", "GB/s"]);

/** Dativ, passt nach "seit" und "vor". */
function duration(seconds) {
  const minutes = Math.floor(seconds / 60);
  if (minutes < 1) return "unter 1 Minute";
  if (minutes < 60) return unit(minutes, "Minute", "Minuten");
  const hours = Math.floor(minutes / 60);
  if (hours < 48) return unit(hours, "Stunde", "Stunden");
  return unit(Math.floor(hours / 24), "Tag", "Tagen");
}

function runtime(hours) {
  if (!isNum(hours)) return "–";
  if (hours < 48) return unit(Math.round(hours), "Stunde", "Stunden");
  const days = Math.round(hours / 24);
  return days < 365 ? unit(days, "Tag", "Tage") : `${num(hours / 8766, 1)} Jahre`;
}

function dateText(iso) {
  const date = new Date(iso);
  if (!iso || Number.isNaN(date.getTime())) return "–";
  const time = date.toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" });
  const today = new Date();
  const yesterday = new Date(today);
  yesterday.setDate(today.getDate() - 1);
  if (date.toDateString() === today.toDateString()) return `heute, ${time}`;
  if (date.toDateString() === yesterday.toDateString()) return `gestern, ${time}`;
  return `${date.toLocaleDateString("de-DE", { day: "2-digit", month: "2-digit", year: "numeric" })}, ${time}`;
}

function safeUrl(value) {
  if (typeof value !== "string" || !/^https?:\/\//i.test(value)) return null;
  try {
    const url = new URL(value);
    return url.protocol === "http:" || url.protocol === "https:" ? url.href : null;
  } catch {
    return null;
  }
}

/** Eingabe des Nutzers: "" = kein Link, null = ungültig. Ohne Schema wird http:// ergänzt. */
function parseUrlInput(value) {
  const text = value.trim();
  if (!text) return "";
  const url = safeUrl(/^[a-z][a-z0-9+.-]*:\/\//i.test(text) ? text : `http://${text}`);
  return url && url.length <= 2048 ? url : null;
}

const safeImage = (value) =>
  typeof value === "string" && value.startsWith(IMAGE_PREFIX) && /^[A-Za-z0-9+/=]+$/.test(value.slice(IMAGE_PREFIX.length))
    ? value
    : null;

const errorText = (err) => (err && typeof err.message === "string" && err.message) || "Unbekannter Fehler";

/* ---------- Bausteine ---------- */

function link(label, url, cls = "", aria = null, key = null) {
  const href = safeUrl(url);
  if (!href) return null;
  return el(
    "a",
    { class: `btn ${cls}`, href, target: "_blank", rel: "noopener noreferrer", "aria-label": aria, "data-k": key },
    label + ARROW
  );
}

/** Wechselt innerhalb von Home Assistant ohne Neuladen; neuer Tab per Strg/Mitteltaste bleibt möglich. */
function openInApp(event) {
  if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  window.history.pushState(null, "", event.currentTarget.getAttribute("href"));
  window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
}

const tag = (level, isNew = false) => {
  const key = isNew ? "new" : levelOf(level);
  return el("span", { class: `tag ${key}` }, TAGS[key]);
};

function bar(value, level) {
  const width = isNum(value) ? Math.min(100, Math.max(0, value)) : 0;
  const fill = el("i");
  fill.style.width = `${width}%`;
  return el("div", { class: `balken ${level}`, "aria-hidden": "true" }, fill);
}

/** Logo „Blick aus dem Container“, Pfade aus logo/icon.svg (16x16). */
const LOGO = [
  ["#4dff88", "M0 0h16v1h-16zM0 1h1v1h-1zM15 1h1v1h-1zM0 2h16v1h-16zM4 3h2v1h-2zM10 3h2v1h-2zM3 4h2v1h-2zM6 4h1v1h-1zM9 4h2v1h-2zM12 4h1v1h-1zM3 5h2v1h-2zM6 5h1v1h-1zM9 5h2v1h-2zM12 5h1v1h-1zM4 6h2v1h-2zM10 6h2v1h-2zM0 8h16v1h-16zM0 9h16v1h-16zM1 10h1v1h-1zM14 10h1v1h-1zM1 11h1v1h-1zM4 11h1v1h-1zM14 11h1v1h-1zM1 12h1v1h-1zM5 12h1v1h-1zM14 12h1v1h-1zM1 13h1v1h-1zM4 13h1v1h-1zM7 13h3v1h-3zM14 13h1v1h-1zM1 14h1v1h-1zM14 14h1v1h-1zM1 15h14v1h-14z"],
  ["#1b6b38", "M1 1h14v1h-14zM2 10h12v1h-12zM2 11h2v1h-2zM5 11h9v1h-9zM2 12h3v1h-3zM6 12h8v1h-8zM2 13h2v1h-2zM5 13h2v1h-2zM10 13h4v1h-4zM2 14h12v1h-12z"],
  ["#07110a", "M1 3h3v1h-3zM6 3h4v1h-4zM12 3h3v1h-3zM1 4h2v1h-2zM5 4h1v1h-1zM7 4h2v1h-2zM11 4h1v1h-1zM13 4h2v1h-2zM1 5h2v1h-2zM5 5h1v1h-1zM7 5h2v1h-2zM11 5h1v1h-1zM13 5h2v1h-2zM1 6h3v1h-3zM6 6h4v1h-4zM12 6h3v1h-3zM1 7h14v1h-14z"],
];

const logo = () =>
  svg(
    "svg",
    { class: "marke-logo", viewBox: "0 0 16 16", "shape-rendering": "crispEdges", "aria-hidden": "true" },
    ...LOGO.map(([fill, d]) => svg("path", { fill, d }))
  );

const FALLBACK_ROWS = [
  "............", ".##########.", ".#++++++++#.", ".##########.", ".#++++++++#.", ".#++++++++#.",
  ".#++####++#.", ".#++++++++#.", ".#++++++++#.", ".#++++++++#.", ".##########.", "............",
];

function pixelIcon(icon) {
  const rows = Array.isArray(icon?.rows) ? icon.rows : FALLBACK_ROWS;
  const path = (char) => {
    let d = "";
    rows.slice(0, 12).forEach((row, y) => {
      [...String(row)].slice(0, 12).forEach((c, x) => {
        if (c === char) d += `M${x} ${y}h1v1h-1z`;
      });
    });
    return d;
  };
  return svg(
    "svg",
    { viewBox: "0 0 12 12", "shape-rendering": "crispEdges", "aria-hidden": "true" },
    svg("path", { d: path("+"), fill: "#1b6b38" }),
    svg("path", { d: path("#"), fill: "#4dff88" })
  );
}

/** Stufenlinie über 24 h ab der Nulllinie; null ist eine Lücke. */
function sparkline(values) {
  const max = Math.max(...values.filter(isNum)) || 1;
  const step = 320 / values.length;
  const y = (v) => (46 - (Math.max(0, v) / max) * 42).toFixed(1);
  let line = "";
  let area = "";
  let open = false;
  values.forEach((v, i) => {
    const x0 = (i * step).toFixed(1);
    const x1 = ((i + 1) * step).toFixed(1);
    if (!isNum(v)) {
      if (open) area += `V48Z`;
      open = false;
      return;
    }
    line += open ? `V${y(v)}H${x1}` : `M${x0} ${y(v)}H${x1}`;
    area += open ? `V${y(v)}H${x1}` : `M${x0} 48V${y(v)}H${x1}`;
    open = true;
  });
  if (open) area += "V48Z";
  return svg(
    "svg",
    { viewBox: "0 0 320 48", preserveAspectRatio: "none", "aria-hidden": "true" },
    svg("path", { d: area, fill: "#0f3a1e" }),
    svg("path", { d: line, fill: "none", stroke: "#4dff88", "stroke-width": 1.5, "vector-effect": "non-scaling-stroke" })
  );
}

function history(label, values, format) {
  const valid = (values || []).filter(isNum);
  const enough = valid.length > 1;
  return el(
    "div",
    { class: "verlauf" },
    el("div", { class: "dim" }, enough ? `${label}, 24 Stunden · max. ${format(Math.max(...valid))}` : `${label}, 24 Stunden`),
    enough ? sparkline(values) : el("div", { class: "klein dim" }, "Verlauf braucht noch Daten")
  );
}

/** Verlauf des Leistungssensors in gleich lange Abschnitte mitteln, nach Dauer gewichtet. */
function bucketHistory(states, start, end, count = 96) {
  const points = (states || [])
    .map((s) => ({ t: (s.lu ?? s.lc) * 1000, v: s.s === "" ? NaN : Number(s.s) }))
    .filter((p) => Number.isFinite(p.t))
    .sort((a, b) => a.t - b.t);
  const size = (end - start) / count;
  const sum = new Array(count).fill(0);
  const weight = new Array(count).fill(0);
  points.forEach((p, i) => {
    if (!Number.isFinite(p.v)) return;
    const from = Math.max(start, p.t);
    const to = Math.min(end, i + 1 < points.length ? points[i + 1].t : end);
    if (to <= from) return;
    const last = Math.min(count - 1, Math.floor((to - start) / size));
    for (let b = Math.floor((from - start) / size); b <= last; b += 1) {
      const part = Math.min(to, start + (b + 1) * size) - Math.max(from, start + b * size);
      if (part > 0) {
        sum[b] += p.v * part;
        weight[b] += part;
      }
    }
  });
  return sum.map((s, i) => (weight[i] ? s / weight[i] : null));
}

/** Gewählte Bilddatei auf höchstens 96x96 als PNG verkleinern. */
async function shrinkImage(file) {
  if (file.size > 20 * 1024 * 1024) throw new Error("Das Bild ist zu groß, höchstens 20 MB.");
  const objectUrl = URL.createObjectURL(file);
  try {
    const img = new Image();
    img.src = objectUrl;
    await img.decode();
    const w = img.naturalWidth || IMAGE_SIZE;
    const h = img.naturalHeight || IMAGE_SIZE;
    const scale = Math.min(IMAGE_SIZE / w, IMAGE_SIZE / h);
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(w * scale));
    canvas.height = Math.max(1, Math.round(h * scale));
    const ctx = canvas.getContext("2d");
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
    const data = canvas.toDataURL("image/png");
    if (!safeImage(data)) throw new Error();
    return data;
  } catch {
    throw new Error("Dieses Bild kann der Browser nicht lesen. Nimm am besten PNG, JPEG oder SVG.");
  } finally {
    URL.revokeObjectURL(objectUrl);
  }
}

/* ---------- Daten ---------- */

/**
 * Gemeinsame Datenquelle aller Karten einer Seite: ein Abo je Eintrag, dazu Icons, Bilder und Stromverlauf.
 * Nach jedem Reconnect wird neu abonniert, auch wenn die Integration nach einem Neustart erst später bereit ist.
 */
class Hub {
  static all = new WeakMap();

  static get(connection, entryId) {
    if (!Hub.all.has(connection)) Hub.all.set(connection, new Map());
    const hubs = Hub.all.get(connection);
    const key = entryId || "";
    if (!hubs.has(key)) hubs.set(key, new Hub(connection, entryId, () => hubs.delete(key)));
    return hubs.get(key);
  }

  constructor(connection, entryId, onClose) {
    this.connection = connection;
    this.entryId = entryId;
    this.onClose = onClose;
    this.cards = new Set();
    this.icons = {};
    this.images = new Map();
    this.power = { entity: null, at: 0, values: null };
    this.snapshot = null;
    this.error = null;
    this.run = 0;
    this.onReady = () => this.start();
    connection.addEventListener?.("ready", this.onReady);
    this.start();
  }

  add(card) {
    clearTimeout(this.closing);
    this.cards.add(card);
    this.loadPower();
  }

  /** Kurz offen halten: Beim Wechsel der Ansicht baut Home Assistant die Karten neu auf. */
  remove(card) {
    this.cards.delete(card);
    if (this.cards.size) return;
    clearTimeout(this.closing);
    this.closing = setTimeout(() => {
      this.run += 1;
      clearTimeout(this.retry);
      this.connection.removeEventListener?.("ready", this.onReady);
      this.stop();
      this.onClose();
    }, LINGER_MS);
  }

  notify() {
    for (const card of [...this.cards]) card._render();
  }

  stop() {
    const unsub = this.unsub;
    this.unsub = null;
    if (unsub) Promise.resolve().then(unsub).catch(() => {});
  }

  call(command, data = {}) {
    return this.connection.sendMessagePromise(this.message(command, data));
  }

  message(command, data = {}) {
    const message = { type: `${DOMAIN}/${command}`, ...data };
    if (this.entryId) message.entry_id = this.entryId;
    return message;
  }

  async start(delay = 5000) {
    this.run += 1;
    const run = this.run;
    clearTimeout(this.retry);
    this.stop();
    try {
      const unsub = await this.connection.subscribeMessage(
        (snapshot) => {
          if (run !== this.run) return;
          this.snapshot = snapshot;
          this.error = null;
          this.notify();
          this.loadPower();
          this.loadImages();
        },
        this.message("subscribe"),
        { resubscribe: false }
      );
      if (run !== this.run) {
        Promise.resolve().then(unsub).catch(() => {});
        return;
      }
      this.unsub = unsub;
      this.loadIcons(run);
    } catch (err) {
      if (run !== this.run) return;
      this.error =
        err?.code === "unknown_command"
          ? "Die Integration „Proxmox Waechter“ ist nicht eingerichtet oder noch nicht gestartet."
          : `Keine Daten von der Integration: ${errorText(err)}`;
      this.notify();
      this.retry = setTimeout(() => this.start(Math.min(delay * 2, 60000)), delay);
    }
  }

  async loadIcons(run) {
    try {
      const result = await this.connection.sendMessagePromise({ type: `${DOMAIN}/icons` });
      if (run !== this.run) return;
      this.icons = result?.icons || {};
      this.notify();
    } catch {
      /* Ersatz-Icon bleibt stehen, der Rest der Karte funktioniert. */
    }
  }

  /** Im Snapshot steht nur ein Prüfwert; jedes Bild wird genau einmal geholt. */
  async loadImages() {
    const guests = (this.snapshot?.guests || []).filter((g) => g.image_id);
    const used = new Set(guests.map((g) => g.image_id));
    for (const id of this.images.keys()) if (!used.has(id)) this.images.delete(id);
    for (const guest of guests) {
      if (this.images.has(guest.image_id)) continue;
      this.images.set(guest.image_id, null);
      try {
        const result = await this.call("image", { guest: guest.id });
        this.images.set(guest.image_id, safeImage(result?.image));
        this.notify();
      } catch {
        this.images.delete(guest.image_id);
      }
    }
  }

  async loadPower() {
    const entity = this.snapshot?.power?.entity;
    const now = Date.now();
    if (!entity || ![...this.cards].some((card) => card._sections.includes("strom"))) return;
    if (this.power.entity === entity && now - this.power.at < POWER_REFRESH_MS) return;
    const values = this.power.entity === entity ? this.power.values : null;
    this.power = { entity, at: now, values };
    const start = now - 24 * 3600 * 1000;
    try {
      const result = await this.connection.sendMessagePromise({
        type: "history/history_during_period",
        start_time: new Date(start).toISOString(),
        end_time: new Date(now).toISOString(),
        entity_ids: [entity],
        minimal_response: true,
        no_attributes: true,
        significant_changes_only: false,
      });
      if (this.power.entity !== entity) return;
      this.power.values = bucketHistory(result?.[entity], start, now);
      this.notify();
    } catch {
      /* Ohne Verlauf zeigt der Bereich nur die aktuellen Werte. */
    }
  }
}

/* ---------- Karte ---------- */

class ProxmoxWaechterCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {};
    this._cache = new Map();
    this._onlyProblems = false;
    this._showHidden = false;
    this._accepting = false;
    this._acceptError = null;
    this._open = new Set();
  }

  static getStubConfig() {
    return {};
  }

  setConfig(config) {
    if (config.sections !== undefined) {
      const valid = Array.isArray(config.sections) && config.sections.every((s) => SECTIONS.includes(s));
      if (!valid) throw new Error(`sections: erlaubt sind ${SECTIONS.join(", ")}`);
    }
    this._config = config;
    this._attach();
    this._render();
  }

  getCardSize() {
    const guests = 2 * (this._snapshot?.guests?.length || 5);
    const sizes = { meldungen: 3, host: 5,  instanzen: guests + 1, strom: 3, speicher: 3, festplatten: 3, updates: 2 + (this._snapshot?.apps?.items?.length || 0) };
    return this._sections.reduce((sum, name) => sum + sizes[name], 0);
  }

  getGridOptions() {
    return { columns: "full", min_columns: 6 };
  }

  set hass(hass) {
    const wasAdmin = this._isAdmin;
    this._hass = hass;
    this._attach();
    if (wasAdmin !== this._isAdmin) this._render();
  }

  get _snapshot() {
    return this._hub?.snapshot;
  }

  get _sections() {
    return this.constructor.section ? [this.constructor.section] : this._config.sections || SECTIONS;
  }

  /** An die gemeinsame Datenquelle hängen, sobald Karte, Konfiguration und Verbindung da sind. */
  _attach() {
    const connection = this.isConnected ? this._hass?.connection : null;
    const hub = connection ? Hub.get(connection, this._config.entry_id) : null;
    if (hub === this._hub) return;
    this._hub?.remove(this);
    this._hub = hub;
    hub?.add(this);
    if (hub) this._render();
  }

  get _isAdmin() {
    return Boolean(this._hass?.user?.is_admin);
  }

  connectedCallback() {
    this._attach();
    this._render();
  }

  disconnectedCallback() {
    this._closeDialog();
    this._attach();
  }

  /* Zeichnen: Unveränderte Teile behalten ihren Knoten, damit Fokus und Klicks nicht verloren gehen. */

  _memo(key, data, build) {
    const json = JSON.stringify(data);
    const hit = this._cache.get(key);
    const node = hit?.json === json ? hit.node : build();
    this._next.set(key, { json, node });
    return node;
  }

  _sync(parent, children) {
    const nodes = children.filter(Boolean);
    const same = nodes.length === parent.childNodes.length && nodes.every((n, i) => parent.childNodes[i] === n);
    if (!same) parent.replaceChildren(...nodes);
    return parent;
  }

  _render() {
    if (!this._body) {
      this._body = el("div", { class: "innen" });
      this.shadowRoot.append(el("style", {}, CSS), el("ha-card", { class: "card" }, this._body));
    }
    const focus = this.shadowRoot.activeElement?.getAttribute("data-k");
    const snap = this._snapshot;
    this._next = new Map();
    // Neue Icons betreffen jede Zeile, dann alles neu bauen.
    if (this._iconsDrawn !== this._hub?.icons) {
      this._iconsDrawn = this._hub?.icons;
      this._cache.clear();
    }
    const single = this.constructor.section;
    const ready = snap?.version === 1;
    const parts = [];
    if (this._sections.includes("meldungen")) {
      parts.push(this._memo("kopf", [snap?.nodes?.[0]?.name, snap?.pve_url, this._messages()], () => this._header()));
    } else {
      // Ohne Kopfzeile müssen Verbindungsprobleme trotzdem sichtbar sein.
      const status = this._statusMessages();
      if (status.length) parts.push(this._memo("status", status, () => this._messageList(status)));
    }
    if (ready) {
      const builders = {
        host: () => this._hosts(snap),
        instanzen: () => this._guests(snap),
        strom: () => this._powerSection(snap),
        speicher: () => this._storages(snap),
        festplatten: () => this._disks(snap),
        updates: () => this._updateSection(snap),
      };
      for (const name of this._sections) if (builders[name]) parts.push(builders[name]() || (single && this._emptySection(name)));
    }
    this._sync(this._body, parts);
    this._cache = this._next;
    if (focus && this.shadowRoot.activeElement?.getAttribute("data-k") !== focus) {
      [...this.shadowRoot.querySelectorAll("[data-k]")].find((n) => n.getAttribute("data-k") === focus)?.focus({ preventScroll: true });
    }
  }

  _emptySection(name) {
    const [, , text] = SINGLE_CARDS[name];
    return this._memo("leer", name, () =>
      el("section", {}, el("h3", {}, `> ${name}`), el("div", { class: "kasten leerzeile dim" }, text))
    );
  }

  _messages() {
    const snap = this._snapshot;
    const list = this._statusMessages();
    if (snap?.version !== 1) return list;
    return [...list, ...(snap.messages || []).map(({ level, text }) => ({ level, text }))];
  }

  /** Probleme mit der Verbindung oder der Version, unabhängig von den Meldungen aus Proxmox. */
  _statusMessages() {
    const snap = this._snapshot;
    const list = [];
    if (this._hub?.error) list.push({ level: "fail", text: this._hub?.error });
    if (!snap) return list.length ? list : [{ level: "off", text: "Verbinde mit der Integration …" }];
    if (snap.version !== 1) {
      return [...list, { level: "fail", text: "Karte und Integration passen nicht zusammen. Lade die Seite neu und leere den Browser-Cache." }];
    }
    if (snap.online === false) {
      list.push({ level: "fail", text: `${snap.error || "Proxmox ist nicht erreichbar"} (letzte Werte: ${dateText(snap.updated)})` });
    }
    return list;
  }

  _messageList(messages) {
    return el(
      "ul",
      { class: "meldungen" },
      messages.map((m) => el("li", { class: levelOf(m.level) }, tag(m.level), el("span", { class: "text" }, m.text)))
    );
  }

  _header() {
    const snap = this._snapshot;
    return el(
      "section",
      {},
      el(
        "div",
        { class: "zeile" },
        el(
          "div",
          { class: "titelkopf" },
          logo(),
          el("div", {}, el("div", { class: "dim klein" }, "Proxmox Waechter"), el("h2", {}, `root@${snap?.nodes?.[0]?.name || "pve"}:~# status`, el("span", { class: "cursor", "aria-hidden": "true" })))
        ),
        link("PVE-Admin öffnen", snap?.pve_url, "voll hauptknopf", null, "admin")
      ),
      this._messageList(this._messages())
    );
  }

  _valueLevel(value) {
    const limits = this._snapshot.limits || {};
    if (!isNum(value)) return "off";
    if (value >= (limits.fail_percent ?? 95)) return "fail";
    return value >= (limits.warn_percent ?? 85) ? "warn" : "ok";
  }

  _hosts(snap) {
    if (!snap.nodes?.length) return null;
    return this._memo("host", [snap.nodes, snap.limits], () =>
      el(
        "section",
        {},
        el("h3", {}, "> host"),
        el("div", { class: "kasten" }, snap.nodes.map((n) => this._host(n, snap.limits?.backup_hours)))
      )
    );
  }

  _host(node, backupHours) {
    const info = [
      node.level !== "ok" && node.state,
      isNum(node.uptime) && `läuft seit ${duration(node.uptime)}`,
    ].filter(Boolean);
    const backup = node.backup;
    return el(
      "div",
      { class: "host innenabstand" },
      el(
        "div",
        { class: "hostkopf" },
        tag(node.level),
        el("strong", { class: "hell hostname" }, node.name),
        el("span", { class: "dim info" }, info.join(" · ")),
        link("konsole", node.console_url, "", `Konsole von ${node.name}`, `konsole-${node.id}`),
        link("logs", node.logs_url, "", `Logs von ${node.name}`, `logs-${node.id}`)
      ),
      el(
        "div",
        { class: "hostwerte" },
        el(
          "div",
          { class: "hostbalken" },
          ["cpu", "ram", "disk"].map((key) =>
            el(
              "div",
              { class: "reihe" },
              el("span", { class: "dim" }, key),
              bar(node[key], this._valueLevel(node[key])),
              el("strong", {}, percent(node[key]))
            )
          )
        ),
        history("cpu", node.cpu_history, percent),
        backup &&
          el(
            "div",
            { class: "hostbackup" },
            el("div", { class: "dim" }, "letztes Backup"),
            el("strong", { class: "hell" }, backup.at ? dateText(backup.at) : "noch keins"),
            isNum(backup.total) && backup.total > 0
              ? el("div", { class: levelOf(backup.level) }, `${num(backup.ok ?? 0)} von ${num(backup.total)} erfolgreich`)
              : null,
            isNum(backupHours) && el("div", { class: "dim klein" }, `Warnung ab ${unit(backupHours, "Stunde", "Stunden")}`)
          )
      ),
      this._updates(node)
    );
  }

  /**
   * apps ist null, solange die Funktion in der Integration ausgeschaltet ist. Dann bleibt es bei den Host-Updates,
   * und die stehen in der Übersicht schon im Bereich "host".
   */
  _updateSection(snap) {
    const apps = snap.apps || null;
    const withHost = !this._sections.includes("host") && snap.nodes?.length > 0;
    if (!apps && !withHost) return null;
    const hosts = withHost ? snap.nodes.map((n) => [n.id, n.name, n.updates, n.update_packages, n.updates_error, n.updates_checked]) : [];
    const images = (apps?.items || []).map((a) => {
      const id = snap.guests?.find((g) => g.id === a.guest)?.image_id;
      return id && this._hub.images.get(id) ? id : null;
    });
    return this._memo("updates", [hosts, apps, images], () =>
      el(
        "section",
        {},
        el(
          "div",
          { class: "zeile" },
          el("h3", {}, apps?.items?.some((a) => a.cves || a.summary) ? "> updates & sicherheit" : "> updates"),
          apps?.checked ? el("span", { class: "dim klein" }, `Apps geprüft ${dateText(apps.checked)}`) : null
        ),
        el(
          "div",
          { class: "kasten" },
          withHost
            ? el(
                "div",
                { class: "innenabstand nurupdates" },
                snap.nodes.map((n) => el("div", {}, snap.nodes.length > 1 ? el("strong", { class: "hell" }, n.name) : null, this._updates(n)))
              )
            : null,
          apps ? this._apps(apps) : null
        )
      )
    );
  }

  /** Ausstehende Updates des Hosts, nur Anzeige. Ohne Wert nie "keine Updates" behaupten. */
  _updates(node) {
    const row = (level, text) =>
      el("div", { class: "updates zeilig" }, tag(level), el("span", { class: level === "warn" || level === "upd" ? level : "dim" }, text));
    if (node.updates_error) return row("warn", node.updates_error.text || "Updates konnten nicht abgefragt werden.");
    if (!isNum(node.updates)) return row("off", "Updates: noch nicht abgefragt");
    const checked = node.updates_checked ? ` · geprüft ${dateText(node.updates_checked)}` : "";
    if (node.updates === 0) return row("ok", `Proxmox ist aktuell${checked}`);
    const packages = node.update_packages || [];
    const title = unit(node.updates, "Update für Proxmox verfügbar", "Updates für Proxmox verfügbar");
    if (!packages.length) return row("upd", title + checked);
    const key = `updates-${node.id}`;
    const details = el(
      "details",
      { class: "updates", open: this._open.has(key) },
      el(
        "summary",
        { "data-k": key },
        tag("upd"),
        el("span", {}, el("span", { class: "upd" }, title), el("span", { class: "dim klein" }, checked)),
        el("span", { class: "pfeil dim", "aria-hidden": "true" })
      ),
      el(
        "ul",
        {},
        packages.map((p) =>
          el(
            "li",
            {},
            el("span", { class: "hell" }, p.name || "–"),
            el("span", { class: "dim klein" }, [p.from, p.to].filter(Boolean).join(" → ")),
            p.title ? el("span", { class: "klein titelzeile" }, p.title) : null
          )
        )
      )
    );
    this._rememberOpen(details, key);
    return details;
  }

  /** Der Bereich wird bei neuen Werten neu gebaut, der aufgeklappte Zustand muss das überleben. */
  _rememberOpen(details, key) {
    details.addEventListener("toggle", () => (details.open ? this._open.add(key) : this._open.delete(key)));
  }

  /** App-Updates und Sicherheitslücken. Unauffällige Apps stehen gesammelt am Ende. */
  _apps(apps) {
    const rows = [];
    if (apps.error) rows.push(el("div", { class: "sammel" }, el("div", {}, tag("warn"), el("span", { class: "warn" }, apps.error))));
    const quiet = (a) => ["ok", "off"].includes(levelOf(a.level)) && !a.cves?.length && !a.summary;
    const items = apps.items || [];
    rows.push(...items.filter((a) => !quiet(a)).map((a) => this._app(a)));
    const groups = new Map();
    for (const a of items.filter(quiet)) {
      const key = `${levelOf(a.level)}|${a.state || "unbekannt"}`;
      if (!groups.has(key)) groups.set(key, { level: levelOf(a.level), state: a.state || "unbekannt", names: [] });
      groups.get(key).names.push(a.name);
    }
    if (groups.size) {
      rows.push(
        el(
          "div",
          { class: "sammel" },
          [...groups.values()].map((g) =>
            el("div", {}, tag(g.level), el("span", {}, el("span", { class: "hell" }, g.state), el("span", { class: "dim klein" }, ` · ${g.names.join(", ")}`)))
          )
        )
      );
    }
    if (!items.length && !apps.error) {
      rows.push(el("div", { class: "leerzeile dim" }, apps.checked ? "Keine App gefunden, deren Version sich lesen lässt." : "Die erste Prüfung der Apps läuft noch."));
    }
    return rows;
  }

  _app(app) {
    const level = levelOf(app.level);
    const versions = [app.version, app.latest !== app.version && app.latest].filter(Boolean).join(" → ");
    const guest = this._snapshot.guests?.find((g) => g.id === app.guest);
    return el(
      "div",
      { class: "app" },
      el(
        "div",
        { class: "appkopf" },
        tag(level),
        this._logo({ icon: app.icon, image_id: guest?.image_id }),
        el(
          "div",
          { class: "name" },
          el("h4", {}, app.name || app.guest),
          // Ohne Adminrechte liefert die Integration keine Versionen. Das ist nicht dasselbe wie „unbekannt“.
          versions || this._isAdmin ? el("div", { class: "klein hell" }, versions || "Version unbekannt") : null,
          el("div", { class: `klein ${level}` }, app.state || "")
        ),
        link("was ist neu", app.notes_url, "", `Neuerungen in ${app.name}`, `neu-${app.guest}`)
      ),
      this._cves(app, level)
    );
  }

  _cves(app, level) {
    if (!app.cves?.length) return app.summary ? el("div", { class: `klein ${level}` }, app.summary) : null;
    const key = `cve-${app.guest}`;
    const tones = { fail: "fail", warn: "warn", info: "dim", off: "off" };
    const details = el(
      "details",
      { class: "luecken", open: this._open.has(key) },
      el(
        "summary",
        { "data-k": key },
        el("span", { class: `klein ${level}` }, app.summary || unit(app.cves.length, "Eintrag", "Einträge")),
        el("span", { class: "pfeil dim", "aria-hidden": "true" })
      ),
      el(
        "ul",
        {},
        app.cves.map((c) => {
          const href = safeUrl(c.url);
          return el(
            "li",
            {},
            el("strong", { class: `stufe ${tones[c.level] || "off"}` }, c.label || "unklar"),
            el(
              "div",
              {},
              el("div", { class: "hell" }, c.text || c.title || "Keine Beschreibung"),
              c.text && c.title ? el("div", { class: "klein", lang: "en" }, c.title) : null,
              el(
                "div",
                { class: "klein dim" },
                href ? el("a", { href, target: "_blank", rel: "noopener noreferrer" }, c.id) : c.id,
                c.fix ? ` · ${c.fix}` : null
              )
            )
          );
        })
      )
    );
    this._rememberOpen(details, key);
    return details;
  }

  _guests(snap) {
    const all = snap.guests || [];
    const admin = this._isAdmin;
    const hidden = all.filter((g) => g.hidden);
    const pool = admin && this._showHidden ? all : all.filter((g) => !g.hidden);
    const isProblem = (g) => g.level === "warn" || g.level === "fail";
    const problems = pool.filter(isProblem);
    const shown = this._onlyProblems ? problems : pool;
    // Wiederverwendete Nummern nie gesammelt übernehmen: Dort stehen die Einstellungen des alten Containers.
    const fresh = pool.filter((g) => g.new);
    const acceptable = fresh.filter((g) => !g.reused);

    const head = this._memo("gast-kopf", [problems.length, hidden.length, admin, this._onlyProblems, this._showHidden], () =>
      el(
        "div",
        { class: "zeile" },
        el("h3", {}, "> instanzen"),
        el(
          "div",
          { class: "zeile" },
          admin && hidden.length > 0
            ? el(
                "button",
                { class: "btn", type: "button", "data-k": "ausgeblendet", "aria-pressed": String(this._showHidden), onclick: () => this._toggle("_showHidden") },
                `ausgeblendete (${hidden.length})`
              )
            : null,
          problems.length > 0 || this._onlyProblems
            ? el(
                "button",
                { class: "btn", type: "button", "data-k": "probleme", "aria-pressed": String(this._onlyProblems), onclick: () => this._toggle("_onlyProblems") },
                `nur Probleme (${problems.length})`
              )
            : null
        )
      )
    );

    const box =
      admin && fresh.length > 0
        ? this._memo("neu", [fresh.length, acceptable.map((g) => g.id), this._accepting, this._acceptError], () =>
            this._newBox(fresh, acceptable)
          )
        : null;

    const rows = shown.map((g) => this._memo(`gast-${g.id}`, [g, admin, snap.limits, Boolean(this._hub.images.get(g.image_id)), this._appOf(g.id)], () => this._guest(g, admin)));
    if (!rows.length) {
      const text = this._onlyProblems ? "Keine Probleme, alles läuft." : all.length ? "Alle Container sind ausgeblendet." : "Noch keine Container oder VMs gefunden.";
      rows.push(this._memo("gast-leer", text, () => el("div", { class: "leerzeile dim" }, text)));
    }
    this._guestList ??= el("div", { class: "kasten" });
    this._guestSection ??= el("section");
    return this._sync(this._guestSection, [head, box, this._sync(this._guestList, rows)]);
  }

  _toggle(field) {
    this[field] = !this[field];
    this._render();
  }

  _newBox(fresh, acceptable) {
    return el(
      "div",
      { class: "zeile neubox" },
      el(
        "div",
        {},
        el("div", {}, el("span", { class: "tag new" }, `${TAGS.new} `), `${unit(fresh.length, "neue Instanz", "neue Instanzen")} gefunden`),
        el("div", { class: "klein dim" }, "Name, Icon und Link sind vorgeschlagen, soweit erkannt. Ändern kannst du sie jederzeit."),
        el("div", { class: "klein fail", role: "status" }, this._acceptError || "")
      ),
      acceptable.length > 0
        ? el(
            "button",
            { class: "btn stark hauptknopf", type: "button", "data-k": "alle", disabled: this._accepting, onclick: () => this._acceptAll(acceptable.map((g) => g.id)) },
            this._accepting ? "übernehme …" : `alle Vorschläge übernehmen (${acceptable.length})`
          )
        : null
    );
  }

  async _acceptAll(guests) {
    this._accepting = true;
    this._acceptError = null;
    this._render();
    try {
      await this._hub.call("guest/accept", { guests });
    } catch (err) {
      this._acceptError = `Übernehmen fehlgeschlagen: ${errorText(err)}`;
    }
    this._accepting = false;
    this._render();
  }

  _logo(guest) {
    const image = this._hub.images.get(guest.image_id);
    return el("div", { class: "logo", "aria-hidden": "true" }, image ? el("img", { src: image, alt: "" }) : pixelIcon(this._hub.icons[guest.icon]));
  }

  _appOf(id) {
    return this._snapshot.apps?.items?.find((a) => a.guest === id) || null;
  }

  _guest(guest, admin) {
    const app = this._appOf(guest.id);
    const kind = guest.type === "qemu" ? "VM" : "Container";
    const running = guest.status === "running";
    const web = guest.web || {};
    const setup = admin && guest.new;
    return el(
      "article",
      { class: `gast${guest.new ? " neu" : ""}${guest.hidden ? " versteckt" : ""}` },
      el(
        "div",
        { class: "kopf" },
        tag(guest.level, guest.new),
        this._logo(guest),
        el(
          "div",
          { class: "name" },
          el("h4", {}, guest.name || guest.pve_name || guest.id),
          el("div", { class: "klein dim" }, `${kind} ${guest.id}${guest.hidden ? " · ausgeblendet" : ""}`),
          el("div", { class: `klein ${levelOf(guest.level)}` }, guest.state || "")
        ),
        admin && !guest.new
          ? el(
              "button",
              { class: "btn zahnrad", type: "button", "data-k": `edit-${guest.id}`, "aria-label": `${guest.name} bearbeiten`, title: "Bearbeiten", onclick: () => this._openDialog(guest.id) },
              "⚙\uFE0E"
            )
          : null
      ),
      el(
        "div",
        { class: "messwerte" },
        ["cpu", "ram", "disk"].map((key) =>
          el(
            "div",
            { class: "messwert" },
            el("div", {}, el("span", { class: "dim" }, key), el("strong", {}, percent(guest[key]))),
            bar(guest[key], this._valueLevel(guest[key]))
          )
        )
      ),
      el(
        "div",
        { class: "knoepfe" },
        setup
          ? el("button", { class: "btn stark", type: "button", "data-k": `edit-${guest.id}`, "aria-label": `${guest.name} einrichten`, onclick: () => this._openDialog(guest.id) }, "einrichten")
          : link("web", web.url, "stark", `Weboberfläche von ${guest.name}`, `web-${guest.id}`) || el("span", { class: "leer" }),
        link("konsole", guest.console_url, "", `Konsole von ${guest.name}`, `konsole-${guest.id}`),
        link("logs", guest.logs_url, "", `Logs von ${guest.name}`, `logs-${guest.id}`)
      ),
      el(
        "div",
        { class: "details" },
        this._detail("ip", guest.ip || "–"),
        running ? this._detail("läuft seit", isNum(guest.uptime) ? duration(guest.uptime) : "–") : null,
        running ? this._detail("netz", `↓ ${rate(guest.net_in)} ↑ ${rate(guest.net_out)}`) : null,
        this._detail("backup", this._backupText(guest.backup), guest.backup_check !== false && ["warn", "fail"].includes(guest.backup?.level) ? guest.backup.level : ""),
        app?.version
          ? el(
              "span",
              {},
              el("span", { class: "dim" }, "version "),
              app.version,
              app.update && app.latest ? el("span", { class: "upd" }, ` → ${app.latest}`) : null
            )
          : null,
        web.url && web.ok === false ? this._detail("web", "antwortet nicht", "fail") : null
      ),
      guest.new && guest.reused ? el("div", { class: "hinweis" }, "Nummer war schon vergeben, alte Einstellungen prüfen") : null
    );
  }

  _detail(label, value, cls = "") {
    return el("span", {}, el("span", { class: "dim" }, `${label} `), el("span", { class: cls }, value));
  }

  _backupText(backup) {
    const age = isNum(backup?.age) ? `vor ${duration(backup.age)}` : null;
    if (backup?.ok === false) return age ? `fehlgeschlagen, ${age}` : "fehlgeschlagen";
    return age || "noch keins";
  }

  _powerSection(snap) {
    const power = snap.power;
    if (!power) return null;
    const values = this._hub.power.entity === power.entity ? this._hub.power.values : null;
    // Das Energie-Dashboard kann abgeschaltet oder für diesen Nutzer gesperrt sein, dann kein Link.
    const linked = Boolean(this._hass?.panels?.energy);
    return this._memo("strom", [power, values, linked], () => {
      const value = (label, text, cls = "hell") =>
        el("div", {}, el("div", { class: "dim" }, label), el("div", { class: `gross ${cls}` }, text));
      return el(
        "section",
        {},
        el("div", { class: "zeile" }, el("h3", {}, "> strom"), linked ? el("span", { class: "dim klein", "aria-hidden": "true" }, "energie-dashboard [>]") : null),
        el(
          linked ? "a" : "div",
          {
            class: `kasten innenabstand strom${linked ? " klickbar" : ""}`,
            ...(linked && { href: "/energy", "data-k": "energie", title: "Energie-Dashboard öffnen", onclick: openInApp }),
          },
          value("gerade", isNum(power.watts) ? `${num(power.watts)} W` : "–", "ok"),
          value("heute", isNum(power.today_kwh) ? `${num(power.today_kwh, 1)} kWh` : "–"),
          isNum(power.gpu_watts) ? value("davon GPU", `${num(power.gpu_watts)} W`) : null,
          power.entity ? history("Watt", values, (v) => `${num(v)} W`) : null
        )
      );
    });
  }

  _storages(snap) {
    if (!snap.storages?.length) return null;
    const many = snap.nodes?.length > 1;
    return this._memo("speicher", [snap.storages, many], () =>
      el(
        "section",
        {},
        el("h3", {}, "> speicher"),
        el(
          "div",
          { class: "kasten innenabstand speicher" },
          snap.storages.map((s) => {
            const level = levelOf(s.level);
            const size = isNum(s.used) && isNum(s.total) ? `${bytes(s.used)} von ${bytes(s.total)}` : null;
            return el(
              "div",
              { class: "platz" },
              tag(level),
              el("span", { class: "hell" }, many ? `${s.name} (${s.node})` : s.name),
              bar(s.percent, level),
              el("strong", { class: "hell zahl" }, percent(s.percent)),
              el("span", { class: "notiz" }, el("span", { class: level === "ok" ? "dim" : level }, s.text || ""), size && el("span", { class: "dim klein" }, `${s.text ? " · " : ""}${size}`))
            );
          })
        )
      )
    );
  }

  _disks(snap) {
    if (!snap.disks?.length) return null;
    const many = snap.nodes?.length > 1;
    const columns = ["ampel", "platte", "zustand", "temperatur", "verschleiß", "betriebszeit"];
    // Die Rollen stehen ausdrücklich da, weil die Tabelle auf dem Handy per CSS umbricht.
    const cell = (label, text) => el("td", { role: "cell" }, el("span", { class: "marke dim", "aria-hidden": "true" }, `${label} `), text);
    return this._memo("festplatten", [snap.disks, many], () =>
      el(
        "section",
        {},
        el("h3", {}, "> festplatten"),
        el(
          "div",
          { class: "kasten" },
          el(
            "table",
            { role: "table" },
            el("thead", { role: "rowgroup" }, el("tr", { role: "row" }, columns.map((c) => el("th", { class: "dim", scope: "col", role: "columnheader" }, c)))),
            el(
              "tbody",
              { role: "rowgroup" },
              snap.disks.map((d) =>
                el(
                  "tr",
                  { role: "row" },
                  el("td", { class: `tag ${levelOf(d.level)}`, role: "cell" }, TAGS[levelOf(d.level)]),
                  el(
                    "th",
                    { class: "hell", scope: "row", role: "rowheader" },
                    d.name || "–",
                    isNum(d.size) ? el("span", { class: "dim klein" }, ` ${bytes(d.size)}`) : null,
                    many ? el("span", { class: "dim klein" }, ` ${d.node}`) : null
                  ),
                  cell("zustand", d.health || "–"),
                  cell("temperatur", isNum(d.temperature) ? `${num(d.temperature)} °C` : "–"),
                  cell("verschleiß", percent(d.wear)),
                  cell("betriebszeit", runtime(d.hours))
                )
              )
            )
          )
        )
      )
    );
  }

  /* ---------- Einrichten und Bearbeiten ---------- */

  _closeDialog() {
    const dialog = this._dialog;
    this._dialog = null;
    if (!dialog) return;
    if (dialog.open) dialog.close();
    dialog.remove();
  }

  _openDialog(id) {
    const guest = this._snapshot?.guests?.find((g) => g.id === id);
    if (!guest || !this._isAdmin) return;
    this._closeDialog();

    const hint = guest.new ? guest.suggestion : null;
    const start = {
      name: hint ? hint.name || "" : guest.name === guest.pve_name ? "" : guest.name || "",
      url: (hint ? hint.url : guest.web?.url) || "",
      icon: hint?.icon || guest.icon || null,
    };
    let icon = start.icon;
    let image = this._hub.images.get(guest.image_id) || null;
    let imageChanged = false;

    const name = el("input", { id: "name", type: "text", maxlength: 64, autocomplete: "off", placeholder: guest.pve_name, "aria-describedby": "name-info" });
    name.value = start.name;
    const url = el("input", { id: "url", type: "text", inputmode: "url", maxlength: 2048, autocomplete: "off", autocapitalize: "none", spellcheck: "false", placeholder: "http://192.168.178.20:8080", "aria-describedby": "url-info" });
    url.value = start.url;
    const check = el("input", { type: "checkbox" });
    check.checked = guest.web?.check !== false;
    const backup = el("input", { type: "checkbox" });
    backup.checked = guest.backup_check !== false;
    const hide = el("input", { type: "checkbox" });
    hide.checked = Boolean(guest.hidden);

    let urlInfo = "Leer lassen, dann gibt es keinen Web-Knopf.";
    if (hint?.url && !guest.reused) {
      const answer = hint.url_ok === true ? ", antwortet" : hint.url_ok === false ? ", antwortet aber gerade nicht" : "";
      urlInfo = `Vorschlag aus IP und üblichem Port${answer}. ${urlInfo}`;
    }
    const urlHelp = el("span", { id: "url-info", class: "klein dim" }, urlInfo);

    const grid = el("div", { class: "icons", role: "group", "aria-labelledby": "icon-titel" });
    const buttons = Object.entries(this._hub.icons).map(([key, data]) => {
      const label = data?.label || key;
      const button = el("button", { type: "button", "aria-label": label, title: label }, pixelIcon(data));
      button.addEventListener("click", () => {
        icon = key;
        setImage(null);
      });
      return [key, button];
    });
    grid.append(...buttons.map(([, b]) => b));

    const file = el("input", { type: "file", accept: "image/*", hidden: true });
    const preview = el("div", { class: "logo" });
    const removeImage = el("button", { class: "btn", type: "button" }, "Bild entfernen");
    const status = el("div", { class: "meldung fail", role: "alert" });

    const refresh = () => {
      buttons.forEach(([key, b]) => b.setAttribute("aria-pressed", String(!image && key === icon)));
      preview.hidden = !image;
      removeImage.hidden = !image;
      preview.replaceChildren(...(image ? [el("img", { src: image, alt: "Gewähltes Bild" })] : []));
    };
    const setImage = (value) => {
      if (value !== image || (!value && guest.image_id)) imageChanged = true;
      image = value;
      refresh();
    };
    const pick = el("button", { class: "btn", type: "button", onclick: () => file.click() }, "Bild auswählen");
    removeImage.addEventListener("click", () => {
      setImage(null);
      pick.focus();
    });
    file.addEventListener("change", async () => {
      const chosen = file.files?.[0];
      file.value = "";
      if (!chosen) return;
      status.textContent = "";
      try {
        setImage(await shrinkImage(chosen));
      } catch (err) {
        status.textContent = errorText(err);
      }
    });
    refresh();

    const save = el("button", { class: "btn voll", type: "submit" }, "Speichern");
    const kind = guest.type === "qemu" ? "VM" : "Container";
    const form = el(
      "form",
      { novalidate: true },
      el(
        "div",
        { class: "dkopf" },
        el("h3", { id: "dialog-titel", tabindex: -1, autofocus: true }, `${guest.new ? "Einrichten" : "Bearbeiten"}: ${guest.pve_name || guest.name}`),
        el("div", { class: "klein dim" }, [`${kind} ${guest.id}`, guest.ip].filter(Boolean).join(" · ")),
        guest.new && guest.reused ? el("p", { class: "klein warn" }, "Nummer war schon vergeben, alte Einstellungen prüfen. Vorausgefüllt ist, was für den früheren Container galt.") : null
      ),
      el(
        "div",
        { class: "dinhalt" },
        el(
          "div",
          { class: "spalte" },
          el("div", { class: "feld" }, el("label", { for: "name" }, "Anzeigename"), name, el("span", { id: "name-info", class: "klein dim" }, "Leer lassen für den Namen aus Proxmox")),
          el("div", { class: "feld" }, el("label", { for: "url" }, "Web-Adresse"), url, urlHelp),
          el("label", { class: "haken" }, check, "Prüfen, ob die Webseite antwortet"),
          el("label", { class: "haken" }, backup, "Backup überwachen"),
          el("label", { class: "haken" }, hide, "Im Dashboard ausblenden")
        ),
        el(
          "div",
          { class: "spalte" },
          el("div", { class: "titel", id: "icon-titel" }, "Icon ", hint && !guest.reused ? el("span", { class: "klein dim" }, "automatisch nach Name vorgeschlagen") : null),
          buttons.length ? grid : el("div", { class: "klein dim" }, "Icons konnten nicht geladen werden."),
          el(
            "div",
            { class: "feld" },
            el("div", { class: "titel" }, "Oder eigenes Bild"),
            el("div", { class: "bild" }, preview, pick, removeImage, file),
            el("span", { class: "klein dim" }, "PNG, JPEG oder SVG, wird automatisch verkleinert")
          )
        )
      ),
      el("div", { class: "dfuss" }, status, el("button", { class: "btn", type: "button", onclick: () => this._closeDialog() }, "Abbrechen"), save)
    );

    url.addEventListener("input", () => url.removeAttribute("aria-invalid"));
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (save.disabled) return;
      const address = parseUrlInput(url.value);
      if (address === null) {
        url.setAttribute("aria-invalid", "true");
        status.textContent = "Die Web-Adresse ist ungültig. Sie muss mit http:// oder https:// beginnen.";
        url.focus();
        return;
      }
      status.textContent = "";
      save.disabled = true;
      save.textContent = "speichert …";
      const data = { guest: guest.id, name: name.value.trim() || null, url: address || null, check: check.checked, backup_check: backup.checked, hidden: hide.checked, icon };
      if (imageChanged) data.image = image;
      try {
        await this._hub.call("guest/update", data);
        if (this._dialog === dialog) this._closeDialog();
      } catch (err) {
        status.textContent = `Speichern fehlgeschlagen: ${errorText(err)}`;
        save.disabled = false;
        save.textContent = "Speichern";
      }
    });

    const dialog = el("dialog", { "aria-labelledby": "dialog-titel" }, form);
    // Kürzel von Home Assistant (z. B. "e", "c") nicht beim Tippen auslösen.
    dialog.addEventListener("keydown", (event) => event.stopPropagation());
    dialog.addEventListener("close", () => {
      if (this._dialog === dialog) this._closeDialog();
      [...this.shadowRoot.querySelectorAll("[data-k]")].find((n) => n.getAttribute("data-k") === `edit-${id}`)?.focus({ preventScroll: true });
    });
    this._dialog = dialog;
    this.shadowRoot.append(dialog);
    dialog.showModal();
  }
}

/* Home Assistant tauscht beim Start window.customElements gegen eine eigene Fassung aus. Wer sich
   vorher anmeldet, ist danach unbekannt ("Konfigurationsfehler"). Diese Datei ist klein und oft
   schneller geladen als die App, deshalb erst anmelden, wenn die App steht. */
const CARDS = [
  { type: "proxmox-waechter-card", element: ProxmoxWaechterCard, name: "Proxmox Waechter: Übersicht", description: "Alles in einer Karte im Terminal-Look" },
  ...Object.entries(SINGLE_CARDS).map(([section, [name, description]]) => ({
    type: `proxmox-waechter-${section}-card`,
    element: class extends ProxmoxWaechterCard {
      static section = section;
    },
    name: `Proxmox Waechter: ${name}`,
    description,
  })),
];
const define = () => {
  const registry = window.customElements;
  for (const { type, element } of CARDS) if (!registry.get(type)) registry.define(type, element);
};
if (document.querySelector("home-assistant") && !customElements.get("home-assistant")) {
  customElements.whenDefined("home-assistant").then(define);
} else {
  define();
}

window.customCards = window.customCards || [];
for (const { type, name, description } of CARDS) {
  if (!window.customCards.some((c) => c.type === type)) window.customCards.push({ type, name, description, preview: false });
}
