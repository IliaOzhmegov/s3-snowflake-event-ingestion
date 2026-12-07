"""Generator configuration: defaults, validation and file-size bounds."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

# "2KB-16KB" from the brief, as binary kilobytes.
MIN_FILE_BYTES = 2 * 1024
MAX_FILE_BYTES = 16 * 1024
# A single NDJSON line is always well below this; fill targets leave this much headroom so that the
# line which crosses the target can never push a file over MAX_FILE_BYTES.
MAX_LINE_BYTES = 1024


def default_end_date() -> date:
    """Yesterday (UTC): the most recent *complete* day."""
    return datetime.now(UTC).date() - timedelta(days=1)


@dataclass(frozen=True, slots=True)
class GeneratorConfig:
    days: int = 3
    end_date: date | None = None
    files_per_day_min: int = 20
    files_per_day_max: int = 60
    prefix: str = "events"
    seed: int | None = None
    malformed_rate: float = 0.01
    duplicate_rate: float = 0.02
    late_rate: float = 0.03

    def __post_init__(self) -> None:
        if self.days < 1:
            raise ValueError("days must be >= 1")
        if not 1 <= self.files_per_day_min <= self.files_per_day_max:
            raise ValueError("need 1 <= files_per_day_min <= files_per_day_max")
        for name in ("malformed_rate", "duplicate_rate", "late_rate"):
            value = getattr(self, name)
            if not 0.0 <= value < 1.0:
                raise ValueError(f"{name} must be in [0, 1)")
        if self.prefix.startswith("/") or self.prefix.endswith("/"):
            raise ValueError("prefix must not start or end with '/'")

    @property
    def resolved_end_date(self) -> date:
        return self.end_date or default_end_date()

    @property
    def day_list(self) -> list[date]:
        """Days to generate, oldest first."""
        end = self.resolved_end_date
        return [end - timedelta(days=offset) for offset in reversed(range(self.days))]
