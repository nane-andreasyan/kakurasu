"""Step-by-step event recording shared by the solvers.

A disabled recorder counts events but builds and keeps none, so benchmarks are
not distorted by tracing overhead. When a trace exceeds the cap, the first and
last halves are kept and ``Trace.total`` still reports the real event count.
"""
from collections import deque
from dataclasses import dataclass, field


@dataclass
class Event:
    step: int  # original position in the full stream, not the list index
    kind: str
    payload: dict
    explain: str


@dataclass
class Trace:
    events: list = field(default_factory=list)
    truncated: bool = False
    total: int = 0


class TraceRecorder:
    def __init__(self, enabled: bool, cap: int = 20_000):
        self.enabled = enabled
        self.cap = cap
        self._head_size = cap // 2
        self._head: list = []
        self._tail: deque = deque(maxlen=cap - self._head_size)
        self._total = 0

    def emit(self, kind: str, payload: dict, explain: str) -> None:
        step = self._total
        self._total += 1
        if not self.enabled:
            return
        event = Event(step, kind, payload, explain)
        if step < self._head_size:
            self._head.append(event)
        else:
            self._tail.append(event)

    def finish(self) -> Trace:
        if not self.enabled:
            return Trace([], False, self._total)
        # Each event is stored in exactly one of head/tail, and they are
        # disjoint, so concatenating never duplicates. Over cap the tail has
        # evicted the middle; at or under cap nothing has been evicted.
        return Trace(self._head + list(self._tail), self._total > self.cap, self._total)
