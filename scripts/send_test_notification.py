"""Enqueue a real notification via the normal worker pipeline."""

import argparse
from uuid import uuid4
from app.db import db
from app.service import notify


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("email")
    args = parser.parse_args()
    with db() as c:
        u = c.execute(
            "SELECT id,chat_id FROM users WHERE email=%s AND status='active'",
            (args.email.lower(),),
        ).fetchone()
        if not u or not u["chat_id"]:
            parser.error("Account not found or Telegram not linked")
        notify(
            c,
            u["id"],
            "telegram-test:" + uuid4().hex,
            "✅ Тестовое уведомление Unswipe. Система работает!",
            "/inbox",
        )
    print("Queued. The worker will deliver the notification.")


if __name__ == "__main__":
    main()
