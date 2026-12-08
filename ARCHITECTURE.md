# Architektur – Routenoptimierung und Transportmanagement (TMS)

Stand: Phasen 1–6 ohne API-Kostenmanagement (Dezember 2026). Dieses Dokument beschreibt die Zielarchitektur, den bereits umgesetzten Teil sowie die fachlichen Definitionen, auf denen Kennzahlen und Ereignisse beruhen. Aussagen, die vor einer wissenschaftlichen Verwendung durch Fachliteratur zu belegen sind, tragen den Vermerk **[Quelle erforderlich]**.

---

## 1. Leitprinzipien

1. **Erweiterung statt Neubau.** Der bestehende Routenoptimierer (OR-Tools, Zeitfenster, Lenk- und Ruhezeiten, Kostenmodell, Google-Routes-Anbindung) bleibt unverändert und ist der einzige Ort der Reihenfolgeoptimierung. Das TMS ruft dieselben Funktionen auf (`solve_open_tsp`, `arc_cost_matrix`, `simulate`, `summarize_schedule`) und enthält keine zweite Berechnungslogik.
2. **Kennzahlen werden berechnet, nicht hinterlegt.** Jede Kennzahl im Dashboard lässt sich auf Touren, Aufträge und Konfigurationswerte zurückführen (Abschnitt 6). Es gibt keine fest codierten Anzeigewerte.
3. **Demo- und Produktivdaten sind technisch getrennt.** Demodaten entstehen deterministisch im Speicher (`Dataset.source = "demo"`), liegen je Browsersitzung in einer eigenen Sandbox, werden nie persistiert und tragen in jeder API-Antwort `meta.source` und `meta.simulated`. Die Oberfläche kennzeichnet sie durchgängig (Badge „DEMO“, Kartenhinweis „Simulierte Positionen“).
4. **Keine kostenpflichtigen Aufrufe ohne Freigabe.** Das TMS arbeitet ohne externe Routing-Anbieter, indem es Fahrstrecken schätzt (Abschnitt 5.2). Google-Routes-Aufrufe erfolgen ausschließlich im Modul „Tourenplanung & Optimierung“, nur auf ausdrückliche Nutzeraktion und innerhalb des vorhandenen Kostenlos-Kontingents.
5. **Der Disponent entscheidet.** Ereignisse erzeugen Empfehlungen. Operative Änderungen aus Neuoptimierung, Ersatzplanung und automatischer Tagesplanung entstehen als Vorschlag und werden erst nach Bestätigung durch den Disponenten wirksam (Abschnitt 4.3).
6. **Keine Rechtsverbindlichkeit aus Telematik.** Lenk- und Ruhezeiten im TMS sind Schätzungen aus Planung und simuliertem Verlauf. Sie ersetzen keine Tachographendaten nach VO (EU) Nr. 165/2014 und werden entsprechend beschriftet.

---

## 2. Systemüberblick

```
┌──────────────────────────── Browser (Next.js 16, React 19) ─────────────────────────────┐
│  AppShell: Sidebar (12 Module) · Topbar (Suche, Ereignisse, Uhr, Status, Theme, Profil) │
│  ┌───────────────┐ ┌──────────────────────┐ ┌───────────────┐ ┌──────────────────────┐ │
│  │ Dashboard     │ │ Tourenplanung &      │ │ Live-Karte    │ │ Fachmodule           │ │
│  │ (TMS)         │ │ Optimierung (Bestand)│ │               │ │ (Phasen 2–6)         │ │
│  └──────┬────────┘ └──────────┬───────────┘ └──────┬────────┘ └──────────────────────┘ │
│         │ SessionProvider (Token) · TmsDataProvider (Polling 15 s) · Fahrer-App (mobil)  │
└─────────┼────────────────────────────────────┼──────────────────────────────────────────┘
          │ /api/tms/* (Proxy, alle Methoden)  │ /api/optimize, /api/geocode … (Bestand)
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
| `dataset.py` | Datenbestand eines Arbeitsbereichs (Stammdaten, Aufträge, Touren, Vorfälle, Vorschläge, Benutzer, Protokoll). |
| `commands.py` | Schreibende Fachbefehle mit Validierung: Stammdaten, Aufträge (Statusautomat), Tourbildung mit Restriktionsprüfung (Kapazität, Führerschein, Anforderungen, Schicht, Abwesenheit, Wartung, Überschneidung). |
| `execution.py` | Ausführung: Einfrieren des simulierten Verlaufs, Rückmeldungen (Start, Ankunft, Zustellung, Nichtzustellung), Ist-basierte Fortschreibung, Szenario-Injektion. |
| `operations.py` | Orchestrierung der Fahrer-App- und Simulationsbefehle inklusive Auftragsstatus und Fahrzeugverfügbarkeit. |
| `vrp.py` | Automatische Tagesplanung als CVRPTW mit heterogener Flotte (OR-Tools); Reihenfolge je Tour anschließend über `planning.plan_tour`. |
| `proposals.py` | Vorschläge (Neuoptimierung, Ersatzfahrzeug, Tagesplanung) mit Vorher-Nachher-Kennwerten, Gültigkeit 15 min, Übernahme mit Revisionsprüfung. |
| `auth.py` | Rollen, Rechte, Passwort-Hash (scrypt), signierte Sitzungstoken, Erstadministrator. |
| `geocode.py`, `geo.py` | Adresssuche über OpenStreetMap Nominatim (gedrosselt, zwischengespeichert) oder Ortsverzeichnis ohne Netzzugriff; Entfernungsfunktionen. |
| `api.py` | REST-Endpunkte unter `/api/tms` mit Rechteprüfung je Endpunkt und Audit-Protokoll. |

Die API-Schicht arbeitet ausschließlich gegen `Runtime.snapshot()`. Die Datenhaltung ist austauschbar (`TMS_LIVE_STORE`: JSON-Datei, Cloud Firestore oder Arbeitsspeicher), ohne Auswertung, Kennzahlen und Oberfläche zu verändern.

### 2.3 Arbeitsbereiche

| | Demo | Betrieb |
|---|---|---|
| Kennzeichnung | `meta.source = "demo"`, `meta.simulated = true`, Badge „DEMO“ | `meta.source = "live"`, Badge „Betrieb“ |
| Datenbestand | eigene Sandbox je Browsersitzung (Kopie des deterministischen Datensatzes; Verwerfen nach 4 h Inaktivität) | gemeinsamer Bestand, jede Änderung sofort gespeichert |
| Uhr | Echtzeit (Demodaten des Kalendertags, Schichtbetrieb rund um die Uhr; Zurücksetzen möglich). Nur in Tests mit festem Tag: steuerbare Simulationsuhr ab 10:30 Uhr | Echtzeit |
| Anmeldung | ohne Passwort, Rolle frei wählbar | E-Mail und Passwort; Konten verwaltet der Administrator |

Beide Bereiche nutzen getrennte Objekte und Speicher; ein Sitzungstoken ist an genau einen Bereich gebunden.

### 2.2 Schichten im Frontend (`frontend/src/`)

| Bereich | Inhalt |
|---|---|
| `app/(platform)/` | Routengruppe mit gemeinsamem `AppShell`-Layout und Rechteprüfung: `/` (Dashboard), `/tourenplanung` (bestehender Optimierer), `/live-karte`, `/auftraege`, `/disposition`, `/fahrer`, `/fuhrpark`, `/control-tower`, `/analytics`, `/kunden-finanzen`, `/einstellungen`; `/[module]` nur noch für das nicht umgesetzte API-Kostenmanagement. Außerhalb: `/anmelden`, `/fahrer-app` (mobil). |
| `components/shell/` | Sidebar, Topbar, globale Suche, Ereigniszentrale, Systemstatus, Profilmenü, Simulationsuhr. |
| `components/dashboard/` | KPI-Raster, Flottenkarte, Tourentabelle, Tourdetail, Fahrerübersicht, Finanzen, Schnellzugriffe. |
| `components/modules/` | Fachmodule (Aufträge, Disposition mit Gantt und Tourbildung, Fahrer, Fuhrpark, Control Tower, Analytics, Kunden, Einstellungen, Anmeldung, Fahrer-App). |
| `components/tms/`, `components/charts/` | Vorschlagsansicht, Touraktionen, Adressfeld mit Geokodierung; Diagramme (gruppierte Balken, Linie mit Zielwert) mit Tooltip und Tabellenansicht. |
| `components/ui/` | Basiskomponenten (Card, Pill, Sparkline, Progress, Segmented, Skeleton/Empty/Error, Drawer/Dialog/Popover). |
| `lib/tms/` | Sitzung und Rollen (`session.tsx`), Hooks für Laden und Aktionen mit Rückmeldung (`hooks.tsx`), Beschriftungen (`labels.ts`), Typen, API-Client, Datenkontext (Polling), Formatierung, Statusfarben, KPI-Metadaten, CSV-Export, Übergabe an den Optimierer. |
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
| `critical` | Panne (Fahrzeug steht), Verspätung ≥ 30 min oder prognostizierte Zeitfensterverletzung |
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

### 4.3 Vorschläge und Bestätigung

Neuoptimierung offener Stopps, Ersatzfahrzeug bei Ausfall und automatische Tagesplanung erzeugen einen **Vorschlag** mit Vorher-Nachher-Kennwerten (Strecke, Kosten, Verspätung, Zeitfensterverletzungen). Erst die Übernahme durch den Disponenten macht ihn wirksam; dabei wird die Revisionsnummer der betroffenen Touren geprüft. Hat sich eine Tour zwischenzeitlich geändert oder sind 15 Minuten vergangen, gilt der Vorschlag als veraltet und muss neu erstellt werden. Abgeschlossene Stopps bleiben unverändert.

### 4.4 Automatische Tagesplanung (VRP)

Offene Aufträge eines Depots und Tages werden als Capacitated Vehicle Routing Problem with Time Windows mit heterogener Flotte modelliert (Kapazität in Gewicht und Palettenstellplätzen, harte Zeitfenster, Fixkosten je Fahrzeug, maximale Einsatzdauer; Toth/Vigo 2014). Nicht zulässig einplanbare Aufträge werden über Disjunktionen ausgelassen und mit Begründung ausgewiesen. Die Reihenfolge je Tour bestimmt anschließend der bestehende Optimierer.

---

## 5. Simulation (Demomodus)

### 5.1 Datengenerierung

- **Determinismus:** Der Zufallsgenerator wird aus Seed und Datum initialisiert. Gleiche Eingaben erzeugen identische Daten (getestet).
- **Umfang (bewusst überschaubar):** 2 Depots (Köln, Frankfurt am Main), 7 Kunden, 14 Fahrzeuge (je Depot sechs mit Stammfahrer, eine Reserve), 20 Fahrer (je Depot neun Schichtfahrer im rollierenden Dienstplan und ein Springer), 12 Touren im Zwei-Stunden-Takt zuzüglich der Touren vom Vorabend, die über Mitternacht laufen, rund 70 Aufträge am Betriebstag (einschließlich ungeplanter, dringender und neuer Aufträge) sowie 35 Tage Historie ohne Sonntage. Die Historie entnimmt je Depot und Werktag drei bis vier Abfahrten (samstags eine) demselben Dienstplan, und zwar nur solche, die vor Mitternacht enden; Fahrer und Ruhezeiten sind damit über Historie und Betriebstag konsistent.
- **Konsistenz:** Kapazitäten (Gewicht, Paletten), Führerscheinklassen, maximal eine Tour je Fahrer und Fahrzeug, referentielle Integrität (getestet).
- **Szenarien:** Verspätung, ungeplanter Halt, Signalverlust, Routenabweichung, Panne (Stillstand, danach Weiterfahrt). Historie: 55 % planmäßig, 27 % Verspätung 15–40 min, 13 % Verspätung 40–95 min, Rest ungeplanter Halt. Weil die Simulation eine Verspätung gleichmäßig über die Tour verteilt (Abschnitt 5.4), wird sie auf 12 % der Tourdauer begrenzt; so bleiben die mit Puffer geplanten Lenkblöcke (≤ 4 h) unter 4,5 h. Diese Verteilung ist eine Modellannahme zur Erzeugung einer realistischen Termintreue um 95 % **[Quelle erforderlich: Branchenwerte zur Termintreue im Stückgut- und Teilladungsverkehr]**.

### 5.2 Fahrstreckenschätzung

Straßenentfernung = Luftlinie (Haversine) × Umwegfaktor 1,3. Fahrzeit = Straßenentfernung / typabhängige Durchschnittsgeschwindigkeit (62–72 km/h). Der Umwegfaktor liegt im üblichen Bereich von 1,2 bis 1,4 für Straßennetze **[Quelle erforderlich, z. B. Boscoe et al. 2012 oder vergleichbare Untersuchungen für Deutschland]**. Strecken auf der Karte werden deshalb schematisch als Luftlinien dargestellt und so beschriftet.

### 5.3 Uhr und Schichtbetrieb der Demo

- **Echtzeit:** Die Demo läuft in realer Uhrzeit (Europe/Berlin, `RealtimeDemoClock`); Tempo, Pause und Zeitsprung entfallen (`meta.clock.controllable = false`, `POST sim` antwortet mit 409). Erhalten bleibt „Demodaten zurücksetzen“. Zeitstempel der Fahrer-App (Offline-Nachsendung) werden übernommen, weil Gerät und Server dieselbe Zeitbasis haben. Automatisierte Tests mit festem Tag verwenden weiterhin die steuerbare Simulationsuhr (`SimClock`, Start 10:30 Uhr).
- **Abfahrten:** Köln 00, 04, 08, 12, 16 und 20 Uhr, Frankfurt 02, 06, 10, 14, 18 und 22 Uhr (gemeinsam ein Zwei-Stunden-Takt). Die Tourdauer wird bei der Erzeugung auf 6,5 bis 8,5 h begrenzt (Anzahl der Zustellungen wird angepasst). Da die drei jüngsten Abfahrten höchstens 6 h zurückliegen, sind zu jeder Uhrzeit mindestens drei Touren unterwegs, meist vier (geprüft in `tests/test_tms_realtime.py` sowie über 30 Tage: Minimum 3, Mittel 3,8). Unterschreitet eine Tour die Abdeckung, übernimmt der Springer eine Zusatztour. Schichtbeginn 30 min vor Abfahrt, Schichtlänge 10 h (§ 3 ArbZG); Depots sind rund um die Uhr geöffnet (`opening_from = opening_to = "00:00"`).
- **Rollierender Dienstplan:** Je Depot neun Schichtfahrer; Fahrer *i* arbeitet am Tag *n* nach `ROSTER[(n + 7 i) mod 63]` (Zyklus neun Wochen, Ziffer = Abfahrtsslot, „-“ = frei; `backend/app/tms/demo.py`). Das Muster wurde mit CP-SAT (OR-Tools) bestimmt und erfüllt: jeden Tag ist jede Abfahrt genau einmal besetzt, drei Fahrer haben frei; höchstens fünf Arbeitstage am Stück; freie Tage stets als Block von mindestens zwei Tagen; innerhalb eines Blocks beginnt der Dienst nie früher als am Vortag, sodass die tägliche Ruhezeit mindestens 24 h abzüglich Tourdauer beträgt (≥ 13,5 h; verlangt sind 11 h nach Art. 8 Abs. 2 VO (EG) Nr. 561/2006); zwischen zwei Blöcken liegen mindestens 45 h (regelmäßige wöchentliche Ruhezeit, Art. 8 Abs. 6), gerechnet mit einem konservativen Tourende von 10 h nach Abfahrt. Freie Tage stehen als Abwesenheit „Ruhetag (Dienstplan)“ am Fahrer; die Disposition plant diese Fahrer nicht ein und schlägt sie nicht als Ersatz vor. Die Regeln prüft `test_roster_rules`, die Verstoßfreiheit der simulierten Tätigkeiten `test_simulated_duty_without_violations` (zusätzlich ausgewertet über 21 Tage, je 8 Zeitpunkte und alle Fahrer: keine Verstöße). Die Fahrerlaubnis der Schichtfahrer ist einheitlich CE (Modellannahme), die des Springers C.
- **Sonntag:** Berührt eine Tour einschließlich Wendezeit den Zeitraum sonntags 0–22 Uhr, fahren nur Fahrzeuge bis 7,5 t zulässiger Gesamtmasse (Klassen B und C1), angelehnt an das Sonn- und Feiertagsfahrverbot für Lkw über 7,5 t nach § 30 Abs. 3 StVO. Feiertage werden nicht berücksichtigt.
- **Sondersituationen** (Panne, große und kleine Verspätung, Signalverlust) sind über den Tag verteilt.
- **Offene Aufträge:** Beim Anlegen einer Sandbox werden die ungeplanten Aufträge des Tages auf Lieferfenster ab frühestens 2 h nach der aktuellen Uhrzeit verschoben (`retime_open_orders`), damit sie disponierbar bleiben.
- **Tageswechsel:** Um Mitternacht wird der Demodatensatz für den neuen Tag erzeugt. Bestehende Sandboxen bleiben erhalten und übernehmen beim nächsten Zugriff dessen Touren und Aufträge sowie die Ruhetage des Dienstplans (`DemoManager._roll_over`); eigene Änderungen, Kopplungen und Nachrichten bleiben bestehen. Lagebild (Übersicht, Live-Karte, Meldungen, Ressourcen, Gantt) und Fahrer-App umfassen auch Touren vom Vorabend, die über Mitternacht laufen (`Dataset.tours_active_on`); Tageskennzahlen beruhen weiterhin auf dem Einsatzdatum (Abfahrtstag).
- **Zeitleiste der Disposition:** 0–24 Uhr; beim Öffnen wird zur aktuellen Uhrzeit gescrollt, Schichten über Mitternacht werden geteilt dargestellt.

### 5.3a Ausführung und Rückmeldungen

Solange eine Tour simuliert läuft, folgt sie dem Szenario (Abschnitt 5.4). Mit der ersten Rückmeldung aus der Fahrer-App oder einer Szenario-Injektion wird der bisherige Verlauf **eingefroren** und die Tour auf Rückmeldungen umgestellt (`execution_mode = "reported"`). Danach gelten gemeldete Ist-Zeiten; ETA und Verspätung offener Stopps werden aus dem aktuellen Ist-Stand fortgeschrieben. Die Reihenfolge der Meldungen ist erzwungen (Depotabfahrt → Ankunft → Zustellung oder Nichtzustellung → nächster Stopp → Rückkehr zum Depot).

### 5.3b Neuberechnung ab GPS-Position und Prognose

**Restplan ab GPS-Position** (`_gps_rest`, `backend/app/tms/execution.py`): Ist eine gemeldete Tour unterwegs zum nächsten offenen Stopp und liegt eine GPS-Position nach der letzten Abfahrt vor, wird der Restplan neu berechnet. Erster Abschnitt: Luftlinie Position → nächster Stopp × Umwegfaktor bei planmäßiger Durchschnittsgeschwindigkeit der Tour; weitere Abschnitte: Planwerte. `app.timeplan.simulate` fügt die Pausen nach denselben Regeln wie die Planung ein (4 h Lenkzeit, 5:15 h Arbeitszeit). Ausgangspunkt sind die geschätzte Lenk- und Arbeitszeit seit der letzten Pause (`TimeConfig.initial_drive_s`, `initial_work_s`; letzte Pause = gemeldetes Pausenende oder Ende einer zurückliegenden Planpause). Die Reihenfolge bleibt unverändert, die Planzeiten bleiben Bezugsgröße für die Verspätung. Eine geänderte Reihenfolge ist eine operative Änderung und entsteht nur als Vorschlag (*Tour neu optimieren*). Ein Abschnitt, der allein länger als der Arbeitsblock ist, löst keine Pause vor der Abfahrt aus, sondern wird an der Lenkzeitgrenze unterbrochen.

**Prognose** (`Forecast`, `_complete_forecast`) für jede Tour in Ausführung:

- Mehrstrecke = (Luftlinie letzter Stopp → Position + Position → nächster Stopp) × Umwegfaktor − geplanter Abschnitt; das ist eine Untergrenze. In der Simulation gilt Mehrstrecke = Strecke × (Kostenfaktor − 1).
- Tourende-Abweichung = prognostiziertes Tourende − geplantes Tourende.
- Arbeitszeit = Einsatz (Tourstart bis prognostiziertes Tourende) − Pausen; Mehrarbeitszeit = max(0; Arbeitszeit − Plan-Arbeitszeit).
- Tageslenkzeit = geplante Abschnitte bis zum letzten Stopp + seit Abfahrt verstrichene Zeit + prognostizierte Restlenkzeit.
- Mehrkosten = Kraftstoff, Maut und streckenabhängige Fahrzeugkosten × Mehrstrecke / Planstrecke (die Tagesfixkosten `Tour.vehicle_fixed_eur` bleiben unverändert) + Personal = Mehrarbeitszeit × Stundensatz.
- Tagesgrenzen (Hinweis / Verstoß): Tageslenkzeit 9 h / 10 h (Art. 6 Abs. 1 VO (EG) 561/2006), Arbeitszeit 9,5 h / 10 h (§ 3, § 21a ArbZG), Einsatzzeit 13 h / 15 h (Art. 8: tägliche Ruhezeit 11 h bzw. reduziert 9 h binnen 24 h). Ein Verstoß setzt das Ereignis `duty_overrun` (Tour *kritisch*), ein Hinweis `duty_risk` (Tour *gefährdet*).

Bezug ist die einzelne Tour; im Dienstplan fährt jeder Fahrer eine Tour je Tag. Weitere Arbeitszeiten desselben Tages (z. B. eine zweite Tour) fließen nicht ein. Alle Werte sind Schätzungen, kein Tachographennachweis. Die Hinweisschwelle 9,5 h Arbeitszeit ist eine Annahme für einen Vorlauf von 30 min **[Annahme]**.

### 5.4 Live-Auswertung

Eine Szenarioverspätung `D_final` wird über die Tour gestreckt: Plan-Zeitpunkt τ und reale Zeit t stehen im Verhältnis t = τ · (1 + D_final / D_plan). Daraus folgen Position (Interpolation zwischen Stopps), Fortschritt, Verspätung und ETA (Plan + aktuelle Verspätung). Ereignisse (Halt, Panne, Signalverlust) wirken ab einem Anteil `event_at_share` der Tourdauer; fiele ein Halt in eine geplante Fahrtunterbrechung, wird er an deren Ende verschoben, damit die Pause zusammenhängend bleibt. In eine laufende Tour eingespielte Ereignisse treten rund 15 s nach dem Einspielen ein (`SCENARIO_LEAD_MINUTES`).

**Panne ohne Abbruch:** Eine Panne ist ein Stillstand mit Standzeit `event_minutes` (Standardannahme 75 min für Pannenhilfe vor Ort **[Quelle erforderlich: typische Einsatzdauer der Pannenhilfe für Nutzfahrzeuge]**). Während des Stillstands bleibt die Tour *in Ausführung* und ist *kritisch*; `TourLive.resume_at` nennt die voraussichtliche Weiterfahrt, die ETA aller offenen Stopps enthält die Standzeit. Danach fährt die Tour verspätet weiter. Im Tätigkeitsprotokoll zählt der Stillstand als Bereitschaft. Ein Ersatzfahrzeug-Vorschlag entfällt (`POST tours/{id}/replacement` antwortet mit 409); abgebrochene Touren aus älteren Datenständen werden weiterhin angezeigt.

**Pausenplanung mit Puffer:** Die TMS-Tourenplanung legt die 45-min-Fahrtunterbrechung bereits nach 4 h Lenkzeit (`PLAN_DRIVE_LIMIT_MINUTES`) bzw. 5:15 h Arbeitszeit einschließlich Laden und Entladen (`PLAN_WORK_LIMIT_MINUTES`, § 4 ArbZG: höchstens 6 h ohne Ruhepause) ein. Der Puffer fängt verkehrsbedingte Verlängerungen ab; die Unterbrechung erfüllt zugleich die Ruhepause nach § 4 ArbZG. Der allgemeine Routenoptimierer bleibt unverändert (Pause bei 4,5 h Lenkzeit, keine Arbeitszeitgrenze).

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
- Mehrkosten laufender Touren: siehe Abschnitt 5.3b (Ist/Prognose − Plan je Kostenart).

Diese Werte sind Planungsannahmen **[Quelle erforderlich: aktuelle Kostensätze, z. B. BGL-Kostenentwicklung, ADAC-Kraftstoffpreise, BFStrMG-Mautsätze]**.

**Deckungsbeitrag** = Umsatz (Transportpreise der Aufträge) − Transportkosten, ohne Gemeinkosten. Es handelt sich um einen tourbezogenen Deckungsbeitrag, nicht um ein Betriebsergebnis.

**CO₂** = Kraftstoff (l) × 2,65 kg CO₂/l (Tank-to-Wheel) **[Quelle erforderlich: DIN EN ISO 14083:2023 bzw. Vorgängernorm DIN EN 16258]**.

---

## 7. Ereigniserkennung

| Regel | Schweregrad | Empfehlung |
|---|---|---|
| Panne (Fahrzeug steht) | kritisch | Fahrer kontaktieren, Kunden informieren; die Tour läuft nach der Standzeit weiter (Meldung mit voraussichtlicher Weiterfahrt) |
| Drohende Zeitfensterverletzung | kritisch | Reihenfolge prüfen bzw. neu optimieren, Kunden informieren |
| Verspätung ≥ 30 min | kritisch | Tour neu optimieren |
| Verspätung ≥ 10 min | Warnung | Kunden vorinformieren |
| Kein GPS-Signal > 10 min | Warnung | Fahrer kontaktieren |
| Routenabweichung ≥ 25 km bzw. ≥ 40 % der Teilstrecke (GPS) | kritisch | Fahrer kontaktieren, Reihenfolge ab aktueller Position prüfen |
| Routenabweichung ≥ 10 km bzw. ≥ 20 % der Teilstrecke (GPS) | Warnung | Fahrer kontaktieren |
| Voraussichtliche Überschreitung einer Tagesgrenze (Lenkzeit > 10 h, Arbeitszeit > 10 h, Einsatzzeit > 15 h) | kritisch | Fahrer kontaktieren, Restplan neu optimieren bzw. Stopps abgeben, Kunden informieren |
| Tagesgrenze knapp (Lenkzeit > 9 h, Arbeitszeit > 9,5 h, Einsatzzeit > 13 h) | Warnung | wie oben |
| Ungeplanter Halt | Warnung | Fahrer kontaktieren |
| Restlenkzeit bis Pause < 45 min | Warnung | Pause einplanen |
| Dringender Auftrag ungeplant | Warnung | Auftrag einplanen |
| Wartung bald fällig | Information | – |

**Routenabweichung (Modellannahme):** Für jede Fahrer-App-Position einer laufenden Tour wird der kleinste Abstand zu den Luftlinien-Teilstrecken zwischen den geplanten Stopps berechnet (`route_offset`, `backend/app/tms/execution.py`). Weil die Straßenführung von der Luftlinie abweicht, wächst die Toleranz mit der Teilstreckenlänge: Warnung ab max(`off_route_warning_km` = 10 km; 0,2 · Teilstrecke), kritisch ab max(`off_route_critical_km` = 25 km; 0,4 · Teilstrecke). Die Werte sind Annahmen für den Demonstrator, keine empirisch kalibrierten Grenzwerte **[Quelle/Kalibrierung erforderlich]**; sie sind unter *Einstellungen* änderbar. Die Einstufung der Tour folgt dem Ereignis (`off_route` → kritisch, `route_deviation` → gefährdet); `TourLive.off_route_km` wird in der Tourzeile ausgegeben. Kritische Ereignisse mit Tourbezug öffnen in der Oberfläche der Disposition ein Fenster, das je Arbeitsbereich quittiert wird (Gerätespeicher).

Ab Phase 4 werden Empfehlungen zu ausführbaren Vorschlägen mit Bestätigungsdialog.

---

### 7a Fahrergeräte und Android-App

- **Kopplungscode:** `POST auth/pair` (Recht `dispatch`) erzeugt einen sechsstelligen Code für einen Fahrer, `POST auth/pair/redeem` (öffentlich, 8 Versuche je Minute und IP) löst ihn einmalig ein. Codes liegen nur im Arbeitsspeicher (eine Backend-Instanz) und gelten 10 Minuten. Demo: Die Fahrersitzung erhält dieselbe Sandbox-ID wie die Disposition. Betrieb: Es wird das aktive Fahrerkonto verwendet oder ein Gerätekonto mit unbekanntem Zufallspasswort angelegt.
- **Übernahme simulierter Touren:** Die Fahrer-App zeigt laufende simulierte Touren mit ihrem simulierten Fortschritt. Die erste Rückmeldung friert diesen Stand ein und gleicht den gespeicherten Status an (`in_progress`, `completed`, `aborted`).
- **Android-App (`android-app/`):** Capacitor-Hülle, die `<Webapp>/fahrer-app` lädt. Über die Capacitor-Brücke nutzt die Fahrer-App das Plugin *background-geolocation* (Vordergrunddienst, Benachrichtigung „Tour läuft – Standort wird übertragen“); im Browser bleibt es bei `navigator.geolocation` bei geöffneter Seite. Positionen werden während einer laufenden Tour alle 30 s gesendet: im Browser zusätzlich zu `watchPosition` durch eine aktive Abfrage (`getCurrentPosition`) alle 30 s, damit auch im Stillstand Meldungen eingehen, und sofort nach dem Entsperren (`visibilitychange`); in der Android-App ohne Distanzfilter. Der Mindestabstand zweier Sendungen beträgt 25 s (Toleranz für Timer-Ungenauigkeit).
- **Offline-Puffer:** Rückmeldungen (Start, Ankunft, Zustellung, Fehlversuch, Tätigkeit, Meldung) und Positionen gehen über eine Warteschlange im Gerätespeicher (`frontend/src/lib/tms/outbox.ts`, FIFO). Vorübergehende Fehler (keine Verbindung, 401, 408, 429, 5xx) werden alle 15 s und bei wiederhergestellter Verbindung erneut gesendet; dauerhafte Ablehnungen erscheinen als „Nicht übernommen“. Jede Meldung trägt den Gerätezeitstempel `at`. Das Backend übernimmt ihn nur im Betrieb (Echtzeituhr), begrenzt auf die letzten 24 h und nicht vor das letzte Ereignis der Tour; Positionen werden gebündelt (`POST driver/tours/{id}/positions`, höchstens 500 Punkte je Anfrage) und zeitlich einsortiert. Ein Service Worker (`public/sw.js`) hält die Seite `/fahrer-app` und ihre statischen Dateien vor; Schnittstellenantworten werden nicht vom Service Worker, sondern als zuletzt geladene Touren im Gerätespeicher gehalten.
- **Gerätestatus:** Jede Anfrage einer Fahrersitzung an `driver/*` gilt als Lebenszeichen (App fragt alle 20 s ab), jede Positionsmeldung zusätzlich als GPS-Zeitpunkt; die Geräteart sendet der Client im Header `X-TMS-Client` (`android-app` bzw. `browser`). `DeviceRegistry` (`backend/app/tms/devices.py`) hält diese Angaben je Arbeitsbereich nur im Arbeitsspeicher und in realer Uhrzeit. Zustände: *verbunden* (≤ 90 s), *zuletzt aktiv* (≤ 15 min), *getrennt*; GPS gilt bis 3 min als aktuell. Die Fahrerliste (`GET drivers`, `GET overview`) enthält je Fahrer `device`. Der Kopplungsdialog fragt `GET auth/pair/{code}` alle 3 s ab und bestätigt die Einlösung („Gerät gekoppelt“); der Status ist nur für denselben Arbeitsbereich bzw. dieselbe Sandbox abrufbar. Nach einem Serverneustart ist der Status leer, bis sich das Gerät wieder meldet.
- **Gerätebindung:** Je Gerät ist höchstens ein Fahrer gekoppelt und je Fahrer höchstens ein Gerät. Die Fahrer-App erzeugt einmalig eine zufällige Gerätekennung (lokaler Speicher, kein Hardwaremerkmal) und sendet sie im Header `X-TMS-Device`. Beim Einlösen eines Codes speichert das Backend die Kopplung am Fahrer (`Driver.device`: Kennung, Gerätekennung, Geräteart, Zeitpunkt) und schreibt ihre Kennung in das Sitzungstoken. Die Bindung ist strikt: Ist das Gerät bereits mit einem anderen Fahrer oder der Fahrer bereits mit einem anderen Gerät gekoppelt, lehnt `POST auth/pair/redeem` mit 409 ab, und der Code bleibt einlösbar. Dasselbe Gerät kann sich mit demselben Fahrer erneut koppeln. Beim Abmelden in der Fahrer-App gibt das Gerät die Kopplung frei (`POST driver/device/release`, Grund *released*). Tokens gekoppelter Geräte gelten 7 Tage. Die Disposition kann ein Gerät entkoppeln (`POST drivers/{id}/device/unpair`, Recht `dispatch`, protokolliert; Grund *unpaired*). Jede Anfrage einer gekoppelten Fahrersitzung wird gegen die gespeicherte Kopplung geprüft; ist sie beendet, antwortet das Backend mit 401, Begründung und Header `X-TMS-Reason: device-unpaired`. Die Fahrer-App meldet sich dann ab, zeigt die Begründung und bietet die erneute Kopplung an (keine stille Demo-Anmeldung). Kennt eine neu angelegte Demo-Sandbox (Neustart des Servers) die Kopplung nicht, wird sie aus dem Token übernommen; beim Tageswechsel bleibt die Sandbox ohnehin erhalten (Abschnitt 5.3). Fahrersitzungen aus „Demo als Fahrer“ oder der Anmeldung mit Benutzerkonto sind nicht an ein Gerät gebunden.
- **Gerätestandort (Standortfreigabe):** Direkt nach der Kopplung fragt die Fahrer-App nach der Freigabe des Standorts für die Disposition (ausdrückliche Wahl, keine Vorauswahl; gespeichert im Gerätespeicher je Arbeitsbereich). Bei Freigabe sendet sie sofort, danach alle 30 s, bei Rückkehr in die App und auf Anfrage den Gerätestandort (`POST driver/location`, nur Fahrerrolle), auch ohne laufende Tour; während der Tourübertragung ruht dieser Kanal. Läuft eine Tour des Fahrers, wird die Position zusätzlich als Tourposition übernommen. Das Backend hält je Fahrergerät nur die letzte Position (Breite, Länge, Genauigkeit, Zeitpunkt) im Arbeitsspeicher (`DeviceRegistry`), nicht in der Datenhaltung. `POST drivers/{id}/location/request` (Recht `dispatch`, protokolliert, 409 ohne Kopplung) setzt eine Standortanfrage; die App fragt `GET driver/status` alle 10 s ab und antwortet bei erteilter Freigabe automatisch, sonst mit der Rückfrage *Einmal senden* bzw. *Immer teilen*. Die Anfrage verfällt nach 15 min oder mit der nächsten Position. Live-Karte und Fahrerdetails zeigen Position, Alter und Genauigkeit; gekoppelte Handys ohne laufende Tour erscheinen als eigene Marker.
- **Nachrichten:** `Message` (Fahrer, Tour, Absender `dispatch`\|`driver`, Verfasser, Text bis 1 000 Zeichen, Zeitpunkt, Lesezeitpunkt), je Fahrer höchstens 200 gespeichert; ohne Angabe wird die laufende bzw. nächste Tour zugeordnet. Die Zustellung erfolgt durch Abfrage (Fahrer-App 15 s, geöffneter Verlauf 5 s, Übersicht der Disposition 15 s); ein Push-Dienst wird nicht verwendet. `GET overview` und `GET drivers` enthalten je Fahrer `unread_messages`. Die Vorschau der Disposition in der Fahrer-App markiert keine Nachrichten als gelesen.
- **GPS-Diagnose:** Bei eingeschalteter Standortübertragung zeigt die Fahrer-App aufklappbar Berechtigung, sichere Verbindung (HTTPS), letzten Standort mit Genauigkeit, letzte erfolgreiche Übertragung, ausstehende Positionen sowie zuletzt aufgetretene GPS-Fehler und vom Server abgelehnte Meldungen (z. B. „Positionsmeldungen erst nach Tourstart“).
- **Navigation:** Übergabe an die Navigations-App des Geräts über Google-Maps-URLs (`dir_action=navigate`, Restroute mit höchstens 9 Zwischenzielen) bzw. `geo:`-URI unter Android. Es entstehen keine API-Kosten.
- **Verteilung der APK:** GitHub-Release `fahrer-app` (Vorabversion), Datei `tms-fahrer.apk` mit SHA-256-Prüfsumme; `versionCode` entspricht der Laufnummer des Workflows. `GET app/info` (öffentlich) liefert die Download-Adresse für die Installationsseite `/fahrer-app/installieren`.

### 7b Tätigkeitsprotokoll, Lenk- und Ruhezeiten

Je Fahrer wird ein Tätigkeitsprotokoll (`Driver.duty_log`, 35 Tage) mit den Tätigkeiten *Lenken*, *Arbeit*, *Bereitschaft*, *Pause* und *Ruhe* geführt. Einträge entstehen automatisch aus Tourereignissen (Tourstart → Arbeit, Abfahrt/Zustellung/Fehlversuch → Lenken, Ankunft → Arbeit, Tourende → Ruhe, Panne → Bereitschaft) oder manuell über die Tätigkeitstasten der Fahrer-App (`POST driver/duty`). In der Demo werden simulierte Einträge aus dem Simulationsverlauf erzeugt und als `simulated` gekennzeichnet. `duty.evaluate` (`backend/app/tms/duty.py`) prüft:

| Regel | Grenzwert | Grundlage |
|---|---|---|
| Lenkzeitblock | 4,5 h, danach 45 min Pause oder 15 + 30 min | VO (EG) 561/2006 Art. 7 |
| Tageslenkzeit | 9 h, zweimal je Woche 10 h | Art. 6 Abs. 1 |
| Wochen- und Doppelwochenlenkzeit | 56 h bzw. 90 h | Art. 6 Abs. 2 und 3 |
| Tägliche Ruhezeit | 11 h, höchstens dreimal 9 h, innerhalb von 24 h | Art. 8 Abs. 1 und 2 |
| Wöchentliche Ruhezeit | spätestens nach sechs 24-h-Zeiträumen (144 h) | Art. 8 Abs. 6 |
| Arbeitszeit ohne Pause | 6 h; Pause 30 min (> 6 h) bzw. 45 min (> 9 h) in Abschnitten ≥ 15 min | ArbZG § 4 |
| Tagesarbeitszeit | 10 h | ArbZG § 3 |
| Wochenarbeitszeit | 60 h | ArbZG § 21a Abs. 4 |

Maßgeblich für die tägliche und die wöchentliche Ruhezeit ist der rechtzeitige **Beginn**: Eine vor Fristablauf begonnene, noch andauernde Ruhezeit gilt nicht als Verstoß. In der Demo zählen Stillstände bei Panne und ungeplantem Halt als Bereitschaft.

Vereinfachungen: Als tägliche Ruhezeit zählt jeder zusammenhängende Ruhe- oder Pausenblock ≥ 9 h; die aufgeteilte Ruhezeit (3 h + 9 h, Art. 4 lit. g) und reduzierte wöchentliche Ruhezeiten werden nicht erkannt. Die Zeit vor Beginn des Protokolls gilt als Ruhe. Eine Tätigkeit ohne Folgeeintrag gilt nach 15 h als unbekannt. Bereitschaft zählt weder als Arbeit noch als Pause. Fährzeiten, Ausnahmen nach Art. 12 und Mehrfahrerbetrieb sind nicht abgebildet. GPS-Positionen fließen nicht in die Bewertung ein. Die Anzeige ist ein Planungs- und Erinnerungshilfsmittel, **kein rechtsverbindlicher Nachweis** **[rechtliche Prüfung erforderlich]**.

## 8. Schnittstellen

Alle Endpunkte liegen unter `/api/tms` und verlangen – außer `auth/config`, `auth/demo` und `auth/login` – ein Bearer-Token. Die vollständige, maschinenlesbare Beschreibung liefert FastAPI unter `/docs`.

| Bereich | Endpunkte (Auszug) | Recht |
|---|---|---|
| Anmeldung | `POST auth/demo`, `POST auth/login`, `POST auth/pair/redeem`, `GET auth/me`, `POST auth/password` | – |
| Gerätekopplung | `POST auth/pair`, `GET auth/pair/{code}` (Stand: offen, eingelöst, abgelaufen), `POST drivers/{id}/device/unpair`, `POST drivers/{id}/location/request` | `dispatch` |
| Nachrichten | `GET messages` (Übersicht je Fahrer), `GET messages/{driver_id}`, `POST messages`, `POST messages/read` | `dispatch` |
| Lesen | `GET overview`, `tours`, `tours/{id}`, `dispatch`, `orders`, `drivers`, `vehicles`, `customers`, `depots`, `incidents`, `proposals` | `read` |
| Prognose (in Tourzeile) | `forecast` (Quelle, Mehrstrecke, Tourende-Abweichung, Arbeits-, Lenk- und Einsatzzeit, Prüfungen, Pausen, Restroute, Mehrkosten); je Stopp `contact` und `notified_at`; je Fahrer `end_delay_minutes`, `duty_forecast` | `read` |
| Finanzen, Analytics | `GET finance`, `GET analytics?period=week\|month\|custom` | `finance` |
| Aufträge | `POST/PUT orders`, `POST orders/{id}/status`, `POST orders/import`, `GET/POST orders/{id}/notification` | `orders` |
| Disposition | `POST tours/preview`, `POST tours`, `PATCH tours/{id}`, `POST tours/{id}/orders\|release\|unrelease\|cancel\|resume\|reoptimize\|replacement`, `POST dispatch/auto-plan`, `POST proposals/{id}/accept\|reject` | `dispatch` |
| Stammdaten | `POST/PUT/DELETE customers`, `depots`, `vehicles`, `drivers`; Wartung, Abwesenheiten | `masterdata` bzw. `customers` |
| Control Tower | `POST incidents/{id}` (Status, Zuständigkeit, Notiz) | `incidents` |
| Simulation (nur Demo) | `POST sim` (Uhrsteuerung nur mit Simulationsuhr; `reset` immer), `POST demo/reset`, `POST sim/tours/{id}/scenario` | `simulation` |
| Fahrer-App | `GET driver/tours`, `POST driver/tours/{id}/start\|position\|positions\|activity\|incident`, `POST driver/tours/{id}/stops/{stop}/arrive\|complete\|fail`, `GET/POST driver/duty`, `GET/POST driver/messages`, `POST driver/messages/read`, `POST driver/device/release`, `GET driver/status`, `POST driver/location` (nur Fahrerrolle) | `driver_app` |
| App-Verteilung | `GET app/info` (öffentlich) | – |
| Verwaltung | `GET/PUT settings`, `GET/POST/PATCH users`, `GET audit` | `settings`, `users`, `audit` |

Rechte je Rolle: Administrator alle; Disponent alle außer Einstellungen, Benutzer und Protokoll; Controlling Lesen, Finanzen, Kunden und Protokoll; Lesezugriff nur Lesen; Fahrer nur Fahrer-App und nur eigene Touren. Jede Antwort enthält `meta` mit `source`, `simulated`, `day`, `now`, Uhrstatus und Routingverfahren. Der Next.js-Proxy leitet alle Methoden auf `tms/…` weiter, reicht den `Authorization`-Header durch und prüft den Pfad gegen ein Muster ohne `..`.

---

## 9. Sicherheit und Datenschutz

- API-Schlüssel bleiben im Backend (Secret Manager in Cloud Run, lokal `.env`, nicht versioniert).
- Die Demo verarbeitet ausschließlich fiktive Personen- und Unternehmensdaten.
- Betrieb: Passwörter werden mit scrypt (RFC 7914) gehasht; Sitzungstoken sind mit HMAC-SHA256 signiert (Schlüssel `TMS_SESSION_SECRET` im Secret Manager) und 12 h gültig. Das Erstpasswort des Administrators wird beim Deployment erzeugt und liegt nur im Secret Manager; es sollte nach der ersten Anmeldung geändert werden.
- Schreibende Aktionen werden mit Zeitpunkt, Benutzer, Rolle, Objekt und Änderung im Audit-Protokoll festgehalten.
- Standortdaten werden in der Fahrer-App nur auf ausdrückliche Wahl übertragen: als Gerätestandort nach erteilter Standortfreigabe (bei geöffneter App alle 30 s und auf Anfrage der Disposition, auch ohne Tour; nur die letzte Position, nur im Arbeitsspeicher) und als Tourposition nach *Tour starten* und *Einschalten* (alle 30 s). Die Freigabe ist in der App jederzeit widerrufbar. Ein Löschkonzept für Positionsdaten (Aufbewahrungsfrist) ist vor dem Produktiveinsatz festzulegen **[rechtliche Prüfung erforderlich]**.
- Kundenbenachrichtigungen sind Entwürfe; es findet kein automatischer Versand statt.
- Für den Produktivbetrieb mit Standortdaten von Beschäftigten sind eine Rechtsgrundlage nach Art. 6 DSGVO bzw. § 26 BDSG, eine Datenschutz-Folgenabschätzung nach Art. 35 DSGVO und ggf. eine Betriebsvereinbarung nach § 87 Abs. 1 Nr. 6 BetrVG zu prüfen **[rechtliche Prüfung erforderlich]**. Die Plattform behauptet keine Rechtskonformität.

---

## 10. Bekannte Grenzen

1. Fahrstrecken sind geschätzt (Luftlinie × Umwegfaktor); für das TMS gibt es keine Straßengeometrie und keine Verkehrslage.
2. In der Demo sind Positionen, Verspätungen und Ereignisse simuliert; im Betrieb stammen Positionen ausschließlich aus der Fahrer-App (keine Telematik-Anbindung).
3. Lenk- und Ruhezeiten beruhen auf Tätigkeitsangaben der Fahrer-App bzw. auf Schätzungen, nicht auf Fahrtenschreiberdaten; aufgeteilte tägliche Ruhezeit, reduzierte Wochenruhezeit und Ausnahmen sind nicht abgebildet (Abschnitt 7b). Sie sind kein Nachweis.
8. Die Fahrer-App wurde im Browser mit Geräteemulation geprüft, nicht auf allen Android-Herstellervarianten; Energiesparfunktionen können die Hintergrundübertragung beenden. Die Tourkarte verbindet Stopps als Luftlinie (Reihenfolge, keine Straßengeometrie).
4. Die Datenhaltung ist auf einen Prozess ausgelegt (Cloud Run mit höchstens einer Instanz). Für mehrere Instanzen ist eine transaktionale Datenbank erforderlich.
5. Das Kostenmodell kennt keine Gemeinkosten, keine Zuschläge und keine Wartezeitvergütung.
6. Nicht umgesetzt: API-Kostenmanagement (bewusst ausgenommen), Versand von Benachrichtigungen, PDF-Berichte, CO₂-Bilanzierung, englische Oberfläche, Anmeldung über einen Identitätsanbieter (OIDC).
9. Demo: Feiertage, Urlaubsplanung und Krankheit werden im Dienstplan nicht berücksichtigt (Ausnahme: der Frankfurter Springer ist im Urlaub); der Springer ist nicht in den Dienstplan eingebunden. Die Standzeit bei Pannen (75 min) und die Begrenzung der Verspätung auf 12 % der Tourdauer sind Modellannahmen. Der Dienstplan sichert die Ruhezeiten nur für die simulierten Touren; vom Disponenten zusätzlich angelegte Touren prüft die Tourbildung nicht gegen die Ruhezeiten des Fahrers. Die Einhaltung der Lenk- und Ruhezeiten ist damit nur innerhalb des Modells gezeigt **[rechtliche Prüfung erforderlich]**. Um Mitternacht übernimmt jede Sandbox die Touren des neuen Tages (Abschnitt 5.3). Die Gerätekennung ist an den lokalen Speicher gebunden; nach dem Löschen der App-Daten gilt das Handy als neues Gerät. Die Gerätebindung verhindert keine Anmeldung mit Benutzerkonto auf mehreren Geräten.
10. Die Neuberechnung ab GPS-Position beruht auf Luftlinie × Umwegfaktor und der planmäßigen Durchschnittsgeschwindigkeit, ohne Straßennetz und Verkehrslage. Die Mehrstrecke ist eine Untergrenze (Umweg über die aktuelle Position). Die Prognose der Tagesgrenzen betrachtet nur die jeweilige Tour. Die Kundenbenachrichtigung erstellt nur einen Textvorschlag und vermerkt den Versand; sie versendet nichts.
7. Adresssuche über Nominatim unterliegt dessen Nutzungsrichtlinie (höchstens 1 Anfrage je Sekunde, keine Massenabfragen); für größere Auftragsimporte sind Koordinaten mitzuliefern.

---

## 11. Literatur

- Verordnung (EG) Nr. 561/2006 über Lenk- und Ruhezeiten im Straßenverkehr, insbesondere Art. 6 und 7.
- Verordnung (EU) Nr. 165/2014 über Fahrtenschreiber im Straßenverkehr.
- DIN EN ISO 14083:2023 – Treibhausgase: Quantifizierung und Berichterstattung über Treibhausgasemissionen von Transportketten.
- Toth, P.; Vigo, D. (Hrsg.) (2014): *Vehicle Routing: Problems, Methods, and Applications*. 2. Aufl., SIAM.
- Voudouris, C.; Tsang, E. (1999): Guided local search and its application to the traveling salesman problem. *European Journal of Operational Research* 113(2), S. 469–499.
- Google OR-Tools: Routing Library, Dokumentation (developers.google.com/optimization).
- Gudehus, T. (2010): *Logistik. Grundlagen – Strategien – Anwendungen*. 4. Aufl., Springer.
