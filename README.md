# Routenoptimierung (FastAPI + OR-Tools + Next.js + Google Maps)

Lokal lauffähige Web-Anwendung, die die Besuchsreihenfolge einer Tour wahlweise nach **Fahrzeit**, **Fahrstrecke** oder **Gesamtkosten** (Kraftstoff- und Personalkosten) optimiert. Sie stellt das Ergebnis der eingegebenen Reihenfolge gegenüber. Die Distanz- und Fahrzeitmatrix sowie die Detailrouten stammen aus der Google Maps Routes API. Die Reihenfolge berechnet Google OR-Tools.

```
route-optimizer/
├── .env.example            Vorlage für API-Schlüssel und Einstellungen
├── backend/                FastAPI, OR-Tools, httpx
│   ├── main.py             Einstiegspunkt, Endpunkte /api/optimize und /api/health
│   ├── app/
│   │   ├── models.py       Pydantic-Modelle (Anfrage/Antwort)
│   │   ├── costs.py        Kosten- und Zeitformeln je Abschnitt und je Route, Ersparnis
│   │   ├── optimizer.py    Offenes, asymmetrisches TSP mit festem Start und Ziel (OR-Tools)
│   │   ├── google_routes.py  computeRouteMatrix, computeRoutes (inkl. FUEL_EFFICIENT)
│   │   ├── service.py      Ablauf: Matrix → Vorher-Berechnung → Optimierung → Detailrouten
│   │   ├── polyline.py     Dekodierung von Encoded Polylines
│   │   └── maps_links.py   Google-Maps-Links für das Smartphone
│   └── tests/              pytest (Formeln, Solver gegen Vollenumeration, API mit Mock)
└── frontend/               Next.js 16, React 19, TypeScript, Tailwind CSS 4
    └── src/
        ├── app/            Seite und Layout
        ├── components/     Dashboard, Stoppliste (Drag & Drop), Autovervollständigung,
        │                   Kostenparameter, Moduswahl, Ergebniskarten, Karte
        └── lib/            API-Client, Typen, Formatierung
```

## 1. Google Cloud Console einrichten

1. Ein Projekt anlegen und ein **Rechnungskonto** verknüpfen. Ohne Abrechnung liefern die Maps-APIs keine Ergebnisse.
2. Unter *APIs & Dienste → Bibliothek* aktivieren:

   | API | Zweck |
   |---|---|
   | **Routes API** | `computeRouteMatrix` (Distanz-/Fahrzeitmatrix, Live-Verkehr) und `computeRoutes` (Detailrouten, Alternativ- und spritsparende Route). Die Adressen geokodiert die Routes API selbst; eine separate Geocoding API ist nicht erforderlich. |
   | **Maps JavaScript API** | Interaktive Karte, Polylinien, Advanced Markers |
   | **Places API (New)** | Adress-Autovervollständigung (`AutocompleteSuggestion`) und Place-Details |

3. Unter *APIs & Dienste → Anmeldedaten* einen API-Schlüssel erzeugen. Empfohlen werden zwei Schlüssel:
   - **Serverschlüssel** (`GOOGLE_MAPS_API_KEY`): nur auf die *Routes API* beschränken.
   - **Browserschlüssel** (`NEXT_PUBLIC_GOOGLE_MAPS_API_KEY`): auf *Maps JavaScript API* und *Places API (New)* sowie auf den HTTP-Referrer `http://localhost:3000/*` beschränken.

   Für einen schnellen lokalen Test genügt ein einziger Schlüssel in `GOOGLE_MAPS_API_KEY`; das Frontend übernimmt ihn dann. Dieser Schlüssel ist im Browser sichtbar und darf deshalb nicht unbeschränkt öffentlich betrieben werden.
4. Optional: Unter *Google Maps Platform → Kartenverwaltung* eine **Map-ID** (JavaScript, Vektor) anlegen und als `NEXT_PUBLIC_GOOGLE_MAP_ID` eintragen. Ohne Map-ID wird `DEMO_MAP_ID` verwendet, die für die Entwicklung ausreicht.

## 2. Lokal starten

Voraussetzungen: Python ≥ 3.11 und Node.js ≥ 20.9.

```bash
cd route-optimizer
cp .env.example .env    # danach GOOGLE_MAPS_API_KEY eintragen
```

**Backend** (Terminal 1):

```bash
cd route-optimizer/backend
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

Prüfung: `http://localhost:8000/api/health` liefert `"api_key_configured": true`. Die interaktive API-Dokumentation steht unter `http://localhost:8000/docs`.

**Frontend** (Terminal 2):

```bash
cd route-optimizer/frontend
npm install
npm run dev
```

Anschließend `http://localhost:3000` öffnen. Das Frontend leitet `/api/*` über einen Next.js-Rewrite an das Backend weiter (`BACKEND_URL`, Standard `http://localhost:8000`). Die `.env` im Ordner `route-optimizer/` lesen beide Server.

**Tests und Prüfungen:**

```bash
cd route-optimizer/backend && pip install -r requirements-dev.txt && pytest && ruff check .
```

```bash
cd route-optimizer/frontend && npm run lint && npm run typecheck && npm run format:check && npm run build
```

## 3. Fachliches Modell

### 3.1 Problemklasse

Gesucht ist eine Reihenfolge der Zwischenstopps bei festem Start (erster Eintrag) und festem Ziel (letzter Eintrag). Formal handelt es sich um ein **offenes, asymmetrisches Traveling-Salesman-Problem** (Hamiltonpfad minimaler Kosten). Die Asymmetrie (c<sub>ij</sub> ≠ c<sub>ji</sub>) entsteht durch Einbahnstraßen, Abbiegebeschränkungen und richtungsabhängige Verkehrslage. Eine Rundtour wird abgebildet, indem das Frontend den Start als Ziel wiederholt (Option *Rundtour*). Kapazitäten und Zeitfenster sind nicht modelliert; das Problem ist damit kein Vehicle Routing Problem im engeren Sinne (vgl. Toth/Vigo 2014).

### 3.2 Kosten je Abschnitt i → j

Die Aufenthaltsdauer am Ziel-Stopp j ist im Abschnitt enthalten:

| Größe | Formel |
|---|---|
| Gesamtdauer | `Fahrzeit_s + service_time_minutes_j · 60` |
| Kraftstoff (L) | `(Meter / 1000) · (Verbrauch / 100)` |
| Spritkosten (€) | `Kraftstoff · Spritpreis` |
| Personalkosten (€) | `(Gesamtdauer / 3600) · Stundenlohn` |
| Gesamtkosten (€) | `Spritkosten + Personalkosten` |

### 3.3 Zielfunktion je Modus (ganzzahlig für OR-Tools)

| Modus | Kantengewicht |
|---|---|
| `TIME` | Fahrzeit in Sekunden |
| `DISTANCE` | Distanz in Metern |
| `TOTAL_COST` | Gesamtkosten des Abschnitts in Zehntel-Cent (1 € = 1000) |

Die Summe der Aufenthaltszeiten ist bei festem Stoppset reihenfolgeunabhängig. Sie verändert deshalb die optimale Reihenfolge nicht, wohl aber die ausgewiesenen Kosten und die Einsatzzeit.

### 3.4 Lösungsverfahren

OR-Tools Routing mit der Eröffnungsheuristik *Path Cheapest Arc* und der Metaheuristik *Guided Local Search* (Voudouris/Tsang 1999). Das Zeitlimit beträgt 1 s + 0,15 s je Knoten, höchstens 5 s. Das Verfahren ist heuristisch und weist keine Optimalität nach. In den Tests stimmt es bei zufälligen asymmetrischen Instanzen mit 8 Knoten mit der Vollenumeration überein. Eine Absicherung verhindert, dass die ausgegebene Reihenfolge schlechter ist als die Eingabe.

### 3.5 API-Ablauf

1. `computeRouteMatrix` (`routingPreference: TRAFFIC_AWARE`, Abfahrt jetzt): n × n-Matrix aus Distanz (m) und Fahrzeit (s).
2. Vorher-Berechnung aller Kennzahlen für die eingegebene Reihenfolge.
3. Optimierung mit OR-Tools gemäß Modus.
4. `computeRoutes` je Abschnitt der optimierten Reihenfolge, mit `computeAlternativeRoutes: true`, `requestedReferenceRoutes: ["FUEL_EFFICIENT"]`, `extraComputations: ["FUEL_CONSUMPTION"]` und `routingPreference: TRAFFIC_AWARE_OPTIMAL`. Lehnt die API diese Kombination ab (HTTP 400), fragt das Backend ohne Referenzroute erneut an und zeigt die nächstbeste Alternativroute an.
5. Ersparnis = Original − optimiert. Positive Werte sind Ersparnisse, negative Werte zeigt die Oberfläche als „Mehraufwand“.

## 4. Modellannahmen und Grenzen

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

## 5. Literatur und Quellen

- Applegate, D. L.; Bixby, R. E.; Chvátal, V.; Cook, W. J. (2006): *The Traveling Salesman Problem: A Computational Study*. Princeton: Princeton University Press.
- Dantzig, G.; Fulkerson, R.; Johnson, S. (1954): Solution of a Large-Scale Traveling-Salesman Problem. *Journal of the Operations Research Society of America* 2(4), S. 393–410.
- Toth, P.; Vigo, D. (Hrsg.) (2014): *Vehicle Routing: Problems, Methods, and Applications*. 2. Aufl. Philadelphia: SIAM.
- Voudouris, C.; Tsang, E. (1999): Guided Local Search and its Application to the Traveling Salesman Problem. *European Journal of Operational Research* 113(2), S. 469–499.
- Google OR-Tools: Routing-Dokumentation, https://developers.google.com/optimization/routing
- Google Maps Platform: Routes API, https://developers.google.com/maps/documentation/routes
- Verordnung (EG) Nr. 561/2006 über Lenk- und Ruhezeiten im Straßenverkehr.

Die bibliografischen Angaben sind vor einer Übernahme in eine Abschlussarbeit am Original zu prüfen.
