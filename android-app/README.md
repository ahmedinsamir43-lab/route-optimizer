# TMS Fahrer – Android-App

Android-Hülle (Capacitor 8) für die Fahrer-App der Webapp. Die Oberfläche wird von der
bereitgestellten Webapp geladen (`<Adresse>/fahrer-app`); Änderungen an der Webapp erreichen
die App daher ohne neue APK. Die App ergänzt, was ein Browser nicht kann:

- **Standortübertragung im Hintergrund** über einen Android-Vordergrunddienst mit dauerhafter
  Benachrichtigung (Plugin `@capacitor-community/background-geolocation`, MIT). Übertragen wird
  nur während einer laufenden Tour und nur nach Wahl des Fahrers („GPS (Hintergrund)“).
- Eigenes Symbol, Vollbild, Zurück-Taste (Plugin `@capacitor/app`), Offline-Hinweis.

## APK erhalten

Die APK baut GitHub Actions (Workflow **Android-App**, `.github/workflows/android.yml`) bei jeder
Änderung unter `android-app/` oder manuell über *Actions → Android-App → Run workflow*. Ergebnis:
Artefakt `tms-fahrer-apk` (ZIP mit `app-debug.apk`) am jeweiligen Lauf, 30 Tage verfügbar.

Installation auf dem Handy: APK öffnen und „Installation aus unbekannten Quellen“ für den
Browser bzw. Dateimanager erlauben. Die APK ist mit einem Debug-Schlüssel signiert und für die
direkte Weitergabe gedacht, nicht für den Play Store.

Ohne das optionale Secret `ANDROID_DEBUG_KEYSTORE_B64` erzeugt jeder Lauf einen neuen Schlüssel;
eine neue Version muss dann vor der Installation die alte ersetzen (deinstallieren). Mit Secret
(Base64 einer `debug.keystore`) bleibt die Signatur gleich.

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

- Ohne Internetverbindung ist die App nicht nutzbar (Hinweisseite mit „Erneut versuchen“).
- Hersteller-Energiesparfunktionen können den Hintergrunddienst beenden; ggf. die
  Akku-Optimierung für „TMS Fahrer“ deaktivieren.
- Eine Veröffentlichung im Play Store erfordert ein Entwicklerkonto (einmalige Gebühr) und eine
  Release-Signatur; sie ist nicht Teil dieses Projekts.
