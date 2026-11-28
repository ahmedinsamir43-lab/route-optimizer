# Routenoptimierung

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
│   │   └── maps_links.py   Google-Maps-Links für das Smartphone
│   └── tests/              pytest (Formeln, Solver, API mit Mock, Sicherheit)
└── frontend/               Next.js (output: standalone, Dockerfile)
    └── src/
        ├── app/            Seite, Layout, Design-Tokens, Proxy /api/[...path]
        ├── components/     Dashboard, Stoppliste (Drag & Drop), Autovervollständigung,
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
   | **Maps JavaScript API** | Interaktive Karte, Polylinien, Advanced Markers |
   | **Places API (New)** | Adress-Autovervollständigung und Place-Details |

3. Schlüssel:
   - **Serverschlüssel** (`GOOGLE_MAPS_API_KEY`): nur auf die *Routes API* beschränken. Er verbleibt im Backend und erreicht den Browser nie.
   - **Browserschlüssel** (`MAPS_BROWSER_API_KEY`): auf *Maps JavaScript API* und *Places API (New)* sowie auf den HTTP-Referrer der Webapp beschränken. Er ist im Browser sichtbar. Das Deploy-Skript legt ihn mit diesen Beschränkungen an.
4. Optional eine **Map-ID** (JavaScript, Vektor) anlegen (`MAPS_MAP_ID`); ohne sie wird `DEMO_MAP_ID` verwendet.
5. Unter *Google Maps Platform → Kontingente* Tageslimits setzen und unter *Abrechnung → Budgets* eine Budgetwarnung anlegen.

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
2. fragt Serverschlüssel und Zugangspasswort ab und legt beide im **Secret Manager** ab,
3. baut und startet das Backend (`route-optimizer-api`, Region `europe-west3`, höchstens eine Instanz),
4. baut und startet das Frontend (`route-optimizer`),
5. erzeugt einen auf die Frontend-URL beschränkten Browserschlüssel und hinterlegt ihn,
6. gibt die URL der Webapp aus.

Aktualisierungen nach Codeänderungen: Skript erneut ausführen; vorhandene Secrets und Schlüssel werden wiederverwendet. Passwort ändern:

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
| Backend | `GOOGLE_MAPS_API_KEY` (Secret) | Serverschlüssel Routes API |
| Backend | `APP_PASSWORD` (Secret) | Zugangspasswort; leer = offen |
| Backend | `RATE_LIMIT_PER_MINUTE` | Optimierungen je Client und Minute (Standard 10) |
| Backend | `DAILY_REQUEST_LIMIT` | Optimierungen je Tag insgesamt (Standard 500) |
| Frontend | `BACKEND_URL` | URL des Backend-Dienstes |
| Frontend | `MAPS_BROWSER_API_KEY` | Browserschlüssel (Karte, Autovervollständigung) |
| Frontend | `MAPS_MAP_ID` | Map-ID; leer = `DEMO_MAP_ID` |

## 4. Sicherheit und Kosten

Jede Optimierung löst kostenpflichtige Anfragen an die Routes API aus (eine Matrixanfrage und je Abschnitt eine Routenanfrage). Der Schutz ist mehrstufig:

- **Zugangspasswort:** `/api/optimize` verlangt den Header `X-App-Password`. Die Oberfläche fragt das Passwort ab und prüft es zuerst über `/api/auth/check`; diese Prüfung belastet das Kontingent nicht und ist gegen Durchprobieren begrenzt (10 Versuche je Minute und IP). Das Passwort wird nur für die Dauer der Browsersitzung gespeichert.
- **Ratenbegrenzung:** höchstens `RATE_LIMIT_PER_MINUTE` Optimierungen je Client-IP und Minute (HTTP 429 mit `Retry-After`).
- **Tageskontingent:** höchstens `DAILY_REQUEST_LIMIT` Optimierungen je Tag.
- **Schlüsseltrennung:** Der Serverschlüssel liegt im Secret Manager; der Browserschlüssel ist auf zwei APIs und die Domain der Webapp beschränkt.
- **Google-seitige Kontingente und Budget** (Abschnitt 1, Schritt 5) als letzte Absicherung.

## 5. Oberfläche

- **Dunkles Design** als Standard; der Umschalter oben rechts wechselt zum hellen Design, die Wahl bleibt im Browser gespeichert. Ein Inline-Skript setzt das Thema vor dem ersten Rendern, sodass beim Laden kein Wechsel sichtbar wird. Die Google-Karte folgt dem Thema (`colorScheme`).
- **Karte:** optimierte Hauptroute (blau), spritsparende bzw. alternative Route (grün gestrichelt), nummerierte Stopps (Start grün, Ziel rot). Ohne gültigen Browserschlüssel, auch bei Ablehnung durch Google (`gm_authFailure`), zeigt die App dieselben Routen auf einer **OpenStreetMap-Ersatzkarte** (Leaflet, Kacheln von tile.openstreetmap.org gemäß deren Nutzungsrichtlinie). Für einen stark frequentierten Betrieb ist ein eigener Kachelanbieter vorzusehen.

## 6. Fachliches Modell

### 6.1 Problemklasse

Gesucht ist eine Reihenfolge der Zwischenstopps bei festem Start (erster Eintrag) und festem Ziel (letzter Eintrag). Formal handelt es sich um ein **offenes, asymmetrisches Traveling-Salesman-Problem** (Hamiltonpfad minimaler Kosten). Die Asymmetrie (c<sub>ij</sub> ≠ c<sub>ji</sub>) entsteht durch Einbahnstraßen, Abbiegebeschränkungen und richtungsabhängige Verkehrslage. Eine Rundtour wird abgebildet, indem das Frontend den Start als Ziel wiederholt (Option *Rundtour*). Kapazitäten und Zeitfenster sind nicht modelliert; das Problem ist damit kein Vehicle Routing Problem im engeren Sinne (vgl. Toth/Vigo 2014).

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

### 6.5 API-Ablauf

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
| A10 | Ratenbegrenzung und Tageskontingent werden im Arbeitsspeicher einer Backend-Instanz gezählt. | Wirksam nur bei genau einer Instanz (`--max-instances 1`); nach einem Neustart beginnen die Zähler neu. Die Client-IP stammt aus `X-Forwarded-For` und ist fälschbar; maßgeblich bleiben Passwort und Tageskontingent. |

## 8. Literatur und Quellen

- Applegate, D. L.; Bixby, R. E.; Chvátal, V.; Cook, W. J. (2006): *The Traveling Salesman Problem: A Computational Study*. Princeton: Princeton University Press.
- Dantzig, G.; Fulkerson, R.; Johnson, S. (1954): Solution of a Large-Scale Traveling-Salesman Problem. *Journal of the Operations Research Society of America* 2(4), S. 393–410.
- Toth, P.; Vigo, D. (Hrsg.) (2014): *Vehicle Routing: Problems, Methods, and Applications*. 2. Aufl. Philadelphia: SIAM.
- Voudouris, C.; Tsang, E. (1999): Guided Local Search and its Application to the Traveling Salesman Problem. *European Journal of Operational Research* 113(2), S. 469–499.
- Google OR-Tools: Routing-Dokumentation, https://developers.google.com/optimization/routing
- Google Maps Platform: Routes API, https://developers.google.com/maps/documentation/routes
- Verordnung (EG) Nr. 561/2006 über Lenk- und Ruhezeiten im Straßenverkehr.

Die bibliografischen Angaben sind vor einer Übernahme in eine Abschlussarbeit am Original zu prüfen.
