"""A kind's charts and the Analytics page travel between devices: the
scenarios of `civex.testing.charts`, run against projects in folders."""

from __future__ import annotations


from civex.testing import charts


def test_charts_and_the_page_travel(project, authority):
    assert charts.travels(project, authority) == []


def test_two_first_edits_of_the_page_settle_on_the_authoritys(project, authority):
    assert charts.two_first_edits(project, authority) == []
