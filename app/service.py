from datetime import UTC, datetime, timedelta
from urllib.parse import quote
from zoneinfo import ZoneInfo

from psycopg.types.json import Jsonb

from app.db import settings
from matching.engine import districts, match, objective, valid
from matching.constraints import check
from random import Random

MSK = ZoneInfo("Europe/Moscow")
QUESTIONS = [
    "Какое хобби вы хотели бы попробовать?",
    "Какой фильм вы пересматриваете?",
    "Какую книгу посоветуете?",
    "Какое блюдо любите готовить?",
    "Куда бы отправились завтра?",
    "Какой навык хотите освоить?",
    "Какой концерт запомнился?",
    "Какой город вас удивил?",
    "Как проводите выходные?",
    "Какой настольной игре отдаёте предпочтение?",
    "Какой персонаж вам близок?",
    "Какую музыку слушаете утром?",
    "Какой музей любите?",
    "Какой сезон предпочитаете?",
    "Какой спорт вам нравится?",
    "Что недавно вас рассмешило?",
    "Какой десерт выберете?",
    "Какой маршрут для прогулки посоветуете?",
    "Что вы коллекционируете?",
    "Какой язык хотели бы выучить?",
    "Какое место в Москве любите?",
    "Что нового узнали на этой неделе?",
    "Какой подкаст слушаете?",
    "Какая игра запомнилась с детства?",
    "Какой праздник любите?",
    "Что бы взяли в путешествие?",
    "Какой необычный факт знаете?",
    "Какому вымышленному миру отдали бы предпочтение?",
    "Какие животные вам нравятся?",
    "Какую профессию хотели попробовать?",
    "Какой подарок вам запомнился?",
    "Какая музыка поднимает настроение?",
    "Какой завтрак идеален?",
    "Какой сериал посоветуете?",
    "Что предпочитаете: горы или море?",
    "Какой танец хотели освоить?",
    "Какую выставку посетили?",
    "Какая игра объединяет друзей?",
    "Какую кухню предпочитаете?",
    "Какой вид творчества вам интересен?",
    "Где любите читать?",
    "Какой фестиваль хотели посетить?",
    "Какой инструмент хотели освоить?",
    "Какой необычный чай пробовали?",
    "Какая прогулка запомнилась?",
    "Какой персонаж настольной игры вам нравится?",
    "Какую тему можете обсуждать часами?",
    "Какой проект хотели начать?",
    "Какое маленькое открытие сделали недавно?",
    "Как выглядит идеальный свободный день?",
]


def now():
    return datetime.now(UTC)


def feedback_at(starts, p):
    return (starts.astimezone(MSK) + timedelta(days=1)).replace(
        hour=p["feedback_next_day_hour"], minute=0, second=0, microsecond=0
    )


def event(c, u, name, props=None):
    c.execute(
        "INSERT INTO events(user_id,name,props) VALUES (%s,%s,%s)",
        (u, name, Jsonb(props or {})),
    )


def notify(c, u, key, text, link="/meetings"):
    c.execute(
        "INSERT INTO notifications(user_id,key,text,link) VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
        (u, key, text, link),
    )


def alert(c, key, text, link):
    for operator in c.execute(
        "SELECT id FROM users WHERE role IN ('admin','operator') AND status='active'"
    ):
        notify(c, operator["id"], key, text, link)


def weekly(c):
    d = now().astimezone(MSK)
    for i in range(settings(c)["schedule_days"]):
        day = d + timedelta(days=i)
        if day.weekday() in (3, 5):
            t = day.replace(
                hour=19, minute=30 if day.weekday() == 3 else 0, second=0, microsecond=0
            )
            if t > now():
                c.execute(
                    "INSERT INTO slots(starts_at) VALUES (%s) ON CONFLICT DO NOTHING",
                    (t,),
                )


def candidates(c, slot, statuses=("open",)):
    rows = c.execute(
        "SELECT u.*,r.activity FROM requests r JOIN users u ON u.id=r.user_id WHERE r.slot_id=%s AND r.status=ANY(%s) AND u.status='active' AND u.birth IS NOT NULL",
        (slot, list(statuses)),
    ).fetchall()
    for u in rows:
        today = now().date()
        birth = u["birth"]
        u["age"] = (
            today.year
            - birth.year
            - ((today.month, today.day) < (birth.month, birth.day))
        )
        u["priority"] = bool(u["priority_until"] and u["priority_until"] > now())
        u["excluded"] = [
            r["id"]
            for r in c.execute(
                "SELECT to_id AS id FROM blocks WHERE from_id=%s UNION SELECT from_id FROM blocks WHERE to_id=%s UNION SELECT b.user_id FROM seats a JOIN seats b ON a.table_id=b.table_id WHERE a.user_id=%s AND a.status='attended' AND b.status='attended'",
                (u["id"],) * 3,
            )
        ]
    return rows


def run(c, slot):
    s = c.execute("SELECT * FROM slots WHERE id=%s FOR UPDATE", (slot,)).fetchone()
    if not s or s["status"] not in ("open", "matching"):
        raise ValueError("Подбор недоступен")
    p = settings(c)
    lookup = {u["id"]: u for u in candidates(c, slot)}
    result = match(list(lookup.values()), p)
    if check(result["tables"], list(lookup.values()), p):
        raise ValueError("Invalid generated matching")
    for t in result["tables"]:
        v = c.execute(
            "SELECT id,district FROM venues WHERE active AND district=ANY(%s) AND budget=%s AND activity=%s AND max_size >= %s ORDER BY id LIMIT 1",
            (
                list(districts([lookup[i] for i in t["members"]])),
                t["budget"],
                t["activity"],
                len(t["members"]),
            ),
        ).fetchone()
        t["venue"] = v["id"] if v else None
        if v:
            t["district"] = v["district"]
    objective_value = sum(
        objective([lookup[i] for i in t["members"]], p) for t in result["tables"]
    )
    c.execute(
        "INSERT INTO matching_runs(slot_id,seed,params,result,objective) VALUES (%s,%s,%s,%s,%s)",
        (slot, slot, Jsonb(p), Jsonb(result), objective_value),
    )
    c.execute(
        "UPDATE requests SET at_cutoff=true WHERE slot_id=%s AND status='open'", (slot,)
    )
    c.execute(
        "UPDATE slots SET result=%s,status='matching' WHERE id=%s",
        (Jsonb(result), slot),
    )
    alert(c, f"run:{slot}", "Подбор готов к проверке.", f"/admin/slot/{slot}")
    return result


def price_for(c, u, p):
    c.execute("SELECT id FROM users WHERE id=%s FOR UPDATE", (u,))
    return (
        p["seat_price"]
        if c.execute(
            "SELECT 1 FROM seats WHERE user_id=%s AND (paid_at IS NOT NULL OR status='awaiting_payment')",
            (u,),
        ).fetchone()
        else p["first_seat_price"]
    )


def make_seat(c, slot, table, u, p, visible, deadline):
    price = price_for(c, u, p)
    sid = c.execute(
        "INSERT INTO seats(table_id,user_id,price,deadline,visible_at) VALUES (%s,%s,%s,%s,%s) RETURNING id",
        (table, u, price, deadline, visible),
    ).fetchone()["id"]
    c.execute(
        "UPDATE requests SET status='matched' WHERE user_id=%s AND slot_id=%s",
        (u, slot),
    )
    event(
        c, u, "match_published", {"seat_id": sid, "price_rub": price, "slot_id": slot}
    )
    return sid


def match_notice(c, s):
    group = c.execute(
        "SELECT u.interests FROM seats s JOIN users u ON u.id=s.user_id WHERE s.table_id=%s AND s.status IN ('awaiting_payment','paid','attended')",
        (s["table_id"],),
    ).fetchall()
    tags = sorted(
        {
            x
            for u in group
            for x in u["interests"]
            if sum(x in v["interests"] for v in group) > 1
        }
    )
    goal = {
        "friends": "новые друзья",
        "dating": "свидания",
        "networking": "нетворкинг",
    }.get(s["goal"], s["goal"])
    notify(
        c,
        s["user_id"],
        f"match:{s['id']}",
        f"Мы нашли вам компанию! {s['starts_at'].astimezone(MSK):%d.%m %H:%M}, район {s['district_label']}. Участников: {len(group)}. Цель: {goal}. Общие интересы: {', '.join(tags) or 'уточним на встрече'}. Стоимость: {s['price']} ₽. Оплатите до {s['deadline'].astimezone(MSK):%d.%m %H:%M}.",
        f"/seat/{s['id']}",
    )


def seat_notifications(c, table=None):
    return c.execute(
        """SELECT s.*,t.activity,t.goal,t.status AS table_status,t.booking,l.starts_at,v.name,v.address,coalesce(d.label,v.district) district_label FROM seats s JOIN tables t ON t.id=s.table_id JOIN slots l ON l.id=t.slot_id JOIN venues v ON v.id=t.venue_id LEFT JOIN districts d ON d.code=v.district WHERE (%s::int IS NULL OR t.id=%s)""",
        (table, table),
    ).fetchall()


def publish(c, slot, override_reason=None):
    s = c.execute("SELECT * FROM slots WHERE id=%s FOR UPDATE", (slot,)).fetchone()
    if not s or s["status"] != "matching":
        return
    p = settings(c)
    lookup = {u["id"]: u for u in candidates(c, slot)}
    seen = set()
    for t in s["result"]["tables"]:
        if not t["venue"]:
            raise ValueError("Назначьте место встречи")
        if any(i not in lookup or i in seen for i in t["members"]):
            raise ValueError("Недоступный или повторный участник")
        seen.update(t["members"])
        group = [lookup[i] for i in t["members"]]
        # Safety constraints cannot be overridden.
        if any(b["id"] in a["excluded"] for a in group for b in group if a != b):
            raise ValueError("Заблокированная пара")
        if not valid(group, p) and not override_reason:
            raise ValueError("Нарушены ограничения подбора")
        v = c.execute(
            "SELECT * FROM venues WHERE id=%s AND active", (t["venue"],)
        ).fetchone()
        if (
            not v
            or v["max_size"] < len(group)
            or any(v["activity"] != u["activity"] for u in group)
        ):
            raise ValueError("Место не подходит")
        if (
            any(
                v["district"] not in u["districts"] or v["budget"] != u["budget"]
                for u in group
            )
            and not override_reason
        ):
            raise ValueError("Место не подходит")
    visible = (
        now()
        if s["demo"]
        else max(now(), s["starts_at"] - timedelta(hours=p["publish_hours"]))
    )
    deadline = max(
        visible + timedelta(minutes=5),
        s["starts_at"] - timedelta(hours=p["publish_hours"] - p["pay_window_hours"]),
    )
    run_id = c.execute(
        "SELECT id FROM matching_runs WHERE slot_id=%s ORDER BY id DESC LIMIT 1",
        (slot,),
    ).fetchone()["id"]
    for t in s["result"]["tables"]:
        tid = c.execute(
            "INSERT INTO tables(slot_id,venue_id,goal,activity,run_id,target_size,status) VALUES (%s,%s,%s,%s,%s,%s,'awaiting_payment') RETURNING id",
            (slot, t["venue"], t["goal"], t["activity"], run_id, len(t["members"])),
        ).fetchone()["id"]
        for u in t["members"]:
            make_seat(c, slot, tid, u, p, visible, deadline)
        if visible <= now():
            for seat in seat_notifications(c, tid):
                match_notice(c, seat)
    c.execute(
        "UPDATE requests SET status='standby' WHERE slot_id=%s AND status='open'",
        (slot,),
    )
    c.execute(
        "UPDATE matching_runs SET published_at=now(),result=%s,override_reason=%s WHERE id=%s",
        (Jsonb(s["result"]), override_reason, run_id),
    )
    c.execute("UPDATE slots SET status='published' WHERE id=%s", (slot,))


def cancel_table(c, tid):
    p = settings(c)
    c.execute("UPDATE tables SET status='cancelled' WHERE id=%s", (tid,))
    for seat in c.execute(
        "UPDATE seats SET status='cancelled_by_us' WHERE table_id=%s AND status IN ('paid','awaiting_payment') RETURNING *",
        (tid,),
    ).fetchall():
        notify(
            c,
            seat["user_id"],
            f"cancel:{seat['id']}",
            "Встреча отменена организатором.",
        )
        c.execute(
            "UPDATE users SET priority_until=now()+%s WHERE id=%s",
            (timedelta(days=p["priority_days"]), seat["user_id"]),
        )
        event(c, seat["user_id"], "cancelled_by_us")


def tick(c):
    weekly(c)
    p = settings(c)
    for s in c.execute(
        "SELECT * FROM slots WHERE status='open' AND starts_at<=now()+%s AND starts_at>now()",
        (timedelta(hours=p["cutoff_hours"]),),
    ).fetchall():
        run(c, s["id"])
    for s in seat_notifications(c):
        sid, u = s["id"], s["user_id"]
        hours = (s["starts_at"] - now()).total_seconds() / 3600
        if s["table_status"] == "cancelled":
            continue
        if s["status"] == "awaiting_payment" and s["deadline"] <= now():
            released = c.execute(
                "UPDATE seats SET status='released' WHERE id=%s AND status='awaiting_payment' RETURNING id",
                (sid,),
            ).fetchone()
            if released:
                event(c, u, "seat_released")
                notify(c, u, f"release:{sid}", "Срок оплаты истёк.")
        elif s["status"] == "awaiting_payment" and s["visible_at"] <= now():
            match_notice(c, s)
        if s["status"] in ("paid", "attended", "no_show"):
            map_url = "https://yandex.ru/maps/?text=" + quote(s["address"] + ", Москва")
            if hours <= p["reveal_hours"]:
                notify(
                    c,
                    u,
                    f"reveal:{sid}",
                    f"Место встречи: {s['name']}, {s['address']}. {s['starts_at'].astimezone(MSK):%d.%m %H:%M}. Бронь: {s['booking'] or 'Unswipe'}. {map_url}",
                    f"/seat/{sid}",
                )
            if hours <= p["reminder_hours"] and hours > 0:
                notify(
                    c,
                    u,
                    f"remind:{sid}",
                    f"Сегодня встреча! {map_url}\nВопрос: {Random(s['table_id']).choice(QUESTIONS)}",
                    f"/seat/{sid}",
                )
            if now() >= feedback_at(s["starts_at"], p) and s["status"] == "attended":
                notify(c, u, f"feedback:{sid}", "Как прошла встреча?", f"/seat/{sid}")
    for t in c.execute(
        """SELECT t.id,t.slot_id,t.target_size,t.status,t.booking,l.starts_at,count(*) FILTER (WHERE s.status IN ('paid','awaiting_payment')) remaining,count(*) FILTER (WHERE s.status='paid') paid,count(*) FILTER (WHERE s.status='awaiting_payment') waiting FROM tables t JOIN seats s ON s.table_id=t.id JOIN slots l ON l.id=t.slot_id WHERE t.status NOT IN ('cancelled','done') GROUP BY t.id,l.starts_at"""
    ).fetchall():
        minimum = 2 if t["target_size"] == 2 else p["group_min"]
        if t["remaining"] < minimum and t["starts_at"] > now():
            alert(
                c,
                f"underfilled:{t['id']}",
                "Стол требует внимания: недостаточно участников.",
                f"/admin/slot/{t['slot_id']}",
            )
        elif t["paid"] >= minimum and not t["waiting"]:
            c.execute(
                "UPDATE tables SET status=%s WHERE id=%s",
                ("booked" if t["booking"] else "confirmed", t["id"]),
            )
        if t["starts_at"] < now() and not t["paid"] and not t["waiting"]:
            c.execute("UPDATE tables SET status='done' WHERE id=%s", (t["id"],))

    c.execute(
        "UPDATE slots l SET status='done' WHERE status='published' AND starts_at<now() AND NOT EXISTS(SELECT 1 FROM tables t WHERE t.slot_id=l.id AND t.status NOT IN ('done','cancelled'))"
    )
