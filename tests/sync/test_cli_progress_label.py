"""The command line's progress line shows the time left and what holds a transfer up."""

from civex.cli.sync import _progress_label
from civex.domain.sync import SENDING, SyncProgress
from civex.services import link_state


def test_the_label_shows_time_left_and_the_note():
    link_state.forget()
    p = SyncProgress(
        SENDING,
        1,
        4,
        bytes_done=1024 * 1024,
        rate=1024 * 1024,
        bytes_total=61 * 1024 * 1024,
    )
    assert "left" in _progress_label(p)
    link_state.waiting(30, "the server is busy")
    try:
        assert "waiting 30 s" in _progress_label(p)
    finally:
        link_state.forget()
