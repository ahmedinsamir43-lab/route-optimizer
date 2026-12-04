# Umsetzungsplan – Intelligent Transport & Fleet Management System

Stand: Dezember 2026, Branch `feature/tms-phase-1`. Ausgangspunkt ist der Checkpoint `checkpoint/pre-tms` (Commit `ba9c5bc`), der den Routenoptimierer vor Beginn der TMS-Erweiterung sichert.

---

## 1. Analyse des Bestands

### 1.1 Vorhandene Funktionen (bleiben vollständig erhalten)

| Bereich | Umsetzung | Wiederverwendung im TMS |
|---|---|---|
| Reihenfolgeoptimierung (offene und geschlossene Touren) | `app/optimizer.py`, OR-Tools mit Guided Local Search | ja, unverändert (`solve_open_tsp`) |
| Zielfunktionen Zeit, Strecke, Gesamtkosten, gewichtet | `app/costs.py` | ja (`arc_cost_matrix`) |
| Harte Zeitfenster, Standzeiten, Schichtbeginn, zeitabhängige Fahrzeiten | `app/timeplan.py` | ja (`simulate`, `TimeConfig`, `Window`) |
| Lenkzeitunterbrechung nach Art. 7 VO (EG) Nr. 561/2006 | `app/timeplan.py` | ja |
| Kennwerte eines Plans | `app/planning.py` | ja (`summarize_schedule`) |
| Google Routes (Matrix, Route, Geokodierung) mit Kontingentsteuerung | `app/google_routes.py`, `app/usage.py` | nur im Modul „Tourenplanung“ |
| Zugriffsschutz, Notabschaltung | `app/security.py` | unverändert |
| Oberfläche Optimierer (Formular, Karte, Ergebnis, Kostenlos-Modus) | `frontend/src/components/Dashboard.tsx` u. a. | eingebettet unter `/tourenplanung` |
| Tests | 61 Backend-Tests vor Beginn | vollständig grün, ergänzt um 17 TMS-Tests |

### 1.2 Lücken gegenüber dem Projektauftrag

- Kein Domänenmodell für Aufträge, Fahrer, Fahrzeuge, Kunden und Touren über einen Tag hinaus.
- Keine Ist-Daten (Positionen, Verspätungen, Ereignisse) und keine Kennzahlen.
- Keine Plattformnavigation; die Anwendung bestand aus einer einzelnen Seite.
- Keine Persistenz, keine Rollen, keine Schreiboperationen auf Touren.

### 1.3 Integrationsentscheidungen

1. **Backend:** neues Paket `app/tms/` neben dem Bestand; der Optimierer wird über einen Adapter (`tms/planning.py`) genutzt.
2. **Frontend:** Routengruppe `(platform)` mit gemeinsamem Layout. Der bestehende Optimierer zieht unverändert nach `/tourenplanung` um und erhält eine optionale Vorbelegung aus dem Dashboard.
3. **Daten:** Phase 1 nutzt einen deterministischen Demodatengenerator im Speicher. Ab Phase 2 kommt ein Repository-Interface mit Datenbank hinzu; die API arbeitet bereits nur gegen `Runtime.snapshot()`.
4. **Kosten:** Das TMS schätzt Fahrstrecken ohne externen Anbieter. Google wird nur bei ausdrücklicher Nutzeraktion im Optimierer aufgerufen.

### 1.4 Risiken

| Risiko | Auswirkung | Gegenmaßnahme |
|---|---|---|
| Rechenzeit der Demodaten (≈ 400 Touren mit OR-Tools) | langsamer Erstaufruf | kurze Zeitlimits je Tour, Vorwärmen beim Start (`TMS_PREWARM`) |
| Unrealistische Kennzahlen aus Zufallsdaten | Glaubwürdigkeit | kalibrierte Szenarioverteilung; Plausibilitätstests (Termintreue, Auslastung, Kostenquote) |
| Verwechslung von Demo- und Echtdaten | Fehlentscheidungen | `meta.source`, Kennzeichnung in jeder Ansicht, keine Persistenz |
| Unbeabsichtigte Google-Kosten | Kosten | keine automatische Berechnung, bestehende Kontingentsperre |
| Datenschutz bei echten Standortdaten | rechtlich | Phase 6: Rollen, Protokollierung, Löschfristen; rechtliche Prüfung vor Produktivbetrieb |
| Cloud-Run-Instanzen ohne gemeinsamen Zustand | abweichende Simulationszeit je Instanz | deterministische Daten; ab Phase 2 Datenbank und zentrale Uhr |

---

## 2. Phasen

### Phase 1 – Plattformgerüst und Disponenten-Dashboard ✅ (dieser Branch)

**Umfang**

- Backend `app/tms/`: Domänenmodell, Konfiguration, Demodaten, Live-Auswertung, Kennzahlen, Finanzen, Ereignisse, REST-API.
- Plattform-Layout: einklappbare Sidebar mit 12 Modulen; Topbar mit globaler Suche, Ereigniszentrale, Simulationsuhr, Systemstatus, Hell-/Dunkelmodus, Profil und „Neuer Auftrag“.
- Dashboard:
  - 13 konfigurierbare Kennzahlen mit Detaildialog (Formel, Datenbasis, 14-Tage-Verlauf).
  - Live-Karte mit Filtern und Auto-Zentrierung.
  - Ereignisse und Schnellzugriffe.
  - Tourentabelle mit Filter, Sortierung, Suche, Auswahl und CSV-Export.
  - Tourdetail mit Stopps, Kostenvergleich und Historie.
  - Fahrerübersicht und Finanzen nach Zeitraum.
- Übergabe einer Tour an den bestehenden Optimierer.
- Live-Karte als eigenes Modul; Platzhalterseiten mit geplantem Funktionsumfang.
- Designsystem: Dunkel als Standard, Hell optional, Inter, Lucide, semantische Farbtoken, deutsche Texte im Katalog `i18n/de.ts`.

**Abnahmekriterien (erfüllt)**

- Alle bestehenden Tests grün, 17 neue TMS-Tests grün (insgesamt 78).
- `ruff`, `eslint`, `tsc`, `next build` fehlerfrei.
- Kennzahlen konsistent mit den Daten (Test `test_kpis_are_consistent_with_data`).
- Jede Schaltfläche ist funktionsfähig oder mit „Phase n“ gekennzeichnet.
- Lade-, Leer- und Fehlerzustände in allen Datenbereichen.
- Keine horizontale Seitenverschiebung bei 390 px Breite.

### Phase 2 – Stammdaten, Aufträge, Persistenz

- Repository-Interface und SQLite/PostgreSQL (SQLAlchemy, Alembic). Demodaten als getrennter Mandant oder getrenntes Schema.
- **Auftragsmanagement:** Liste, Anlage, Bearbeitung und Statuswechsel über `check_transition`; Import per CSV.
- **Disposition:** Gantt-Ansicht je Fahrzeug und Tag; manuelle Zuordnung von Aufträgen zu Touren mit Kapazitäts- und Führerscheinprüfung.
- **Fahrer:** Stammdaten, Qualifikationen, Abwesenheiten.
- **Fuhrpark:** Fahrzeuge, Kapazitäten, Kostensätze, Wartungstermine.
- Schreibende Endpunkte mit optimistischer Sperre (`Tour.version`).

### Phase 3 – Simulator und Fahrer-Backend

- Bedienelemente der Simulationsuhr (Start, Pause, Geschwindigkeit 1×–120×, Zurücksetzen, Zeitsprung).
- Szenario-Injektion (Stau, Ausfall, Signalverlust) für Schulung und Vorführung.
- Fahrer-App-Backend: Statusmeldungen, Zustellnachweis, Positionsmeldungen (Ingest-Endpunkt, Validierung, Ratenbegrenzung).
- GPS-Simulator, der dieselbe Ingest-Schnittstelle bespielt wie echte Telematik.

### Phase 4 – Control Tower und dynamische Neuoptimierung

- Ereignisliste mit Bearbeitungsstatus (offen, in Bearbeitung, erledigt) und Zuständigkeit.
- Neuoptimierung offener Stopps einer Tour über den bestehenden Optimierer; Ergebnis als Vorschlag (neue Tourversion) mit Vergleich und **Bestätigung durch den Disponenten**.
- Tourübergreifende Umplanung (VRP mit mehreren Fahrzeugen über OR-Tools-Routing mit Kapazitäts- und Zeitfensterdimensionen).
- Kundenbenachrichtigung als Entwurf (Versand erst nach Freigabe).

### Phase 5 – Analytics, Kunden und Finanzen, API-Kostenmanagement

- Auswertungen über frei wählbare Zeiträume (Termintreue, Kosten je km und Auftrag, Auslastung, Leerkilometer, CO₂ nach DIN EN ISO 14083).
- Kunden- und Tourendeckungsbeiträge, Preisliste, Gutschriften.
- API-Kostenmanagement: Anzeige der vorhandenen Kontingentzählung (`app/usage.py`), Budgets, Warnschwellen, Protokoll je Aufruf.
- Exporte (CSV, PDF-Bericht).

### Phase 6 – Sicherheit, Rollen, Einstellungen, Internationalisierung

- Anmeldung (OIDC), Rollen und Rechte (Disponent, Fahrer, Administrator, Controlling, Lesezugriff).
- Protokollierung von Änderungen (Audit-Log), Löschkonzept für Positionsdaten.
- Einstellungen: Kostensätze, Zielwerte, Schwellenwerte (heute `TmsConfig`), Kartenanbieter.
- Englische Oberfläche (`i18n/en.ts`) und Sprachumschaltung.

---

## 3. Querschnittsregeln für alle Phasen

1. Nach jeder Phase: Backend-Tests, `ruff`, `eslint`, `tsc`, `next build` und visuelle Prüfung (Desktop, Mobil, Hell/Dunkel).
2. Keine kostenpflichtigen Dienste oder API-Aufrufe ohne Freigabe.
3. Simulierte Daten sind gekennzeichnet; Demo- und Produktivdaten sind technisch getrennt.
4. Operative Änderungen werden durch den Disponenten bestätigt.
5. Entscheidungen und Grenzen werden in `ARCHITECTURE.md` dokumentiert.

---

## 4. Lokaler Test von Phase 1

```bash
cd backend && uvicorn main:app --reload --port 8000
```

```bash
cd frontend && npm run dev
```

Danach `http://localhost:3000` öffnen. Ohne Google-Schlüssel funktionieren Dashboard und Live-Karte vollständig. Der Optimierer benötigt den Schlüssel erst bei „Route optimieren“.
