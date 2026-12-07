"""Turns lifecycle stories into per-day NDJSON files of 2-16 KB.

Algorithm (days processed oldest first, so events only ever spill *forward*):
  1. Each event lands on the UTC day of its ``event_ts`` - or, with ``late_rate``, one day later
     (a late event). Events landing after the window haven't "arrived" yet and are dropped.
  2. For a day, draw a target file count N and a random byte target per file.
  3. Fill files from the day's pending lines (spilled from earlier days first), generating new
     stories that start within the day whenever the queue runs dry, until each file reaches its
     target. Targets are <= MAX_FILE_BYTES - MAX_LINE_BYTES, so the last line never overflows.
  4. Lines left over from the last story go into files that still have room (or an extra file),
     so no event of a story is ever silently lost.
Edge cases (duplicates, malformed lines) are injected as lines are produced.
"""

from __future__ import annotations

import random
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta

from event_generator.config import (
    MAX_FILE_BYTES,
    MAX_LINE_BYTES,
    MIN_FILE_BYTES,
    GeneratorConfig,
)
from event_generator.events import Event, StoryFactory
from event_generator.naming import unique_names


@dataclass(frozen=True, slots=True)
class Line:
    ts: datetime
    text: str

    @property
    def size(self) -> int:
        return len(self.text.encode()) + 1  # + newline


@dataclass(slots=True)
class _FileBuf:
    lines: list[Line] = field(default_factory=list)
    size: int = 0

    def add(self, line: Line) -> None:
        self.lines.append(line)
        self.size += line.size


@dataclass(frozen=True, slots=True)
class GeneratedFile:
    day: date
    key: str
    body: bytes
    line_count: int

    @property
    def size(self) -> int:
        return len(self.body)


@dataclass(frozen=True, slots=True)
class DayStats:
    day: date
    files: int
    lines: int
    bytes: int


def _day_start(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=UTC)


class _Generator:
    def __init__(self, config: GeneratorConfig) -> None:
        self.cfg = config
        self.rng = random.Random(config.seed)
        self.stories = StoryFactory(self.rng)
        self.days = config.day_list
        self.window_end = _day_start(self.days[-1] + timedelta(days=1))
        self.spill: dict[date, list[Line]] = defaultdict(list)

    # ---------- line production ----------
    def _to_lines(self, event: Event) -> list[Line]:
        text = event.to_json()
        if len(text.encode()) >= MAX_LINE_BYTES:  # pragma: no cover - guarded by schema size
            raise AssertionError(f"event line too long: {len(text)} bytes")
        if self.rng.random() < self.cfg.malformed_rate:
            # Truncated write: a realistic producer failure (cut mid-object, invalid JSON).
            text = text[: self.rng.randint(10, len(text) - 10)]
        lines = [Line(event.event_ts, text)]
        if self.rng.random() < self.cfg.duplicate_rate:
            lines.append(Line(event.event_ts, text))  # at-least-once delivery duplicate
        return lines

    def _landing_day(self, event: Event) -> date | None:
        landing = event.event_ts.date()
        if self.rng.random() < self.cfg.late_rate:
            landing += timedelta(days=1)
        return landing if landing <= self.days[-1] else None

    def _emit_story(self, day: date, pending: deque[Line]) -> None:
        start = _day_start(day) + timedelta(seconds=self.rng.uniform(0, 86_399))
        for event in self.stories.story(start):
            if event.event_ts >= self.window_end:
                continue  # in the future relative to the window: not happened yet
            landing = self._landing_day(event)
            if landing is None:
                continue  # will arrive after the window
            lines = self._to_lines(event)
            if landing == day:
                for line in lines:
                    pending.insert(self.rng.randint(0, len(pending)), line)
            else:
                self.spill[landing].extend(lines)

    # ---------- packing ----------
    def _target(self) -> int:
        return self.rng.randint(MIN_FILE_BYTES, MAX_FILE_BYTES - MAX_LINE_BYTES)

    def _fill(self, buf: _FileBuf, target: int, day: date, pending: deque[Line]) -> None:
        while buf.size < target:
            if not pending:
                self._emit_story(day, pending)
                continue
            buf.add(pending.popleft())

    def _pack_day(self, day: date) -> list[_FileBuf]:
        carried = self.spill.pop(day, [])
        self.rng.shuffle(carried)
        pending: deque[Line] = deque(carried)
        n_files = self.rng.randint(self.cfg.files_per_day_min, self.cfg.files_per_day_max)
        files: list[_FileBuf] = []
        for _ in range(n_files):
            buf = _FileBuf()
            self._fill(buf, self._target(), day, pending)
            files.append(buf)
        # Leftovers (tail of the last story, or more spilled lines than the targets absorbed).
        while pending:
            line = pending.popleft()
            roomiest = min(files, key=lambda f: f.size)
            if roomiest.size + line.size <= MAX_FILE_BYTES:
                roomiest.add(line)
            else:
                buf = _FileBuf()
                buf.add(line)
                self._fill(buf, self._target(), day, pending)
                files.append(buf)
        return files

    def run(self) -> list[GeneratedFile]:
        out: list[GeneratedFile] = []
        for day in self.days:
            bufs = self._pack_day(day)
            names = unique_names(self.rng, len(bufs))
            for buf, name in zip(bufs, names, strict=True):
                if not MIN_FILE_BYTES <= buf.size <= MAX_FILE_BYTES:  # pragma: no cover
                    raise AssertionError(f"file size {buf.size} outside bounds")
                ordered = sorted(buf.lines, key=lambda line: line.ts)
                body = "".join(f"{line.text}\n" for line in ordered).encode()
                key = f"{self.cfg.prefix}/dt={day.isoformat()}/{name}"
                out.append(GeneratedFile(day, key, body, len(ordered)))
        return out


def generate(config: GeneratorConfig) -> list[GeneratedFile]:
    """Generate all files for the configured window (pure: no I/O)."""
    return _Generator(config).run()


def summarize(files: list[GeneratedFile]) -> list[DayStats]:
    by_day: dict[date, list[GeneratedFile]] = defaultdict(list)
    for f in files:
        by_day[f.day].append(f)
    return [
        DayStats(day, len(fs), sum(f.line_count for f in fs), sum(f.size for f in fs))
        for day, fs in sorted(by_day.items())
    ]
