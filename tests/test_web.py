import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.db import db
from app.main import TAGS, app

pytestmark = pytest.mark.skipif(
    not os.getenv("DATABASE_URL"), reason="PostgreSQL required"
)


def test_signup_and_login():
    with TestClient(app) as client:
        assert client.get("/healthz").status_code == 200
        assert client.get("/signup").status_code == 200
        email = f"{uuid4()}@example.test"

        def post(path, data):
            return client.post(
                path,
                data={"csrf": client.cookies["csrf"], **data},
                follow_redirects=False,
            )

        assert (
            post(
                "/signup", {"email": email, "password": "safe-test-password"}
            ).status_code
            == 303
        )
        assert client.get("/profile").status_code == 200
        data = dict(
            name="Демо",
            birth="2000-01-01",
            gender="m",
            goal="friends",
            size="3",
            preferred_gender="any",
            budget="2",
            districts=["north"],
            interests=TAGS[:10],
            rules="on",
            privacy="on",
            consent="on",
        )
        assert post("/profile", data).status_code == 303
        assert post("/profile", {**data, "interests": TAGS[:11]}).status_code == 200
        assert client.get("/book").status_code == 200
        with db() as c:
            assert (
                c.execute(
                    "SELECT status FROM users WHERE email=%s", (email,)
                ).fetchone()["status"]
                == "active"
            )
        with db() as c:
            slot = c.execute(
                "SELECT id FROM slots WHERE status='open' AND starts_at>now()+interval '52 hours' ORDER BY starts_at LIMIT 1"
            ).fetchone()["id"]
        assert post(f"/book/{slot}", {"activity": "Ужин"}).status_code == 303
        assert "Отменить заявку" in client.get("/meetings").text
        with db() as c:
            req = c.execute(
                "SELECT r.id FROM requests r JOIN users u ON u.id=r.user_id WHERE u.email=%s AND r.slot_id=%s",
                (email, slot),
            ).fetchone()["id"]
        assert post(f"/request/{req}/cancel", {}).status_code == 303
        with db() as c:
            assert (
                c.execute("SELECT status FROM requests WHERE id=%s", (req,)).fetchone()[
                    "status"
                ]
                == "cancelled"
            )
        assert post(f"/book/{slot}", {"activity": "Ужин"}).status_code == 303
        assert post("/logout", {}).status_code == 303
        assert (
            post(
                "/login", {"email": email.upper(), "password": "safe-test-password"}
            ).status_code
            == 303
        )


def test_demo_payment_flow():
    import secrets
    from datetime import date, timedelta

    from argon2 import PasswordHasher

    from app.db import settings
    from app.service import now, publish, run, tick

    with TestClient(app) as client:
        with db() as c:
            slot = c.execute(
                "INSERT INTO slots(starts_at,demo) VALUES (%s,true) RETURNING id",
                (now() + timedelta(days=20),),
            ).fetchone()["id"]
            ids = []
            hashed = PasswordHasher().hash("demo-password")
            for i in range(10):
                u = c.execute(
                    "INSERT INTO users(email,password,status,name,birth,gender,goal,size,districts,budget,interests) VALUES (%s,%s,'active',%s,%s,%s,%s,%s,ARRAY['north'],2,ARRAY['Кино','Музыка','Книги']) RETURNING id",
                    (
                        f"{uuid4()}@example.test",
                        hashed,
                        f"Test {i}",
                        date(2000, 1, 1),
                        "m" if i % 2 else "f",
                        "friends" if i < 6 else "dating",
                        3 if i < 6 else 2,
                    ),
                ).fetchone()["id"]
                ids.append(u)
                c.execute(
                    "INSERT INTO requests(user_id,slot_id,activity) VALUES (%s,%s,'Ужин')",
                    (u, slot),
                )
            result = run(c, slot)
            assert sorted(len(t["members"]) for t in result["tables"]) == [2, 2, 3, 3]
            publish(c, slot)
            seats = c.execute(
                "SELECT s.* FROM seats s JOIN tables t ON t.id=s.table_id WHERE t.slot_id=%s ORDER BY s.user_id",
                (slot,),
            ).fetchall()
            assert len(seats) == 10 and all(
                s["price"] == settings(c)["first_seat_price"] for s in seats
            )
            tokens = []
            for uid in ids[:2]:
                token = secrets.token_urlsafe(32)
                tokens.append(token)
                c.execute(
                    "INSERT INTO sessions VALUES (%s,%s,%s)",
                    (token, uid, now() + timedelta(days=1)),
                )
        client.cookies.set("session", tokens[0])
        assert client.get(f"/seat/{seats[0]['id']}").status_code == 200
        csrf = client.cookies["csrf"]
        assert (
            client.post(
                f"/seat/{seats[1]['id']}/pay",
                data={"csrf": csrf},
                follow_redirects=False,
            ).status_code
            == 404
        )
        assert (
            client.post(
                f"/seat/{seats[0]['id']}/pay",
                data={"csrf": csrf},
                follow_redirects=False,
            ).status_code
            == 303
        )
        assert (
            client.post(
                f"/seat/{seats[0]['id']}/pay",
                data={"csrf": csrf},
                follow_redirects=False,
            ).status_code
            == 303
        )
        with db() as c:
            assert (
                c.execute(
                    "SELECT status FROM seats WHERE id=%s", (seats[0]["id"],)
                ).fetchone()["status"]
                == "paid"
            )
            assert (
                c.execute(
                    "SELECT count(*) n FROM events WHERE user_id=%s AND name='seat_paid'",
                    (ids[0],),
                ).fetchone()["n"]
                == 1
            )
            c.execute(
                "UPDATE seats SET deadline=now()-interval '1 minute' WHERE table_id IN (SELECT id FROM tables WHERE slot_id=%s)",
                (slot,),
            )
            tick(c)
            assert (
                c.execute(
                    "SELECT status FROM seats WHERE id=%s", (seats[1]["id"],)
                ).fetchone()["status"]
                == "released"
            )


def test_metrics_and_admin_catalog():
    with TestClient(app) as client:
        client.get("/login")
        response = client.post(
            "/login",
            data={
                "csrf": client.cookies["csrf"],
                "email": os.getenv("ADMIN_EMAIL", "admin@unswipe.test"),
                "password": os.getenv("ADMIN_PASSWORD", "test-admin-password"),
            },
            follow_redirects=False,
        )
        assert response.status_code == 303
        for path in (
            "/admin",
            "/admin/settings",
            "/admin/venues",
            "/admin/districts",
            "/admin/metrics",
            "/admin/venue-stats",
            "/admin/export/seats",
            "/admin/export/events",
            "/admin/export/feedback",
        ):
            response = client.get(path)
            assert response.status_code == 200, path
        assert "Оценки 4–5" in client.get("/admin/metrics").text
        assert client.get("/admin/metrics?price=290&source=direct").status_code == 200


def test_24_user_lifecycle(monkeypatch):
    from io import BytesIO
    from PIL import Image
    from app import worker
    from datetime import date, timedelta

    from argon2 import PasswordHasher

    from app.metrics import metrics
    from app.notifier import FakeNotifier
    from app.service import now, publish, run, tick
    from app.worker import deliver

    with TestClient(app):
        with db() as c:
            slot = c.execute(
                "INSERT INTO slots(starts_at,demo) VALUES (%s,true) RETURNING id",
                (now() + timedelta(days=22),),
            ).fetchone()["id"]
            hashed = PasswordHasher().hash("demo-password")
            ids = []
            for i in range(24):
                u = c.execute(
                    "INSERT INTO users(email,password,status,name,birth,gender,goal,size,districts,budget,interests,source) VALUES (%s,%s,'active',%s,%s,%s,'friends',4,ARRAY['north'],2,ARRAY['Кино','Музыка','Книги'],'test-24') RETURNING id",
                    (
                        f"{uuid4()}@example.test",
                        hashed,
                        f"Test {i}",
                        date(2000, 1, 1),
                        "m" if i % 2 else "f",
                    ),
                ).fetchone()["id"]
                ids.append(u)
                c.execute(
                    "INSERT INTO requests(user_id,slot_id,activity) VALUES (%s,%s,'Ужин')",
                    (u, slot),
                )
            result = run(c, slot)
            assert not result["standby"]
            publish(c, slot)
            seats = c.execute(
                "SELECT s.id,s.user_id FROM seats s JOIN tables t ON t.id=s.table_id WHERE t.slot_id=%s ORDER BY s.id",
                (slot,),
            ).fetchall()
            assert len(seats) == 24
            tokens = []
            for uid in ids:
                token = uuid4().hex
                tokens.append(token)
                c.execute(
                    "INSERT INTO sessions VALUES (%s,%s,%s)",
                    (token, uid, now() + timedelta(days=1)),
                )
            c.execute("UPDATE users SET chat_id=123456 WHERE id=%s", (ids[0],))
        fake = FakeNotifier()
        deliver(fake)
        assert any(x[0] == 123456 and "http" in x[1] for x in fake.messages)
        monkeypatch.setattr(worker, "TOKEN", "fake")
        fake.call = lambda *args, **kwargs: [
            {
                "update_id": 987654,
                "message": {"chat": {"id": 123456, "type": "private"}, "text": "/test"},
            }
        ]
        assert worker.telegram(0, fake) == 987655
        assert any("Тестовое уведомление" in x[1] for x in fake.messages)
        client = TestClient(app)
        token_by_user = dict(zip(ids, tokens))
        for seat in seats[:20]:
            client.cookies.set("session", token_by_user[seat["user_id"]])
            client.get("/seat/" + str(seat["id"]))
            response = client.post(
                f"/seat/{seat['id']}/pay",
                data={"csrf": client.cookies["csrf"]},
                follow_redirects=False,
            )
            assert response.status_code == 303
        with db() as c:
            peers = c.execute(
                "SELECT id,user_id FROM seats WHERE table_id=(SELECT table_id FROM seats WHERE id=%s) AND status='paid' ORDER BY id",
                (seats[0]["id"],),
            ).fetchall()
        owner, peer = peers[:2]
        client.cookies.set("session", token_by_user[owner["user_id"]])
        client.get("/profile")
        photo = BytesIO()
        Image.new("RGB", (40, 60), "red").save(photo, "PNG")
        assert (
            client.post(
                "/profile/avatar",
                data={"csrf": client.cookies["csrf"]},
                files={"image": ("avatar.png", photo.getvalue(), "image/png")},
                follow_redirects=False,
            ).status_code
            == 303
        )
        assert client.get("/profile/avatar").headers["content-type"] == "image/jpeg"
        client.cookies.set("session", token_by_user[peer["user_id"]])
        photo_url = f"/seat/{peer['id']}/participants/{owner['user_id']}/avatar"
        listing = client.get(f"/seat/{peer['id']}/participants")
        assert (
            listing.status_code == 200
            and photo_url in listing.text
            and "Кино" in listing.text
        )
        assert client.get(photo_url).status_code == 200
        client.cookies.set("session", token_by_user[seats[-1]["user_id"]])
        assert client.get(f"/seat/{seats[-1]['id']}/participants").status_code == 403
        assert client.get(photo_url).status_code == 404
        with db() as c:
            c.execute(
                "UPDATE seats SET deadline=now()-interval '1 minute' WHERE table_id IN (SELECT id FROM tables WHERE slot_id=%s)",
                (slot,),
            )
            tick(c)
            counts = {
                x["status"]: x["n"]
                for x in c.execute(
                    "SELECT s.status,count(*) n FROM seats s JOIN tables t ON t.id=s.table_id WHERE t.slot_id=%s GROUP BY s.status",
                    (slot,),
                )
            }
            assert counts == {"paid": 20, "released": 4}
            stats = dict(
                metrics(
                    c,
                    now() - timedelta(days=1),
                    now() + timedelta(days=23),
                    "test-24",
                    None,
                )
            )
            assert (
                stats["Заполняемость"] == "83.3%"
                and stats["Конверсия оплаты"] == "83.3%"
            )
        # Shift the synthetic slot through its lifecycle without waiting for wall-clock time.
        with db() as c:
            c.execute(
                "UPDATE slots SET starts_at=now()+interval '2 hours' WHERE id=%s",
                (slot,),
            )
            tick(c)
            assert (
                c.execute(
                    "SELECT count(*) n FROM notifications n JOIN seats s ON n.key='reveal:'||s.id::text JOIN tables t ON t.id=s.table_id WHERE t.slot_id=%s",
                    (slot,),
                ).fetchone()["n"]
                == 20
            )
            assert (
                c.execute(
                    "SELECT count(*) n FROM notifications n JOIN seats s ON n.key='remind:'||s.id::text JOIN tables t ON t.id=s.table_id WHERE t.slot_id=%s",
                    (slot,),
                ).fetchone()["n"]
                == 20
            )
            c.execute(
                "UPDATE slots SET starts_at=now()-interval '2 days' WHERE id=%s",
                (slot,),
            )
            group = c.execute(
                "SELECT s.id,s.user_id,s.table_id FROM seats s JOIN tables t ON t.id=s.table_id WHERE t.slot_id=%s AND s.table_id=(SELECT min(id) FROM tables WHERE slot_id=%s) ORDER BY s.id",
                (slot, slot),
            ).fetchall()
            assert len(group) >= 4
            c.execute(
                "UPDATE seats SET status='attended' WHERE table_id=%s AND status='paid'",
                (group[0]["table_id"],),
            )
            tick(c)

        def as_user(seat, path, data):
            client.cookies.set("session", token_by_user[seat["user_id"]])
            client.get("/seat/" + str(seat["id"]))
            return client.post(
                path,
                data={"csrf": client.cookies["csrf"], **data},
                follow_redirects=False,
            )

        a, b = group[:2]
        for x, y in [(a, b), (b, a)]:
            assert (
                as_user(
                    x,
                    f"/seat/{x['id']}/feedback",
                    {"rating": "5", "comment": "test", "again": str(y["user_id"])},
                ).status_code
                == 303
            )
        assert (
            as_user(
                a,
                f"/seat/{a['id']}/contact/{b['user_id']}",
                {"contact": "@first_private"},
            ).status_code
            == 303
        )
        assert "@first_private" not in client.get(f"/seat/{a['id']}").text
        assert (
            as_user(
                b,
                f"/seat/{b['id']}/contact/{a['user_id']}",
                {"contact": "@second_private"},
            ).status_code
            == 303
        )
        assert "@first_private" in client.get(f"/seat/{b['id']}").text
        for reporter in group[1:4]:
            assert (
                as_user(
                    reporter,
                    f"/seat/{reporter['id']}/report/{a['user_id']}",
                    {"reason": "test report", "block": "on"},
                ).status_code
                == 303
            )
        with db() as c:
            assert (
                c.execute(
                    "SELECT status FROM users WHERE id=%s", (a["user_id"],)
                ).fetchone()["status"]
                == "suspended"
            )
            assert (
                c.execute(
                    "SELECT count(*) n FROM blocks WHERE to_id=%s", (a["user_id"],)
                ).fetchone()["n"]
                == 3
            )
        assert as_user(b, "/delete", {"confirm": "on"}).status_code == 303
        with db() as c:
            assert (
                c.execute(
                    "SELECT status FROM users WHERE id=%s", (b["user_id"],)
                ).fetchone()["status"]
                == "deleted"
            )
            assert not c.execute(
                "SELECT 1 FROM choices WHERE from_id=%s OR to_id=%s",
                (b["user_id"], b["user_id"]),
            ).fetchone()
            assert c.execute("SELECT 1 FROM seats WHERE id=%s", (b["id"],)).fetchone()
