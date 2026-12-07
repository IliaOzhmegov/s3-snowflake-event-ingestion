"""Unpredictable object names: no dates, no sequence numbers, varying shape and extension.

The day is expressed by the S3 prefix (dt=YYYY-MM-DD), never by the file name (ADR 0003).
"""

from __future__ import annotations

import random
import string
import uuid

EXTENSIONS = ("", ".json", ".ndjson", ".jsonl", ".log", ".txt", ".dat")
WORDS = ("evt", "ops", "batch", "part", "chunk", "dump", "stream", "x", "tmp", "out")
_B36 = string.digits + string.ascii_lowercase


def _hex(rng: random.Random, n: int) -> str:
    return f"{rng.getrandbits(4 * n):0{n}x}"


def _b36(rng: random.Random, n: int) -> str:
    return "".join(rng.choice(_B36) for _ in range(n))


def random_name(rng: random.Random) -> str:
    style = rng.randrange(5)
    if style == 0:
        stem = _hex(rng, 32)
    elif style == 1:
        stem = str(uuid.UUID(int=rng.getrandbits(128), version=4))
    elif style == 2:
        stem = f"{rng.choice(WORDS)}-{_hex(rng, rng.randint(6, 14))}"
    elif style == 3:
        stem = f"{rng.choice(WORDS)}_{_b36(rng, rng.randint(5, 12))}_{_hex(rng, 4)}"
    else:
        stem = _b36(rng, rng.randint(8, 24)).upper() if rng.random() < 0.3 else _b36(rng, 16)
    return stem + rng.choice(EXTENSIONS)


def unique_names(rng: random.Random, count: int) -> list[str]:
    names: set[str] = set()
    ordered: list[str] = []
    while len(ordered) < count:
        name = random_name(rng)
        if name not in names:
            names.add(name)
            ordered.append(name)
    return ordered
