# Routenoptimierung und Transportmanagement

> **Transport- und Flottenmanagement (Phasen 1–6).** Die Webapp enthält neben dem Routenoptimierer eine Disponentenplattform: Dashboard, Live-Karte, Auftragsmanagement (inkl. CSV-Import), Disposition mit Gantt-Zeitleiste und Tourbildung, automatische Tagesplanung (VRP), Fahrer, Fuhrpark, Control Tower mit Neuoptimierungs- und Ersatzvorschlägen, Analytics, Kunden und Finanzen, Einstellungen mit Benutzern und Audit-Protokoll sowie eine mobile **Fahrer-App** (`/fahrer-app`) mit GPS-Simulator. Operative Änderungen aus Vorschlägen werden erst nach Bestätigung durch den Disponenten wirksam. Die **Demo** (ohne Anmeldung, je Sitzung eine eigene Sandbox) umfasst 2 Depots, 20 Fahrer (rollierender Dienstplan) und 14 Fahrzeuge mit fiktiven Daten; der **Betrieb** speichert echte Daten getrennt davon (Anmeldung, Abschnitt 4.4). Das API-Kostenmanagement ist bewusst nicht umgesetzt. Das TMS ruft keine kostenpflichtigen Dienste auf. Architektur, Rechte und Grenzen: [ARCHITECTURE.md](ARCHITECTURE.md); Umsetzungsstand: [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md).

Webapp zur Optimierung der Besuchsreihenfolge einer Tour nach **Fahrzeit**, **Fahrstrecke** oder **Gesamtkosten** (Kraftstoff- und Personalkosten). Die Gegenüberstellung mit der eingegebenen Reihenfolge weist die Ersparnis aus. Die Distanz- und Fahrzeitmatrix sowie die Detailrouten stammen aus der Google Maps Routes API; die Reihenfolge berechnet Google OR-Tools.

**Technik:** FastAPI, OR-Tools und httpx im Backend; Next.js 16, React 19, TypeScript und Tailwind CSS 4 im Frontend. Die Karte ist Google Maps (`@vis.gl/react-google-maps`); ohne gültigen Browserschlüssel erscheint OpenStreetMap (Leaflet). Für den Betrieb laufen beide Teile als Container in Google Cloud Run.

```
├── .env.example            Vorlage für Schlüssel, Passwort und Grenzwerte
├── docker-compose.yml      Beide Container lokal starten
├── deploy/cloudrun.sh      Bereitstellung auf Google Cloud Run
├── .github/workflows/ci.yml  Tests, Lint, Build und Container-Build
├── backend/                FastAPI, OR-Tools, httpx (Dockerfile)
│   ├── main.py             Endpunkte /api/optimize, /api/auth/check, /api/health
│   ├── app/
│   │   ├── models.py       Pydantic-Modelle (Anfrage/Antwort)
│   │   ├── costs.py        Kosten- und Zeitformeln je Abschnitt und je Route, Ersparnis
│   │   ├── optimizer.py    Offenes, asymmetrisches TSP mit festem Start und Ziel (OR-Tools)
│   │   ├── google_routes.py  computeRouteMatrix, computeRoutes (inkl. FUEL_EFFICIENT)
│   │   ├── service.py      Ablauf: Matrix → Vorher-Berechnung → Optimierung → Detailrouten
│   │   ├── security.py     Zugangspasswort und Ratenbegrenzung
│   │   ├── polyline.py     Dekodierung von Encoded Polylines
│   │   ├── maps_links.py   Google-Maps-Links für das Smartphone
│   │   └── tms/            Transportmanagement: Domänenmodell, Demodaten, Arbeitsbereiche,
│   │                       Befehle, Ausführung, VRP, Vorschläge, Rollen, Kennzahlen,
│   │                       Finanzen, Ereignisse, API /api/tms/*
│   └── tests/              pytest (Formeln, Solver, API mit Mock, Sicherheit)
└── frontend/               Next.js (output: standalone, Dockerfile)
    └── src/
        ├── app/            Layout, Design-Tokens, Proxy /api/[...path];
        │                   (platform)/: Dashboard, Tourenplanung, Live-Karte und Fachmodule;
        │                   anmelden/, fahrer-app/
        ├── components/     modules/ (Fachmodule), tms/, charts/, Dashboard, Stoppliste (Drag & Drop), Autovervollständigung,
        │                   Kostenparameter, Moduswahl, Ergebniskarten,
        │                   Google-Karte, OpenStreetMap-Ersatzkarte, Themenumschalter
        └── lib/            API-Client, Typen, Formatierung, Thema
```

## 1. Google Cloud Console einrichten

1. Ein Projekt anlegen und ein **Rechnungskonto** verknüpfen; ohne Abrechnung liefern die Maps-APIs keine Ergebnisse.
2. Folgende APIs aktivieren (das Deploy-Skript erledigt dies automatisch):

   | API | Zweck |
   |---|---|
   | **Routes API** | `computeRouteMatrix` (Distanz-/Fahrzeitmatrix, Live-Verkehr) und `computeRoutes` (Detailrouten, Alternativ- und spritsparende Route). Die Adressen geokodiert die Routes API selbst; eine separate Geocoding API ist nicht erforderlich. |
   | **Places API (New)** | Adressvorschläge (über das Backend) |
   | **Maps JavaScript API** | Google-Karte – nur im erweiterten Modus (`COST_MODE=full`) |

3. Schlüssel:
   - **Serverschlüssel** (`GOOGLE_MAPS_API_KEY`): auf *Routes API* und *Places API (New)* beschränkt. Er verbleibt im Backend und erreicht den Browser nie. Das Deploy-Skript erzeugt ihn auf Wunsch automatisch.
   - **Browserschlüssel** (`MAPS_BROWSER_API_KEY`): nur im erweiterten Modus, beschränkt auf die *Maps JavaScript API* und den HTTP-Referrer der Webapp.
4. Optional eine **Map-ID** (JavaScript, Vektor) anlegen (`MAPS_MAP_ID`); ohne sie wird `DEMO_MAP_ID` verwendet.
5. Kostenschutz: Kostenlos-Modus und Notabschaltung (Abschnitt 4).

## 2. Lokal starten

```bash
cp .env.example .env    # GOOGLE_MAPS_API_KEY eintragen; APP_PASSWORD lokal leer lassen
```

**Variante A – Docker Compose** (beide Container, http://localhost:3000):

```bash
docker compose up --build
```

**Variante B – Entwicklungsserver** (Python ≥ 3.11, Node.js ≥ 20.9):

```bash
cd backend && python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt && uvicorn main:app --reload --port 8000
```

```bash
cd frontend && npm install && npm run dev
```

Prüfung: `http://localhost:8000/api/health` liefert `"api_key_configured": true`. Die API-Dokumentation steht unter `http://localhost:8000/docs`.

**Tests und Prüfungen:**

```bash
cd backend && pip install -r requirements-dev.txt && pytest && ruff check . && ruff format --check .
```

```bash
cd frontend && npm run lint && npm run typecheck && npm run format:check && npm run build
```

## 3. Betrieb als Webapp (Google Cloud Run)

Backend und Frontend laufen als zwei Cloud-Run-Dienste im selben Projekt wie die Maps-APIs. Der Browser spricht nur das Frontend an; dessen Route Handler `/api/*` leitet serverseitig an das Backend weiter.

**Einmalige Bereitstellung** (in der [Google Cloud Shell](https://shell.cloud.google.com) oder lokal mit angemeldeter gcloud CLI):

```bash
git clone <URL dieses Repositorys> && cd <Repository>
```

```bash
PROJECT_ID=<ihre-projekt-id> ./deploy/cloudrun.sh
```

Das Skript

1. aktiviert die benötigten APIs,
2. fragt den Serverschlüssel ab (Enter = automatisch erzeugen, beschränkt auf Routes API und Places API) und legt ihn im **Secret Manager** ab; mit `PASSWORD_PROTECTED=true` zusätzlich ein Zugangspasswort (Standard: öffentlich ohne Passwort),
3. erzeugt für das TMS einen Sitzungsschlüssel und ein Erstpasswort für den Administrator (Secrets `tms-session-secret`, `tms-admin-password`),
4. legt die Firestore-Datenbank für die Monatszähler und die TMS-Betriebsdaten an,
5. baut und startet Backend (`route-optimizer-api`) und Frontend (`route-optimizer`) in `europe-west3`, je höchstens eine Instanz, ohne dauerhaft laufende Instanz,
6. setzt Bereinigungsregeln für Container-Images und Quellarchive,
7. gibt die URL der Webapp und den Befehl zum Anzeigen des Erstpassworts aus.

Standard ist der **Kostenlos-Modus** (Abschnitt 4). Den erweiterten Modus mit Live-Verkehr, Alternativrouten und Google-Karte aktiviert `COST_MODE=full PROJECT_ID=… ./deploy/cloudrun.sh`; er kann Kosten verursachen.

Aktualisierungen nach Codeänderungen: Skript erneut ausführen; vorhandene Secrets und Schlüssel werden wiederverwendet. Passwort ändern (nur mit `PASSWORD_PROTECTED=true`):

```bash
printf '%s' 'neues-passwort' | gcloud secrets versions add route-optimizer-app-password --data-file=-
```

```bash
gcloud run services update route-optimizer-api --region europe-west3 --update-secrets APP_PASSWORD=route-optimizer-app-password:latest
```

Bricht der Quell-Build mit einer Berechtigungsmeldung ab, benötigt das Standard-Dienstkonto `<Projektnummer>-compute@developer.gserviceaccount.com` die Rolle *Cloud Run Builder* bzw. *Cloud Build Service Account*; die Meldung von gcloud nennt die fehlende Rolle.

**Konfiguration zur Laufzeit** (kein Neubau nötig):

| Dienst | Variable | Bedeutung |
|---|---|---|
| Backend | `GOOGLE_MAPS_API_KEY` (Secret) | Serverschlüssel Routes API und Places API |
| Backend | `APP_PASSWORD` (Secret) | Zugangspasswort; nur mit `PASSWORD_PROTECTED=true`, sonst offen |
| Backend | `DAILY_FRACTION` | Anteil des Monatskontingents je Tag (Standard 0,05 = 1/20; 0 = aus) |
| Backend | `COST_MODE` | `free` (Standard) oder `full` |
| Backend | `LIVE_TRAFFIC` | Live-Verkehr im Kostenlos-Modus (Standard `true`) |
| Backend | `FREE_MATRIX_TRAFFIC_ELEMENTS_PER_MONTH` | Monatsgrenze Matrixelemente mit Live-Verkehr (Standard 4 500) |
| Backend | `FREE_ROUTES_TRAFFIC_PER_MONTH` | Monatsgrenze Routen mit Live-Verkehr (Standard 4 500) |
| Backend | `USAGE_STORE` | `firestore` (Cloud Run) oder `memory` (lokal) |
| Backend | `FREE_MATRIX_ELEMENTS_PER_MONTH` | Monatsgrenze Matrixelemente (Standard 9 000) |
| Backend | `FREE_ROUTES_PER_MONTH` | Monatsgrenze Detailrouten (Standard 9 000) |
| Backend | `FREE_AUTOCOMPLETE_PER_MONTH` | Monatsgrenze Adressvorschläge (Standard 9 000) |
| Backend | `RATE_LIMIT_PER_MINUTE` | Optimierungen je Client und Minute (Standard 10) |
| Backend | `DAILY_REQUEST_LIMIT` | Optimierungen je Tag und Instanz (Standard 300) |
| Backend | `TMS_SESSION_SECRET` (Secret) | Signaturschlüssel der TMS-Sitzungstoken |
| Backend | `TMS_ADMIN_EMAIL`, `TMS_ADMIN_PASSWORD` (Secret) | Erster Administrator; wird nur angelegt, solange kein Benutzer existiert |
| Backend | `TMS_LIVE_STORE` | `firestore` (Cloud Run), `file` (lokal, `backend/data/tms-live.json`) oder `memory` |
| Backend | `TMS_GEOCODER` | `nominatim` (OpenStreetMap, Standard) oder `offline` (Ortsverzeichnis) |
| Backend | `TMS_DEMO_MAX_SANDBOXES` | Höchstzahl gleichzeitiger Demo-Sandboxen (Standard 40) |
| Frontend | `BACKEND_URL` | URL des Backend-Dienstes |
| Frontend | `MAPS_BROWSER_API_KEY` | Browserschlüssel für die Google-Karte (nur `full`) |
| Frontend | `MAPS_MAP_ID` | Map-ID; leer = `DEMO_MAP_ID` (nur `full`) |

### 3.1 Eigene Domain (z. B. `routen.vorname-nachname.de`)

Cloud Run verbindet eigene Domains direkt („Domain Mapping“, Vorschau-Funktion) nur in bestimmten Regionen, nicht in `europe-west3`; das Skript zieht die Webapp deshalb nach `europe-west1` (Belgien) um ([Mapping custom domains](https://docs.cloud.google.com/run/docs/mapping-custom-domains)). Die Kosten bleiben bei 0 €, abgesehen von der Domain selbst.

1. Domain bei einem Anbieter kaufen (z. B. one.com); ein Hosting-Paket ist nicht nötig.
2. Hauptdomain bei Google bestätigen: `gcloud domains verify vorname-nachname.de` und den angezeigten TXT-Eintrag beim Anbieter anlegen (one.com: Kontrollpanel → Erweiterte Einstellungen → DNS-Einstellungen).
3. Skript ausführen:

```bash
DOMAIN=routen.vorname-nachname.de PROJECT_ID=<projekt-id> ./deploy/custom-domain.sh
```

4. Den ausgegebenen DNS-Eintrag (in der Regel `CNAME routen → ghs.googlehosted.com.`) beim Anbieter anlegen. Google stellt das HTTPS-Zertifikat danach automatisch aus (Minuten bis einige Stunden).

Das Skript fragt vor dem Löschen der alten Dienste in `europe-west3` nach.

## 4. Kosten und Sicherheit

### 4.1 Kostenlos-Modus (Standard)

Seit März 2025 gewährt die Google Maps Platform statt eines Monatsguthabens ein kostenfreies Kontingent **je SKU**: 10 000 Ereignisse für SKUs der Stufe *Essentials*, 5 000 für *Pro*, 1 000 für *Enterprise* ([Preisliste](https://developers.google.com/maps/billing-and-pricing/pricing)). Die Matrix wird **je Element** abgerechnet (Start- × Zielpunkte), Routen **je Anfrage**. Verkehrsabhängige Berechnungen (`TRAFFIC_AWARE`, `TRAFFIC_AWARE_OPTIMAL`) fallen unter *Pro* („Compute Route Matrix Pro“, „Compute Routes Pro“, [SKU-Details](https://developers.google.com/maps/billing-and-pricing/sku-details/routes)); *Essentials* erlaubt höchstens 10 Zwischenziele je Route ([Routes API Usage and Billing](https://developers.google.com/maps/documentation/routes/usage-and-billing)).

Da die Freikontingente je SKU gelten, nutzt der Kostenlos-Modus zwei getrennte Töpfe: zuerst **Live-Verkehr** über die *Pro*-SKUs, nach deren Verbrauch automatisch die **Reserve ohne Verkehrslage** über die *Essentials*-SKUs.

| Funktion | Kostenlos-Modus | Verbrauch je Optimierung (n Stopps) |
|---|---|---|
| Distanzmatrix | Live-Verkehr (`TRAFFIC_AWARE`, Pro, Grenze 4 500/Monat); danach ohne Verkehr (Essentials, Grenze 9 000/Monat) | n² Elemente (6 Stopps: 36, 12 Stopps: 144) |
| Detailroute | **eine** Anfrage mit Zwischenzielen, ohne Alternativen; Live-Verkehr (Pro, 4 500), danach Essentials (9 000) | 1 Anfrage |
| Adressvorschläge | über das Backend (Places API New) | 1 je Eingabepause |
| Karte | OpenStreetMap (Leaflet), kein Google-Kartenaufruf | 0 |
| Stopps je Tour | höchstens 12 (Start, 10 Zwischenziele, Ziel) | – |

**Monats- und Tageszähler:** Vor jeder Google-Anfrage reserviert das Backend den Verbrauch in Firestore, atomar für den Monat (`usage/<JJJJ-MM>`) und den Tag (`usage/d-<JJJJ-MM-TT>`), jeweils in der Abrechnungszeitzone America/Los_Angeles. Je Tag ist höchstens `DAILY_FRACTION` (Standard 1/20) des Monatskontingents nutzbar; so kann die öffentlich zugängliche Seite nicht an einem Tag, etwa durch automatisierte Zugriffe, das ganze Monatskontingent verbrauchen. Ist das Live-Verkehr-Kontingent ausgeschöpft, rechnet die App ohne Verkehrslage weiter und weist darauf hin; ist auch die Reserve ausgeschöpft, unterbleibt die Anfrage (HTTP 429). Die Grenzen liegen mit 4 500 bzw. 9 000 unter den 5 000 bzw. 10 000 freien Ereignissen. Die Oberfläche zeigt den Stand im Feld „Kostenlos-Modus“ und kennzeichnet jedes Ergebnis mit „Live-Verkehr“ oder „Ohne Verkehrslage“.

**Größenordnung:** Mit Live-Verkehr reichen 4 500 Matrixelemente für etwa 125 Optimierungen mit 6 Stopps oder 31 mit 12 Stopps je Monat; die Reserve ohne Verkehr erlaubt danach weitere rund 250 bzw. 62.

**Übrige Google-Cloud-Dienste:** Cloud Run (ohne dauerhaft laufende Instanz), Cloud Build, Secret Manager, Firestore, Pub/Sub und Cloud Run functions bleiben bei dieser Nutzung in ihren Freikontingenten. Container-Images werden auf die jeweils neueste Version begrenzt (Artifact Registry: 0,5 GB frei), Quellarchive nach einem Tag gelöscht.

**Funktionsunterschiede zum erweiterten Modus (`COST_MODE=full`):** Live-Verkehr nur im Rahmen des freien Kontingents, keine spritsparende oder alternative Route, OpenStreetMap statt Google-Karte, höchstens 12 statt 25 Stopps.

### 4.2 Notabschaltung (optional)

Die Monatszähler (Abschnitt 4.1) schränken die Funktion ein, bevor die Freikontingente der Maps-APIs verbraucht sind; die Seite bleibt dabei erreichbar. Wer zusätzlich eine harte Grenze für **alle** Dienste des Projekts wünscht und dafür einen vollständigen Ausfall der Webapp in Kauf nimmt, richtet die Notabschaltung ein. Google Cloud kennt keine Ausgabenobergrenze; Budgets warnen nur. Die von Google beschriebene Lösung ([Disable billing usage with notifications](https://docs.cloud.google.com/billing/docs/how-to/disable-billing-with-notifications)) richtet `deploy/kill-switch.sh` ein:

```bash
PROJECT_ID=<projekt-id> ./deploy/kill-switch.sh
```

Ein Budget meldet den Kostenstand mehrmals täglich an eine Funktion; erreicht er `MAX_COST` (Standard 0,01 in der Kontowährung), trennt sie das Projekt vom Rechnungskonto. Danach ist die Webapp offline. Wieder einschalten:

```bash
gcloud billing projects link <projekt-id> --billing-account=<konto-id>
```

**Grenzen der Absicherung:** Budgetdaten treffen mit Verzögerung von mehreren Stunden ein; Kosten in diesem Zeitraum kann die Abschaltung nicht verhindern. Bei abgeschalteter Abrechnung stellt Google alle Dienste des Projekts ein; laut Google können Ressourcen bei längerer Abschaltung gelöscht werden.

**Mildere Alternative – nur E-Mail-Warnung:** Ein Budget ohne Abschaltung benachrichtigt die Rechnungsadministratoren per E-Mail, die Webapp bleibt in Betrieb:

```bash
gcloud billing budgets create --billing-account=<konto-id> --display-name="Route Optimizer Warnung" --budget-amount=1EUR --filter-projects=projects/<projekt-id> --threshold-rule=percent=0.01 --threshold-rule=percent=1.0
```

### 4.3 Zugang

Standardmäßig ist die Webapp **öffentlich ohne Passwort** nutzbar, etwa für Recruiter. Kosten verhindern die Monats- und Tagesgrenzen; im ungünstigsten Fall ist das Kontingent eines Tages vorzeitig verbraucht, dann rechnet die App ohne Verkehrslage weiter bzw. sperrt bis zum nächsten Tag.

- **Optionales Zugangspasswort** (`PASSWORD_PROTECTED=true PROJECT_ID=… ./deploy/cloudrun.sh`): `/api/optimize` und `/api/places/autocomplete` verlangen dann den Header `X-App-Password`. Die Prüfung über `/api/auth/check` belastet die Kontingente nicht und ist gegen Durchprobieren begrenzt (10 Versuche je Minute und IP). Das Passwort wird nur für die Dauer der Browsersitzung gespeichert.
- **Ratenbegrenzung:** höchstens `RATE_LIMIT_PER_MINUTE` Optimierungen und 60 Adressvorschläge je Client-IP und Minute.
- **Schlüssel:** Im Kostenlos-Modus gibt es keinen Browserschlüssel; der Serverschlüssel liegt im Secret Manager, ist auf Routes API und Places API beschränkt und verlässt das Backend nicht.

### 4.4 Anmeldung im TMS

- **Demo:** Auf `/anmelden` „Demo starten“ wählen und eine Rolle festlegen (Disponent, Administrator, Controlling, Fahrer, Lesezugriff). Jede Browsersitzung erhält eine eigene Sandbox; die Uhr läuft in Echtzeit, und im Schichtbetrieb sind rund um die Uhr mindestens drei Touren unterwegs (Abfahrten im Zwei-Stunden-Takt, sonntags von 0 bis 22 Uhr nur Fahrzeuge bis 7,5 t). Die Fahrer arbeiten nach einem rollierenden Dienstplan mit Ruhetagen; die Lenk- und Ruhezeitauswertung der App meldet für die simulierten Touren keine Verstöße (Modellprüfung, kein Nachweis). Touren werden nicht abgebrochen: Bei einer Panne steht das Fahrzeug (Standardannahme 75 min) und fährt danach verspätet weiter. Um Mitternacht übernimmt die Sandbox die Touren des neuen Tages; Kopplungen und Nachrichten bleiben erhalten. Änderungen werden nicht gespeichert; „Demodaten zurücksetzen“ in der Uhr stellt den Ausgangszustand wieder her. Die Rolle lässt sich im Profilmenü wechseln.
- **Betrieb:** Anmeldung mit `admin@tms.local` (bzw. dem beim Deployment gesetzten `TMS_ADMIN_EMAIL`) und dem Erstpasswort, das nur Sie in der Cloud Shell anzeigen können:

```bash
gcloud secrets versions access latest --secret=tms-admin-password
```

  Danach das Passwort im Profilmenü ändern und unter *Einstellungen → Benutzer* weitere Konten anlegen (Disponent, Controlling, Fahrer mit Zuordnung zu einem Fahrerdatensatz, Lesezugriff).
- **Fahrer** melden sich mit ihrem Konto an und gelangen direkt in die Fahrer-App (`/fahrer-app`, für Smartphones ausgelegt).

### 4.5 Fahrergeräte koppeln und Android-App

- **Kopplung:** Unter *Fahrer → Fahrergerät koppeln* (auch Schnellzugriff im Dashboard) erzeugt die Disposition für einen Fahrer einen sechsstelligen Code mit QR-Code (10 Minuten gültig, einmalig verwendbar, gegen Durchprobieren begrenzt). Der Fahrer gibt ihn in der Fahrer-App ein oder scannt den QR-Code. In der **Demo** arbeitet das Handy danach in derselben Sandbox wie die Disposition: Tourstart, Zustellungen, Positionen und Meldungen erscheinen sofort in Disposition, Live-Karte und Control Tower. Im **Betrieb** wird für den Fahrer bei Bedarf ein Gerätekonto ohne Passwort angelegt; die Kopplung wird protokolliert.
- **Prüfung der Kopplung:** Der Kopplungsdialog zeigt „Warte auf Fahrergerät …“ und nach dem Einlösen des Codes „Gerät gekoppelt“ (Android-App oder Browser). Die Fahrerübersicht hat die Spalte *Gerät* (verbunden, zuletzt aktiv vor …, getrennt, kein Gerät; Satellitensymbol bei aktuellem GPS); Fahrerdetails und Live-Karte zeigen Gerät, letzte GPS-Meldung und Kopplungszeitpunkt.
- **Ein Handy je Fahrer, Entkoppeln:** Die Kopplung gilt strikt eins zu eins. Ein bereits gekoppeltes Handy kann keinen Code eines anderen Fahrers einlösen, und ein bereits gekoppelter Fahrer kann nicht mit einem zweiten Handy gekoppelt werden; die App meldet in beiden Fällen, dass zuerst entkoppelt werden muss (der Code bleibt gültig). Dasselbe Handy kann sich mit demselben Fahrer erneut koppeln. Meldet sich der Fahrer in der App ab, wird die Kopplung freigegeben. Unter *Fahrer → Fahrer auswählen → Gerät entkoppeln* beendet die Disposition die Kopplung; die Fahrer-App zeigt dann „Die Disposition hat dieses Gerät vom Fahrer entkoppelt“ und bietet die erneute Kopplung an.
- **Standortfreigabe direkt nach der Kopplung:** Die Fahrer-App fragt unmittelbar nach dem Koppeln, ob der Standort für die Disposition freigegeben wird („Standort teilen“ / „Nicht jetzt“; keine Vorauswahl). Bei Freigabe sendet sie sofort und danach alle 30 s den Gerätestandort, auch ohne laufende Tour, solange die App geöffnet ist; die Freigabe lässt sich in der App jederzeit beenden. Bereits vor dieser Version gekoppelte Handys zeigen die Frage beim nächsten Öffnen der App.
- **Standort anfragen und Live-Karte aktualisieren:** In der Live-Karte (Fahrzeug bzw. Handy auswählen) und in den Fahrerdetails fragt *Standort anfragen* den aktuellen Standort beim gekoppelten Handy an. Bei erteilter Freigabe antwortet die App binnen etwa 10 s automatisch; sonst erscheint auf dem Handy die Anfrage mit *Einmal senden* und *Immer teilen*. *Aktualisieren* im Kopf der Live-Karte lädt das Lagebild sofort neu (sonst alle 15 s). Gekoppelte Handys ohne laufende Tour erscheinen als eigene Marker und in der Liste „Gekoppelte Handys ohne laufende Tour“.
- **Standortübertragung während der Tour:** Nach *Tour starten* und *Einschalten* sendet die App alle 30 s die aktuelle Position, auch im Stillstand; im Browser bei geöffneter App und eingeschaltetem Bildschirm, in der Android-App auch bei gesperrtem Bildschirm. Nach dem Entsperren wird sofort gesendet.
- **Routenabweichung:** Jede Position wird gegen die geplante Strecke (Luftlinien zwischen den Stopps) geprüft. Ab 10 km Abstand (bzw. 20 % der Teilstrecke) gilt die Tour als *gefährdet*, ab 25 km (bzw. 40 %) als *kritisch*; die Schwellen sind unter *Einstellungen* änderbar. Kritische Touren erscheinen rot auf der Live-Karte, und die Disposition erhält auf jeder Seite ein Fenster „Kritische Tour“ mit Ursache, nächstem Stopp, ETA und den Schaltflächen *Tour öffnen*, *Fahrer anschreiben* und *Zur Kenntnis genommen*.
- **Neuberechnung ab GPS-Position:** Sobald eine laufende Tour GPS-Positionen der Fahrer-App erhält, wird der Restplan ab der letzten Position neu berechnet (Reihenfolge unverändert, Pausen nach den Planungsregeln). Das Tourfenster zeigt je verbleibendem Stopp Planankunft, neue ETA und Abweichung (z. B. „Plan 01:22 · ETA neu 08:47 (+7 h 25 min)“), außerdem Tourende Plan → Prognose, Mehrstrecke, Mehrarbeitszeit und **Mehrkosten** (Kraftstoff, Personal, Maut, Fahrzeug). Die Live-Karte zeichnet die neu berechnete Restroute violett gepunktet. Die Planzeiten bleiben verbindlich; eine geänderte Reihenfolge berechnet *Tour neu optimieren* als Vorschlag zur Bestätigung.
- **Voraussichtliche Arbeitszeitüberschreitung:** Für jede laufende Tour werden Tageslenkzeit (9 h, Verstoß über 10 h), Arbeitszeit (Verstoß über 10 h, Hinweis ab 9,5 h) und Einsatzzeit (Hinweis ab 13 h, Verstoß über 15 h) bis zum prognostizierten Tourende geschätzt. Eine Überschreitung wird rot gemeldet: Tour *kritisch*, Ereignis im Control Tower, Hinweis in „Fahrer live“ und im Tourfenster. Schätzung ohne Tachographendaten.
- **Verspätete Kunden kontaktieren:** Bei verspäteten Lieferstopps (Zeitfenster gefährdet bzw. verletzt oder mindestens 15 min hinter Plan) zeigt das Tourfenster Ansprechpartner und Telefonnummer (Anruf per Klick) sowie *Verspätung avisieren*: Textvorschlag mit neuer ETA und Abweichung, E-Mail-Link, Vermerk „avisiert“. Die Plattform selbst versendet keine E-Mails oder SMS.
- **Fahrer live:** Die Übersicht auf dem Dashboard zeigt je Fahrer die ETA mit Verspätung am Tourende und eine drohende Arbeitszeitüberschreitung.
- **Nachrichten:** Disposition und Fahrer schreiben sich über ein Nachrichtenfenster (Fahrer → Fahrer auswählen → *Nachricht senden*, Tourfenster, Fenster „Kritische Tour“; in der Fahrer-App oben *Nachrichten an die Disposition*). Neue Nachrichten werden in der Fahrer-App als Hinweis mit Vibration, in der Disposition als Hinweis unten rechts und als Zähler in der Fahrerliste angezeigt. Die Zustellung erfolgt durch regelmäßige Abfrage (Fahrer-App alle 15 s, geöffnetes Fenster alle 5 s), nicht per Push-Dienst.
- **Tourfenster in der Live-Karte:** Ein Klick auf eine Tour (Marker oder Liste) öffnet das Tourfenster mit Ursachen der Einstufung, nächstem Stopp, ETA nächster Stopp und Tourende, offenen Zustellungen, Abstand zur Route, den verbleibenden Stopps und der Schaltfläche *Nachricht an …*.
- **GPS-Diagnose:** Bei eingeschalteter Standortübertragung zeigt die Fahrer-App unter *GPS-Diagnose* Berechtigung, letzten Standort mit Genauigkeit, letzte Übertragung, ausstehende Positionen und Fehlermeldungen. Positionen werden erst nach *Tour starten* angenommen.
- **App installieren per QR-Code:** Im Dialog *Fahrergerät koppeln* zeigt der Reiter „1 · App installieren“ einen QR-Code zur öffentlichen Seite `/fahrer-app/installieren`. Auf einem Android-Handy bietet diese Seite den Download der APK an, am Rechner einen QR-Code. Die Download-Adresse liefert `GET /api/tms/app/info`; Standard ist das GitHub-Release `fahrer-app` (`…/releases/download/fahrer-app/tms-fahrer.apk`), abweichend über die Umgebungsvariable `TMS_ANDROID_APK_URL`.
- **Android-App** (`android-app/`, Capacitor): lädt die Fahrer-App der Webapp, überträgt den Standort während der Tour auch bei gesperrtem Bildschirm (Vordergrunddienst mit Benachrichtigung) und wird von GitHub Actions als APK gebaut (Workflow *Android-App*). Bei jedem Lauf auf `main` (oder manuell mit *publish*) ersetzt der Workflow die APK im Release `fahrer-app`. Details: [android-app/README.md](android-app/README.md).
- **Funktionen der Fahrer-App:** Tourkarte (OpenStreetMap) mit nummerierten Stopps und eigener Position; „Navigation starten“ öffnet Google Maps bzw. eine andere Navigations-App mit dem nächsten Ziel oder der Restroute (keine kostenpflichtige API-Abfrage); **Offline-Puffer** für Rückmeldungen und Positionen (Gerätespeicher, automatische Nachsendung mit Zeitstempel des Geräts, Anzeige „x Meldungen werden nachgesendet“); zuletzt geladene Touren auch ohne Verbindung; **Lenk- und Ruhezeiten** aus dem Tätigkeitsprotokoll (siehe ARCHITECTURE, Abschnitt 7b).
- **Ohne App:** Die Webapp ist als PWA installierbar (Chrome → *App installieren*); im Browser wird der Standort nur bei geöffneter App übertragen.

Rechtlicher Hinweis: Die Lenk- und Ruhezeitanzeige beruht auf den Tätigkeitsangaben der Fahrer-App und vereinfacht die Regeln der VO (EG) Nr. 561/2006 und des ArbZG; sie ist kein Nachweis. Maßgeblich ist der Fahrtenschreiber nach VO (EU) Nr. 165/2014. Vor dem Produktiveinsatz mit Standortdaten von Beschäftigten sind Datenschutz (DSGVO, BDSG) und Mitbestimmung (§ 87 Abs. 1 Nr. 6 BetrVG) zu prüfen **[rechtliche Prüfung erforderlich]**.

## 5. Oberfläche

- **Plattform:** einklappbare Seitenleiste mit 12 Modulen; Module ohne Recht der aktuellen Rolle zeigen einen Hinweis statt Daten. Das nicht umgesetzte API-Kostenmanagement ist als „geplant“ gekennzeichnet und zeigt keine Platzhalterdaten. Die Kopfleiste enthält globale Suche, Ereigniszentrale, Uhr (Demo: Echtzeit), Systemstatus und Themenumschalter.
- **Dashboard:** 13 berechnete Kennzahlen (ein- und ausblendbar, mit Formel und 14-Tage-Verlauf), Live-Karte, Ereignisse mit Empfehlungen, Tourentabelle (Filter, Sortierung, Suche, CSV-Export) mit Detailansicht, Fahrerübersicht und Finanzen nach Zeitraum. „Im Routenoptimierer öffnen“ übergibt eine Tour an den Optimierer, ohne automatisch eine Berechnung auszulösen.

- **Dunkles Design** als Standard; der Umschalter oben rechts wechselt zum hellen Design, die Wahl bleibt im Browser gespeichert. Ein Inline-Skript setzt das Thema vor dem ersten Rendern, sodass beim Laden kein Wechsel sichtbar wird. Die Google-Karte folgt dem Thema (`colorScheme`).
- **Karte:** optimierte Hauptroute (blau), im erweiterten Modus zusätzlich spritsparende bzw. alternative Route (grün gestrichelt), nummerierte Stopps (Start grün, Ziel rot). Im Kostenlos-Modus, ohne gültigen Browserschlüssel und bei Ablehnung durch Google (`gm_authFailure`) zeigt die App die Routen auf **OpenStreetMap** (Leaflet, Kacheln von tile.openstreetmap.org gemäß deren Nutzungsrichtlinie). Für einen stark frequentierten Betrieb ist ein eigener Kachelanbieter vorzusehen.

## 6. Fachliches Modell

### 6.1 Problemklasse

Gesucht ist eine Reihenfolge der Zwischenstopps bei festem Start (erster Eintrag) und festem Ziel (letzter Eintrag); zu zeitlichen Restriktionen siehe Abschnitt 6.5. Formal handelt es sich um ein **offenes, asymmetrisches Traveling-Salesman-Problem** (Hamiltonpfad minimaler Kosten). Die Asymmetrie (c<sub>ij</sub> ≠ c<sub>ji</sub>) entsteht durch Einbahnstraßen, Abbiegebeschränkungen und richtungsabhängige Verkehrslage. Eine Rundtour wird abgebildet, indem das Frontend den Start als Ziel wiederholt (Option *Rundtour*). Kapazitäten und Zeitfenster sind nicht modelliert; das Problem ist damit kein Vehicle Routing Problem im engeren Sinne (vgl. Toth/Vigo 2014).

### 6.2 Kosten je Abschnitt i → j

Die Aufenthaltsdauer am Ziel-Stopp j ist im Abschnitt enthalten:

| Größe | Formel |
|---|---|
| Gesamtdauer | `Fahrzeit_s + service_time_minutes_j · 60` |
| Kraftstoff (L) | `(Meter / 1000) · (Verbrauch / 100)` |
| Spritkosten (€) | `Kraftstoff · Spritpreis` |
| Personalkosten (€) | `(Gesamtdauer / 3600) · Stundenlohn` |
| Gesamtkosten (€) | `Spritkosten + Personalkosten` |

### 6.3 Zielfunktion je Modus (ganzzahlig für OR-Tools)

| Modus | Kantengewicht |
|---|---|
| `TIME` | Fahrzeit in Sekunden |
| `DISTANCE` | Distanz in Metern |
| `TOTAL_COST` | Gesamtkosten des Abschnitts in Zehntel-Cent (1 € = 1000) |

Die Summe der Aufenthaltszeiten ist bei festem Stoppset reihenfolgeunabhängig. Sie verändert deshalb die optimale Reihenfolge nicht, wohl aber die ausgewiesenen Kosten und die Einsatzzeit.

### 6.4 Lösungsverfahren

OR-Tools Routing mit der Eröffnungsheuristik *Path Cheapest Arc* und der Metaheuristik *Guided Local Search* (Voudouris/Tsang 1999). Das Zeitlimit beträgt 1 s + 0,15 s je Knoten, höchstens 5 s. Das Verfahren ist heuristisch und weist keine Optimalität nach. In den Tests stimmt es bei zufälligen asymmetrischen Instanzen mit 8 Knoten mit der Vollenumeration überein. Eine Absicherung verhindert, dass die ausgegebene Reihenfolge schlechter ist als die Eingabe.

### 6.5 Zeitliche Restriktionen

Mit Zeitfenstern, Pausen und zeitabhängigen Fahrzeiten wird aus dem offenen TSP ein **offenes TSP mit Zeitfenstern und zeitabhängigen Reisezeiten** (TD-TSPTW; vgl. Solomon 1987; Malandraki/Daskin 1992; Ichoua et al. 2003), ergänzt um Fahrerarbeitszeiten (vgl. Goel 2009).

| Restriktion | Modellierung im Löser (OR-Tools, Zeitdimension) | Exakte Nachrechnung (Zeitplan) |
|---|---|---|
| **Zeitfenster (hart)** je Stopp, Eingabe HH:MM | Bedienbeginn ∈ [a, b]; Ankunft vor a ⇒ Wartezeit (Schlupf) | Wartezeit bis a; Bedienbeginn nach b ⇒ Verletzung |
| **Lenkzeitunterbrechung** (Art. 7 VO (EG) Nr. 561/2006) | Pausenintervalle à 45 min, spätestens alle 4,5 h (konservativ über die Gesamtzeit) | Pause exakt bei Erreichen von 4,5 h **Lenkzeit**, auch mitten auf einem Abschnitt; im TMS mit Puffer bereits nach 4 h Lenkzeit bzw. 5:15 h Arbeitszeit (§ 4 ArbZG), siehe ARCHITECTURE, Abschnitt 5.4 |
| **Tageslenkzeit** max. 9 h (Art. 6) | – | Warnhinweis bei Überschreitung |
| **Maximale Schichtlänge** (Standard 10 h, vgl. § 3 ArbZG) | Obergrenze für das Tourende | Warnhinweis bei Überschreitung |
| **Tageszeitabhängige Fahrzeiten** | Kantenzeit zur geschätzten Abfahrtszeit des Ausgangsknotens; iterativ neu gelöst (max. 3 Iterationen) | Jede Fahrt mit dem Faktor ihrer tatsächlichen Abfahrtszeit |

**Zeitabhängige Fahrzeit:** τ_ij(t) = τ_ij(t₀) · f(t) / f(t₀). τ_ij(t₀) liefert Google für die geplante Abfahrt t₀ (Live-Verkehr bzw. Verkehrsprognose für eine spätere Abfahrt; ohne Verkehrslage gilt f(t₀) = 1). f ist ein stündliches Ganglinienprofil der Reisezeit relativ zur freien Fahrt mit Morgen- und Nachmittagsspitze (Werktag bis Faktor 1,35, Nacht 1,0, Wochenende flacher), zwischen den Stunden linear interpoliert (`backend/app/timeplan.py`). Für spätere Abschnitte entstehen so **keine zusätzlichen Google-Abfragen**; der Kostenlos-Modus bleibt erhalten.

**Verfahren:** (1) Zeitplan der aktuellen Reihenfolge simulieren ⇒ Abfahrtszeit je Knoten; (2) Fahrzeiten zeitabhängig bewerten und das Modell mit Zeitfenstern, Pausen und Schichtgrenze lösen; (3) Ergebnis exakt simulieren; Wiederholung bis zur Stabilität. Ist das Modell unlösbar, folgen ein Versuch ohne Pausen im Löser (Pausen dann nur in der Simulation) und ein Ersatzmodell, das Verspätungen minimiert; Verletzungen werden ausgewiesen. Bewertet wird lexikografisch: Zeitfensterverletzungen, Verspätung, Schichtüberschreitung, Zielwert. Die Eingabereihenfolge ist stets Kandidat. In den Modi „Schnellste Zeit“ und „Niedrigste Gesamtkosten“ gehen Warte- und Pausenzeiten über Schlupfkosten der Zeitdimension in die Zielfunktion ein (1 je Sekunde bzw. Stundenlohn in Zehntel-Cent je Sekunde); „Schnellste Zeit“ minimiert damit die Einsatzdauer, nicht nur die reine Fahrzeit.

**Kennzahlen mit Zeitplan:** Gesamteinsatzzeit = Lenkzeit + Bedienzeit + Wartezeit + Pausen. Personalkosten = (Einsatzzeit − Pausen) · Stundenlohn, da Ruhepausen keine Arbeitszeit sind (§ 2 Abs. 1, § 4 ArbZG); Wartezeit beim Kunden wird bezahlt.

### 6.6 API-Ablauf

Im Kostenlos-Modus entfallen in Schritt 1 die Verkehrslage (`TRAFFIC_UNAWARE`) und in Schritt 4 die Einzelabfragen: Es gibt genau eine `computeRoutes`-Anfrage mit Zwischenzielen, ohne Alternativ- und Referenzrouten (Abschnitt 4.1). Die folgende Beschreibung gilt für den erweiterten Modus.

1. `computeRouteMatrix` (`routingPreference: TRAFFIC_AWARE`, Abfahrt jetzt): n × n-Matrix aus Distanz (m) und Fahrzeit (s).
2. Vorher-Berechnung aller Kennzahlen für die eingegebene Reihenfolge.
3. Optimierung mit OR-Tools gemäß Modus.
4. `computeRoutes` je Abschnitt der optimierten Reihenfolge, mit `computeAlternativeRoutes: true`, `requestedReferenceRoutes: ["FUEL_EFFICIENT"]`, `extraComputations: ["FUEL_CONSUMPTION"]` und `routingPreference: TRAFFIC_AWARE_OPTIMAL`. Lehnt die API diese Kombination ab (HTTP 400), fragt das Backend ohne Referenzroute erneut an und zeigt die nächstbeste Alternativroute an.
5. Ersparnis = Original − optimiert. Positive Werte sind Ersparnisse, negative Werte zeigt die Oberfläche als „Mehraufwand“.

## 7. Modellannahmen und Grenzen

Aussagen mit **[zu verifizieren]** beruhen auf dem Kenntnisstand zur Google-Dokumentation. Diese war während der Entwicklung aus der Arbeitsumgebung nicht abrufbar. Die Aussagen sind deshalb vor einer Verwendung in einer wissenschaftlichen Arbeit an der aktuellen Dokumentation zu prüfen.

| Nr. | Annahme | Begründung / Auswirkung |
|---|---|---|
| A1 | Start und Ziel sind fest, nur Zwischenstopps werden permutiert. | Entspricht der typischen Depot-zu-Depot- bzw. Depot-zu-Endkunde-Tour. |
| A2 | Die Aufenthaltsdauer am Startpunkt (z. B. Beladung) fließt einmalig in Einsatzzeit und Personalkosten ein. | Sie ist keinem Abschnitt zugeordnet und reihenfolgeneutral. |
| A3 | Der Vorher-Nachher-Vergleich beruht auf der Matrix (Live-Verkehr zum Anfragezeitpunkt). | Beide Reihenfolgen werden auf identischer Datenbasis bewertet. Die angezeigten Detailrouten (`TRAFFIC_AWARE_OPTIMAL`) können geringfügig abweichen. Die zeitliche Verschiebung der Abfahrt an späteren Stopps (zeitabhängiges TSP) bleibt unberücksichtigt. |
| A4 | Der Kraftstoffverbrauch ist streckenproportional (konstanter Verbrauch je 100 km). | Vereinfachung; Geschwindigkeit, Steigung, Beladung und Stop-and-go bleiben unberücksichtigt. Die verbrauchssensitive Schätzung von Google wird separat als „≈ … L“ ausgewiesen. |
| A5 | Personalkosten sind zeitproportional, ohne Pausen, Überstundenzuschläge und Lenkzeitvorgaben. | Lenk- und Ruhezeiten nach VO (EG) Nr. 561/2006 sind bei Touren über 4,5 h Lenkzeit zu ergänzen. |
| A6 | Detailrouten werden je Abschnitt angefragt statt in einer Anfrage mit Zwischenzielen. | Die Routes API liefert Alternativrouten nach Kenntnisstand nicht für Anfragen mit Zwischenzielen. **[zu verifizieren]** |
| A7 | Höchstens 25 Stopps. | Für Wegpunkte als Adresse oder Place-ID begrenzt `computeRouteMatrix` die Summe aus Start- und Zielpunkten auf 50. **[zu verifizieren]** |
| A8 | Ein Google-Maps-Link enthält höchstens 9 Zwischenziele; längere Touren werden in mehrere Links geteilt. | Grenze der Maps URLs; mobile Browser können weniger Wegpunkte unterstützen. **[zu verifizieren]** |
| A9 | Nicht auffindbare Adressen werden daran erkannt, dass der Stopp in der Matrix mit keinem anderen Stopp verbunden ist (HTTP 422). | Die Routes API meldet Geokodierungsfehler elementweise. |
| A10 | Ratenbegrenzung und Tageskontingent werden im Arbeitsspeicher einer Backend-Instanz gezählt. | Nach Skalierung auf null beginnen sie neu; die Client-IP aus `X-Forwarded-For` ist fälschbar. Die kostenrelevante Grenze bilden daher die Monatszähler in Firestore (A11). |
| A11 | Die Monatszähler bilden die Abrechnung der Google Maps Platform nach (Matrix: n² Elemente; Route: 1 Anfrage; Vorschlag: 1 Anfrage). | Zählung konservativ: auch fehlgeschlagene Anfragen werden gezählt. Die Einordnung von Adressvorschlägen ohne abschließenden Place-Details-Abruf als einzeln abgerechnete Anfragen ist an der aktuellen Preisliste zu prüfen. **[zu verifizieren]** |
| A12 | Live-Verkehr bzw. Verkehrsprognose von Google gilt für die geplante Abfahrt t₀; spätere Abschnitte werden über das Ganglinienprofil skaliert (A13). | Nach Ausschöpfung des Live-Kontingents beruhen Fahrzeiten auf `TRAFFIC_UNAWARE`; das Ergebnis ist entsprechend gekennzeichnet. |
| A13 | Ganglinienprofil der Reisezeit (Werktag: Spitzen 7–9 Uhr und 16–18 Uhr bis Faktor 1,35; Nacht 1,0; Wochenende bis 1,12), bundesweit einheitlich. | Vereinfachung ohne regionale oder streckentypbezogene Differenzierung; die Faktoren sind plausibel gewählt, aber nicht empirisch kalibriert. **[zu verifizieren]**, z. B. an Verkehrsindizes oder Dauerzählstellen. |
| A14 | Bedienzeiten beim Kunden sind „andere Arbeiten“ und unterbrechen die Lenkzeit nicht; Wartezeit von mindestens 45 min gilt als Fahrtunterbrechung. Geteilte Unterbrechungen (15 + 30 min) und die zweimal wöchentliche Verlängerung der Tageslenkzeit auf 10 h werden nicht genutzt. | Konservative, aber nicht vollständige Abbildung der VO (EG) Nr. 561/2006; Wochen- und Doppelwochenlenkzeiten sowie Ruhezeiten zwischen Schichten sind nicht modelliert. |
| A15 | Zeitfenster gelten für den Kalendertag der Abfahrt (Ortszeit Europe/Berlin); eine Tour endet innerhalb von 36 h. | Mehrtägige Touren und Fenster über Mitternacht sind nicht abgebildet. |
| A16 | Die iterative Behandlung zeitabhängiger Fahrzeiten ist eine Heuristik ohne Optimalitätsgarantie; die FIFO-Eigenschaft (spätere Abfahrt ⇒ keine frühere Ankunft) ist durch die stückweise lineare Interpolation näherungsweise, nicht streng gewährleistet. | Vgl. Ichoua et al. (2003) zur Modellierung mit FIFO-konsistenten Geschwindigkeitsprofilen. |

## 8. Literatur und Quellen

- Goel, A. (2009): Vehicle Scheduling and Routing with Drivers' Working Hours. *Transportation Science* 43(1), S. 17–26.
- Ichoua, S.; Gendreau, M.; Potvin, J.-Y. (2003): Vehicle Dispatching with Time-Dependent Travel Times. *European Journal of Operational Research* 144(2), S. 379–396.
- Malandraki, C.; Daskin, M. S. (1992): Time Dependent Vehicle Routing Problems: Formulations, Properties and Heuristic Algorithms. *Transportation Science* 26(3), S. 185–200.
- Solomon, M. M. (1987): Algorithms for the Vehicle Routing and Scheduling Problems with Time Window Constraints. *Operations Research* 35(2), S. 254–265.
- Arbeitszeitgesetz (ArbZG) vom 6. Juni 1994, insb. §§ 2–4.
- Applegate, D. L.; Bixby, R. E.; Chvátal, V.; Cook, W. J. (2006): *The Traveling Salesman Problem: A Computational Study*. Princeton: Princeton University Press.
- Dantzig, G.; Fulkerson, R.; Johnson, S. (1954): Solution of a Large-Scale Traveling-Salesman Problem. *Journal of the Operations Research Society of America* 2(4), S. 393–410.
- Toth, P.; Vigo, D. (Hrsg.) (2014): *Vehicle Routing: Problems, Methods, and Applications*. 2. Aufl. Philadelphia: SIAM.
- Voudouris, C.; Tsang, E. (1999): Guided Local Search and its Application to the Traveling Salesman Problem. *European Journal of Operational Research* 113(2), S. 469–499.
- Google OR-Tools: Routing-Dokumentation, https://developers.google.com/optimization/routing
- Google Maps Platform: Routes API, https://developers.google.com/maps/documentation/routes
- Verordnung (EG) Nr. 561/2006 über Lenk- und Ruhezeiten im Straßenverkehr.

Die bibliografischen Angaben sind vor einer Übernahme in eine Abschlussarbeit am Original zu prüfen.
