"""Transport-Management-System (TMS): Domänenmodell, Demodaten, Live-Auswertung, Kennzahlen.

Das Paket baut auf dem bestehenden Optimierungskern auf (``app.optimizer``, ``app.costs``,
``app.timeplan``) und dupliziert keine Berechnungslogik. Schichten:

- ``domain``      Datenmodell (Pydantic) und zulässige Statusübergänge
- ``config``      zentrale, überschreibbare Kostensätze und Zielwerte
- ``planning``    Tourenplanung über den bestehenden Optimierer (Reihenfolge, Zeitplan, Kosten)
- ``demo``        deterministischer Demodatensatz (getrennt von Produktivdaten)
- ``live``        Ist-Zustand einer Tour zu einem Zeitpunkt (Position, ETA, Verspätung)
- ``kpi``/``finance``/``alerts``  abgeleitete Kennzahlen und Ereignisse
- ``runtime``     Simulationsuhr und Datenquelle
- ``api``         REST-Schnittstellen unter /api/tms
"""
