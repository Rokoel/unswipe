import argparse
from datetime import date

from argon2 import PasswordHasher

from app.catalog import VENUES
from app.db import db, init
from app.service import run, weekly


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
            u = c.execute(
                "INSERT INTO users(email,password,status,name,birth,gender,goal,size,districts,budget,interests) VALUES (%s,%s,'active',%s,%s,%s,%s,%s,ARRAY['north'],2,ARRAY['Кино','Музыка','Книги']) ON CONFLICT(email) DO UPDATE SET password=excluded.password RETURNING id",
                (
                    f"demo{i + 1:02}@unswipe.test",
                    hashed,
                    f"Демо {i + 1}",
                    date(2002, 1, 1),
                    "m" if i % 2 else "f",
                    goal,
                    size,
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
