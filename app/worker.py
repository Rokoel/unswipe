import json
import logging
import os

from apscheduler.schedulers.blocking import BlockingScheduler

from app.db import db, init
from app.notifier import TelegramNotifier
from app.service import tick, notify

logging.basicConfig(level=logging.INFO, format="%(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
TOKEN = os.getenv("TELEGRAM_TOKEN", "")
BASE = os.getenv("PUBLIC_URL", "http://localhost:8000").rstrip("/")


def deliver(notifier):
    with db() as c:
        rows = c.execute(
            "SELECT n.*,u.chat_id FROM notifications n JOIN users u ON u.id=n.user_id WHERE NOT n.sent AND u.chat_id IS NOT NULL AND u.status='active' ORDER BY n.id LIMIT 30"
        ).fetchall()
    for n in rows:
        try:
            notifier.send(n["chat_id"], n["text"] + "\n" + BASE + n["link"])
            with db() as c:
                c.execute("UPDATE notifications SET sent=true WHERE id=%s", (n["id"],))
        except Exception as exc:
            logging.warning(
                json.dumps(
                    {"event": "notification_failed", "error": type(exc).__name__}
                )
            )


def telegram(offset, notifier):
    if not TOKEN:
        return offset
    for update in notifier.call(
        "getUpdates", offset=offset, timeout=0, allowed_updates=["message"]
    ):
        offset = update["update_id"] + 1
        msg = update.get("message", {})
        text = msg.get("text", "")
        chat = msg.get("chat", {})
        if chat.get("type") != "private":
            continue
        if text.strip().split("@", 1)[0] == "/test":
            with db() as c:
                user = c.execute(
                    "SELECT id FROM users WHERE chat_id=%s AND status='active'",
                    (chat["id"],),
                ).fetchone()
                if user:
                    notify(
                        c,
                        user["id"],
                        f"telegram-test:{update['update_id']}",
                        "✅ Тестовое уведомление Unswipe. Система работает!",
                        "/inbox",
                    )
            if not user:
                notifier.send(
                    chat["id"], "Сначала подключите Telegram в профиле Unswipe."
                )
            continue
        if not text.startswith("/start link_"):
            continue
        with db() as c:
            code = c.execute(
                "DELETE FROM codes WHERE code=%s AND expires>now() RETURNING user_id",
                (text.removeprefix("/start link_"),),
            ).fetchone()
            if code:
                c.execute(
                    "UPDATE users SET chat_id=NULL WHERE chat_id=%s", (chat["id"],)
                )
                bound = c.execute(
                    "UPDATE users SET chat_id=%s WHERE id=%s AND status='active' RETURNING id",
                    (chat["id"], code["user_id"]),
                ).fetchone()
            else:
                bound = None
        if bound:
            notifier.send(chat["id"], "Telegram подключён к Unswipe.")
    deliver(notifier)
    return offset


def main():
    init()
    offset = 0
    notifier = TelegramNotifier(TOKEN)

    def job():
        nonlocal offset
        try:
            with db() as c:
                c.execute("SELECT pg_advisory_xact_lock(9012)")
                tick(c)
            offset = telegram(offset, notifier)
        except Exception as exc:
            logging.warning(
                json.dumps({"event": "worker_error", "error": type(exc).__name__})
            )

    scheduler = BlockingScheduler(timezone="UTC")
    scheduler.add_job(job, "interval", seconds=10, max_instances=1, coalesce=True)
    job()
    scheduler.start()


if __name__ == "__main__":
    main()
