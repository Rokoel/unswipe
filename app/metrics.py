"""Local analytics with explicit cohorts and reusable CSV filters."""

from datetime import date, datetime, timedelta

from app.service import MSK, now


def filters(query):
    start = date.fromisoformat(query.get("start", "2000-01-01"))
    end = date.fromisoformat(
        query.get("end", (now().date() + timedelta(days=14)).isoformat())
    )
    if end < start:
        raise ValueError("Неверный диапазон")
    price = query.get("price", "")
    return (
        datetime.combine(start, datetime.min.time(), MSK),
        datetime.combine(end + timedelta(days=1), datetime.min.time(), MSK),
        query.get("source", ""),
        int(price) if price else None,
    )


def datasets(c, begin, end, source, price):
    seats = c.execute(
        """SELECT s.*,u.source,t.slot_id,l.starts_at,t.venue_id,t.minutes,t.status table_status,f.rating,f.comment FROM seats s JOIN users u ON u.id=s.user_id JOIN tables t ON t.id=s.table_id JOIN slots l ON l.id=t.slot_id LEFT JOIN feedback f ON f.seat_id=s.id WHERE l.starts_at >= %s AND l.starts_at < %s AND (%s='' OR u.source=%s) AND (%s::int IS NULL OR s.price=%s)""",
        (begin, end, source, source, price, price),
    ).fetchall()
    events = c.execute(
        """SELECT e.* FROM events e LEFT JOIN users u ON u.id=e.user_id WHERE e.ts >= %s AND e.ts < %s AND (%s='' OR coalesce(u.source,e.props->>'source')=%s) AND (%s::int IS NULL OR e.props->>'price_rub'=%s)""",
        (begin, end, source, source, price, str(price)),
    ).fetchall()
    return seats, events


def metrics(c, begin, end, source, price):
    seats, events = datasets(c, begin, end, source, price)

    def ratio(a, b):
        return f"{100 * a / b:.1f}%" if b else "—"

    all_paid = [s for s in seats if s["paid_at"]]
    ratings = [s["rating"] for s in seats if s["rating"] is not None]
    table_ids = {s["table_id"] for s in seats}
    minutes = {s["table_id"]: s["minutes"] for s in seats}
    mutual = {
        x["table_id"]
        for x in c.execute(
            "SELECT DISTINCT a.table_id FROM choices a JOIN choices b ON a.from_id=b.to_id AND a.to_id=b.from_id AND a.table_id=b.table_id"
        )
    }
    values = [
        ("Конверсия оплаты", ratio(len(all_paid), len(seats))),
        (
            "Неявки",
            ratio(sum(s["status"] == "no_show" for s in all_paid), len(all_paid)),
        ),
        ("Средняя оценка", f"{sum(ratings) / len(ratings):.2f}" if ratings else "—"),
        ("Оценки 4–5", ratio(sum(x >= 4 for x in ratings), len(ratings))),
        ("Взаимный выбор", ratio(len(mutual & table_ids), len(table_ids))),
        (
            "Минуты оператора",
            f"{sum(minutes.values()) / len(minutes):.1f}" if minutes else "—",
        ),
    ]
    first = c.execute(
        """WITH first AS (SELECT DISTINCT ON (s.user_id) s.user_id,s.paid_at,s.price,u.source FROM seats s JOIN users u ON u.id=s.user_id WHERE s.paid_at IS NOT NULL ORDER BY s.user_id,s.paid_at,s.id) SELECT count(*) n,count(*) FILTER (WHERE EXISTS(SELECT 1 FROM seats s WHERE s.user_id=f.user_id AND s.paid_at>f.paid_at AND s.paid_at<=f.paid_at+interval '30 days')) repeated FROM first f WHERE f.paid_at >= %s AND f.paid_at < %s AND (%s='' OR f.source=%s) AND (%s::int IS NULL OR f.price=%s)""",
        (begin, end, source, source, price, price),
    ).fetchone()
    values.append(("Повтор за 30 дней", ratio(first["repeated"], first["n"])))
    if price is None:
        cutoff = c.execute(
            """SELECT count(*) n FROM requests r JOIN slots l ON l.id=r.slot_id JOIN users u ON u.id=r.user_id WHERE r.at_cutoff AND l.starts_at >= %s AND l.starts_at < %s AND (%s='' OR u.source=%s)""",
            (begin, end, source, source),
        ).fetchone()["n"]
        paid_requests = c.execute(
            """SELECT count(*) n FROM requests r JOIN slots l ON l.id=r.slot_id JOIN users u ON u.id=r.user_id WHERE r.at_cutoff AND l.starts_at >= %s AND l.starts_at < %s AND (%s='' OR u.source=%s) AND EXISTS(SELECT 1 FROM seats s JOIN tables t ON t.id=s.table_id WHERE s.user_id=r.user_id AND t.slot_id=r.slot_id AND s.paid_at IS NOT NULL)""",
            (begin, end, source, source),
        ).fetchone()["n"]
        signup = {x["user_id"] for x in events if x["name"] == "signup"}
        done = {
            x["user_id"]
            for x in c.execute(
                "SELECT DISTINCT user_id FROM events WHERE name='onboarding_done'"
            )
        }
        active = c.execute(
            "SELECT count(*) n FROM users WHERE status='active' AND role='guest' AND (%s='' OR source=%s)",
            (source, source),
        ).fetchone()["n"]
        requested = c.execute(
            "SELECT count(DISTINCT r.user_id) n FROM requests r JOIN users u ON u.id=r.user_id WHERE u.status='active' AND r.created_at >= %s AND r.created_at < %s AND (%s='' OR u.source=%s)",
            (end - timedelta(days=30), end, source, source),
        ).fetchone()["n"]
        values.extend(
            [
                ("Заполняемость", ratio(paid_requests, cutoff)),
                ("Анкеты", ratio(len(signup & done), len(signup))),
                ("Заявки за 30 дней", ratio(requested, active)),
            ]
        )
    return values


def export_rows(c, name, begin, end, source, price):
    seats, events = datasets(c, begin, end, source, price)
    if name == "events":
        return ["id", "user_id", "name", "props", "ts"], events
    if name == "seats":
        return [
            "id",
            "table_id",
            "user_id",
            "status",
            "price",
            "paid_at",
            "deadline",
            "starts_at",
            "source",
        ], seats
    return ["seat_id", "rating", "comment", "starts_at", "source"], [
        dict(s, seat_id=s["id"]) for s in seats if s["rating"] is not None
    ]
