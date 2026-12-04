# Architektur – Routenoptimierung und Transportmanagement (TMS)

Stand: Phase 1 (Dezember 2026). Dieses Dokument beschreibt die Zielarchitektur, den bereits umgesetzten Teil sowie die fachlichen Definitionen, auf denen Kennzahlen und Ereignisse beruhen. Aussagen, die vor einer wissenschaftlichen Verwendung durch Fachliteratur zu belegen sind, tragen den Vermerk **[Quelle erforderlich]**.

---

## 1. Leitprinzipien

1. **Erweiterung statt Neubau.** Der bestehende Routenoptimierer (OR-Tools, Zeitfenster, Lenk- und Ruhezeiten, Kostenmodell, Google-Routes-Anbindung) bleibt unverändert und ist der einzige Ort der Reihenfolgeoptimierung. Das TMS ruft dieselben Funktionen auf (`solve_open_tsp`, `arc_cost_matrix`, `simulate`, `summarize_schedule`) und enthält keine zweite Berechnungslogik.
2. **Kennzahlen werden berechnet, nicht hinterlegt.** Jede Kennzahl im Dashboard lässt sich auf Touren, Aufträge und Konfigurationswerte zurückführen (Abschnitt 6). Es gibt keine fest codierten Anzeigewerte.
3. **Demo- und Produktivdaten sind technisch getrennt.** Demodaten entstehen deterministisch im Speicher (`Dataset.source = "demo"`), werden nie persistiert und tragen in jeder API-Antwort `meta.source` und `meta.simulated`. Die Oberfläche kennzeichnet sie durchgängig (Badge „DEMO“, Kartenhinweis „Simulierte Positionen“).
4. **Keine kostenpflichtigen Aufrufe ohne Freigabe.** Das TMS arbeitet ohne externe Routing-Anbieter, indem es Fahrstrecken schätzt (Abschnitt 5.2). Google-Routes-Aufrufe erfolgen ausschließlich im Modul „Tourenplanung & Optimierung“, nur auf ausdrückliche Nutzeraktion und innerhalb des vorhandenen Kostenlos-Kontingents.
5. **Der Disponent entscheidet.** Ereignisse erzeugen Empfehlungen. Operative Änderungen an Touren werden erst nach Bestätigung durch den Disponenten wirksam (ab Phase 4).
6. **Keine Rechtsverbindlichkeit aus Telematik.** Lenk- und Ruhezeiten im TMS sind Schätzungen aus Planung und simuliertem Verlauf. Sie ersetzen keine Tachographendaten nach VO (EU) Nr. 165/2014 und werden entsprechend beschriftet.

---

## 2. Systemüberblick

```
┌──────────────────────────── Browser (Next.js 16, React 19) ─────────────────────────────┐
│  AppShell: Sidebar (12 Module) · Topbar (Suche, Ereignisse, Uhr, Status, Theme, Profil) │
│  ┌───────────────┐ ┌──────────────────────┐ ┌───────────────┐ ┌──────────────────────┐ │
│  │ Dashboard     │ │ Tourenplanung &      │ │ Live-Karte    │ │ Platzhalter-Module   │ │
│  │ (TMS)         │ │ Optimierung (Bestand)│ │               │ │ Phase 2–6            │ │
│  └──────┬────────┘ └──────────┬───────────┘ └──────┬────────┘ └──────────────────────┘ │
│         │ TmsDataProvider (Polling 15 s)     │ Übernahme einer Tour per sessionStorage │
└─────────┼────────────────────────────────────┼──────────────────────────────────────────┘
          │ /api/tms/*  (Next.js-Proxy, nur GET)│ /api/optimize, /api/geocode … (Bestand)
┌─────────▼────────────────────────────────────▼──────────────────────────────────────────┐
│ FastAPI (backend/main.py)                                                               │
│  app/tms/api.py ──► Runtime.snapshot() ──► Dataset + SimClock + TmsConfig              │
│        │                 │                                                              │
│        ▼                 ▼                                                              │
│  live.evaluate ──► analytics (KPI, Finanzen) ──► alerts.detect ──► views (DTO)          │
│        ▲                                                                                │
│  demo.build_demo_dataset ──► tms/planning.plan_tour ──► optimizer · costs · timeplan    │
│                                                        (bestehender Kern, unverändert)  │
└─────────────────────────────────────────────────────────────────────────────────────────┘
```

### 2.1 Schichten im Backend (`backend/app/tms/`)

| Modul | Verantwortung |
|---|---|
| `domain.py` | Fachobjekte (Pydantic): Kunde, Depot, Fahrzeugtyp, Fahrzeug, Fahrer, Auftrag, Tour, Stopp, Pause, Kostenaufschlüsselung, Szenario; Statusautomaten (`ORDER_TRANSITIONS`, `check_transition`). |
| `config.py` | Parameter (Kraftstoffpreis, Stundenlohn, Umwegfaktor, Zielwerte, Schwellen, Fahrzeugtypen); Überschreibung per JSON-Datei (`TMS_CONFIG_FILE`). |
| `planning.py` | Adapter zum bestehenden Optimierer: Matrixschätzung, Kostenaufschlüsselung, `plan_tour()`. |
| `demo.py` | Deterministischer Demodatengenerator (Seed + Datum): 5 Depots, 40 Fahrzeuge, 40 Fahrer, 100 Aufträge des Tages, 35 Tage Historie. |
| `live.py` | Zustandsauswertung einer Tour zu einem Zeitpunkt (Position, Fortschritt, Verspätung, ETA, Zeitfensterstatus, Lenkzeit). |
| `runtime.py` | Datenquelle und Simulationsuhr; einziger Einstiegspunkt der API (`Runtime.snapshot()`). |
| `analytics.py` | Tagesstatistiken, 13 Kennzahlen, Finanzauswertung je Zeitraum. |
| `alerts.py` | Regelbasierte Ereigniserkennung mit Schweregrad und Empfehlungen. |
| `views.py` | Abbildung auf API-Antworten (Darstellungsschicht, keine Fachlogik). |
| `api.py` | REST-Endpunkte unter `/api/tms`. |

Die API-Schicht arbeitet ausschließlich gegen `Runtime.snapshot()`. Ein späteres Repository mit Datenbank (Phase 2) ersetzt die Datenquelle, ohne Auswertung, Kennzahlen und Oberfläche zu verändern.

### 2.2 Schichten im Frontend (`frontend/src/`)

| Bereich | Inhalt |
|---|---|
| `app/(platform)/` | Routengruppe mit gemeinsamem `AppShell`-Layout: `/` (Dashboard), `/tourenplanung` (bestehender Optimierer), `/live-karte`, `/[module]` (Platzhalter mit geplantem Funktionsumfang). |
| `components/shell/` | Sidebar, Topbar, globale Suche, Ereigniszentrale, Systemstatus, Profilmenü, Simulationsuhr. |
| `components/dashboard/` | KPI-Raster, Flottenkarte, Tourentabelle, Tourdetail, Fahrerübersicht, Finanzen, Schnellzugriffe. |
| `components/ui/` | Basiskomponenten (Card, Pill, Sparkline, Progress, Segmented, Skeleton/Empty/Error, Drawer/Dialog/Popover). |
| `lib/tms/` | Typen, API-Client, Datenkontext (Polling), Formatierung, Statusfarben, KPI-Metadaten, CSV-Export, Übergabe an den Optimierer. |
| `lib/maps/provider.ts` | Kartenanbieter-Abstraktion: OSM aktiv; Mapbox und Google vorbereitet, aber deaktiviert (kostenpflichtig bzw. Schlüssel erforderlich). |
| `i18n/` | Textkatalog `de.ts` mit `t()` und `statusLabel()`; Struktur für weitere Sprachen (z. B. `en.ts`) vorbereitet. |

---

## 3. Datenmodell

### 3.1 Entitäten (Auszug)

| Entität | Wesentliche Attribute | Beziehungen |
|---|---|---|
| `Customer` | Name, Branche, Standort, Zahlungsziel | 1 : n Aufträge |
| `Depot` | Name, Standort, Betriebszeiten | 1 : n Fahrzeuge, Fahrer, Touren |
| `VehicleType` | Nutzlast, Volumen, Palettenstellplätze, Abmessungen, Verbrauch, km-Kosten, Tagesfixkosten, Maut je km, Durchschnittsgeschwindigkeit, Führerscheinklasse | 1 : n Fahrzeuge |
| `Vehicle` | Kennzeichen, Typ, Verfügbarkeit, km-Stand, Wartungsstatus, Telematik | 0..1 Fahrer, 0..1 Tour je Tag |
| `Driver` | Name, Führerscheinklassen, Status, Abwesenheitsgrund | 0..1 Fahrzeug, 0..1 Tour je Tag |
| `Order` | Nummer, Kunde, Abhol- und Lieferort, hartes Lieferzeitfenster, Gewicht, Paletten, Volumen, Priorität, Preis, Status, Statushistorie | 0..1 Tour |
| `Tour` | Nummer, Version, Depot, Fahrer, Fahrzeug, Stopps, Pausen, Plan- und Referenzwerte (km, Lenkzeit, Kosten), Umsatz, Ladung, Szenario, Historie, `simulated` | 1 : n Stopps |
| `TourStop` | Reihenfolge, Art (Depotstart, Zustellung, Depotende), Ort, Zeitfenster, Standzeit, geplante Ankunft | 0..1 Auftrag |

### 3.2 Auftragsstatus

```
new ─► open ─► planned ─► assigned ─► pickup ─► in_transit ─► delivered
 │      │      ▲   │       │   │                 ▲   │            ▲
 │      │      └───┼───────┘   │                 │   ▼            │
 │      │          │           │              delayed ────────────┘
 └──────┴──────────┴───────────┴──► cancelled
```

Rücksprünge sind nur in der Planung zulässig (`planned → open`, `assigned → planned`). Nach Beginn der Abholung ist keine Stornierung mehr möglich. Unzulässige Übergänge (z. B. `delivered → open`) lösen `InvalidTransition` aus. Der *effektive* Status eines Auftrags ergibt sich zur Laufzeit aus dem Live-Zustand seiner Tour (`effective_order_status`); der *Planungsstatus* bleibt gespeichert.

### 3.3 Tourzustände (Live)

| Zustand | Bedingung (Standardwerte aus `TmsConfig`) |
|---|---|
| `planned` | Tour noch nicht gestartet |
| `on_time` | Tour abgeschlossen |
| `en_route` | unterwegs, Verspätung < 10 min, kein Zeitfenster gefährdet |
| `risk` | Verspätung ≥ 10 min oder prognostizierte Ankunft in den letzten 15 min eines Zeitfensters |
| `critical` | Fahrzeugausfall, Verspätung ≥ 30 min oder prognostizierte Zeitfensterverletzung |
| `no_signal` | letzte Positionsmeldung älter als 10 min (Vorrang vor Verspätungszuständen, nicht vor Ausfall) |

---

## 4. Integration des bestehenden Routenoptimierers

### 4.1 Gemeinsamer Optimierungskern

`tms/planning.plan_tour()` übergibt die Stopps einer Tour an dieselben Funktionen wie der interaktive Optimierer:

1. `estimate_matrix()` bildet eine Fahrzeit- und Distanzmatrix (Abschnitt 5.2).
2. `costs.arc_cost_matrix()` gewichtet die Kanten nach dem Optimierungsziel (Standard: Gesamtkosten).
3. `optimizer.solve_open_tsp()` bestimmt die Reihenfolge (OR-Tools, Guided Local Search).
4. `timeplan.simulate()` erzeugt den Zeitplan mit Standzeiten, Zeitfenstern und Lenkzeitunterbrechungen nach Art. 7 VO (EG) Nr. 561/2006.
5. `planning.summarize_schedule()` liefert Kennwerte (Strecke, Lenkzeit, Einsatzzeit).

Als Referenz dient die Auftragseingangsreihenfolge. Die Differenz beider Planungen ergibt die ausgewiesene Einsparung („prognostiziert, nicht gemessen“).

### 4.2 Übergabe aus dem Dashboard

„Im Routenoptimierer öffnen“ schreibt Stopps, Standzeiten, Zeitfenster und Abfahrtszeit in den `sessionStorage` und ruft `/tourenplanung?tour=<id>` auf. Der Optimierer übernimmt diese Werte als Anfangszustand. Es wird **keine** Berechnung automatisch gestartet: Ein Google-Aufruf entsteht erst, wenn der Nutzer „Route optimieren“ wählt.

### 4.3 Geplante Rückführung (Phase 4)

Eine Neuoptimierung offener Stopps erzeugt eine neue Tourversion (`version + 1`) als Vorschlag. Erst die Bestätigung durch den Disponenten macht sie verbindlich. Abgeschlossene Stopps bleiben unverändert.

---

## 5. Simulation (Demomodus)

### 5.1 Datengenerierung

- **Determinismus:** Der Zufallsgenerator wird aus Seed und Datum initialisiert. Gleiche Eingaben erzeugen identische Daten (getestet).
- **Umfang:** 5 Depots mit je 8 Fahrzeugen und Fahrern, 27 Touren am Betriebstag, 100 Aufträge (einschließlich ungeplanter, dringender und stornierter Aufträge) sowie 35 Tage Historie ohne Sonntage.
- **Konsistenz:** Kapazitäten (Gewicht, Paletten), Führerscheinklassen, maximal eine Tour je Fahrer und Fahrzeug, referentielle Integrität (getestet).
- **Szenarien:** Verspätung, ungeplanter Halt, Signalverlust, Routenabweichung, Fahrzeugausfall. Historie: 55 % planmäßig, 27 % Verspätung 15–40 min, 13 % Verspätung 40–95 min, Rest ungeplanter Halt. Diese Verteilung ist eine Modellannahme zur Erzeugung einer realistischen Termintreue um 95 % **[Quelle erforderlich: Branchenwerte zur Termintreue im Stückgut- und Teilladungsverkehr]**.

### 5.2 Fahrstreckenschätzung

Straßenentfernung = Luftlinie (Haversine) × Umwegfaktor 1,3. Fahrzeit = Straßenentfernung / typabhängige Durchschnittsgeschwindigkeit (62–72 km/h). Der Umwegfaktor liegt im üblichen Bereich von 1,2 bis 1,4 für Straßennetze **[Quelle erforderlich, z. B. Boscoe et al. 2012 oder vergleichbare Untersuchungen für Deutschland]**. Strecken auf der Karte werden deshalb schematisch als Luftlinien dargestellt und so beschriftet.

### 5.3 Simulationsuhr

Die Simulation beginnt beim Prozessstart um 10:30 Uhr des aktuellen Tages, läuft in Echtzeit und beginnt nach 19:30 Uhr von vorn. Pause, Geschwindigkeit, Zurücksetzen und das Setzen einer Uhrzeit sind im Backend vorhanden; die Bedienelemente folgen in Phase 3.

### 5.4 Live-Auswertung

Eine Szenarioverspätung `D_final` wird über die Tour gestreckt: Plan-Zeitpunkt τ und reale Zeit t stehen im Verhältnis t = τ · (1 + D_final / D_plan). Daraus folgen Position (Interpolation zwischen Stopps), Fortschritt, Verspätung und ETA (Plan + aktuelle Verspätung). Ereignisse (Halt, Ausfall, Signalverlust) wirken ab einem Anteil `event_at_share` der Tourdauer.

**Lenkzeitschätzung:** Rest bis Pflichtpause = 270 min − Lenkzeit seit letzter Pause; Tagesrest = 540 min − Tageslenkzeit (Art. 6 und 7 VO (EG) Nr. 561/2006). Verlängerungen auf 10 h und Pausenaufteilung 15 + 30 min sind nicht modelliert.

---

## 6. Kennzahlen

Alle Kennzahlen werden je Abruf aus dem aktuellen Simulationszeitpunkt berechnet. Die Veränderung bezieht sich auf den letzten Betriebstag (zum gleichen Zeitpunkt bzw. Tagesendwert); Sparklines zeigen 14 Betriebstage.

| Nr. | Kennzahl | Definition |
|---|---|---|
| 1 | Aktive Fahrzeuge | Fahrzeuge mit laufender oder abgebrochener Tour |
| 2 | Verfügbare Fahrer | Fahrer ohne laufende Tour und ohne Abwesenheit |
| 3 | Offene Aufträge | Aufträge mit Status `new` oder `open` |
| 4 | Aktive Touren | Touren in Phase `in_progress` oder `aborted` |
| 5 | Heute fällig | Aufträge mit Lieferzeitfensterende am Betriebstag |
| 6 | Überfällige Aufträge | nicht zugestellte Aufträge mit überschrittenem Zeitfensterende |
| 7 | Termintreue (OTD) | pünktliche Zustellungen / Zustellungen × 100; pünktlich = Ankunft ≤ Ende des harten Zeitfensters; Zielwert 95 % |
| 8 | Transportkosten | Σ (Kraftstoff + Personal + Maut + Fahrzeug); Ist-Schätzung für abgeschlossene, Prognose für laufende, Plan für nicht gestartete Touren |
| 9 | Kosten je km | Transportkosten / Strecke |
| 10 | Fahrzeugauslastung | Mittelwert über Touren von max(Gewicht/Nutzlast, Paletten/Stellplätze) × 100; Zielwert 75 % |
| 11 | Eingesparte km | Σ (Referenzstrecke − optimierte Strecke) |
| 12 | Eingesparte Kosten | Σ (Referenzkosten − optimierte Kosten) |
| 13 | Kritische Touren | Touren im Zustand `critical` |

**Kostenmodell je Tour:**

- Kraftstoff = km × Verbrauch/100 × Dieselpreis (1,65 €/l).
- Personal = Einsatzzeit × Stundenlohn (25 €/h).
- Maut = km × Mautsatz des Typs.
- Fahrzeug = km × variable Kosten je km + Tagesfixkosten.

Diese Werte sind Planungsannahmen **[Quelle erforderlich: aktuelle Kostensätze, z. B. BGL-Kostenentwicklung, ADAC-Kraftstoffpreise, BFStrMG-Mautsätze]**.

**Deckungsbeitrag** = Umsatz (Transportpreise der Aufträge) − Transportkosten, ohne Gemeinkosten. Es handelt sich um einen tourbezogenen Deckungsbeitrag, nicht um ein Betriebsergebnis.

**CO₂** = Kraftstoff (l) × 2,65 kg CO₂/l (Tank-to-Wheel) **[Quelle erforderlich: DIN EN ISO 14083:2023 bzw. Vorgängernorm DIN EN 16258]**.

---

## 7. Ereigniserkennung

| Regel | Schweregrad | Empfehlung |
|---|---|---|
| Fahrzeugausfall | kritisch | Ersatzfahrzeug prüfen, offene Stopps neu disponieren, Kunden informieren |
| Drohende Zeitfensterverletzung | kritisch | Reihenfolge prüfen bzw. neu optimieren, Kunden informieren |
| Verspätung ≥ 30 min | kritisch | Tour neu optimieren |
| Verspätung ≥ 10 min | Warnung | Kunden vorinformieren |
| Kein GPS-Signal > 10 min | Warnung | Fahrer kontaktieren |
| Routenabweichung | Warnung | Fahrer kontaktieren |
| Ungeplanter Halt | Warnung | Fahrer kontaktieren |
| Restlenkzeit bis Pause < 45 min | Warnung | Pause einplanen |
| Dringender Auftrag ungeplant | Warnung | Auftrag einplanen |
| Wartung bald fällig | Information | – |

Ab Phase 4 werden Empfehlungen zu ausführbaren Vorschlägen mit Bestätigungsdialog.

---

## 8. Schnittstellen

| Methode | Pfad | Inhalt |
|---|---|---|
| GET | `/api/tms/overview` | Kennzahlen, Touren, Fahrzeuge, Fahrer, Ereignisse, Meta |
| GET | `/api/tms/tours/{id}` | Tourdetail mit Stopps, Kosten (Referenz/Plan/Ist), Pausen, Historie |
| GET | `/api/tms/finance?period=today\|yesterday\|week\|month\|custom&from&to` | Kostenaufschlüsselung, Umsatz, Deckungsbeitrag, Tagesreihe |
| GET | `/api/tms/orders`, `/drivers`, `/vehicles`, `/customers` | Stammdaten- und Bewegungslisten |

Jede Antwort enthält `meta` mit `source`, `simulated`, `day`, `now`, Uhrstatus und Routingverfahren. Der Next.js-Proxy leitet nur GET-Anfragen auf `tms/…` weiter und prüft den Pfad gegen ein Muster ohne `..`.

---

## 9. Sicherheit und Datenschutz

- API-Schlüssel bleiben im Backend (Secret Manager in Cloud Run, lokal `.env`, nicht versioniert).
- Das TMS verarbeitet in Phase 1 ausschließlich fiktive Personen- und Unternehmensdaten.
- Rollen (Disponent, Fahrer, Administrator, Controlling) und Anmeldung folgen in Phase 6. Bis dahin ist die Plattform öffentlich lesbar, schreibende TMS-Endpunkte existieren noch nicht.
- Für den Produktivbetrieb mit Standortdaten von Beschäftigten sind eine Rechtsgrundlage nach Art. 6 DSGVO bzw. § 26 BDSG, eine Datenschutz-Folgenabschätzung nach Art. 35 DSGVO und ggf. eine Betriebsvereinbarung nach § 87 Abs. 1 Nr. 6 BetrVG zu prüfen **[rechtliche Prüfung erforderlich]**. Die Plattform behauptet keine Rechtskonformität.

---

## 10. Bekannte Grenzen (Phase 1)

1. Fahrstrecken sind geschätzt (Luftlinie × Umwegfaktor); für das TMS gibt es keine Straßengeometrie.
2. Positionen, Verspätungen und Ereignisse sind simuliert.
3. Lenkzeiten sind Schätzungen ohne Tachographendaten und ohne Sonderregeln (Verlängerung, geteilte Pause, Wochenruhezeit).
4. Der Datenbestand liegt nur im Speicher; ein Neustart erzeugt ihn deterministisch neu.
5. Das Kostenmodell kennt keine Gemeinkosten, keine Zuschläge und keine Wartezeitvergütung.
6. Die Tourenbildung ist für die Demo vereinfacht (Zuordnung je Depot und Kapazität, danach Reihenfolgeoptimierung). Ein Vehicle Routing Problem mit Flottenzuordnung ist für Phase 4 vorgesehen.

---

## 11. Literatur

- Verordnung (EG) Nr. 561/2006 über Lenk- und Ruhezeiten im Straßenverkehr, insbesondere Art. 6 und 7.
- Verordnung (EU) Nr. 165/2014 über Fahrtenschreiber im Straßenverkehr.
- DIN EN ISO 14083:2023 – Treibhausgase: Quantifizierung und Berichterstattung über Treibhausgasemissionen von Transportketten.
- Toth, P.; Vigo, D. (Hrsg.) (2014): *Vehicle Routing: Problems, Methods, and Applications*. 2. Aufl., SIAM.
- Voudouris, C.; Tsang, E. (1999): Guided local search and its application to the traveling salesman problem. *European Journal of Operational Research* 113(2), S. 469–499.
- Google OR-Tools: Routing Library, Dokumentation (developers.google.com/optimization).
- Gudehus, T. (2010): *Logistik. Grundlagen – Strategien – Anwendungen*. 4. Aufl., Springer.
