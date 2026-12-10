import argparse
from datetime import date

from argon2 import PasswordHasher

from app.catalog import VENUES
from app.db import db, init
from app.service import run, weekly


# Deterministic fictional profiles, with compatible ages and shared interests.
PROFILES = [
    ("Анна", 2002, 4, 12, ["Кино", "Музыка", "Книги", "Фотография"]),
    ("Александр", 2001, 8, 24, ["Кино", "Музыка", "IT", "Настолки"]),
    ("Мария", 2003, 2, 17, ["Кино", "Книги", "Искусство", "Театр"]),
    ("Дмитрий", 2002, 11, 5, ["Кино", "Музыка", "Настолки", "TTRPG"]),
    ("София", 2001, 6, 9, ["Кино", "Книги", "Кофе", "Путешествия"]),
    ("Михаил", 2003, 9, 21, ["Кино", "Музыка", "Наука", "Шахматы"]),
    ("Екатерина", 2002, 3, 15, ["Кино", "Музыка", "Танцы", "Рисование"]),
    ("Артём", 2001, 12, 3, ["Кино", "Музыка", "Гитара", "Игры"]),
    ("Полина", 2003, 7, 28, ["Кино", "Книги", "Коты", "Дизайн"]),
    ("Илья", 2002, 10, 11, ["Кино", "Книги", "Спорт", "Кулинария"]),
]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--users", type=int, default=10)
    args = parser.parse_args()
    init()
    password = "DemoPassword123"
    hashed = PasswordHasher().hash(password)
    with db() as c:
        weekly(c)
        for v in VENUES:
            c.execute(
                "INSERT INTO venues(name,address,district,budget,activity) SELECT %s,%s,%s,%s,%s WHERE NOT EXISTS(SELECT 1 FROM venues WHERE name=%s AND address=%s AND activity=%s)",
                v + (v[0], v[1], v[4]),
            )
        slot = c.execute(
            "SELECT id FROM slots WHERE status='open' AND starts_at>now()+interval '52 hours' ORDER BY starts_at LIMIT 1"
        ).fetchone()["id"]
        for i in range(args.users):
            size = 3 if i % 10 < 6 else 2
            goal = "friends" if size == 3 else "dating"
            name, year, month, day, interests = PROFILES[i % len(PROFILES)]
            u = c.execute(
                "INSERT INTO users(email,password,status,name,birth,gender,goal,size,districts,budget,interests) VALUES (%s,%s,'active',%s,%s,%s,%s,%s,ARRAY['north'],2,%s) ON CONFLICT(email) DO UPDATE SET password=excluded.password,name=excluded.name,birth=excluded.birth,interests=excluded.interests RETURNING id",
                (
                    f"demo{i + 1:02}@unswipe.test",
                    hashed,
                    name,
                    date(year, month, day),
                    "m" if i % 2 else "f",
                    goal,
                    size,
                    interests,
                ),
            ).fetchone()["id"]
            c.execute(
                "INSERT INTO requests(user_id,slot_id,activity) VALUES (%s,%s,'Ужин') ON CONFLICT DO NOTHING",
                (u, slot),
            )
        c.execute("UPDATE slots SET demo=true WHERE id=%s", (slot,))
        result = run(c, slot)
        print(
            f"Slot {slot}: {len(result['tables'])} tables, {len(result['standby'])} standby"
        )
    print(f"Demo password: {password}")


if __name__ == "__main__":
    main()
