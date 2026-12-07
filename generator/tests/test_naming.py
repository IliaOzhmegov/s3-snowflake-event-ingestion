from __future__ import annotations

import random
import re

from event_generator.generator import GeneratedFile
from event_generator.naming import EXTENSIONS, unique_names

DATE_LIKE = re.compile(r"20\d\d[-_]?[01]\d[-_]?[0-3]\d")


def _names(files: list[GeneratedFile]) -> list[str]:
    return [f.key.rsplit("/", 1)[1] for f in files]


def test_names_contain_no_dates(default_files: list[GeneratedFile]) -> None:
    assert not [n for n in _names(default_files) if DATE_LIKE.search(n)]


def test_names_are_not_sequential(default_files: list[GeneratedFile]) -> None:
    names = _names(default_files)
    # Sequential names (part-0001, part-0002, ...) collapse to one shape once digits are removed.
    shapes = {re.sub(r"\d", "", n) for n in names}
    assert len(shapes) > 0.9 * len(names)


def test_names_vary_in_shape_and_extension() -> None:
    names = unique_names(random.Random(0), 500)
    extensions = {("." + n.rsplit(".", 1)[1]) if "." in n else "" for n in names}
    assert extensions == set(EXTENSIONS)
    assert len({len(n) for n in names}) > 10


def test_unique_names_are_unique() -> None:
    names = unique_names(random.Random(1), 1000)
    assert len(names) == len(set(names)) == 1000
