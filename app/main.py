import csv
import html
import io
import os
import secrets
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from urllib.parse import quote, urlencode

from argon2 import PasswordHasher
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import (
    HTMLResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
)
from fastapi.staticfiles import StaticFiles
from jinja2 import Environment, FileSystemLoader, select_autoescape

from app.catalog import seed_venues
from app.db import db, init, settings
from psycopg.types.json import Jsonb
from app.service import (
    MSK,
    cancel_table,
    candidates,
    event,
    feedback_at,
    make_seat,
    match_notice,
    notify,
    now,
    publish,
    run,
    seat_notifications,
    weekly,
)
from app.avatars import normalize, MAX_UPLOAD
from matching.engine import districts, score, valid, pair
from itertools import combinations

TEMPLATES = Environment(
    loader=FileSystemLoader("templates"), autoescape=select_autoescape(["html"])
)
ph = PasswordHasher()


def e(x):
    return html.escape(str(x if x is not None else ""))


STATUS = {
    "open": "Открыта",
    "matching": "Подбор",
    "published": "Опубликована",
    "matched": "Компания найдена",
    "standby": "В резерве",
    "awaiting_payment": "Ожидает оплаты",
    "paid": "Оплачено",
    "released": "Срок оплаты истёк",
    "cancelled": "Отменена",
    "cancelled_by_user": "Отменено вами",
    "late_cancel": "Поздняя отмена",
    "cancelled_by_us": "Отменено организатором",
    "attended": "Посетил",
    "no_show": "Неявка",
    "active": "Активен",
    "suspended": "Приостановлен",
    "onboarding": "Заполняет анкету",
}


def status_label(value):
    return STATUS.get(value, value)


def red(url):
    return RedirectResponse(url, 303)


def field(name, label, kind="text", value=""):
    return f'<label>{e(label)}<input name="{name}" type="{kind}" value="{e(value)}" required></label>'


def select(name, label, options, value=None):
    return (
        f'<label>{e(label)}<select name="{name}">'
        + "".join(
            f'<option value="{e(k)}" {"selected" if str(k) == str(value) else ""}>{e(v)}</option>'
            for k, v in options
        )
        + "</select></label>"
    )


def form(r, action, body, button="Сохранить"):
    return f'<form method="post" action="{action}"><input type="hidden" name="csrf" value="{e(r.state.csrf)}">{body}<button>{e(button)}</button></form>'


def page(r, title, body):
    u = r.state.user
    nav = '<a href="/book">Встречи</a><a href="/meetings">Мои встречи</a><a href="/inbox">Уведомления</a><a href="/profile">Профиль</a>'
    if not u:
        nav = '<a href="/login">Войти</a><a class="pill" href="/signup">Регистрация</a>'
    elif u["role"] != "guest":
        nav = '<a href="/admin">Управление</a><a href="/admin/venues">Места</a><a href="/admin/settings">Настройки</a><a href="/admin/metrics">Метрики</a><a href="/inbox">Уведомления</a>'
    if u:
        with db() as c:
            unread = c.execute(
                "SELECT count(*) n FROM notifications WHERE user_id=%s AND read_at IS NULL",
                (u["id"],),
            ).fetchone()["n"]
        if unread:
            nav = nav.replace(">Уведомления<", f">Уведомления ({unread})<")
    return HTMLResponse(
        TEMPLATES.get_template("base.html").render(title=title, nav=nav, body=body)
    )


def require(r, admin=False):
    u = r.state.user
    if (
        not u
        or u["status"] in ("deleted", "suspended")
        or (admin and u["role"] == "guest")
    ):
        raise HTTPException(403, "Доступ запрещён")
    return u


@asynccontextmanager
async def lifespan(app):
    init()
    with db() as c:
        weekly(c)
        seed_venues(c)
        pw = os.getenv("ADMIN_PASSWORD")
        if pw:
            c.execute(
                "INSERT INTO users(email,password,role,status) VALUES (%s,%s,'admin','active') ON CONFLICT DO NOTHING",
                (os.getenv("ADMIN_EMAIL", "admin@unswipe.test").lower(), ph.hash(pw)),
            )
    yield


app = FastAPI(lifespan=lifespan)
app.mount("/static", StaticFiles(directory="static"), name="static")


@app.middleware("http")
async def session(r, call):
    token = r.cookies.get("session")
    csrf = r.cookies.get("csrf") or secrets.token_urlsafe(32)
    r.state.csrf = csrf
    r.state.user = None
    if token:
        with db() as c:
            r.state.user = c.execute(
                "SELECT u.* FROM users u JOIN sessions s ON s.user_id=u.id WHERE s.token=%s AND s.expires>now()",
                (token,),
            ).fetchone()
    if r.method == "POST":
        # Origin validation and signed-in synchronizer cookie token.
        if (
            r.url.path == "/profile/avatar"
            and int(r.headers.get("content-length", "0")) > MAX_UPLOAD + 65536
        ):
            return PlainTextResponse("Фото слишком большое", 413)
        await r.body()
        f = await r.form()
        if not r.cookies.get("csrf") or not secrets.compare_digest(
            str(f.get("csrf", "")), csrf
        ):
            return PlainTextResponse("CSRF", 403)
    response = await call(r)
    response.set_cookie(
        "csrf",
        csrf,
        httponly=True,
        samesite="strict",
        secure=os.getenv("SECURE_COOKIE") == "1",
    )
    return response


@app.get("/healthz")
def health():
    with db() as c:
        c.execute("SELECT 1")
    return {"ok": True}


@app.get("/")
def home(r: Request):
    with db() as c:
        event(
            c,
            None,
            "landing_view",
            {"source": r.query_params.get("utm_source", "direct")},
        )
    response = page(
        r,
        "Хватит свайпать. Встречайтесь.",
        '<section class="hero"><div><p class="lead">Новые друзья, свидания и общие увлечения. Мы подберём людей и организуем встречу — вам останется прийти.</p><a class="cta" href="/book">Найти компанию →</a></div><div class="orbit"><b>2</b><b>3</b><b>6</b></div></section><div class="grid"><article><h2>01. Заполните анкету</h2>Расскажите о себе.</article><article><h2>02. Получите подбор</h2>Без свайпов и бесконечных чатов.</article><article><h2>03. Встречайтесь</h2>Ужин, настолки или другое хобби.</article></div>',
    )
    if r.query_params.get("utm_source"):
        response.set_cookie(
            "source", r.query_params["utm_source"][:100], samesite="lax", httponly=True
        )
    return response


@app.get("/legal")
def legal(r: Request):
    return page(
        r,
        "Правила и конфиденциальность",
        "<article>Шаблон — требует проверки юристом. Только 18+. Уважайте границы участников. Данные хранятся на сервере Unswipe; профиль можно удалить. Передача контактов только по взаимному согласию.</article>",
    )


@app.get("/help")
def help(r: Request):
    with db() as c:
        contact = settings(c)["help_contact"]
    return page(
        r,
        "Помощь",
        "<article>Заявка бесплатна. Оплата в демо не списывает деньги. Место встречи открывается за сутки. Контакт: "
        + e(contact or "не задан")
        + "</article>",
    )


@app.get("/signup")
@app.get("/login")
def auth(r: Request):
    signup = r.url.path == "/signup"
    return page(
        r,
        "Регистрация" if signup else "Вход",
        form(
            r,
            r.url.path,
            field("email", "Email", "email") + field("password", "Пароль", "password"),
            "Создать аккаунт" if signup else "Войти",
        ),
    )


@app.post("/signup")
@app.post("/login")
async def auth_post(r: Request):
    f = await r.form()
    email = str(f["email"]).strip().lower()
    password = str(f["password"])
    signup = r.url.path == "/signup"
    with db() as c:
        if signup:
            if len(password) < 8 or "@" not in email:
                return page(r, "Ошибка", "Пароль должен содержать минимум 8 символов.")
            u = c.execute(
                "INSERT INTO users(email,password,source) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING RETURNING *",
                (email, ph.hash(password), r.cookies.get("source", "direct")),
            ).fetchone()
            if not u:
                return page(r, "Ошибка", "Email уже зарегистрирован.")
            event(c, u["id"], "signup")
        else:
            ip = r.client.host
            if (
                c.execute(
                    "SELECT count(*) n FROM attempts WHERE (email=%s OR ip=%s) AND ts>now()-interval '15 minutes'",
                    (email, ip),
                ).fetchone()["n"]
                >= 5
            ):
                return page(r, "Ошибка", "Попробуйте через 15 минут.")
            u = c.execute("SELECT * FROM users WHERE email=%s", (email,)).fetchone()
            try:
                ok = (
                    u
                    and ph.verify(u["password"], password)
                    and u["status"] not in ("deleted", "suspended")
                )
            except Exception:
                ok = False
            if not ok:
                c.execute("INSERT INTO attempts(email,ip) VALUES (%s,%s)", (email, ip))
                return page(r, "Ошибка", "Неверные данные.")
        token = secrets.token_urlsafe(32)
        c.execute(
            "INSERT INTO sessions VALUES (%s,%s,%s)",
            (token, u["id"], now() + timedelta(days=7)),
        )
    response = red(
        "/admin"
        if u["role"] != "guest"
        else "/profile"
        if u["status"] == "onboarding"
        else "/book"
    )
    response.set_cookie(
        "session",
        token,
        httponly=True,
        samesite="strict",
        secure=os.getenv("SECURE_COOKIE") == "1",
    )
    return response


def district_options(c, active=True):
    return [
        (x["code"], x["label"])
        for x in c.execute(
            "SELECT * FROM districts WHERE active OR NOT %s ORDER BY label", (active,)
        )
    ]


TAGS = [
    "Кино",
    "Музыка",
    "Книги",
    "Настолки",
    "TTRPG",
    "IT",
    "Искусство",
    "Спорт",
    "Бег",
    "Путешествия",
    "Кофе",
    "Театр",
    "Фотография",
    "Еда",
    "Игры",
    "Наука",
    "История",
    "Языки",
    "Танцы",
    "Йога",
    "Велосипед",
    "Рисование",
    "Гитара",
    "Психология",
    "Дизайн",
    "Кулинария",
    "Природа",
    "Шахматы",
    "Коты",
    "Волонтёрство",
]


def avatar_html(u, has_image, url):
    name = e(u.get("name") or "Участник")
    if has_image:
        return f'<img class="avatar" src="{e(url)}" alt="Фото: {name}" loading="lazy">'
    return f'<span class="avatar avatar-fallback" aria-label="{name}">{e((u.get("name") or "?")[0].upper())}</span>'


def artwork(activity):
    icons = {
        "Ужин": "dinner",
        "Настольные игры": "games",
        "TTRPG": "dice",
        "Совместные хобби": "hobbies",
    }
    return f'<img class="meeting-art" src="/static/art/{icons.get(activity, "hobbies")}.svg" alt="" aria-hidden="true">'


def meeting_date(starts):
    d = starts.astimezone(MSK)
    days = [
        "Понедельник",
        "Вторник",
        "Среда",
        "Четверг",
        "Пятница",
        "Суббота",
        "Воскресенье",
    ]
    return f"{days[d.weekday()]} · {d:%d.%m · %H:%M}"


@app.get("/profile")
def profile(r: Request):
    u = require(r)
    with db() as c:
        options = district_options(c)
        has_image = bool(
            c.execute(
                "SELECT 1 FROM profile_images WHERE user_id=%s", (u["id"],)
            ).fetchone()
        )

    def chips(name, choices, selected):
        return (
            '<div class="chips">'
            + "".join(
                f'<label class="choice-chip"><input type="checkbox" name="{name}" value="{e(k)}" {"checked" if k in selected else ""}><span>{e(v)}</span></label>'
                for k, v in choices
            )
            + "</div>"
        )

    avatar = avatar_html(u, has_image, "/profile/avatar")
    photo = (
        '<section class="profile-panel photo-panel"><div class="photo-row">'
        + avatar
        + '<div><h2>Фото профиля</h2><p class="muted">Видно другим оплатившим участникам вашей встречи.</p></div></div><form method="post" action="/profile/avatar" enctype="multipart/form-data"><input type="hidden" name="csrf" value="'
        + e(r.state.csrf)
        + '"><label>Выбрать фото<input type="file" name="image" accept="image/jpeg,image/png,image/webp" required></label><button>Загрузить фото</button></form>'
    )
    if has_image:
        photo += form(r, "/profile/avatar/remove", "", "Удалить фото")
    photo += "</section>"
    identity = (
        '<section class="profile-panel"><div class="section-kicker">01 · О ВАС</div><h2>Основная информация</h2><div class="profile-fields">'
        + field("name", "Имя", value=u["name"])
        + field("birth", "Дата рождения", "date", u["birth"])
        + select("gender", "Пол", [("m", "Мужчина"), ("f", "Женщина")], u["gender"])
        + "</div></section>"
    )
    preferences = (
        '<section class="profile-panel"><div class="section-kicker">02 · ВСТРЕЧИ</div><h2>Как вам комфортно знакомиться?</h2><div class="profile-fields">'
        + select(
            "goal",
            "Цель",
            [
                ("friends", "Друзья"),
                ("dating", "Свидания"),
                ("networking", "Нетворкинг"),
            ],
            u["goal"],
        )
        + select(
            "budget",
            "Бюджет",
            [(1, "До 1500 ₽"), (2, "1500–2500 ₽"), (3, "От 2500 ₽")],
            u["budget"],
        )
        + "</div>"
        + f'<label class="size-control">Предпочитаемый размер встречи <output>{u["size"]}</output><input name="size" type="range" min="2" max="6" value="{u["size"]}" oninput="this.previousElementSibling.value=this.value"><span class="range-labels"><span>2 человека</span><span>6 человек</span></span></label>'
        + select(
            "preferred_gender",
            "Предпочтение для встречи вдвоём",
            [("any", "Не важно"), ("m", "Мужчина"), ("f", "Женщина")],
            u["preferred_gender"],
        )
        + "<h3>Удобные районы</h3>"
        + chips("districts", options, u["districts"])
        + "</section>"
    )
    interests = (
        '<section class="profile-panel"><div class="section-kicker">03 · ИНТЕРЕСЫ</div><div class="section-heading"><h2>Что вам нравится?</h2><output id="interest-count">'
        + str(len(u["interests"]))
        + ' / 10</output></div><p class="muted">Выберите от 3 до 10 интересов для более точного подбора.</p>'
        + chips("interests", [(t, t) for t in TAGS], u["interests"])
        + "</section>"
    )
    consent = ""
    if u["status"] == "onboarding":
        consent = (
            '<section class="profile-panel"><h2>Согласия</h2>'
            + "".join(
                f'<label><input required type="checkbox" name="{d}"> Принимаю: <a href="/legal">{t}</a></label>'
                for d, t in [
                    ("rules", "Правила"),
                    ("privacy", "Политика"),
                    ("consent", "Обработка данных"),
                ]
            )
            + "</section>"
        )
    account = (
        '<section class="profile-panel"><h2>Аккаунт</h2>'
        + (
            form(r, "/telegram/unlink", "", "Отключить Telegram")
            if u["chat_id"]
            else form(r, "/telegram", "", "Подключить Telegram")
        )
        + form(r, "/logout", "", "Выйти")
        + form(
            r,
            "/delete",
            '<label><input required type="checkbox" name="confirm">Подтверждаю удаление</label>',
            "Удалить профиль",
        )
        + "</section>"
    )
    return page(
        r,
        "Ваш профиль",
        '<div class="profile-layout"><div>'
        + photo
        + account
        + "</div><div>"
        + form(
            r,
            "/profile",
            identity + preferences + interests + consent,
            "Сохранить профиль",
        ).replace("<form ", '<form class="profile-form" ', 1)
        + "</div></div>",
    )


@app.post("/profile")
async def profile_post(r: Request):
    u = require(r)
    f = await r.form()
    if u["role"] != "guest":
        raise HTTPException(403)
    with db() as c:
        options = district_options(c)
    try:
        birth = date.fromisoformat(f["birth"])
        today = now().date()
        age = (
            today.year
            - birth.year
            - ((today.month, today.day) < (birth.month, birth.day))
        )
        size = int(f["size"])
        budget = int(f["budget"])
        districts = f.getlist("districts")
        tags = f.getlist("interests")
        assert (
            age >= 18
            and 2 <= size <= 6
            and budget in (1, 2, 3)
            and districts
            and all(x in dict(options) for x in districts)
            and 3 <= len(set(tags)) <= 10
            and len(tags) == len(set(tags))
            and all(x in TAGS for x in tags)
            and f["goal"] in ("friends", "dating", "networking")
            and f["gender"] in ("m", "f")
            and f["preferred_gender"] in ("any", "m", "f")
        )
        if f["goal"] == "networking":
            size = max(3, size)
        if u["status"] == "onboarding":
            assert all(f.get(d) for d in ("rules", "privacy", "consent"))
    except Exception:
        return page(r, "Проверьте анкету", "Нужен возраст 18+, район и 3–10 интересов.")
    with db() as c:
        c.execute(
            "UPDATE users SET name=%s,birth=%s,gender=%s,goal=%s,size=%s,preferred_gender=%s,budget=%s,districts=%s,interests=%s,status='active' WHERE id=%s",
            (
                f["name"][:80],
                birth,
                f["gender"],
                f["goal"],
                size,
                f["preferred_gender"],
                budget,
                districts,
                tags,
                u["id"],
            ),
        )
        if u["status"] == "onboarding":
            for d in ("rules", "privacy", "consent"):
                c.execute(
                    "INSERT INTO consents(user_id,doc,version) VALUES (%s,%s,%s)",
                    (u["id"], d, "demo-1"),
                )
            event(c, u["id"], "onboarding_done")
    return red("/book")


@app.post("/logout")
def logout(r: Request):
    with db() as c:
        c.execute("DELETE FROM sessions WHERE token=%s", (r.cookies.get("session"),))
    response = red("/")
    response.delete_cookie("session")
    return response


@app.post("/delete")
async def delete(r: Request):
    u = require(r)
    if u["role"] != "guest" or not (await r.form()).get("confirm"):
        raise HTTPException(403)
    with db() as c:
        c.execute(
            "UPDATE users SET email=%s,password='',name=NULL,birth=NULL,gender=NULL,goal=NULL,districts='{}',interests='{}',chat_id=NULL,status='deleted',deleted_at=now() WHERE id=%s",
            (f"deleted-{u['id']}@invalid", u["id"]),
        )
        uid = u["id"]
        c.execute("DELETE FROM profile_images WHERE user_id=%s", (uid,))
        c.execute(
            "UPDATE requests SET status='cancelled' WHERE user_id=%s AND status IN ('open','standby')",
            (uid,),
        )
        c.execute(
            "UPDATE seats SET status='cancelled_by_user' WHERE user_id=%s AND status IN ('paid','awaiting_payment')",
            (uid,),
        )
        for table in ("sessions", "codes", "notifications"):
            c.execute("DELETE FROM " + table + " WHERE user_id=%s", (uid,))
        c.execute("DELETE FROM attempts WHERE email=%s", (u["email"],))
        c.execute("DELETE FROM choices WHERE from_id=%s OR to_id=%s", (uid, uid))
        c.execute(
            "UPDATE feedback SET comment=NULL WHERE seat_id IN (SELECT id FROM seats WHERE user_id=%s)",
            (uid,),
        )
        c.execute(
            "UPDATE reports SET reason='[удалено]' WHERE from_id=%s OR to_id=%s",
            (uid, uid),
        )
        c.execute(
            "UPDATE users SET source=NULL,preferred_gender=NULL,priority_until=NULL WHERE id=%s",
            (uid,),
        )
        c.execute("UPDATE events SET props='{}' WHERE user_id=%s", (uid,))
        event(c, uid, "account_deleted")
    return red("/")


@app.post("/telegram")
def telegram(r: Request):
    u = require(r)
    bot = os.getenv("TELEGRAM_USERNAME")
    if not bot:
        return page(r, "Telegram", "Бот пока не настроен.")
    code = secrets.token_urlsafe(24)
    with db() as c:
        c.execute(
            "INSERT INTO codes VALUES (%s,%s,%s)",
            (code, u["id"], now() + timedelta(minutes=10)),
        )
    return page(
        r,
        "Подключение Telegram",
        f'<a class="cta" href="https://t.me/{e(bot)}?start=link_{code}">Открыть Telegram</a>',
    )


@app.get("/book")
def book(r: Request):
    if not r.state.user:
        return red("/signup")
    u = require(r)
    if u["status"] == "onboarding":
        return red("/profile")
    with db() as c:
        p = settings(c)
        slots = c.execute(
            "SELECT * FROM slots WHERE status='open' AND starts_at>now()+%s AND starts_at<now()+%s ORDER BY starts_at LIMIT %s",
            (
                timedelta(hours=p["cutoff_hours"]),
                timedelta(days=p["schedule_days"]),
                p["visible_slots"],
            ),
        ).fetchall()
        activities = [
            (a["name"], a["name"])
            for a in c.execute("SELECT name FROM activities WHERE active ORDER BY name")
        ]
    return page(
        r,
        "Ближайшие встречи",
        '<p class="lead">Выберите удобное время и занятие. Заявка бесплатна.</p><div class="meeting-grid">'
        + "".join(
            f'<article class="meeting-card">{artwork("Ужин")}<div class="meeting-content"><span class="section-kicker">ОТКРЫТА ЗАПИСЬ</span><h2>{meeting_date(s["starts_at"])}</h2>'
            + form(
                r,
                f"/book/{s['id']}",
                select("activity", "Занятие", activities),
                "Записаться",
            )
            + "</div></article>"
            for s in slots
        )
        + "</div>",
    )


@app.post("/book/{slot}")
async def book_post(r: Request, slot: int):
    u = require(r)
    f = await r.form()
    with db() as c:
        p = settings(c)
        s = c.execute(
            "SELECT * FROM slots WHERE id=%s AND status='open' AND starts_at>now()+%s FOR UPDATE",
            (slot, timedelta(hours=p["cutoff_hours"])),
        ).fetchone()
        c.execute("SELECT id FROM users WHERE id=%s FOR UPDATE", (u["id"],))
        n = c.execute(
            "SELECT count(*) n FROM requests WHERE user_id=%s AND status='open'",
            (u["id"],),
        ).fetchone()["n"]
        if not s or u["status"] != "active" or n >= p["max_open_requests"]:
            return page(r, "Заявка недоступна", "Проверьте сроки и количество заявок.")
        if not c.execute(
            "SELECT 1 FROM activities WHERE active AND name=%s", (f["activity"],)
        ).fetchone():
            raise HTTPException(400)
        result = c.execute(
            "INSERT INTO requests(user_id,slot_id,activity) VALUES (%s,%s,%s) ON CONFLICT(user_id,slot_id) DO UPDATE SET status='open',activity=excluded.activity,created_at=now(),at_cutoff=false WHERE requests.status='cancelled' RETURNING id",
            (u["id"], slot, f["activity"]),
        ).fetchone()
        if result:
            event(c, u["id"], "request_created")
    return red("/meetings")


@app.get("/meetings")
def meetings(r: Request):
    u = require(r)
    with db() as c:
        rows = c.execute(
            "SELECT s.*,l.starts_at,t.activity FROM seats s JOIN tables t ON t.id=s.table_id JOIN slots l ON l.id=t.slot_id WHERE s.user_id=%s AND s.visible_at<=now() ORDER BY l.starts_at DESC",
            (u["id"],),
        ).fetchall()
        reqs = c.execute(
            "SELECT r.*,s.starts_at,s.status slot_status FROM requests r JOIN slots s ON s.id=r.slot_id WHERE r.user_id=%s",
            (u["id"],),
        ).fetchall()
    return page(
        r,
        "Мои встречи",
        '<p><a href="/inbox">Проверить уведомления →</a></p><div class="meeting-grid">'
        + "".join(
            f'<article class="meeting-card">{artwork(s["activity"])}<div class="meeting-content"><span class="section-kicker">{meeting_date(s["starts_at"])}</span><h2>{e(s["activity"])}</h2><p class="muted">{e(status_label(s["status"]))} · {s["price"]} ₽</p><a class="cta" href="/seat/{s["id"]}">Открыть встречу →</a></div></article>'
            for s in rows
        )
        + '</div><div class="meeting-grid">'
        + "".join(
            f'<article class="meeting-card">{artwork(s["activity"])}<div class="meeting-content"><span class="section-kicker">ЗАЯВКА · {meeting_date(s["starts_at"])}</span><h2>{e(s["activity"])}</h2><p>{e(status_label(s["status"]))}</p>'
            + (
                form(r, f"/request/{s['id']}/cancel", "", "Отменить заявку")
                if s["status"] == "open" and s["slot_status"] == "open"
                else ""
            )
            + "</div></article>"
            for s in reqs
        )
        + '</div><a href="/book">Новая заявка →</a>',
    )


@app.get("/inbox")
def inbox(r: Request):
    u = require(r)
    with db() as c:
        rows = c.execute(
            "SELECT * FROM notifications WHERE user_id=%s ORDER BY id DESC", (u["id"],)
        ).fetchall()
        c.execute(
            "UPDATE notifications SET read_at=now() WHERE user_id=%s AND read_at IS NULL",
            (u["id"],),
        )
    return page(
        r,
        "Уведомления",
        "".join(
            f'<article><a href="{e(n["link"])}">{e(n["text"])}</a></article>'
            for n in rows
        )
        or "<p>Пока нет уведомлений.</p>",
    )


def seat_row(c, sid, u):
    s = c.execute(
        "SELECT s.*,t.activity,t.venue_id,t.slot_id,l.starts_at,v.name,v.address FROM seats s JOIN tables t ON t.id=s.table_id JOIN slots l ON l.id=t.slot_id JOIN venues v ON v.id=t.venue_id WHERE s.id=%s AND s.user_id=%s AND s.visible_at<=now()",
        (sid, u),
    ).fetchone()
    if not s:
        raise HTTPException(404)
    return s


@app.get("/seat/{sid}")
def seat(r: Request, sid: int):
    u = require(r)
    with db() as c:
        s = seat_row(c, sid, u["id"])
        p = settings(c)
        hours = (s["starts_at"] - now()).total_seconds() / 3600
        body = f'<article><h2>{e(s["activity"])} · {s["starts_at"].astimezone(MSK):%d.%m %H:%M}</h2><p>{e(status_label(s["status"]))}</p><p class="price">{s["price"]} ₽</p>'
        if s["status"] == "awaiting_payment" and s["deadline"] > now():
            body += form(
                r,
                f"/seat/{sid}/pay",
                "<p>Демо-версия: деньги не списываются.</p>",
                "Оплатить (тест)",
            )
        if s["status"] in ("paid", "attended", "no_show"):
            body += f'<p><a class="cta" href="/seat/{sid}/participants">Участники встречи →</a></p>'
        if s["status"] == "paid" and hours > 0:
            if hours <= p["reveal_hours"]:
                body += (
                    f'<h2>{e(s["name"])}</h2><p>{e(s["address"])}</p><p><a href="https://yandex.ru/maps/?text={quote(s["address"] + ", Москва")}">На карте →</a></p>'
                    + form(r, f"/seat/{sid}/confirm", "", "Я приду")
                )
            body += form(r, f"/seat/{sid}/cancel", "", "Не смогу")
        if s["status"] == "attended" and now() >= feedback_at(s["starts_at"], p):
            peers = c.execute(
                "SELECT u.id,u.name FROM seats s JOIN users u ON u.id=s.user_id WHERE s.table_id=%s AND s.user_id<>%s AND s.status='attended'",
                (s["table_id"], u["id"]),
            ).fetchall()
            body += form(
                r,
                f"/seat/{sid}/feedback",
                select("rating", "Оценка", [(i, "★" * i) for i in range(1, 6)])
                + '<label>Комментарий<textarea name="comment"></textarea></label>'
                + "".join(
                    f'<label><input type="checkbox" name="again" value="{x["id"]}">Хочу снова встретиться: {e(x["name"])}</label>'
                    for x in peers
                ),
                "Отправить отзыв",
            )
            for x in peers:
                mutual = c.execute(
                    "SELECT a.contact own,b.contact other FROM choices a JOIN choices b ON a.from_id=b.to_id AND a.to_id=b.from_id AND a.table_id=b.table_id WHERE a.from_id=%s AND a.to_id=%s AND a.table_id=%s",
                    (u["id"], x["id"], s["table_id"]),
                ).fetchone()
                if mutual:
                    body += f"<p>Взаимный выбор: {e(x['name'])}</p>" + form(
                        r,
                        f"/seat/{sid}/contact/{x['id']}",
                        field("contact", "Контакт"),
                        "Поделиться",
                    )
                    if mutual["own"] and mutual["other"]:
                        body += f"<p>Контакт: {e(mutual['other'])}</p>"
                body += form(
                    r,
                    f"/seat/{sid}/report/{x['id']}",
                    field("reason", f"Причина жалобы на {x['name']}")
                    + '<label><input type="checkbox" name="block">Заблокировать</label>',
                    "Пожаловаться",
                )
    return page(r, "Ваше место", body + "</article>")


@app.post("/seat/{sid}/{action}")
async def seat_action(r: Request, sid: int, action: str):
    u = require(r)
    f = await r.form()
    with db() as c:
        c.execute("SELECT id FROM seats WHERE id=%s FOR UPDATE", (sid,))
        s = seat_row(c, sid, u["id"])
        hours = (s["starts_at"] - now()).total_seconds() / 3600
        if (
            action == "pay"
            and s["status"] == "awaiting_payment"
            and s["deadline"] > now()
        ):
            c.execute(
                "UPDATE seats SET status='paid',paid_at=now() WHERE id=%s", (sid,)
            )
            event(c, u["id"], "seat_paid", {"seat_id": sid, "price_rub": s["price"]})
            notify(c, u["id"], f"paid:{sid}", "Место подтверждено!", f"/seat/{sid}")
        elif (
            action == "confirm"
            and s["status"] == "paid"
            and not s["confirmed"]
            and 0 < hours <= settings(c)["reveal_hours"]
        ):
            c.execute("UPDATE seats SET confirmed=true WHERE id=%s", (sid,))
            event(c, u["id"], "reconfirmed")
        elif (
            action == "cancel"
            and s["status"] in ("paid", "awaiting_payment")
            and hours > 0
        ):
            c.execute(
                "UPDATE seats SET status=%s WHERE id=%s",
                ("cancelled_by_user" if hours >= 24 else "late_cancel", sid),
            )
        elif (
            action == "feedback"
            and s["status"] == "attended"
            and now() >= feedback_at(s["starts_at"], settings(c))
        ):
            c.execute(
                "INSERT INTO feedback VALUES (%s,%s,%s) ON CONFLICT(seat_id) DO UPDATE SET rating=excluded.rating,comment=excluded.comment",
                (sid, int(f["rating"]), f.get("comment", "")[:2000]),
            )
            for peer in f.getlist("again"):
                c.execute(
                    "INSERT INTO choices(from_id,to_id,table_id) SELECT %s,user_id,%s FROM seats WHERE table_id=%s AND user_id=%s AND user_id<>%s AND status='attended' AND NOT EXISTS(SELECT 1 FROM blocks b WHERE (b.from_id=%s AND b.to_id=seats.user_id) OR (b.to_id=%s AND b.from_id=seats.user_id)) ON CONFLICT DO NOTHING",
                    (
                        u["id"],
                        s["table_id"],
                        s["table_id"],
                        int(peer),
                        u["id"],
                        u["id"],
                        u["id"],
                    ),
                )
            event(c, u["id"], "feedback_submitted", {"seat_id": sid})
            for peer in c.execute(
                "SELECT a.to_id FROM choices a JOIN choices b ON a.from_id=b.to_id AND a.to_id=b.from_id AND a.table_id=b.table_id WHERE a.from_id=%s AND a.table_id=%s",
                (u["id"], s["table_id"]),
            ):
                pair = sorted([u["id"], peer["to_id"]])
                key = f"mutual:{s['table_id']}:{pair[0]}:{pair[1]}"
                if not c.execute(
                    "SELECT 1 FROM notifications WHERE user_id=%s AND key=%s",
                    (u["id"], key),
                ).fetchone():
                    event(c, u["id"], "meet_again_mutual", {"table_id": s["table_id"]})
                for person in pair:
                    notify(
                        c,
                        person,
                        key,
                        "Взаимный выбор! Вы оба хотите встретиться снова.",
                    )
    return red(f"/seat/{sid}")


@app.post("/seat/{sid}/{action}/{peer}")
async def peer_action(r: Request, sid: int, action: str, peer: int):
    u = require(r)
    f = await r.form()
    with db() as c:
        s = seat_row(c, sid, u["id"])
        if (
            s["status"] != "attended"
            or peer == u["id"]
            or not c.execute(
                "SELECT 1 FROM seats WHERE table_id=%s AND user_id=%s AND status='attended'",
                (s["table_id"], peer),
            ).fetchone()
        ):
            raise HTTPException(403)
        if action == "report":
            c.execute(
                "INSERT INTO reports(from_id,to_id,reason) VALUES (%s,%s,%s)",
                (u["id"], peer, f["reason"][:2000]),
            )
            if f.get("block"):
                c.execute(
                    "INSERT INTO blocks VALUES (%s,%s) ON CONFLICT DO NOTHING",
                    (u["id"], peer),
                )
                c.execute(
                    "DELETE FROM choices WHERE (from_id=%s AND to_id=%s) OR (from_id=%s AND to_id=%s)",
                    (u["id"], peer, peer, u["id"]),
                )
            if (
                c.execute(
                    "SELECT count(DISTINCT from_id) n FROM reports WHERE to_id=%s AND NOT reviewed",
                    (peer,),
                ).fetchone()["n"]
                >= settings(c)["auto_suspend_reports"]
            ):
                c.execute("UPDATE users SET status='suspended' WHERE id=%s", (peer,))
            event(c, u["id"], "report_created")
        elif action == "contact":
            c.execute(
                "UPDATE choices a SET contact=%s WHERE a.from_id=%s AND a.to_id=%s AND a.table_id=%s AND EXISTS(SELECT 1 FROM choices b WHERE b.from_id=a.to_id AND b.to_id=a.from_id AND b.table_id=a.table_id)",
                (f["contact"][:200], u["id"], peer, s["table_id"]),
            )
    return red(f"/seat/{sid}")


@app.get("/admin")
def admin(r: Request):
    require(r, True)
    with db() as c:
        slots = c.execute(
            "SELECT s.*,(SELECT count(*) FROM requests WHERE slot_id=s.id) n FROM slots s ORDER BY starts_at DESC"
        ).fetchall()
    body = (
        '<div class="grid"><a class="pill" href="/admin/users">Пользователи</a><a class="pill" href="/admin/reports">Жалобы</a></div>'
        + form(
            r,
            "/admin/slot",
            field("starts", "Новая встреча (МСК)", "datetime-local"),
            "Добавить",
        )
    )
    for s in slots:
        body += f'<article><h2>{s["starts_at"].astimezone(MSK):%d.%m %H:%M}</h2><p>{e(status_label(s["status"]))} · Заявок: {s["n"]}</p><a href="/admin/slot/{s["id"]}">Открыть →</a></article>'
    return page(r, "Управление встречами", body + form(r, "/logout", "", "Выйти"))


@app.post("/admin/slot")
async def new_slot(r: Request):
    require(r, True)
    f = await r.form()
    with db() as c:
        c.execute(
            "INSERT INTO slots(starts_at) VALUES (%s) ON CONFLICT DO NOTHING",
            (datetime.fromisoformat(f["starts"]).replace(tzinfo=MSK),),
        )
    return red("/admin")


@app.get("/admin/slot/{slot}")
def admin_slot(r: Request, slot: int):
    require(r, True)
    with db() as c:
        s = c.execute("SELECT * FROM slots WHERE id=%s", (slot,)).fetchone()
        if not s:
            raise HTTPException(404)
        buckets = c.execute(
            "SELECT u.goal,u.budget,r.activity,count(*) n FROM requests r JOIN users u ON u.id=r.user_id WHERE slot_id=%s GROUP BY u.goal,u.budget,r.activity",
            (slot,),
        ).fetchall()
        body = (
            "<article>Категории заявок: "
            + "".join(
                f"<p>{e(b['goal'])} · бюджет {b['budget']} · {e(b['activity'])}: {b['n']}</p>"
                for b in buckets
            )
            + "</article>"
            + f"<p>{e(status_label(s['status']))}</p>"
            + form(r, f"/admin/slot/{slot}/cancel", "", "Отменить встречу")
        )
        if s["status"] in ("open", "matching"):
            body += form(r, f"/admin/slot/{slot}/run", "", "Запустить подбор")
        if s["status"] == "matching":
            for i, t in enumerate(s["result"]["tables"]):
                venues = c.execute(
                    "SELECT * FROM venues WHERE active AND activity=%s AND district=%s AND budget=%s AND max_size>=%s",
                    (t["activity"], t["district"], t["budget"], len(t["members"])),
                ).fetchall()
                members = c.execute(
                    "SELECT id,name,gender,goal,interests FROM users WHERE id=ANY(%s)",
                    (t["members"],),
                ).fetchall()
                body += (
                    f"<article><h2>Компания {i + 1} · {t['score']}</h2><p>{e(t.get('warning', ''))}</p>"
                    + "".join(
                        f"<p>#{m['id']} {e(m['name'])} · {e(m['interests'])}</p>"
                        for m in members
                    )
                    + form(
                        r,
                        f"/admin/slot/{slot}/venue",
                        f'<input type="hidden" name="index" value="{i}">'
                        + select(
                            "venue",
                            "Место",
                            [(v["id"], v["name"]) for v in venues],
                            t["venue"],
                        ),
                        "Назначить",
                    )
                    + "</article>"
                )
            body += form(
                r,
                f"/admin/slot/{slot}/move",
                field("user", "ID участника", "number")
                + select(
                    "target",
                    "Переместить в",
                    [
                        (i, f"Компания {i + 1}")
                        for i in range(len(s["result"]["tables"]))
                    ]
                    + [(-1, "Резерв")],
                ),
                "Переместить",
            )
            body += f"<article>Резерв: {e(s['result']['standby'])}</article>" + form(
                r,
                f"/admin/slot/{slot}/publish",
                '<label><input type="checkbox" name="override">Переопределить ограничения (кроме безопасности)</label><label>Причина<input name="reason"></label>',
                "Опубликовать",
            )
        for t in c.execute(
            "SELECT t.*,v.name FROM tables t JOIN venues v ON v.id=t.venue_id WHERE slot_id=%s",
            (slot,),
        ):
            body += (
                f"<article><h2>{e(t['name'])} · {e(t['activity'])}</h2><p>{e(status_label(t['status']))}</p>"
                + form(
                    r,
                    f"/admin/table/{t['id']}",
                    field("booking", "Бронь", value=t["booking"])
                    + field("minutes", "Минуты оператора", "number", t["minutes"]),
                )
            )
            for a in c.execute(
                "SELECT s.*,u.name FROM seats s JOIN users u ON u.id=s.user_id WHERE table_id=%s",
                (t["id"],),
            ):
                body += f"<p>{e(a['name'])} · {e(status_label(a['status']))}</p>"
                if a["status"] == "paid" and s["starts_at"] <= now():
                    body += form(
                        r,
                        f"/admin/attendance/{a['id']}",
                        select(
                            "status",
                            "Посещаемость",
                            [("attended", "Пришёл"), ("no_show", "Не пришёл")],
                        ),
                        "Отметить",
                    )
            if t["status"] not in ("cancelled", "done") and s["starts_at"] > now():
                standby = c.execute(
                    "SELECT u.id,u.name FROM requests r JOIN users u ON u.id=r.user_id WHERE r.slot_id=%s AND r.status='standby' AND u.status='active'",
                    (slot,),
                ).fetchall()
                if standby:
                    body += form(
                        r,
                        f"/admin/table/{t['id']}/fill",
                        select(
                            "user", "Резерв", [(x["id"], x["name"]) for x in standby]
                        ),
                        "Предложить место",
                    )
                body += form(r, f"/admin/table/{t['id']}/cancel", "", "Отменить стол")
            body += "</article>"
    return page(r, "Встреча", body)


@app.post("/admin/slot/{slot}/{action}")
async def admin_run(r: Request, slot: int, action: str):
    require(r, True)
    f = await r.form()
    with db() as c:
        s = c.execute("SELECT * FROM slots WHERE id=%s FOR UPDATE", (slot,)).fetchone()
        if not s:
            raise HTTPException(404)
        if action == "cancel" and s["status"] != "cancelled":
            c.execute("UPDATE slots SET status='cancelled' WHERE id=%s", (slot,))
            c.execute(
                "UPDATE requests SET status='cancelled' WHERE slot_id=%s AND status IN ('open','standby')",
                (slot,),
            )
            for table in c.execute(
                "SELECT id FROM tables WHERE slot_id=%s AND status NOT IN ('cancelled','done')",
                (slot,),
            ).fetchall():
                cancel_table(c, table["id"])
        elif action == "run" and s["status"] in ("open", "matching"):
            run(c, slot)
        elif action == "publish":
            if f.get("override") and not str(f.get("reason", "")).strip():
                raise HTTPException(400, "Укажите причину")
            try:
                publish(
                    c,
                    slot,
                    str(f.get("reason", "")).strip() if f.get("override") else None,
                )
            except ValueError as ex:
                return page(r, "Не удалось опубликовать", e(ex))
        elif action == "move" and s["status"] == "matching":
            result = s["result"]
            uid = int(f["user"])
            target = int(f["target"])
            lookup = {u["id"]: u for u in candidates(c, slot)}
            if uid not in lookup or target not in range(-1, len(result["tables"])):
                raise HTTPException(400)
            for table in result["tables"]:
                if uid in table["members"]:
                    table["members"].remove(uid)
            result["standby"] = [x for x in result["standby"] if x["id"] != uid]
            if target == -1:
                result["standby"].append({"id": uid, "reason": "Решение оператора"})
            else:
                result["tables"][target]["members"].append(uid)
            for table in result["tables"]:
                if not table["members"]:
                    continue
                group = [lookup[i] for i in table["members"]]
                if not valid(group, settings(c)):
                    table["warning"] = "Нарушены ограничения"
                else:
                    table.pop("warning", None)
                table["score"] = round(score(group, settings(c)), 3)
                common = districts(group)
                if common:
                    table["district"] = sorted(common)[0]
                table["venue"] = None
            result["tables"] = [t for t in result["tables"] if t["members"]]
            c.execute("UPDATE slots SET result=%s WHERE id=%s", (Jsonb(result), slot))
        elif action == "venue" and s["status"] == "matching":
            t = s["result"]["tables"][int(f["index"])]
            v = c.execute(
                "SELECT id FROM venues WHERE id=%s AND active AND activity=%s AND district=%s AND budget=%s AND max_size>=%s",
                (
                    int(f["venue"]),
                    t["activity"],
                    t["district"],
                    t["budget"],
                    len(t["members"]),
                ),
            ).fetchone()
            if not v:
                raise HTTPException(400)
            t["venue"] = v["id"]
            c.execute(
                "UPDATE slots SET result=%s WHERE id=%s", (Jsonb(s["result"]), slot)
            )
    return red(f"/admin/slot/{slot}")


@app.post("/admin/table/{tid}")
async def table_edit(r: Request, tid: int):
    require(r, True)
    f = await r.form()
    with db() as c:
        t = c.execute(
            "UPDATE tables SET booking=%s,minutes=%s WHERE id=%s RETURNING slot_id",
            (f["booking"], max(0, int(f["minutes"])), tid),
        ).fetchone()
    return red(f"/admin/slot/{t['slot_id']}")


@app.post("/admin/attendance/{sid}")
async def attendance(r: Request, sid: int):
    require(r, True)
    f = await r.form()
    status = f["status"]
    if status not in ("attended", "no_show"):
        raise HTTPException(400)
    with db() as c:
        s = c.execute(
            "UPDATE seats SET status=%s WHERE id=%s AND status='paid' AND table_id IN (SELECT t.id FROM tables t JOIN slots l ON l.id=t.slot_id WHERE l.starts_at<=now()) RETURNING *",
            (status, sid),
        ).fetchone()
        if s:
            event(c, s["user_id"], status)
    return red("/admin")


@app.get("/admin/venues")
def venues(r: Request):
    require(r, True)
    with db() as c:
        acts = [
            (a["name"], a["name"]) for a in c.execute("SELECT name FROM activities")
        ]
        rows = c.execute("SELECT * FROM venues ORDER BY id").fetchall()
        options = district_options(c, False)

    def inputs(v):
        return (
            field("name", "Название", value=v.get("name", ""))
            + field("address", "Адрес", value=v.get("address", ""))
            + select("district", "Район", options, v.get("district"))
            + select("budget", "Бюджет", [(i, i) for i in (1, 2, 3)], v.get("budget"))
            + select("activity", "Занятие", acts, v.get("activity"))
            + field("max_size", "Вместимость", "number", v.get("max_size", 6))
            + field("contact", "Контакт заведения", value=v.get("contact", "")).replace(
                " required", ""
            )
            + field(
                "fee", "Комиссия за гостя, ₽", "number", v.get("fee_per_guest_rub", 0)
            )
            + select(
                "active",
                "Статус",
                [(1, "Активно"), (0, "Неактивно")],
                int(v.get("active", True)),
            )
        )

    return page(
        r,
        "Места встреч",
        form(r, "/admin/activity", field("name", "Новое занятие"), "Добавить занятие")
        + "<article><h2>Новое место</h2>"
        + form(r, "/admin/venue/0", inputs({}), "Добавить")
        + "</article>"
        + "".join(
            "<article>" + form(r, f"/admin/venue/{v['id']}", inputs(v)) + "</article>"
            for v in rows
        ),
    )


@app.post("/admin/activity")
async def activity(r: Request):
    require(r, True)
    f = await r.form()
    with db() as c:
        c.execute(
            "INSERT INTO activities(name) VALUES (%s) ON CONFLICT DO NOTHING",
            (f["name"][:100],),
        )
    return red("/admin/venues")


@app.post("/admin/venue/{vid}")
async def venue(r: Request, vid: int):
    require(r, True)
    f = await r.form()
    vals = (
        f["name"],
        f["address"],
        f["district"],
        int(f["budget"]),
        f["activity"],
        int(f["max_size"]),
        bool(int(f["active"])),
        str(f.get("contact", ""))[:300],
        max(0, int(f.get("fee", 0))),
    )
    with db() as c:
        if vid:
            c.execute(
                "UPDATE venues SET name=%s,address=%s,district=%s,budget=%s,activity=%s,max_size=%s,active=%s,contact=%s,fee_per_guest_rub=%s WHERE id=%s",
                vals + (vid,),
            )
        else:
            c.execute(
                "INSERT INTO venues(name,address,district,budget,activity,max_size,active,contact,fee_per_guest_rub) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                vals,
            )
    return red("/admin/venues")


@app.get("/admin/settings")
def config(r: Request):
    if require(r, True)["role"] != "admin":
        raise HTTPException(403)
    with db() as c:
        p = settings(c)
    return page(
        r,
        "Настройки",
        '<p><a href="/admin/operators">Управление операторами →</a> · <a href="/admin/districts">Районы →</a></p>'
        + form(
            r,
            "/admin/settings",
            "".join(
                field(k, k, "text", v).replace(" required", "")
                if k == "help_contact"
                else field(k, k, "text", v)
                for k, v in p.items()
            ),
        ),
    )


@app.post("/admin/settings")
async def config_post(r: Request):
    if require(r, True)["role"] != "admin":
        raise HTTPException(403)
    f = await r.form()
    with db() as c:
        p = settings(c)
        new = {k: type(v)(f[k]) for k, v in p.items()}
        if (
            not 3 <= new["group_min"] <= new["group_target"] <= new["group_max"] <= 6
            or not 0 <= new["interest_weight"] <= 1
            or any(v < 0 for v in new.values() if isinstance(v, (int, float)))
            or not 0 <= new["feedback_next_day_hour"] <= 23
            or not new["cutoff_hours"]
            >= new["publish_hours"]
            > new["reveal_hours"]
            > new["reminder_hours"]
            or not 0
            < new["pay_window_hours"]
            <= new["publish_hours"] - new["reveal_hours"]
            or not 7 <= new["schedule_days"] <= 180
            or not 1 <= new["visible_slots"] <= 100
            or not new["auto_suspend_reports"] >= 1
            or not new["max_open_requests"] >= 1
        ):
            raise HTTPException(400)
        for k, v in new.items():
            c.execute(
                "INSERT INTO settings VALUES (%s,%s) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (k, Jsonb(v)),
            )
    return red("/admin/settings")


@app.get("/admin/users")
def users(r: Request):
    require(r, True)
    with db() as c:
        rows = c.execute(
            "SELECT id,name,email,status,birth,goal,gender,districts,budget,interests FROM users WHERE role='guest' AND status<>'deleted' AND (email ILIKE %s OR name ILIKE %s) ORDER BY id",
            ("%" + r.query_params.get("q", "") + "%",) * 2,
        ).fetchall()
    return page(
        r,
        "Пользователи",
        '<form method="get"><input name="q" placeholder="Поиск"><button>Найти</button></form>'
        + "".join(
            f"<article>{e(x['name'])} · {e(x['email'])} · {e(status_label(x['status']))}<p>{e(x['birth'])} · {e(x['goal'])} · {e(x['gender'])} · {e(x['districts'])} · {e(x['budget'])} · {e(x['interests'])}</p>"
            + form(
                r,
                f"/admin/user/{x['id']}",
                select(
                    "status",
                    "Статус",
                    [("active", "Активен"), ("suspended", "Приостановлен")],
                    x["status"],
                ),
            )
            + "</article>"
            for x in rows
        ),
    )


@app.post("/admin/user/{uid}")
async def user_edit(r: Request, uid: int):
    require(r, True)
    f = await r.form()
    if f["status"] not in ("active", "suspended"):
        raise HTTPException(400)
    with db() as c:
        c.execute(
            "UPDATE users SET status=%s WHERE id=%s AND role='guest' AND status<>'deleted'",
            (f["status"], uid),
        )
    return red("/admin/users")


@app.get("/admin/reports")
def reports(r: Request):
    require(r, True)
    with db() as c:
        rows = c.execute(
            "SELECT r.*,a.name reporter,b.name subject,b.status subject_status FROM reports r JOIN users a ON a.id=r.from_id JOIN users b ON b.id=r.to_id WHERE NOT reviewed ORDER BY r.id"
        ).fetchall()
    return page(
        r,
        "Жалобы",
        "".join(
            f"<article>#{x['from_id']} {e(x['reporter'])} → #{x['to_id']} {e(x['subject'])}: {e(x['reason'])} · {e(status_label(x['subject_status']))}"
            + form(
                r,
                f"/admin/report/{x['id']}",
                select(
                    "resolution",
                    "Решение",
                    [
                        ("dismiss", "Отклонить"),
                        ("suspend", "Приостановить аккаунт"),
                        ("reviewed", "Рассмотрено без изменения статуса"),
                    ],
                ),
                "Сохранить",
            )
            + "</article>"
            for x in rows
        ),
    )


@app.post("/admin/report/{rid}")
async def report_review(r: Request, rid: int):
    operator = require(r, True)
    f = await r.form()
    resolution = f.get("resolution", "reviewed")
    if resolution not in ("dismiss", "suspend", "reviewed"):
        raise HTTPException(400)
    with db() as c:
        row = c.execute(
            "UPDATE reports SET reviewed=true,reviewed_by=%s,reviewed_at=now(),resolution=%s WHERE id=%s AND NOT reviewed RETURNING to_id",
            (operator["id"], resolution, rid),
        ).fetchone()
        if row and resolution == "suspend":
            c.execute(
                "UPDATE users SET status='suspended' WHERE id=%s AND status<>'deleted' AND role='guest'",
                (row["to_id"],),
            )
    return red("/admin/reports")


@app.get("/admin/metrics")
def metrics(r: Request):
    require(r, True)
    from app.metrics import filters
    from app.metrics import metrics as calculate

    try:
        args = filters(r.query_params)
    except ValueError:
        raise HTTPException(400)
    begin, end, source, price = args
    with db() as c:
        values = calculate(c, *args)
        sources = [("", "Все источники")] + [
            (x["source"], x["source"])
            for x in c.execute(
                "SELECT DISTINCT source FROM users WHERE source IS NOT NULL ORDER BY source"
            )
        ]
        prices = [("", "Все цены")] + [
            (x["price"], x["price"])
            for x in c.execute("SELECT DISTINCT price FROM seats ORDER BY price")
        ]
    query = urlencode(
        dict(
            start=begin.date().isoformat(),
            end=(end.date() - timedelta(days=1)).isoformat(),
            source=source,
            price=price if price is not None else "",
        )
    )
    controls = (
        '<form method="get">'
        + field("start", "С", "date", begin.date())
        + field("end", "По", "date", end.date() - timedelta(days=1))
        + select("source", "Источник", sources, source)
        + select("price", "Стоимость", prices, price if price is not None else "")
        + "<button>Показать</button></form>"
    )
    return page(
        r,
        "Метрики",
        controls
        + '<div class="grid">'
        + "".join(
            f'<article><div class="price">{e(v)}</div>{e(k)}</article>'
            for k, v in values
        )
        + "</div>"
        + '<div class="meeting-grid">'
        + "".join(
            f'<p><a href="/admin/export/{x}?{e(query)}">CSV: {x}</a></p>'
            for x in ("events", "seats", "feedback")
        )
        + '<a href="/admin/venue-stats">Посещения заведений →</a>',
    )


def csv_response(name, columns, rows):
    output = io.StringIO()
    w = csv.writer(output)
    w.writerow(columns)

    def safe(value):
        return (
            "'" + value
            if isinstance(value, str) and value.startswith(("=", "+", "-", "@"))
            else value
        )

    w.writerows([[safe(x.get(k)) for k in columns] for x in rows])
    return PlainTextResponse(
        output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{name}.csv"'},
    )


@app.get("/admin/export/{name}")
def export(r: Request, name: str):
    require(r, True)
    if name not in ("events", "seats", "feedback"):
        raise HTTPException(404)
    from app.metrics import export_rows, filters

    try:
        args = filters(r.query_params)
    except ValueError:
        raise HTTPException(400)
    with db() as c:
        columns, rows = export_rows(c, name, *args)
    return csv_response(name, columns, rows)


@app.get("/admin/venue-stats")
def venue_stats(r: Request):
    require(r, True)
    with db() as c:
        rows = c.execute(
            "SELECT v.id,v.name,to_char(l.starts_at AT TIME ZONE 'Europe/Moscow','YYYY-MM') AS visit_month,count(*) FILTER (WHERE s.status='attended') guests FROM venues v JOIN tables t ON t.venue_id=v.id JOIN slots l ON l.id=t.slot_id JOIN seats s ON s.table_id=t.id GROUP BY v.id,visit_month ORDER BY visit_month DESC,v.name"
        ).fetchall()
    if r.query_params.get("csv"):
        return csv_response(
            "venue_stats", ["id", "name", "visit_month", "guests"], rows
        )
    return page(
        r,
        "Посещения заведений",
        '<a href="?csv=1">CSV</a>'
        + "".join(
            f"<article>{e(x['name'])} · {e(x['visit_month'])} · гостей: {x['guests']}</article>"
            for x in rows
        ),
    )


@app.get("/admin/operators")
def operators(r: Request):
    if require(r, True)["role"] != "admin":
        raise HTTPException(403)
    with db() as c:
        rows = c.execute(
            "SELECT id,email,role,status FROM users WHERE role IN ('admin','operator') ORDER BY id"
        ).fetchall()
    return page(
        r,
        "Команда",
        form(
            r,
            "/admin/operator",
            field("email", "Email", "email") + field("password", "Пароль", "password"),
            "Добавить оператора",
        )
        + "".join(
            f"<article>{e(x['email'])} · {e(x['role'])} · {e(status_label(x['status']))}</article>"
            for x in rows
        ),
    )


@app.post("/admin/operator")
async def new_operator(r: Request):
    if require(r, True)["role"] != "admin":
        raise HTTPException(403)
    f = await r.form()
    if len(f["password"]) < 8 or "@" not in f["email"]:
        raise HTTPException(400)
    with db() as c:
        u = c.execute(
            "INSERT INTO users(email,password,role,status) VALUES (%s,%s,'operator','active') ON CONFLICT DO NOTHING RETURNING id",
            (f["email"].strip().lower(), ph.hash(f["password"])),
        ).fetchone()
        if not u:
            return page(r, "Ошибка", "Этот email уже используется.")
    return red("/admin/operators")


@app.post("/telegram/unlink")
def unlink(r: Request):
    u = require(r)
    with db() as c:
        c.execute("UPDATE users SET chat_id=NULL WHERE id=%s", (u["id"],))
        c.execute("DELETE FROM codes WHERE user_id=%s", (u["id"],))
    return red("/profile")


@app.get("/admin/districts")
def district_admin(r: Request):
    if require(r, True)["role"] != "admin":
        raise HTTPException(403)
    with db() as c:
        rows = c.execute("SELECT * FROM districts ORDER BY label").fetchall()
    return page(
        r,
        "Районы",
        form(
            r,
            "/admin/district",
            field("code", "Код")
            + field("label", "Название")
            + select("active", "Статус", [(1, "Активен"), (0, "Неактивен")]),
        )
        + "".join(
            form(
                r,
                "/admin/district",
                f'<input type="hidden" name="code" value="{e(x["code"])}">'
                + field("label", "Название", value=x["label"])
                + select(
                    "active",
                    "Статус",
                    [(1, "Активен"), (0, "Неактивен")],
                    int(x["active"]),
                ),
            )
            for x in rows
        ),
    )


@app.post("/admin/district")
async def district_edit(r: Request):
    if require(r, True)["role"] != "admin":
        raise HTTPException(403)
    f = await r.form()
    if not f["code"].isalnum() and not all(x.isalnum() or x in "_-" for x in f["code"]):
        raise HTTPException(400)
    with db() as c:
        c.execute(
            "INSERT INTO districts VALUES (%s,%s,%s) ON CONFLICT(code) DO UPDATE SET label=excluded.label,active=excluded.active",
            (f["code"][:40], f["label"][:100], bool(int(f["active"]))),
        )
    return red("/admin/districts")


@app.post("/admin/table/{tid}/{action}")
async def table_action(r: Request, tid: int, action: str):
    require(r, True)
    f = await r.form()
    with db() as c:
        t = c.execute(
            "SELECT t.*,l.starts_at,v.district,v.budget,v.max_size FROM tables t JOIN slots l ON l.id=t.slot_id JOIN venues v ON v.id=t.venue_id WHERE t.id=%s FOR UPDATE OF t",
            (tid,),
        ).fetchone()
        if not t or t["status"] in ("done", "cancelled") or t["starts_at"] <= now():
            raise HTTPException(400)
        if action == "cancel":
            cancel_table(c, tid)
        elif action == "fill":
            uid = int(f["user"])
            p = settings(c)
            if not c.execute(
                "SELECT 1 FROM requests WHERE user_id=%s AND slot_id=%s AND status='standby' FOR UPDATE",
                (uid, t["slot_id"]),
            ).fetchone():
                raise HTTPException(400)
            members = [
                x["user_id"]
                for x in c.execute(
                    "SELECT user_id FROM seats WHERE table_id=%s AND status IN ('paid','awaiting_payment')",
                    (tid,),
                )
            ]
            lookup = {
                u["id"]: u for u in candidates(c, t["slot_id"], ("standby", "matched"))
            }
            if uid not in lookup or any(i not in lookup for i in members):
                raise HTTPException(400)
            group = [lookup[i] for i in members + [uid]]
            if (
                len(group) > min(t["target_size"], t["max_size"])
                or any(not pair(a, b, p) for a, b in combinations(group, 2))
                or any(abs(u["size"] - t["target_size"]) > 1 for u in group)
                or (t["target_size"] == 2 and len(group) == 2 and not valid(group, p))
                or any(
                    t["district"] not in u["districts"]
                    or t["budget"] != u["budget"]
                    or t["activity"] != u["activity"]
                    for u in group
                )
            ):
                raise HTTPException(400, "Несовместимый участник")
            deadline = min(
                t["starts_at"] - timedelta(hours=p["reveal_hours"]),
                now() + timedelta(hours=p["pay_window_hours"]),
            )
            if deadline <= now():
                raise HTTPException(400, "Слишком поздно")
            sid = make_seat(c, t["slot_id"], tid, uid, p, now(), deadline)
            for s in seat_notifications(c, tid):
                if s["id"] == sid:
                    match_notice(c, s)
        else:
            raise HTTPException(404)
    return red(f"/admin/slot/{t['slot_id']}")


@app.post("/request/{rid}/cancel")
def request_cancel(r: Request, rid: int):
    u = require(r)
    with db() as c:
        req = c.execute(
            "SELECT slot_id FROM requests WHERE id=%s AND user_id=%s", (rid, u["id"])
        ).fetchone()
        if not req:
            raise HTTPException(404)
        slot = c.execute(
            "SELECT status,starts_at FROM slots WHERE id=%s FOR UPDATE",
            (req["slot_id"],),
        ).fetchone()
        if slot["status"] == "open" and slot["starts_at"] > now() + timedelta(
            hours=settings(c)["cutoff_hours"]
        ):
            c.execute(
                "UPDATE requests SET status='cancelled' WHERE id=%s AND user_id=%s AND status='open'",
                (rid, u["id"]),
            )
    return red("/meetings")


@app.post("/profile/avatar")
async def upload_avatar(r: Request):
    u = require(r)
    if u["role"] != "guest":
        raise HTTPException(403)
    f = await r.form()
    upload = f.get("image")
    if not hasattr(upload, "read"):
        raise HTTPException(400, "Выберите фото")
    try:
        data = normalize(await upload.read(MAX_UPLOAD + 1))
    except ValueError as exc:
        return page(
            r,
            "Фото не загружено",
            e(exc) + "<p><a href='/profile'>Вернуться в профиль</a></p>",
        )
    with db() as c:
        c.execute(
            "INSERT INTO profile_images(user_id,image) VALUES (%s,%s) ON CONFLICT(user_id) DO UPDATE SET image=excluded.image,updated_at=now()",
            (u["id"], data),
        )
    return red("/profile")


@app.post("/profile/avatar/remove")
def remove_avatar(r: Request):
    u = require(r)
    with db() as c:
        c.execute("DELETE FROM profile_images WHERE user_id=%s", (u["id"],))
    return red("/profile")


def private_photo(c, uid):
    row = c.execute(
        "SELECT image FROM profile_images WHERE user_id=%s", (uid,)
    ).fetchone()
    if not row:
        raise HTTPException(404)
    return Response(
        bytes(row["image"]),
        media_type="image/jpeg",
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@app.get("/profile/avatar")
def own_avatar(r: Request):
    u = require(r)
    with db() as c:
        return private_photo(c, u["id"])


def participant_rows(c, s, u):
    if s["status"] not in ("paid", "attended", "no_show"):
        raise HTTPException(403)
    return c.execute(
        """SELECT u.id,u.name,u.interests,EXISTS(SELECT 1 FROM profile_images p WHERE p.user_id=u.id) has_image
    FROM seats s JOIN users u ON u.id=s.user_id WHERE s.table_id=%s AND s.user_id<>%s AND s.visible_at<=now()
    AND s.status IN ('paid','attended','no_show') AND u.status='active'
    AND NOT EXISTS(SELECT 1 FROM blocks b WHERE (b.from_id=%s AND b.to_id=u.id) OR (b.to_id=%s AND b.from_id=u.id))
    ORDER BY u.name,u.id""",
        (s["table_id"], u["id"], u["id"], u["id"]),
    ).fetchall()


@app.get("/seat/{sid}/participants")
def participants(r: Request, sid: int):
    u = require(r)
    with db() as c:
        s = seat_row(c, sid, u["id"])
        peers = participant_rows(c, s, u)
    body = f'<p class="lead">{e(s["activity"])} · {meeting_date(s["starts_at"])}</p><p class="muted">Здесь только участники, подтвердившие своё место оплатой.</p><div class="participant-grid">'
    for p in peers:
        body += (
            '<article class="participant-card">'
            + avatar_html(
                p, p["has_image"], f"/seat/{sid}/participants/{p['id']}/avatar"
            )
            + f'<h2>{e(p["name"])}</h2><div class="chips">'
            + "".join(
                f'<span class="interest-tag">{e(t)}</span>' for t in p["interests"]
            )
            + "</div></article>"
        )
    return page(
        r,
        "Участники встречи",
        body
        + (
            "</div>"
            if peers
            else "<p>Другие участники пока не подтвердили места.</p></div>"
        )
        + f'<p><a href="/seat/{sid}">← Назад к встрече</a></p>',
    )


@app.get("/seat/{sid}/participants/{uid}/avatar")
def participant_avatar(r: Request, sid: int, uid: int):
    u = require(r)
    with db() as c:
        s = seat_row(c, sid, u["id"])
        if uid not in {p["id"] for p in participant_rows(c, s, u)}:
            raise HTTPException(404)
        return private_photo(c, uid)
