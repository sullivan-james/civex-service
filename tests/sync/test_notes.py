"""Notes and their threads travel between devices: the scenarios of
`civex.testing.notes`, run against projects in folders, and what a device on
the previous protocol is sent."""

from __future__ import annotations


from civex.testing import notes


def test_a_note_and_its_thread_travel(project, authority):
    assert notes.travels(project, authority) == []


def test_two_replies_at_once_are_two_replies(project, authority):
    assert notes.replies_at_once(project, authority) == []
