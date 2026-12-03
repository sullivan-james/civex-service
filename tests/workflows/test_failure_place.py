from civex.workflows.failure_place import failed_at, places_in


def test_a_traceback_and_a_compiler_line_name_the_place() -> None:
    assert places_in(
        'Traceback\n  File "measure.py", line 4, in <module>\nKeyError'
    ) == [("measure.py", 4)]
    assert ("main.c", 12) in places_in("./main.c:12:5: error: expected ;")


def test_a_failed_run_names_its_step_and_the_last_place() -> None:
    got = failed_at(
        "step 'measure': exit 1",
        'File "a.py", line 1\n  File "measure.py", line 4',
        [
            {"step_id": "load", "status": "success"},
            {"step_id": "measure", "status": "failed"},
        ],
    )
    assert got == {"step_id": "measure", "file": "measure.py", "line": 4}
    assert failed_at("boom", "", [{"step_id": "s", "status": "failed"}]) == {
        "step_id": "s",
        "file": None,
        "line": None,
    }
    assert failed_at(None, "", [{"step_id": "s", "status": "success"}]) is None
