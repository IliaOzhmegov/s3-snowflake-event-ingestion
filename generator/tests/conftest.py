from __future__ import annotations

from datetime import date

import pytest

from event_generator.config import GeneratorConfig
from event_generator.generator import GeneratedFile, generate

END = date(2026, 12, 3)


@pytest.fixture(scope="session")
def default_files() -> list[GeneratedFile]:
    return generate(GeneratorConfig(end_date=END, seed=7))


@pytest.fixture(scope="session")
def clean_files() -> list[GeneratedFile]:
    """No injected edge cases: every line valid, unique and on time."""
    return generate(
        GeneratorConfig(end_date=END, seed=11, malformed_rate=0, duplicate_rate=0, late_rate=0)
    )
