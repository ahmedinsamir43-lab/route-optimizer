# TMS Fahrer – Android-App

Android-Hülle (Capacitor 8) für die Fahrer-App der Webapp. Die Oberfläche wird von der
bereitgestellten Webapp geladen (`<Adresse>/fahrer-app`); Änderungen an der Webapp erreichen
die App daher ohne neue APK. Die App ergänzt, was ein Browser nicht kann:

- **Standortübertragung im Hintergrund** über einen Android-Vordergrunddienst mit dauerhafter
  Benachrichtigung (Plugin `@capacitor-community/background-geolocation`, MIT). Übertragen wird
  nur während einer laufenden Tour und nur nach Wahl des Fahrers („GPS (Hintergrund)“).
- Eigenes Symbol, Vollbild, Zurück-Taste (Plugin `@capacitor/app`), Offline-Hinweis.

## APK erhalten

**Für Fahrer:** In der Disposition unter *Fahrer → Fahrergerät koppeln → 1 · App installieren*
den QR-Code mit dem Handy scannen oder direkt `<Webapp>/fahrer-app/installieren` öffnen und
**App herunterladen (APK)** wählen.

**Build und Veröffentlichung:** GitHub Actions (Workflow **Android-App**,
`.github/workflows/android.yml`) baut die APK bei jeder Änderung unter `android-app/` oder
manuell über *Actions → Android-App → Run workflow*. Jeder Lauf legt das Artefakt
`tms-fahrer-apk` ab (30 Tage). Läufe auf `main` – oder manuelle Läufe mit der Option *publish* –
ersetzen zusätzlich die Datei `tms-fahrer.apk` (mit `.sha256`) im Release **`fahrer-app`**:

`https://github.com/<owner>/<repo>/releases/download/fahrer-app/tms-fahrer.apk`

Diese Adresse bleibt bei neuen Versionen gleich; das Backend gibt sie über `GET /api/tms/app/info`
an die Installationsseite weiter (abweichende Adresse: Umgebungsvariable `TMS_ANDROID_APK_URL`).
`versionCode` ist die Laufnummer des Workflows, `versionName` `1.<Laufnummer>`.

Installation auf dem Handy: APK öffnen und „Installation aus unbekannten Quellen“ für den
Browser bzw. Dateimanager erlauben. Die APK ist mit einem Debug-Schlüssel signiert und für die
direkte Weitergabe gedacht, nicht für den Play Store.

**Signaturschlüssel:** Android installiert ein Update nur, wenn es mit demselben Schlüssel
signiert ist. Der Workflow nimmt den Schlüssel aus dem Secret `ANDROID_DEBUG_KEYSTORE_B64`
(Base64 einer `debug.keystore`), sonst aus dem Actions-Cache (`android-debug-keystore-v1`). Der
Cache kann nach längerer Inaktivität verfallen; dann entsteht ein neuer Schlüssel und die App
muss vor dem Update deinstalliert werden. Für dauerhaft gleiche Signatur das Secret setzen
(*Settings → Secrets and variables → Actions*). Der SHA-256-Fingerabdruck des verwendeten
Schlüssels steht im Protokoll jedes Laufs.

## Nutzung

1. Disposition (Browser): *Fahrer → Fahrergerät koppeln* → Fahrer wählen → **Code erzeugen**.
2. App: sechsstelligen Code unter „Mit der Disposition koppeln“ eingeben (10 min gültig, einmalig).
3. Tour öffnen → *Tour starten* → *Abfahrt vom Depot* → je Stopp *Angekommen* und *Zugestellt*.
4. Standortübertragung: **GPS (Hintergrund)**; Android fragt nach Standort- und
   Benachrichtigungsberechtigung.

In der Demo arbeitet das gekoppelte Gerät in derselben Sandbox wie die Disposition; im Betrieb
wird für den Fahrer bei Bedarf ein Gerätekonto angelegt.

## Lokal bauen (Android Studio bzw. Android SDK 36, JDK 21)

```bash
npm ci
TMS_APP_URL=https://<ihre-webapp> npm run build:debug
```

APK: `android/app/build/outputs/apk/debug/app-debug.apk`.

## Grenzen

- Ohne Verbindung startet die App mit den zuletzt geladenen Touren; Rückmeldungen und Positionen
  werden gepuffert und nachgesendet. Beim allerersten Start ist eine Verbindung nötig (sonst
  Hinweisseite, die sich bei wiederhergestellter Verbindung selbst neu lädt).
- Hersteller-Energiesparfunktionen können den Hintergrunddienst beenden; ggf. die
  Akku-Optimierung für „TMS Fahrer“ deaktivieren.
- Eine Veröffentlichung im Play Store erfordert ein Entwicklerkonto (einmalige Gebühr) und eine
  Release-Signatur; sie ist nicht Teil dieses Projekts.
