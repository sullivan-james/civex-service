"""The one meter every transfer is counted and timed by."""

from __future__ import annotations

import ast
from pathlib import Path

import civex
from civex.domain.rates import RATE_WINDOW, Meter

MB = 1_000_000


class Clock:
    now = 100.0

    def __call__(self) -> float:
        return self.now


def test_the_speed_falls_to_nothing_when_nothing_moves():
    clock = Clock()
    meter = Meter(clock=clock)
    assert meter.rate == 0
    for _ in range(10):
        clock.now += 1
        meter.moved(3 * MB)
        rate = meter.rate
    assert rate == 3 * MB
    for _ in range(int(RATE_WINDOW) + 1):
        clock.now += 1
        rate = meter.rate
    assert rate == 0
    assert meter.done == 30 * MB


def test_a_burst_after_a_quiet_spell_is_not_a_speed():
    clock = Clock()
    meter = Meter(clock=clock)
    assert meter.rate == 0
    clock.now += 60  # a big file on its way, and nobody asked
    for _ in range(5):
        clock.now += 0.001
        meter.moved(12 * MB)
        rate = meter.rate
    assert 0 < rate < 1.1 * MB


def test_what_a_file_already_had_moves_the_bar_and_not_the_speed():
    clock = Clock()
    meter = Meter(clock=clock)
    assert meter.rate == 0
    clock.now += 1
    meter.moved(1 * MB)
    meter.settle(100 * MB)  # the other 99 came on an earlier try
    assert meter.done == 100 * MB
    assert meter.rate == 1 * MB
    meter.skipped(50 * MB)
    assert (meter.done, meter.rate) == (150 * MB, 1 * MB)


def test_it_reads_a_connections_count_from_where_it_stands():
    wire = [500]
    meter = Meter(lambda: wire[0])
    wire[0] = 800
    assert meter.done == 300
    meter.follow(None)
    wire[0] = 9000
    assert meter.done == 300
    meter.drop()
    assert meter.done == 0


def test_every_speed_comes_from_the_meter():
    """No other code works a speed out: whatever gives a `rate` reads it off a
    meter or passes on one already worked out."""
    root = Path(civex.__file__).parent
    wrong = []
    for path in root.rglob("*.py"):
        text = path.read_text("utf-8")
        if "SyncProgress(" not in text:
            continue
        for node in ast.walk(ast.parse(text)):
            if not isinstance(node, ast.Call):
                continue
            if getattr(node.func, "id", "") != "SyncProgress":
                continue
            for k in node.keywords:
                if k.arg == "rate" and ast.unparse(k.value).split(".")[-1] != "rate":
                    wrong.append(f"{path.name}:{node.lineno} {ast.unparse(k.value)}")
    assert not wrong
