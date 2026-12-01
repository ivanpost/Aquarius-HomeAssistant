"""Pure calendar rules for HA-owned Aquarius programs (no timers or replay)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

BLUEPRINT_PATH = "aquarius/channel_schedule_v1.yaml"
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


@dataclass(frozen=True)
class Program:
    channel_entity: str
    weekdays: tuple[str, ...]
    start_time: time
    minutes: int

    @classmethod
    def from_config(cls, config: dict) -> Program:
        # raw_config is HA's expanded blueprint configuration, also returned by
        # its automation/config websocket endpoint. No private blueprint fields.
        data = config["variables"]["aquarius_schedule"]
        days = tuple(data["weekdays"])
        start = time.fromisoformat(data["start_time"])
        minutes = data["minutes"]
        entity = data["channel_entity"]
        if (not days or any(day not in WEEKDAYS for day in days)
                or start.tzinfo or start.microsecond
                or isinstance(minutes, bool) or not isinstance(minutes, (int, float))
                or int(minutes) != minutes or not 1 <= minutes <= 999
                or not isinstance(entity, str) or not entity.startswith("switch.")):
            raise ValueError("Invalid Aquarius schedule inputs")
        return cls(entity, days, start, int(minutes))

    def slot(self, when: datetime) -> str:
        """One occurrence per local date, including the repeated DST hour."""
        return f"{when.date().isoformat()}T{self.start_time.isoformat()}"

    def due(self, triggered_at: datetime, now: datetime, zone: ZoneInfo) -> bool:
        """Only a fresh time trigger for the configured local wall clock is due."""
        if triggered_at.tzinfo is None or now.tzinfo is None:
            return False
        age = (now.astimezone(timezone.utc) - triggered_at.astimezone(timezone.utc)).total_seconds()
        local = triggered_at.astimezone(zone)
        planned = datetime.combine(local.date(), self.start_time, zone).replace(fold=local.fold)
        delay = (now.astimezone(timezone.utc) - planned.astimezone(timezone.utc)).total_seconds()
        return (0 <= age <= delay < 60 and WEEKDAYS[local.weekday()] in self.weekdays)

    def next_run(self, now: datetime, zone: ZoneInfo, last_slot: str | None = None) -> datetime | None:
        """Preview the next HA wall-clock trigger; nonexistent DST times are skipped.

        Both folds are checked, but an occurrence already handled that local day
        is never offered again. This computes a preview, not a second scheduler.
        """
        local = now.astimezone(zone)
        candidates = set()
        for offset in range(9):
            day = local.date() + timedelta(days=offset)
            if WEEKDAYS[day.weekday()] not in self.weekdays:
                continue
            for fold in (0, 1):
                at = datetime.combine(day, self.start_time, zone).replace(fold=fold)
                utc = at.astimezone(timezone.utc)
                if utc.astimezone(zone).replace(fold=fold) != at:
                    continue
                if utc > now.astimezone(timezone.utc) and self.slot(at) != last_slot:
                    candidates.add(utc)
        return min(candidates).astimezone(zone) if candidates else None
