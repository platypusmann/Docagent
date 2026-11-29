"""Stratified dev/test split, about 60/40.

Strata are the intended decision plus reason codes, so every reason code and
every band (for example amount review vs amount mismatch) lands in both splits
when it has at least 2 documents. A duplicate and its original form one group
and always share a split, otherwise the duplicate would not be detectable when
a split is run on its own.
"""

from __future__ import annotations

import random
from typing import TYPE_CHECKING

from docagent.reference_rules import MATCH

if TYPE_CHECKING:
    from docagent.generator.build import Doc

DEV_FRACTION = 0.6


def _intended_stratum(d: "Doc") -> str:
    if d.plant is None:
        return MATCH
    codes = "+".join(d.plant.codes)
    return d.plant.decision if not codes else f"{d.plant.decision}:{codes}"


def stratified_split(docs: list["Doc"], rng: random.Random) -> None:
    """Set d.split to dev or test on every doc, in place."""
    # Build groups: each duplicate joins its original.
    group_of: dict[int, list["Doc"]] = {}
    groups: list[list["Doc"]] = []
    for d in docs:
        if d.duplicate_of is not None:
            continue
        g = [d]
        groups.append(g)
        group_of[id(d)] = g
    for d in docs:
        if d.duplicate_of is not None:
            group_of[id(d.duplicate_of)].append(d)

    def key(g: list["Doc"]) -> str:
        # A group's stratum is its most specific member (the duplicate, if any).
        planted = [m for m in g if m.plant is not None]
        return _intended_stratum(planted[-1] if planted else g[0])

    strata: dict[str, list[list["Doc"]]] = {}
    for g in groups:
        strata.setdefault(key(g), []).append(g)

    for name in sorted(strata):
        members = strata[name]
        rng.shuffle(members)
        count = len(members)
        n_test = 0 if count < 2 else max(1, round(count * (1 - DEV_FRACTION)))
        for i, g in enumerate(members):
            for d in g:
                d.split = "test" if i < n_test else "dev"
