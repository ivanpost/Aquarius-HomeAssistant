"""Bounded passive Chn acknowledgement. Never polls or republishes a command."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone


@dataclass
class ChannelCommandReceipt:
    channel: int
    on: bool
    host: str
    revision: int
    at: str
    future: asyncio.Future[str]
    status: str = "pending"
    reason: str = "Команда отправлена. Ожидается подтверждение SENSOR.Chn."
    timer: asyncio.TimerHandle | None = None


class CommandTracker:
    def __init__(self, notify: Callable[[], None]) -> None:
        self.notify = notify
        self.pending: dict[int, ChannelCommandReceipt] = {}
        self.last: dict[int, ChannelCommandReceipt] = {}

    def begin(self, host: str, channel: int, on: bool, revision: int, timeout: float) -> ChannelCommandReceipt:
        if previous := self.pending.get(channel):
            self.finish(previous, "superseded", "Отправлена следующая команда этого канала; подтверждение предыдущей больше не ожидается.")
        loop = asyncio.get_running_loop()
        receipt = ChannelCommandReceipt(channel, on, host, revision, datetime.now(timezone.utc).isoformat(), loop.create_future())
        self.pending[channel] = self.last[channel] = receipt
        receipt.timer = loop.call_later(timeout, self.finish, receipt, "unconfirmed", "SENSOR.Chn не подтвердил состояние за время ожидания. Повтора команды не будет.")
        return receipt

    def finish(self, receipt: ChannelCommandReceipt, status: str, reason: str) -> None:
        if receipt.future.done():
            return
        if receipt.timer:
            receipt.timer.cancel()
        receipt.status, receipt.reason = status, reason
        if self.pending.get(receipt.channel) is receipt:
            self.pending.pop(receipt.channel)
        receipt.future.set_result(status)
        self.notify()

    def observe(self, host: str, revision: int, mask: int, retained: bool) -> None:
        if retained:
            return
        for receipt in tuple(self.pending.values()):
            if receipt.host == host and revision > receipt.revision and bool(mask & (1 << (receipt.channel - 1))) == receipt.on:
                target = "включение" if receipt.on else "выключение"
                self.finish(receipt, "confirmed", f"SENSOR.Chn подтвердил {target} канала {receipt.channel}.")

    def disconnect(self, host: str) -> None:
        for receipt in tuple(self.pending.values()):
            if receipt.host == host:
                self.finish(receipt, "unconfirmed", "Связь с брокером или контроллером прервана до подтверждения SENSOR.Chn. Команда не повторяется.")

    def close(self) -> None:
        for receipt in tuple(self.pending.values()):
            self.finish(receipt, "unconfirmed", "Интеграция выгружена до подтверждения SENSOR.Chn. Команда не повторяется.")
