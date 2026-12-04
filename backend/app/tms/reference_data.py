"""Stammdaten für den Demomodus.

Städtekoordinaten: Stadtzentren (gerundet, öffentlich verfügbare Geodaten). Unternehmen,
Personen, Straßenadressen und Kennzeichen sind frei erfunden; Übereinstimmungen mit realen
Unternehmen oder Personen sind nicht beabsichtigt.
"""

from __future__ import annotations

# Depot-ID -> (Name, Stadt, Breite, Länge, Kennzeichen-Präfix)
DEPOTS: dict[str, tuple[str, str, float, float, str]] = {
    "D-KOE": ("Depot Köln-Eifeltor", "Köln", 50.9050, 6.9380, "K"),
    "D-FRA": ("Depot Frankfurt-Osthafen", "Frankfurt am Main", 50.1100, 8.7300, "F"),
    "D-LEJ": ("Depot Leipzig-Nord", "Leipzig", 51.3900, 12.3800, "L"),
    "D-STR": ("Depot Stuttgart-Hafen", "Stuttgart", 48.7800, 9.2400, "S"),
    "D-HAJ": ("Depot Hannover-Lahe", "Hannover", 52.4100, 9.8100, "H"),
}

# Liefergebiete je Depot: (Stadt, Breite, Länge)
REGIONS: dict[str, list[tuple[str, float, float]]] = {
    "D-KOE": [
        ("Düsseldorf", 51.2277, 6.7735),
        ("Bonn", 50.7374, 7.0982),
        ("Aachen", 50.7753, 6.0839),
        ("Essen", 51.4556, 7.0116),
        ("Dortmund", 51.5136, 7.4653),
        ("Wuppertal", 51.2562, 7.1508),
        ("Leverkusen", 51.0459, 7.0192),
        ("Mönchengladbach", 51.1805, 6.4428),
        ("Duisburg", 51.4344, 6.7623),
        ("Siegen", 50.8748, 8.0243),
    ],
    "D-FRA": [
        ("Mainz", 49.9929, 8.2473),
        ("Wiesbaden", 50.0782, 8.2398),
        ("Darmstadt", 49.8728, 8.6512),
        ("Offenbach am Main", 50.0956, 8.7761),
        ("Hanau", 50.1264, 8.9283),
        ("Gießen", 50.5841, 8.6784),
        ("Aschaffenburg", 49.9807, 9.1356),
        ("Würzburg", 49.7913, 9.9534),
        ("Mannheim", 49.4875, 8.4660),
        ("Fulda", 50.5558, 9.6808),
    ],
    "D-LEJ": [
        ("Halle (Saale)", 51.4969, 11.9688),
        ("Dresden", 51.0504, 13.7373),
        ("Chemnitz", 50.8278, 12.9214),
        ("Zwickau", 50.7189, 12.4964),
        ("Dessau-Roßlau", 51.8380, 12.2460),
        ("Magdeburg", 52.1205, 11.6276),
        ("Erfurt", 50.9848, 11.0299),
        ("Jena", 50.9271, 11.5892),
        ("Gera", 50.8805, 12.0833),
        ("Lutherstadt Wittenberg", 51.8664, 12.6484),
    ],
    "D-STR": [
        ("Heilbronn", 49.1427, 9.2109),
        ("Esslingen am Neckar", 48.7406, 9.3108),
        ("Reutlingen", 48.4914, 9.2043),
        ("Tübingen", 48.5216, 9.0576),
        ("Ulm", 48.4011, 9.9876),
        ("Pforzheim", 48.8922, 8.6946),
        ("Karlsruhe", 49.0069, 8.4037),
        ("Ludwigsburg", 48.8975, 9.1916),
        ("Göppingen", 48.7031, 9.6526),
        ("Sindelfingen", 48.7133, 9.0028),
    ],
    "D-HAJ": [
        ("Braunschweig", 52.2689, 10.5268),
        ("Wolfsburg", 52.4227, 10.7865),
        ("Hildesheim", 52.1508, 9.9511),
        ("Celle", 52.6226, 10.0805),
        ("Bielefeld", 52.0302, 8.5325),
        ("Osnabrück", 52.2799, 8.0472),
        ("Göttingen", 51.5413, 9.9158),
        ("Salzgitter", 52.1508, 10.3593),
        ("Minden", 52.2894, 8.9170),
        ("Peine", 52.3203, 10.2336),
    ],
}

# Fiktive Kunden: (Name, Segment, Depot)
CUSTOMERS: list[tuple[str, str, str]] = [
    ("Rheinbogen Komponenten GmbH", "Automotive Tier 1", "D-KOE"),
    ("Ruhrkamp Metallbau KG", "Metallverarbeitung", "D-KOE"),
    ("Eifelgrund Gussteile GmbH", "Automotive Tier 2", "D-KOE"),
    ("Mainquell Automotive AG", "Automotive OEM", "D-FRA"),
    ("Taunusfeld Batteriesysteme GmbH", "E-Mobilität", "D-FRA"),
    ("Elbaue Fahrzeugteile GmbH", "Automotive Tier 1", "D-LEJ"),
    ("Saaleck Elektronik GmbH", "Elektronik", "D-LEJ"),
    ("Muldental Werkstoffe GmbH", "Chemie/Kunststoffe", "D-LEJ"),
    ("Neckarblick Präzision GmbH", "Automotive Tier 2", "D-STR"),
    ("Albtrauf Antriebe GmbH", "Maschinenbau", "D-STR"),
    ("Leinebrück Kunststoff GmbH", "Automotive Tier 2", "D-HAJ"),
    ("Weserhorn Interieur GmbH", "Automotive Tier 1", "D-HAJ"),
    ("Bergland Kabelsysteme GmbH", "Automotive Tier 2", "D-KOE"),
    ("Wetterau Sitzsysteme GmbH", "Automotive Tier 1", "D-FRA"),
]

# Überschaubarer Demobetrieb: zwei Depots mit je fünf Fahrern
DEMO_DEPOTS = ("D-KOE", "D-FRA")

STREETS = [
    "Industriestraße",
    "Gewerbering",
    "Am Güterbahnhof",
    "Hafenstraße",
    "Robert-Bosch-Straße",
    "Carl-Benz-Straße",
    "Werkstraße",
    "Im Gewerbepark",
    "Siemensstraße",
    "Logistikallee",
]

FIRST_NAMES = [
    "Andreas", "Birgit", "Christian", "Daniela", "Emre", "Frank", "Gabriele", "Hakan",
    "Ingo", "Jana", "Kai", "Lena", "Marek", "Nadine", "Oliver", "Petra", "Ralf", "Sabine",
    "Tobias", "Ulrike", "Viktor", "Wiebke", "Yusuf", "Zoran", "Anja", "Bernd", "Cem",
    "Dirk", "Elena", "Florian",
]  # fmt: skip
LAST_NAMES = [
    "Albers", "Brandt", "Celik", "Dietrich", "Engel", "Fischer", "Görlitz", "Hartmann",
    "Ivanov", "Jansen", "Kowalski", "Lorenz", "Möller", "Nowak", "Ostermann", "Peters",
    "Quandt", "Reuter", "Schulte", "Thiel", "Unger", "Vogt", "Wagner", "Yilmaz", "Zimmer",
    "Arnold", "Böhm", "Claassen", "Dreyer", "Eckert",
]  # fmt: skip

REQUIREMENTS = ["Hebebühne", "ADR (Gefahrgut)", "Temperaturgeführt", "Seitenbeladung"]


def all_places() -> list[tuple[str, float, float]]:
    places = [(d[1], d[2], d[3]) for d in DEPOTS.values()]
    for cities in REGIONS.values():
        places.extend(cities)
    return places
