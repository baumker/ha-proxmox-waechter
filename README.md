<p align="center">
  <img src="custom_components/proxmox_waechter/brand/logo@2x.png" alt="Proxmox Waechter" width="420">
</p>

Proxmox Waechter zeigt deinen Proxmox-Server in Home Assistant: Host, Container, VMs, Backups, Speicher und Festplatten auf einer Karte im Terminal-Look. Neue Container erscheinen von selbst, mit Vorschlag für Name, Icon und Link.

Die Integration liest nur. Sie kann in Proxmox nichts starten, stoppen oder ändern.

> **Stand 0.1.0:** Diese erste Version wurde bisher nur gegen einen nachgestellten Proxmox-Server getestet, noch nicht gegen einen echten.

| Am Rechner | Auf dem Handy |
|---|---|
| <img src="docs/vorschau-desktop.png" alt="Karte am Rechner" width="560"> | <img src="docs/vorschau-handy.png" alt="Karte auf dem Handy" width="230"> |

Die Bilder zeigen Beispielwerte.

## Inhalt

- [Was die Karte zeigt](#was-die-karte-zeigt)
- [Voraussetzungen](#voraussetzungen)
- [Installation](#installation)
- [Zugang zu Proxmox](#zugang-zu-proxmox)
- [Karte einfügen](#karte-einfügen)
- [Container und VMs einrichten](#container-und-vms-einrichten)
- [Optionen](#optionen)
- [Störungen aufs Handy](#störungen-aufs-handy)
- [App-Updates und Sicherheitslücken](#app-updates-und-sicherheitslücken)
- [Wann die Karte warnt](#wann-die-karte-warnt)
- [Wie oft abgefragt wird](#wie-oft-abgefragt-wird)
- [Sicherheit und Datenschutz](#sicherheit-und-datenschutz)
- [Grenzen](#grenzen)
- [Fehlersuche](#fehlersuche)
- [Aktualisieren und entfernen](#aktualisieren-und-entfernen)
- [Entwicklung](#entwicklung)

## Was die Karte zeigt

- **Meldungen:** ganz oben alles, was Aufmerksamkeit braucht, Fehler zuerst.
- **Host:** Laufzeit, CPU, RAM, Systemplatte, CPU-Verlauf über 24 Stunden, letzter Backup-Lauf und ausstehende Proxmox-Updates samt Paketliste.
- **Instanzen:** jeder Container und jede VM mit Zustand, IP, Laufzeit, CPU, RAM, Disk, Netzwerk und letztem Backup. Knöpfe führen zur Weboberfläche der App, zur Konsole und zu den Logs in Proxmox.
- **Strom:** aktuelle Leistung, Verbrauch heute und Verlauf über 24 Stunden, wenn du einen Leistungssensor angibst. Ein Klick führt zum Energie-Dashboard, sofern es in Home Assistant vorhanden ist.
- **Speicher:** Füllstand und eine Prognose, wann der Speicher voll ist.
- **Festplatten:** SMART-Zustand, Temperatur, Verschleiß und Betriebszeit.

Auf Wunsch zeigt eine eigene Karte auch [App-Updates und Sicherheitslücken](#app-updates-und-sicherheitslücken) und meldet die Integration [Störungen aufs Handy](#störungen-aufs-handy). Beides ist zu Beginn aus.

Bei einem Cluster erscheinen alle Knoten, ein einziger Eintrag in Home Assistant genügt.

## Voraussetzungen

- Home Assistant 2026.10 oder neuer
- Proxmox VE, von Home Assistant aus über HTTPS erreichbar (normalerweise Port 8006)
- Zum Einrichten ein Administrator-Konto in Home Assistant
- Entweder ein Lese-Token für Proxmox oder die bereits eingerichtete Integration Proxmox VE Custom

Mit Proxmox VE 9 bekommst du alle Werte mit einem reinen Lesezugang. Zwei Angaben hängen von der Version ab:

| Angabe | Reiner Lesezugang genügt | Davor |
|---|---|---|
| Ausstehende Host-Updates | ab pve-manager 9.2.31 | braucht zusätzlich `Sys.Modify` |
| IP-Adresse von VMs | ab Proxmox VE 9 | braucht zusätzlich `VM.Monitor` |

`Sys.Modify` und `VM.Monitor` sind Schreibrechte. Vergib sie nicht nur für diese Anzeige: Ohne sie fehlt nur die jeweilige Angabe, alles andere funktioniert.

## Installation

### Über den Marketplace (Home Assistant 2026.11 oder neuer)

HACS ist seit Home Assistant 2026.11 als Marketplace eingebaut. Das Repository muss auf GitHub öffentlich sein, und Home Assistant braucht für eigene Repositories eine Verbindung zu einem GitHub-Konto. Falls sie fehlt, führt der Marketplace dich durch die Anmeldung.

1. Öffne **Einstellungen > Marketplace**.
2. Wähle oben rechts **Add from link** (je nach Sprache übersetzt).
3. Trage `https://github.com/baumker/ha-proxmox-waechter` ein und bestätige.
4. Öffne das Repository in der Liste und installiere es.
5. Starte Home Assistant neu, falls es dazu auffordert.

### Über HACS (Home Assistant 2026.10)

1. Öffne HACS und wähle im Drei-Punkte-Menü **Benutzerdefinierte Repositories**.
2. Trage `https://github.com/baumker/ha-proxmox-waechter` mit dem Typ **Integration** ein.
3. Installiere Proxmox Waechter und starte Home Assistant neu.

### Von Hand

Dieser Weg funktioniert auch, solange das Repository privat ist.

1. Kopiere den Ordner `custom_components/proxmox_waechter` nach `custom_components` in deinem Konfigurationsordner. Danach gibt es dort `custom_components/proxmox_waechter/manifest.json`.
2. Starte Home Assistant neu.

## Zugang zu Proxmox

Öffne **Einstellungen > Geräte & Dienste > Integration hinzufügen** und suche nach **Proxmox Waechter**. Ist Proxmox VE Custom geladen, kannst du zwischen zwei Wegen wählen. Sonst erscheint direkt das Formular für den Token.

### Weg 1: eigener Lese-Token

Das ist der sparsamste Zugang, weil er wirklich nur lesen darf. Führe diese Befehle in der Shell deines Proxmox-Hosts aus:

```bash
pveum user add homeassistant@pve --comment "Home Assistant, nur lesen"
pveum acl modify / --users homeassistant@pve --roles PVEAuditor
pveum user token add homeassistant@pve dashboard --privsep 1
pveum acl modify / --tokens 'homeassistant@pve!dashboard' --roles PVEAuditor
```

Der dritte Befehl zeigt das Token-Geheimnis genau einmal an, kopiere es gleich. Die Rolle steht absichtlich zweimal da: Mit getrennten Rechten (`--privsep 1`) darf ein Token nur, was sowohl ihm als auch seinem Benutzer erlaubt ist.

In der Oberfläche von Proxmox geht dasselbe unter **Rechenzentrum > Berechtigungen**: Benutzer anlegen, API-Token anlegen und beiden auf dem Pfad `/` die Rolle `PVEAuditor` geben.

Trage dann in Home Assistant ein:

| Feld | Beispiel |
|---|---|
| Adresse | `192.168.1.10`, ohne `https://` |
| Port | `8006` |
| Token-ID | `homeassistant@pve!dashboard` |
| Token-Geheimnis | der angezeigte Wert |

#### Selbst erstelltes Zertifikat bestätigen

Benutzt Proxmox noch sein selbst erstelltes Zertifikat, zeigt die Einrichtung dessen SHA-256-Fingerabdruck an. Der Token wurde bis dahin noch nicht gesendet.

1. Öffne in Proxmox deinen Knoten und dort **System > Zertifikate**.
2. Vergleiche den Fingerabdruck von `pveproxy-ssl.pem`, oder von `pve-ssl.pem`, wenn es die erste Datei nicht gibt.
3. Bestätige in Home Assistant nur, wenn beide gleich sind.

Danach akzeptiert Home Assistant genau dieses Zertifikat. Wechselt es, etwa weil Proxmox es erneuert, fragt Home Assistant wieder nach. Bis du bestätigst, kommen keine neuen Werte.

### Weg 2: Verbindung von Proxmox VE Custom mitbenutzen

Wähle **Verbindung von Proxmox VE Custom mitbenutzen** und dann den Eintrag. Du brauchst keinen weiteren Token. Die Option „Track everything automatically“ muss dort nicht eingeschaltet sein.

- Proxmox Waechter sieht genau so viel wie der Zugang von Proxmox VE Custom. Fehlen Werte, gib diesem Zugang die Rolle `PVEAuditor` auf `/`.
- Auch wenn dieser Zugang mehr darf, liest Proxmox Waechter nur. Der Zugang selbst behält aber seine Rechte, deshalb ist Weg 1 die schlankere Wahl.
- Der Weg greift auf Interna der anderen Integration zu. Nach einem Update von Proxmox VE Custom kann er deshalb ausfallen. Weg 1 ist davon unabhängig.

## Karte einfügen

Die Karte wird mit der Integration ausgeliefert und geladen. Eine Dashboard-Ressource musst du nicht eintragen.

1. Lade nach der Installation die Seite im Browser neu.
2. Bearbeite ein Dashboard und füge die Karte **Proxmox Waechter: Übersicht** hinzu.

Am besten bekommt sie eine eigene Ansicht vom Typ **Panel (eine Karte)**. In YAML reicht:

```yaml
type: custom:proxmox-waechter-card
```

Mit `sections` zeigst du nur einzelne Bereiche:

```yaml
type: custom:proxmox-waechter-card
sections:
  - host
  - instanzen
```

| Option | Bedeutung |
|---|---|
| `sections` | Auswahl aus `meldungen`, `host`, `updates`, `instanzen`, `strom`, `speicher`, `festplatten`. Ohne Angabe alle. Die Reihenfolge gilt auch auf der Karte, nur `meldungen` steht immer oben. |
| `entry_id` | Nur bei mehreren eingerichteten Proxmox-Zugängen: welcher gemeint ist. Ohne Angabe der erste. |

Ohne `meldungen` fehlt die Kopfzeile samt Meldungen. Die Host-Updates stehen in der Übersicht unter `host`. Den Bereich `updates` gibt es dort deshalb nur, wenn du `host` weglässt. App-Updates und Sicherheitslücken stehen nur auf der [eigenen Karte](#app-updates-und-sicherheitslücken).

Die `entry_id` ist der Teil hinter dem Punkt im Dateinamen `.storage/proxmox_waechter.<entry_id>` in deinem Konfigurationsordner.

### Einzelkarten

Jeden Bereich gibt es auch als eigene Karte. So verteilst du sie frei auf deinem Dashboard oder mischst sie mit anderen Karten.

<img src="docs/vorschau-einzelkarten.png" alt="Die sieben Einzelkarten auf einem Dashboard" width="640">

| Karte | Inhalt |
|---|---|
| `custom:proxmox-waechter-meldungen-card` | Kopfzeile, alle Meldungen und der Knopf zu Proxmox |
| `custom:proxmox-waechter-host-card` | Auslastung, Verlauf, Backup und Updates des Hosts |
| `custom:proxmox-waechter-updates-card` | Host-Updates und, wenn eingeschaltet, App-Updates und Sicherheitslücken |
| `custom:proxmox-waechter-instanzen-card` | Alle Container und VMs |
| `custom:proxmox-waechter-strom-card` | Verbrauch des Servers |
| `custom:proxmox-waechter-speicher-card` | Füllstand und Prognose |
| `custom:proxmox-waechter-festplatten-card` | Zustand der Platten |

In der Kartenauswahl findest du sie ebenfalls unter **Proxmox Waechter**. `entry_id` funktioniert auch hier.

## Container und VMs einrichten

Jeder neue Container und jede neue VM erscheint mit `[NEU ]`. Administratoren können:

- mit **einrichten** eine Instanz einzeln prüfen und speichern,
- mit **alle Vorschläge übernehmen** alle auf einmal bestätigen. Eine vorgeschlagene Web-Adresse wird dabei nur übernommen, wenn sie geantwortet hat.

Später öffnet das Zahnrad dieselben Einstellungen:

| Einstellung | Bedeutung |
|---|---|
| Anzeigename | Leer bedeutet: Name aus Proxmox |
| Web-Adresse | Ziel des Web-Knopfs. Leer bedeutet: kein Web-Knopf |
| Prüfen, ob die Webseite antwortet | Meldet, wenn die App nicht mehr antwortet |
| Backup überwachen | Ausschalten für Instanzen, die absichtlich kein Backup haben |
| Im Dashboard ausblenden | Blendet Zeile und Meldungen aus. Administratoren holen sie über **ausgeblendete** zurück |
| Icon | Eines von 34 mitgelieferten Pixel-Icons |
| Eigenes Bild | PNG, JPEG oder SVG, wird im Browser auf höchstens 96 x 96 Punkte verkleinert |

### Woher die Vorschläge kommen

Der Name des Containers wird mit einer Liste von 87 bekannten Apps verglichen, zum Beispiel Nextcloud, Immich, Jellyfin, Paperless-ngx oder Pi-hole. Aus IP und üblichem Port entsteht die Web-Adresse. Die Ports richten sich nach den [Proxmox VE Helper-Scripts](https://github.com/community-scripts/ProxmoxVE) der Community. Läuft eine App bei dir auf einem anderen Port, trägst du die Adresse selbst ein.

Die Icons stehen für Aufgaben wie Fotos, Medien oder Passwörter und sind keine Originallogos.

### Gelöschte und neu vergebene Nummern

Löschst du einen Container und vergibst seine Nummer neu, fragt die Karte nach, statt die alten Einstellungen still zu übernehmen. „Alle Vorschläge übernehmen“ lässt solche Nummern aus, du richtest sie einzeln ein.

## Optionen

Unter **Einstellungen > Geräte & Dienste > Proxmox Waechter** erreichst du über das Zahnrad:

| Option | Standard | Bedeutung |
|---|---|---|
| Leistung des Servers (Watt) | leer | Sensor deiner Steckdose. Ohne Angabe fehlt der Bereich Strom |
| Verbrauch heute (kWh) | leer | Ein Zähler, der täglich bei null beginnt |
| Leistung der Grafikkarte (Watt) | leer | Wird als „davon GPU“ angezeigt |
| Festplatten auslesen | an | Weckt schlafende Festplatten alle 30 Minuten auf |
| Backup gilt als zu alt nach (Stunden) | 36 | 1 bis 2160 Stunden. Bei wöchentlichen Backups zum Beispiel 192 |
| Adresse der Proxmox-Oberfläche für die Links | leer | Nur nötig, wenn dein Browser Proxmox unter einer anderen Adresse erreicht |
| App-Updates anzeigen | aus | Siehe [App-Updates und Sicherheitslücken](#app-updates-und-sicherheitslücken) |
| Nach Sicherheitslücken in den Apps suchen | aus | Siehe [App-Updates und Sicherheitslücken](#app-updates-und-sicherheitslücken) |
| Störungen auf diese Handys melden | leer | Ohne Auswahl sind die Benachrichtigungen aus |
| Auch Warnungen melden | aus | Meldet zusätzlich Warnungen, Updates und weniger dringende Sicherheitslücken |
| Beim Antippen öffnen | leer | Pfad des Dashboards, zum Beispiel `/lovelace/proxmox`. Leer öffnet nur die App |

Schalte **Festplatten auslesen** aus, wenn deine Platten schlafen sollen. Der Bereich Festplatten verschwindet dann.

## Störungen aufs Handy

Die Nachrichten kommen über die Companion-App von Home Assistant. Ohne ausgewähltes Handy sind sie aus.

### Einrichten

1. Installiere die Companion-App auf dem Handy, melde dich an und erlaube Benachrichtigungen.
2. Öffne in Home Assistant die [Optionen](#optionen) von Proxmox Waechter.
3. Wähle unter **Störungen auf diese Handys melden** ein oder mehrere Handys aus und speichere.
4. Nach etwa einer Minute kommt die Testnachricht „Hier melde ich mich, wenn etwas ausfällt.“

### Was gemeldet wird

Es gibt vier Arten von Nachrichten, jede mit eigenem Kanal:

| Kanal | Inhalt | Kommt |
|---|---|---|
| 🔴 Proxmox Störungen | Backup fehlgeschlagen oder zu alt, Container oder VM läuft nicht mehr, Webseite antwortet nicht, Host oder Proxmox antwortet nicht, Speicher oder Disk zu mindestens 95 % voll, Speicher nicht verfügbar, Festplatte defekt | immer |
| ⚠️ Proxmox Warnungen | Kein Backup gefunden, Speicher oder Disk zu mindestens 85 % voll, Speicher bald voll, SSD stark abgenutzt | mit **Auch Warnungen melden** |
| 🛡️ Proxmox Sicherheit | Sicherheitslücken in Apps: 🔴 sofort handeln, 🟠 bald handeln, 🟡 leichte Lücke | 🔴 immer, der Rest mit **Auch Warnungen melden** |
| ⬆️ Proxmox Updates | Updates für Apps und für den Proxmox-Host | mit **Auch Warnungen melden** |

Sicherheitslücken und App-Updates kommen nur, wenn du die [App-Prüfungen](#app-updates-und-sicherheitslücken) eingeschaltet hast.

### Wie es sich verhält

- Eine Meldung muss rund fünf Minuten bestehen, bevor das Handy sich rührt. Ein normaler Neustart bleibt so meist still.
- Je Kanal gibt es eine Nachricht mit allen offenen Punkten. Sie meldet sich nur neu, wenn etwas dazukommt, und verschwindet, sobald alles behoben ist.
- Hältst du einen Container über Proxmox an, kommt keine Meldung. Fährst du ihn von innen herunter, zählt das als Störung.
- Ausgeblendete Instanzen melden sich nicht. Dasselbe gilt für Backups und Webseiten, deren Überwachung du ausgeschaltet hast.
- Auf Android kannst du Ton und Wichtigkeit je Kanal in den Einstellungen der Home-Assistant-App ändern. Das iPhone kennt keine Kanäle, dort sind die Nachrichten nur gruppiert.

## App-Updates und Sicherheitslücken

Beide Prüfungen sind zu Beginn aus und lassen sich in den [Optionen](#optionen) einzeln einschalten. Solange sie aus sind, geht dafür keine Abfrage raus. Installiert wird nichts, du bekommst nur Hinweise.

Die Ergebnisse stehen auf der eigenen Karte `custom:proxmox-waechter-updates-card`. Die Übersicht zeigt nur eine Zeile, und zwar wenn du bei einer Lücke sofort handeln solltest. Bei den Instanzen steht dazu nichts, dort geht es nur um den Betrieb.

> Die Abfrage der neuesten Versionen bei GitHub wurde noch nicht unter echten Bedingungen getestet.

### Welche Apps erkannt werden

Entscheidend ist der Name des Containers oder der VM in Proxmox, zum Beispiel `jellyfin`. Alle 15 Minuten liest Home Assistant im Heimnetz die installierte Version, ohne Anmeldung.

| Woher die Version kommt | Apps |
|---|---|
| Direkt von der App | Audiobookshelf, Gitea, Grafana, Immich, Jellyfin, Mealie, Nextcloud, Ollama, Open WebUI, Prometheus, Seerr, Vaultwarden |
| Aus der passenden Integration in Home Assistant | AdGuard Home, Paperless-ngx |
| Von Home Assistant selbst | Home Assistant |

Für AdGuard Home und Paperless-ngx muss deren Integration in Home Assistant eingerichtet sein. Alle anderen Apps stehen mit dem Grund am Ende der Liste, zum Beispiel „meldet keine Version“. Ausgeblendete Instanzen werden nicht geprüft.

### Was ins Internet geht

Die Daten werden einmal am Tag geholt. Antwortet ein Dienst nicht, folgt nach einer Stunde der nächste Versuch.

| Option | Dienst | Was er sieht |
|---|---|---|
| App-Updates anzeigen | `api.github.com` | deine öffentliche IP-Adresse und welche Apps du nutzt |
| Nach Sicherheitslücken suchen | `api.osv.dev` | deine öffentliche IP-Adresse und welche Apps du nutzt |
| Nach Sicherheitslücken suchen | `raw.githubusercontent.com`, nur wenn es Treffer gibt | deine öffentliche IP-Adresse |

Die installierten Versionen verlassen dein Heimnetz dabei nicht, den Vergleich macht Home Assistant selbst. Die dritte Abfrage lädt die Liste der US-Behörde CISA mit Lücken, die bereits ausgenutzt werden.

### Was die Stufen auf der Karte bedeuten

| Anzeige | Bedeutung |
|---|---|
| `[FAIL]` | Lücke wird schon ausgenutzt, oder Angreifer kommen ohne Anmeldung über das Netz an Daten. Sofort handeln |
| `[WARN]` | Andere schwere Lücke. Bald handeln |
| `[UPD ]` | Update verfügbar, keine schwere Lücke bekannt |
| `[ OK ]` | Geprüft und unauffällig, höchstens leichte Lücken bekannt |
| `[ -- ]` | Nicht oder nicht vollständig geprüft. Das ist keine Entwarnung |

Hast du nur eine der beiden Prüfungen eingeschaltet, gelten die Stufen auch nur für diese. Die Karte sagt außerdem, ob das verfügbare Update die Lücke behebt, soweit der Eintrag das hergibt.

### Was du nicht daraus schließen solltest

- „Keine bekannten Lücken“ heißt nur, dass die Datenbank OSV für diese Version nichts kennt. Neue Lücken stehen dort oft erst später.
- Die App meldet ihre Version selbst. Ein gehackter Container kann eine falsche nennen und unauffällig aussehen.
- Geprüft wird nur die App, nicht das Betriebssystem im Container und nicht andere Pakete darin.

## Wann die Karte warnt

| Was | `[WARN]` | `[FAIL]` |
|---|---|---|
| Systemplatte, Container-Disk, Speicher | ab 85 % | ab 95 % |
| Speicher-Prognose | voll in weniger als 30 Tagen | |
| Speicher | | nicht verfügbar |
| Backup einer Instanz | keines gefunden | letztes fehlgeschlagen oder zu alt |
| Webseite | | zwei Prüfungen in Folge ohne Antwort |
| Festplatte | SSD zu mindestens 90 % abgenutzt | SMART meldet einen Defekt |
| Host | | nicht erreichbar |
| Sicherheitslücke in einer App, wenn eingeschaltet | nur auf der eigenen Karte | sofort handeln |

- Ausstehende Updates sind keine Störung. Sie erscheinen blau mit `[UPD ]`.
- Gestoppte Instanzen erscheinen grau mit `[ -- ]` und lösen auf der Karte keine Meldung aus.
- Eine Webseite gilt als erreichbar, sobald sie antwortet. Auch eine Anmeldeseite zählt, Serverfehler ab Status 500 nicht.
- Ist Proxmox nicht erreichbar, bleiben die letzten Werte stehen, und oben erscheint ein Fehler.

## Wie oft abgefragt wird

| Was | Abstand |
|---|---|
| Zustand, CPU, RAM, Disk, Netzwerk, Speicher | 30 Sekunden |
| Webseiten der Apps | 1 Minute |
| IP-Adressen und CPU-Verlauf | 5 Minuten |
| Backups | 10 Minuten |
| Festplatten | 30 Minuten |
| Host-Updates | 1 Stunde |
| Installierte App-Versionen, wenn eingeschaltet | 15 Minuten |
| Neueste App-Versionen und Sicherheitslücken, wenn eingeschaltet | 1 Tag |

Die Host-Updates zeigen, was Proxmox bei seiner eigenen Suche zuletzt gefunden hat. Proxmox Waechter stößt keine neue Suche an und installiert nichts.

Für die Prognose merkt sich die Integration alle sechs Stunden den Füllstand, höchstens drei Wochen lang. Die erste Prognose gibt es nach mindestens drei Tagen.

## Sicherheit und Datenschutz

- **Nur lesen:** Beide Zugänge verwenden ausschließlich lesende Abfragen (`GET`). Mit einem `PVEAuditor`-Token setzt Proxmox das zusätzlich selbst durch.
- **Keine Cloud:** Ohne die beiden folgenden Ausnahmen spricht die Integration nur mit deinem Proxmox und mit den Web-Adressen deiner Apps. Die Karte lädt nichts aus dem Internet nach.
- **Ausnahme Handy:** Schaltest du Benachrichtigungen ein, läuft ihr Text über den Push-Dienst der Companion-App (Google oder Apple). Er enthält Namen, zum Beispiel von Containern, und die Art der Störung, aber keine IP-Adressen und keine Zugangsdaten.
- **Ausnahme App-Prüfungen:** Schaltest du App-Updates oder die Suche nach Sicherheitslücken ein, fragt Home Assistant [diese Dienste](#was-ins-internet-geht) ab. Mit Benachrichtigungen kann dann auch der Hinweis auf eine Sicherheitslücke samt Name des Containers über Google oder Apple laufen.
- **Zertifikat:** Beim eigenen Token geht das Geheimnis nur an einen Server mit gültigem oder von dir bestätigtem Zertifikat.
- **Web-Prüfung:** Home Assistant ruft die eingetragenen Adressen ohne Anmeldung auf und speichert keine Cookies. Vorgeschlagene Adressen prüft es nur, wenn sie im privaten Netz liegen. Zertifikate werden dabei nicht geprüft, weil viele Apps im Heimnetz ein eigenes haben.
- **Rechte in Home Assistant:** Ändern dürfen nur Administratoren. Lesen kann jeder angemeldete Benutzer, also auch Namen, IP-Adressen und den Zustand deiner Container. Ausgeblendete Instanzen, die Paketliste der Host-Updates, App-Versionen und einzelne Sicherheitslücken bekommen nur Administratoren. Alle anderen sehen bei Apps nur Stufe und Zusammenfassung.
- **Token:** Home Assistant speichert das Geheimnis unverschlüsselt in seinem Konfigurationsordner, wie bei anderen Integrationen auch. Schütze deshalb diesen Ordner und seine Backups.
- **Konsole und Logs:** Die Knöpfe öffnen nur die Oberfläche von Proxmox. Dort musst du selbst angemeldet sein und die nötigen Rechte haben. Der Lese-Token wird dafür nicht verwendet.

## Grenzen

- **Keine Entitäten:** Die Werte stehen nur in den Karten, eigene Automationen kannst du damit nicht bauen. Störungen meldet die Integration selbst.
- **Keine Überwachung von außen:** Fällt der Server aus, auf dem auch Home Assistant läuft, kommt keine Nachricht. Ohne Internet zu Hause erreicht dich unterwegs ebenfalls nichts.
- **Updates in Containern:** Angezeigt werden Updates für den Host und auf Wunsch für [bestimmte Apps](#welche-apps-erkannt-werden), nicht für die Pakete im Container.
- **Disk von VMs:** Proxmox kennt die Belegung innerhalb einer VM nicht, dort steht „–“.
- **IP von VMs:** Dafür muss in der VM der QEMU Guest Agent laufen und in Proxmox eingeschaltet sein.
- **Backups:** Ausgewertet werden die letzten 30 Backup-Aufgaben je Knoten. Ob sich ein Backup wiederherstellen lässt, prüft die Integration nicht.
- **Sprache:** Die Karte gibt es nur auf Deutsch, die Einrichtung auch auf Englisch.

## Fehlersuche

| Meldung oder Problem | Lösung |
|---|---|
| Der Zugang sieht nichts, ihm fehlt die Rolle PVEAuditor auf / | Gib die Rolle auf `/` sowohl dem Benutzer als auch dem Token. |
| Home Assistant fragt erneut nach dem Zertifikat | Es hat sich geändert. Vergleiche den neuen Fingerabdruck wie bei der [Einrichtung](#selbst-erstelltes-zertifikat-bestätigen). |
| Keine Testnachricht auf dem Handy | Prüfe, ob die Companion-App angemeldet ist und Benachrichtigungen darf. Schlägt das Senden fehl, steht der Grund im Protokoll von Home Assistant. |
| Proxmox lehnt die Zugangsdaten ab | Prüfe Token-ID und Geheimnis und ob der Token abgelaufen ist. Bei einem eigenen Token bittet Home Assistant dich später selbst um einen neuen. |
| Proxmox ist nicht erreichbar | Prüfe Adresse, Port und Firewall zwischen Home Assistant und Proxmox. |
| Proxmox VE Custom ist nicht geladen | Prüfe zuerst die andere Integration unter **Geräte & Dienste**. |
| Updates nicht lesbar | Dein Proxmox ist älter als pve-manager 9.2.31. Nach dem Update klappt es mit dem Lesezugang. |
| „meldet keine Version“ bei einer App | Die App gehört nicht zu den [unterstützten](#welche-apps-erkannt-werden), oder Home Assistant erreicht sie nicht. Prüfe dann ihre Web-Adresse. |
| GitHub, OSV oder die CISA-Liste „antwortet nicht“ | Prüfe, ob Home Assistant ins Internet kommt. Der nächste Versuch folgt nach einer Stunde. |
| VM ohne IP | Installiere den QEMU Guest Agent in der VM und schalte ihn in Proxmox ein. Vor Proxmox VE 9 fehlt dem Lesezugang das Recht. |
| „Webseite antwortet nicht“, im Browser geht sie | Die Prüfung kommt von Home Assistant, nicht von deinem Browser. Prüfe Adresse und Firewall oder schalte die Prüfung für diese Instanz aus. |
| Die Karte fehlt in der Auswahl oder meldet einen Konfigurationsfehler | Prüfe, ob die Integration eingerichtet ist, lade die Seite neu und leere notfalls den Browser-Cache. |
| Konsole oder Logs öffnen die falsche Adresse | Trage in den Optionen die Adresse der Proxmox-Oberfläche ein, die dein Browser erreicht. |

Für ein ausführliches Protokoll ergänze die `configuration.yaml` und starte Home Assistant neu:

```yaml
logger:
  default: warning
  logs:
    custom_components.proxmox_waechter: debug
```

Hilft das nicht, öffne ein [Issue](https://github.com/baumker/ha-proxmox-waechter/issues) mit den Versionen von Home Assistant und Proxmox. Entferne vorher Namen, IP-Adressen und Zugangsdaten aus den Protokollen.

## Aktualisieren und entfernen

**Aktualisieren:** Installiere die neue Version auf demselben Weg wie die erste, starte Home Assistant neu und lade die Seite im Browser neu. Deine Einstellungen bleiben erhalten.

**Entfernen:**

1. Entferne die Karte aus deinen Dashboards.
2. Lösche den Eintrag unter **Einstellungen > Geräte & Dienste**. Damit verschwinden auch die gespeicherten Einstellungen und Messpunkte.
3. Deinstalliere die Integration im Marketplace oder in HACS, oder lösche den Ordner `custom_components/proxmox_waechter`. Starte Home Assistant danach neu.
4. Lösche den Token in Proxmox. Der Befehl entfernt den Benutzer samt Token, verwende ihn nur, wenn du ihn eigens hierfür angelegt hast:

```bash
pveum user delete homeassistant@pve
```

## Entwicklung

Die Tests brauchen Python 3.14 und laufen gegen einen nachgestellten Proxmox-Server:

```bash
python3.14 -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/pytest
.venv/bin/ruff check .
```

| Pfad | Inhalt |
|---|---|
| `custom_components/proxmox_waechter/client.py` | lesender Zugriff auf Proxmox |
| `custom_components/proxmox_waechter/coordinator.py` | Abfragen und Zusammenbau der Daten |
| `custom_components/proxmox_waechter/parse.py` | Auswertung und Warnstufen |
| `custom_components/proxmox_waechter/alerts.py` | Nachrichten aufs Handy |
| `custom_components/proxmox_waechter/appwatch.py`, `advisories.py` | App-Updates und Sicherheitslücken |
| `custom_components/proxmox_waechter/data/` | App-Liste und Icons |
| `custom_components/proxmox_waechter/frontend/` | alle Karten, eine Datei ohne Build-Schritt |

## Lizenz

Proxmox Waechter steht unter der [MIT-Lizenz](LICENSE). Du darfst den Code nutzen, ändern und weitergeben, solange der Lizenztext mit dem Urhebervermerk dabei bleibt.

Proxmox Waechter ist ein privates Projekt und steht in keiner Verbindung zur Proxmox Server Solutions GmbH oder zu Home Assistant. Proxmox ist eine Marke der Proxmox Server Solutions GmbH.
