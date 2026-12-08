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

### Phase 1 – Plattformgerüst und Disponenten-Dashboard ✅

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

### Phasen 2–6 – umgesetzt ✅ (Branch `feature/tms-phases-2-6`)

Die Phasen 2 bis 6 sind gemeinsam umgesetzt. Ausgenommen ist auf Wunsch des Auftraggebers das **API-Kostenmanagement**; das Modul bleibt als gekennzeichneter Platzhalter („geplant“) in der Navigation. Die Demo ist bewusst überschaubar: zunächst **2 Depots, 10 Fahrer und 12 Fahrzeuge**; auf Wunsch des Auftraggebers (rund um die Uhr mindestens drei Fahrer unterwegs, „gerne auch mehr“) erweitert auf **14 Fahrzeuge und 20 Fahrer** im rollierenden Dienstplan mit Ruhetagen (ARCHITECTURE, Abschnitt 5.3).

| Phase | Umgesetzt | Abweichung vom ursprünglichen Plan (Begründung) |
|---|---|---|
| 2 – Stammdaten, Aufträge, Persistenz | Auftragsmanagement (Anlage, Bearbeitung, Freigabe, Storno mit Grund, Reaktivierung, CSV-Import mit Prüflauf und Vorlage, CSV-Export); Disposition mit Gantt je Fahrzeug bzw. Fahrer, Schichten, Sperrzeiten, „Tour bilden“ mit Restriktionsprüfung und Live-Vorschau, Aufträge zu laufenden Touren hinzufügen bzw. entfernen; Fahrer (Stammdaten, Qualifikationen, Abwesenheiten); Fuhrpark (Fahrzeuge, Kapazitäten, Kostensätze, Wartung) | Persistenz über austauschbare Speicher (`TMS_LIVE_STORE` = JSON-Datei, Cloud Firestore, Arbeitsspeicher) statt SQL: Firestore ist im Projekt bereits vorhanden und im kostenlosen Kontingent nutzbar; ein SQL-Dienst (Cloud SQL) verursacht laufende Kosten. Konkurrierende Änderungen werden über eine Revisionsnummer je Tour (`rev`) erkannt. |
| 3 – Simulator und Fahrer-Backend | Simulationsuhr (Start/Pause, Tempo 1×/5×/15×/60×, Zeitsprung, Zurücksetzen); Szenario-Injektion (Stau, ungeplanter Halt, Abweichung, Signalverlust, Panne, Aufheben); Fahrer-App (`/fahrer-app`, mobil): Tourstart, Depotabfahrt, Ankunft, Zustellung mit Empfängername, Nichtzustellung mit Grund, Tätigkeit, Problemmeldung, Standortübertragung per Geräte-GPS oder GPS-Simulator | Positionsmeldungen nutzen dieselbe Schnittstelle für Gerät und Simulator; simulierte Positionen tragen `source = "simulator"`. |
| 4 – Control Tower und Neuoptimierung | Vorfälle mit Status (offen, in Bearbeitung, erledigt), Zuständigkeit, Notizen und Empfehlungen; Neuoptimierung offener Stopps, Ersatzfahrzeug und VRP-Tagesplanung je Depot als **Vorschlag** mit Vorher-Nachher-Vergleich; Wirksamkeit erst nach Übernahme durch den Disponenten (Gültigkeit 15 min); Kundenbenachrichtigung als Entwurf | Kein Versand von E-Mails oder SMS: Entwürfe werden kopiert und als „versendet“ markiert, da ein Versanddienst kostenpflichtig wäre und eine Einwilligung der Empfänger voraussetzt. |
| 5 – Analytics, Kunden und Finanzen | Zeitraum Woche/Monat/frei; Kennzahlen, Kosten und Erlös je Tag (Diagramm mit Tabellenansicht), Termintreue mit Zielwert, Vergleich nach Depot, Fahrer, Fahrzeugtyp und Kunde, Verspätungsliste, CSV-Export; Kunden mit Lieferstellen und Preisliste, Finanzübersicht je Kunde | API-Kostenmanagement nicht umgesetzt (Auftrag). PDF-Bericht nicht umgesetzt; CSV deckt den Export ab. CO₂-Bilanz nach DIN EN ISO 14083 nicht umgesetzt (erfordert belastbare Emissionsfaktoren). |
| 6 – Sicherheit, Rollen, Einstellungen | Anmeldung (Demo ohne Passwort, Betrieb mit E-Mail und Passwort), Rollen Administrator, Disponent, Controlling, Fahrer, Lesezugriff mit Rechten je Endpunkt; Audit-Protokoll mit CSV-Export; Einstellungen (Parameter, Fahrzeugtypen, Depots, Benutzer); Passwortänderung | Anmeldung mit eigenem Benutzerkonto (scrypt-Passworthash nach RFC 7914, HMAC-signierte Sitzungstoken) statt OIDC, da kein Identitätsanbieter vorgegeben ist; OIDC bleibt als Erweiterung möglich. Englische Oberfläche nicht umgesetzt. |

**Ergänzung Fahrergeräte:** Kopplung per sechsstelligem Code bzw. QR-Code (Demo: gemeinsame Sandbox von Disposition und Fahrergerät), Android-App mit Hintergrund-GPS (`android-app/`, Build über GitHub Actions, Verteilung über das Release `fahrer-app` und QR-Code zur Installationsseite), installierbare PWA. Fahrer-App mit Tourkarte, Navigationsübergabe, Offline-Puffer für Rückmeldungen und Positionen sowie Tätigkeitsprotokoll mit Lenk- und Ruhezeitanzeige (VO (EG) 561/2006, ArbZG; vereinfacht, kein Nachweis).

**Abnahme (erfüllt):** 128 Backend-Tests, `ruff`, `prettier --check`, `eslint`, `tsc`, `next build` fehlerfrei; End-to-End-Durchlauf im Browser (Demo-Anmeldung, alle Module, Auftragsanlage, Auto-Planung mit Übernahme, Control Tower, Fahrer-App bis zur Zustellung) ohne Anwendungsfehler.

---

## 3. Querschnittsregeln für alle Phasen

1. Nach jeder Phase: Backend-Tests, `ruff`, `eslint`, `tsc`, `next build` und visuelle Prüfung (Desktop, Mobil, Hell/Dunkel).
2. Keine kostenpflichtigen Dienste oder API-Aufrufe ohne Freigabe.
3. Simulierte Daten sind gekennzeichnet; Demo- und Produktivdaten sind technisch getrennt.
4. Operative Änderungen werden durch den Disponenten bestätigt.
5. Entscheidungen und Grenzen werden in `ARCHITECTURE.md` dokumentiert.

---

## 4. Lokaler Test

```bash
cd backend && uvicorn main:app --reload --port 8000
```

```bash
cd frontend && npm run dev
```

Danach `http://localhost:3000` öffnen; die Anmeldeseite bietet „Demo starten“ (Rollenwahl) und die Anmeldung für den Betrieb. Für den Betriebsbereich lokal vorab `TMS_ADMIN_EMAIL` und `TMS_ADMIN_PASSWORD` setzen; die Daten liegen dann in `backend/data/tms-live.json` (nicht versioniert). Ohne Google-Schlüssel funktionieren alle TMS-Module vollständig. Der Optimierer benötigt den Schlüssel erst bei „Route optimieren“.
