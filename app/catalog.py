# Initial venue candidates; operators must verify price and booking availability.
VENUES = [
    ("J’PAN", "Мясницкая, 22с1", "north", 2, "Ужин"),
    ("J’PAN", "Пятницкая, 6/1", "south", 2, "Ужин"),
    ("Му-Му", "Малый Гнездниковский переулок, 9с7", "west", 1, "Ужин"),
    ("Кофемания", "Тверская, 26", "west", 2, "Ужин"),
    ("Cream Soda", "Мясницкая, 15", "north", 1, "Ужин"),
    ("Beluga", "Моховая, 15/1с1", "west", 3, "Ужин"),
    ("Убежище", "Архангельский переулок, 7с1", "north", 1, "Настольные игры"),
    ("Гнездо", "Лялин переулок, 8с2", "north", 1, "Настольные игры"),
    ("FFA House", "Краснопролетарская, 8с1", "west", 1, "Настольные игры"),
    ("Убежище", "Архангельский переулок, 7с1", "north", 1, "TTRPG"),
    ("FFA House", "Краснопролетарская, 8с1", "west", 1, "Совместные хобби"),
]


def seed_venues(c):
    if c.execute("SELECT 1 FROM venues LIMIT 1").fetchone():
        return
    for v in VENUES:
        c.execute(
            "INSERT INTO venues(name,address,district,budget,activity) VALUES (%s,%s,%s,%s,%s)",
            v,
        )
