from kakurasu.trace import TraceRecorder


def test_disabled_recorder_keeps_nothing_but_counts():
    rec = TraceRecorder(enabled=False)
    for i in range(100):
        rec.emit("assign", {"i": i}, "because")
    t = rec.finish()
    assert t.events == [] and t.total == 100 and not t.truncated


def test_under_cap_keeps_everything_in_order():
    rec = TraceRecorder(enabled=True, cap=100)
    for i in range(100):
        rec.emit("assign", {"i": i}, "")
    t = rec.finish()
    assert not t.truncated and len(t.events) == 100
    assert [e.payload["i"] for e in t.events] == list(range(100))


def test_between_half_cap_and_cap_does_not_duplicate_events():
    # A 150-event trace with cap 200 (halves of 100) must not emit the middle 50 twice.
    rec = TraceRecorder(enabled=True, cap=200)
    for i in range(150):
        rec.emit("assign", {"i": i}, "")
    t = rec.finish()
    assert not t.truncated
    assert [e.payload["i"] for e in t.events] == list(range(150))
    assert [e.step for e in t.events] == list(range(150))


def test_over_cap_keeps_both_ends_and_reports_real_total():
    rec = TraceRecorder(enabled=True, cap=100)
    for i in range(1000):
        rec.emit("assign", {"i": i}, "")
    t = rec.finish()
    assert t.truncated and t.total == 1000 and len(t.events) == 100
    assert t.events[0].payload["i"] == 0 and t.events[-1].payload["i"] == 999
    assert [e.payload["i"] for e in t.events] == list(range(50)) + list(range(950, 1000))


def test_step_numbers_are_original_positions_not_list_indices():
    rec = TraceRecorder(enabled=True, cap=100)
    for i in range(1000):
        rec.emit("assign", {"i": i}, "")
    t = rec.finish()
    assert t.events[-1].step == 999
    assert all(e.step == e.payload["i"] for e in t.events)


def test_odd_cap_at_exactly_cap_keeps_every_event():
    rec = TraceRecorder(enabled=True, cap=5)
    for i in range(5):
        rec.emit("assign", {"i": i}, "")
    t = rec.finish()
    assert not t.truncated and [e.payload["i"] for e in t.events] == list(range(5))
