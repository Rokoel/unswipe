"""Telegram transport interface and a recording fake for integration tests."""

from typing import Protocol

import httpx


class Notifier(Protocol):
    def send(self, chat_id: int, text: str) -> None: ...


class TelegramNotifier:
    def __init__(self, token):
        self.token = token

    def call(self, method, **data):
        response = httpx.post(
            f"https://api.telegram.org/bot{self.token}/{method}", json=data, timeout=15
        )
        response.raise_for_status()
        result = response.json()
        if not result["ok"]:
            raise RuntimeError("Telegram error")
        return result["result"]

    def send(self, chat_id, text):
        self.call("sendMessage", chat_id=chat_id, text=text)


class FakeNotifier:
    def __init__(self):
        self.messages = []

    def send(self, chat_id, text):
        self.messages.append((chat_id, text))
