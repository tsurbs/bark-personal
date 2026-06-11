"""Wall-clock step timing for a single agent turn (CLI debug mode)."""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

UNTRACKED = "(untracked)"


@dataclass
class TurnTimer:
    """Accumulates disjoint wall-clock segments of one turn.

    Segments never overlap, so their sum plus the untracked remainder
    equals the total wall-clock time of the turn.
    """

    durations: dict[str, float] = field(default_factory=dict)
    _start: float = field(default_factory=time.perf_counter)
    _end: float | None = None

    def record(self, name: str, seconds: float) -> None:
        self.durations[name] = self.durations.get(name, 0.0) + seconds

    @contextmanager
    def step(self, name: str) -> Iterator[None]:
        begin = time.perf_counter()
        try:
            yield
        finally:
            self.record(name, time.perf_counter() - begin)

    def finish(self) -> None:
        self._end = time.perf_counter()

    @property
    def total(self) -> float:
        return (self._end if self._end is not None else time.perf_counter()) - self._start

    def rows(self) -> list[tuple[str, float]]:
        """Steps in insertion order, plus the untracked remainder."""
        rows = list(self.durations.items())
        untracked = self.total - sum(self.durations.values())
        if untracked > 0.0005:
            rows.append((UNTRACKED, untracked))
        return rows
