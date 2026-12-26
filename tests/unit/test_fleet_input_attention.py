"""Is a person needed here, and for how long — the attention axis.

The `fleet-input-attention` change. Kept apart from `test_fleet_state.py`
because it tests a different question against a different source: that file
asks *what is this session stopped on* (the log), this one asks *is the loop
running, and since when* (the runtime record).

Every threshold and every mapping asserted here was measured on 2026-08-28
against runtime 2.1.251 — the measurements are in the module docstring of
`set_orch.fleet.state` and in the change's `design.md`.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from set_orch.fleet import state as S
from set_orch.fleet.state import read_state


NOW = 1_800_000_000.0


def _record(status, *, age_seconds=None, **extra):
    rec = {"pid": 4242, "sessionId": "s", "entrypoint": "cli", **extra}
    if status is not None:
        rec["status"] = status
    if age_seconds is not None:
        rec["statusUpdatedAt"] = (NOW - age_seconds) * 1000.0
    return rec


def _finished_turn(tmp_path: Path) -> str:
    path = tmp_path / "finished.jsonl"
    path.write_text(json.dumps(
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "done"}]}}
    ) + "\n", encoding="utf-8")
    return str(path)


def _outstanding(tmp_path: Path, tool: str = "Bash") -> str:
    path = tmp_path / f"outstanding-{tool}.jsonl"
    path.write_text(json.dumps({
        "type": "assistant", "timestamp": "2026-08-28T00:00:00.000Z",
        "message": {"content": [{"type": "tool_use", "id": "t1", "name": tool}]},
    }) + "\n", encoding="utf-8")
    return str(path)


# --------------------------------------------------------------------------- #
# the four values, and the fifth answer
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("status,expected", [
    ("busy", S.ATTENTION_WORKING),
    ("shell", S.ATTENTION_BACKGROUND),
    ("idle", S.ATTENTION_INPUT),
    ("waiting", S.ATTENTION_PROMPT),
])
def test_each_runtime_status_maps_to_its_own_class(tmp_path, status, expected):
    st = read_state(_finished_turn(tmp_path), now=NOW, record=_record(status, age_seconds=30))
    assert st.attention == expected
    assert st.runtime_status == status


def test_a_backgrounded_command_IS_a_person_waiting(tmp_path):
    """The correction of 2026-08-28, and the wrong version is quoted because the
    direction is the lesson.

    This test used to assert `input_wait_seconds is None`, on the reasoning that
    a session with a background command is "not waiting for anybody". The
    runtime's own expression says otherwise, and it was already in hand:
    `base === "idle" && hasRunningBackgroundBash ? "shell" : base` — the BASE is
    idle — and `notify(R === "idle" || R === "shell", R === "busy")`.

    A command the agent LAUNCHED is not the agent working. A dev server runs for
    hours, and the person is needed the whole time. Reported from the live
    screen: a session waited 20 minutes with a question on it and carried no
    colour, because a `dev` server was still up.
    """
    st = read_state(_finished_turn(tmp_path), now=NOW, record=_record("shell", age_seconds=600))
    assert st.attention == S.ATTENTION_BACKGROUND
    assert st.background_running is True
    # It waits, it has an age, and it escalates like any other wait.
    assert st.input_wait_seconds == pytest.approx(600, abs=1)
    assert S.tone_for(st.input_wait_seconds) == S.TONE_RED


def test_a_permission_prompt_carries_its_reason_verbatim(tmp_path):
    st = read_state(
        _finished_turn(tmp_path), now=NOW,
        record=_record("waiting", age_seconds=5, waitingFor="permission prompt"),
    )
    assert st.attention == S.ATTENTION_PROMPT
    assert st.waiting_for == "permission prompt"


def test_a_headless_run_carrying_no_status_is_unmeasured_not_idle(tmp_path):
    """AC-5. Measured 2026-08-28 on runtime 2.1.251, and unchanged since the
    first measurement ten days earlier: `claude -p` registers a record with
    `entrypoint: "sdk-cli"` and NO `status` key at all.

    The fail direction is the point. Reading absence as `idle` would put a
    working orchestration agent on the screen as a person's problem, and the
    reader acts on that by interrupting work that was fine.
    """
    st = read_state(
        _finished_turn(tmp_path), now=NOW,
        record=_record(None, entrypoint="sdk-cli", statusUpdatedAt=(NOW - 900) * 1000.0),
    )
    assert st.attention == S.ATTENTION_UNMEASURED
    assert st.input_wait_seconds is None


def test_a_headless_record_is_not_an_UNRECOGNISED_status(tmp_path, caplog):
    """A missing key is a gap, not a surprise. Warning about it would fire on
    every headless agent in the fleet, which is how a real warning stops being
    read."""
    with caplog.at_level("WARNING"):
        read_state(_finished_turn(tmp_path), now=NOW,
                   record=_record(None, entrypoint="sdk-cli"))
    assert "status this build does not know" not in caplog.text


def test_no_record_at_all_is_unmeasured(tmp_path):
    st = read_state(_finished_turn(tmp_path), now=NOW, record=None)
    assert st.attention == S.ATTENTION_UNMEASURED
    assert st.runtime_status is None


def test_a_status_this_build_does_not_know_is_unmeasured_and_says_so(tmp_path, caplog):
    """A renamed value in a future runtime must not land on a neighbour.

    Mapping an unknown status onto `idle` would make the fleet look like it went
    quiet; onto `busy`, like it went silent. Both are calm readings of an event
    that is really *we stopped understanding the source*.
    """
    with caplog.at_level("WARNING"):
        st = read_state(
            _finished_turn(tmp_path), now=NOW, record=_record("hibernating", age_seconds=10)
        )
    assert st.attention == S.ATTENTION_UNMEASURED
    assert "hibernating" in caplog.text


def test_an_empty_status_is_unmeasured_without_a_warning(tmp_path, caplog):
    """Absent and empty are the same answer — nobody wrote one down — and neither
    deserves the alarm that an unrecognised VALUE does."""
    with caplog.at_level("WARNING"):
        st = read_state(_finished_turn(tmp_path), now=NOW, record=_record("", age_seconds=10))
    assert st.attention == S.ATTENTION_UNMEASURED
    assert "status this build does not know" not in caplog.text


# --------------------------------------------------------------------------- #
# where the duration comes from
# --------------------------------------------------------------------------- #

def test_an_idle_stamp_hours_old_is_the_length_of_the_wait(tmp_path):
    """AC-1, and it is the correction of a decision this repo took on 2026-08-18.

    An eleven-hour-old `idle` stamp was read as a stale field. It is a correctly
    recorded eleven-hour wait: the runtime writes the record when the status
    CHANGES, so the stamp is the age of the state.
    """
    st = read_state(_finished_turn(tmp_path), now=NOW, record=_record("idle", age_seconds=7200))
    assert st.attention == S.ATTENTION_INPUT
    assert st.input_wait_seconds == pytest.approx(7200, abs=1)


def test_the_logs_mtime_does_not_shorten_the_wait(tmp_path):
    """AC-2 — the exact shape measured in 2 of 10 live sessions on 2026-08-28:
    the log FILE was rewritten (mtime moved) while its newest entry stayed put,
    up to 90 minutes apart. A wait taken from mtime would have read as fresh.
    """
    log = _finished_turn(tmp_path)
    # The file is touched NOW; the record says the session went idle an hour ago.
    Path(log).touch()
    st = read_state(log, now=time.time(), record={
        "status": "idle", "statusUpdatedAt": (time.time() - 3600) * 1000.0,
    })
    assert st.input_wait_seconds == pytest.approx(3600, abs=5)
    # And the file's own age is still reported, under its own name, unchanged.
    assert st.last_movement_age < 5


def test_a_stamp_from_the_future_is_zero_not_negative(tmp_path):
    """Two machines' clocks, or one machine's clock moving. A negative wait sorts
    ahead of every real one and renders as a countdown."""
    st = read_state(_finished_turn(tmp_path), now=NOW, record=_record("idle", age_seconds=-60))
    assert st.input_wait_seconds == 0.0


def test_a_record_without_a_stamp_reports_the_class_and_no_duration(tmp_path):
    """The class is still known; only the age is not. Substituting zero would put
    a genuinely long wait in the calmest band."""
    st = read_state(_finished_turn(tmp_path), now=NOW, record=_record("idle"))
    assert st.attention == S.ATTENTION_INPUT
    assert st.input_wait_seconds is None
    assert S.tone_for(st.input_wait_seconds) is None


# --------------------------------------------------------------------------- #
# the measurement outranks the record
# --------------------------------------------------------------------------- #

def test_an_outstanding_question_tool_wins_over_an_idle_record(tmp_path):
    """AC-6. The log names a specific outstanding call; the record only says the
    loop is not running. The more specific claim wins, and both agree a person
    is needed anyway."""
    st = read_state(
        _outstanding(tmp_path, "AskUserQuestion"), now=NOW,
        record=_record("idle", age_seconds=30),
    )
    assert st.state == "asking"
    assert st.attention == S.ATTENTION_PROMPT


def test_an_asking_agent_with_no_record_still_gets_a_duration(tmp_path):
    """How long the question has been open is measurable from the log alone, and
    it is the honest fallback when the record says nothing."""
    st = read_state(_outstanding(tmp_path, "AskUserQuestion"), now=NOW, record=None)
    assert st.attention == S.ATTENTION_PROMPT
    assert st.input_wait_seconds is not None


def test_an_outstanding_call_beats_an_idle_record_and_names_the_disagreement(tmp_path):
    """AC-7. Until 2026-08-28 only a `waiting` record was named as contradicted,
    so the far more common `idle` disagreement was invisible — a contradiction
    nobody can see is one nobody will fix.
    """
    st = read_state(_outstanding(tmp_path), now=NOW, record=_record("idle", age_seconds=30))
    assert st.state == "working"
    assert st.attention == S.ATTENTION_WORKING
    assert st.declaration_ignored == "idle"
    assert st.input_wait_seconds is None


# --------------------------------------------------------------------------- #
# the escalation
# --------------------------------------------------------------------------- #

def test_the_three_bands():
    assert S.tone_for(9) == S.TONE_PLAIN       # AC-8
    assert S.tone_for(45) == S.TONE_AMBER      # AC-9
    assert S.tone_for(240) == S.TONE_RED       # AC-10


def test_the_band_edges_are_where_the_user_put_them():
    """LITERAL seconds, not the constants.

    Written this way after a mutation round: moving the thresholds to 20 s and
    200 s left `test_the_three_bands` green, because 9 / 45 / 240 stay in the
    same bands on either side. A boundary test phrased in terms of the constant
    it is checking asserts the mechanism and is silent about the result.
    """
    assert S.tone_for(14.9) == S.TONE_PLAIN
    assert S.tone_for(15.0) == S.TONE_AMBER
    assert S.tone_for(15.1) == S.TONE_AMBER
    assert S.tone_for(179.9) == S.TONE_AMBER
    assert S.tone_for(180.0) == S.TONE_RED
    assert S.tone_for(180.1) == S.TONE_RED


def test_an_unmeasured_wait_has_no_tone_rather_than_the_calmest_one():
    assert S.tone_for(None) is None


def test_the_thresholds_are_the_numbers_the_user_asked_for():
    """Held in a test because they are a decision, not an implementation detail:
    15 seconds to notice, 3 minutes to shout."""
    assert S.INPUT_WAIT_AMBER_SECONDS == 15
    assert S.INPUT_WAIT_RED_SECONDS == 180


# --------------------------------------------------------------------------- #
# the escalation goes COLD, not louder — the abandoned wait
# --------------------------------------------------------------------------- #

def test_a_wait_past_the_parked_threshold_goes_cold_rather_than_louder():
    """The user's report, 2026-08-28, and it is a design finding rather than a
    styling one.

    A project whose oldest session has waited two hours renders red forever, so
    the forty-second wait the reader is actually working with never surfaces. A
    two-hour wait and a forty-second wait are not the same fact at two volumes:
    the first is abandoned. Measured the same day on the live fleet, the session
    waiting 129.9 minutes had had no human input for 129.9 minutes, while the two
    the user was working with had human input 0.2 and 9.5 minutes ago.
    """
    assert S.tone_for(2690) == S.TONE_RED
    assert S.tone_for(2700) == S.TONE_PARKED
    assert S.tone_for(7200) == S.TONE_PARKED
    # 20 minutes is LIVE — the user's own report is what moved this number, and
    # the wrong value hid a session that had been waiting exactly that long.
    assert S.tone_for(20 * 60) == S.TONE_RED
    # And the band below is untouched — parking must not swallow a live wait.
    assert S.tone_for(200) == S.TONE_RED


def test_the_parked_threshold_is_forty_five_minutes():
    """Bracketed rather than measured: live at 20 minutes (the user's report),
    abandoned by an hour (their own description). It shipped at 15 minutes and
    was wrong in the direction that hides work."""
    assert S.INPUT_WAIT_PARKED_SECONDS == 2700


# --------------------------------------------------------------------------- #
# when a PERSON last wrote here
# --------------------------------------------------------------------------- #

def _log(tmp_path, entries) -> str:
    path = tmp_path / "human.jsonl"
    path.write_text("\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")
    return str(path)


def _human(ts: str, text: str = "csináld meg"):
    return {"type": "user", "timestamp": ts, "message": {"role": "user", "content": text}}


def _tool_result(ts: str):
    """A tool result wears the user's clothes — and is not a person."""
    return {"type": "user", "timestamp": ts, "toolUseResult": {"stdout": "ok"},
            "message": {"role": "user", "content": [{"type": "tool_result", "content": "ok"}]}}


def _agent_says(ts: str, text: str = "kész"):
    return {"type": "assistant", "timestamp": ts,
            "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}


def test_the_human_signal_is_the_last_person_entry(tmp_path):
    log = _log(tmp_path, [
        _human("2026-08-28T10:00:00.000Z"),
        _agent_says("2026-08-28T10:30:00.000Z"),
    ])
    st = read_state(log, now=_epoch("2026-08-28T11:00:00.000Z"), record=_record("idle", age_seconds=1))
    assert st.last_human_input_age == pytest.approx(3600, abs=2)


def test_a_tool_result_is_not_a_person(tmp_path):
    """The reassuring direction: reading tool traffic as human input would make
    every busy agent look freshly attended, which is exactly the session a
    reader could safely ignore."""
    log = _log(tmp_path, [
        _human("2026-08-28T10:00:00.000Z"),
        _tool_result("2026-08-28T10:59:00.000Z"),
    ])
    st = read_state(log, now=_epoch("2026-08-28T11:00:00.000Z"), record=_record("idle", age_seconds=1))
    assert st.last_human_input_age == pytest.approx(3600, abs=2)


def test_no_human_entry_in_the_tail_is_UNKNOWN_not_never(tmp_path):
    """The tail is bounded, so a session producing tool traffic for hours can
    push its last human message out of view. `None` means *not seen in what we
    read* — rendering it as neglect would be a claim nobody measured."""
    log = _log(tmp_path, [_agent_says("2026-08-28T10:59:00.000Z")])
    st = read_state(log, now=_epoch("2026-08-28T11:00:00.000Z"), record=_record("idle", age_seconds=1))
    assert st.last_human_input_age is None


def _epoch(ts: str) -> float:
    import datetime
    return datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()


def test_a_background_wait_parks_like_any_other(tmp_path):
    """Nothing special about it past the threshold either — a dev server left up
    overnight is an abandoned wait, not a permanent alarm."""
    st = read_state(_finished_turn(tmp_path), now=NOW, record=_record("shell", age_seconds=7200))
    assert S.tone_for(st.input_wait_seconds) == S.TONE_PARKED


def test_only_working_is_not_a_wait():
    """The one class that means a person is NOT needed."""
    assert S.ATTENTION_WORKING not in S.ATTENTION_WAITING_CLASSES
    assert set(S.ATTENTION_WAITING_CLASSES) == {
        S.ATTENTION_INPUT, S.ATTENTION_PROMPT, S.ATTENTION_BACKGROUND,
    }


def _ask_result(ts: str, answers: dict, *, with_tur: bool = True, old_wording: bool = False, is_error: bool = False):
    body = ", ".join(f'"{q}"="{a}"' for q, a in answers.items())
    prefix = "The user answered:" if old_wording else "Your questions have been answered:"
    block = {"type": "tool_result", "tool_use_id": "toolu_q", "content": f"{prefix} {body}. Continue."}
    if is_error:
        block["is_error"] = True
    entry = {"type": "user", "timestamp": ts, "message": {"role": "user", "content": [block]}}
    if with_tur:
        entry["toolUseResult"] = {
            "questions": [{"question": q} for q in answers],
            "answers": answers,
            "annotations": {},
        }
    return entry


def test_b418_person_question_answer_sets_human_input_age(tmp_path):
    """B-418: a person's answer to `AskUserQuestion` (terminal, Discord, or legacy wording)
    counts as human input, setting `last_human_input_age`."""
    now = _epoch("2026-08-28T11:00:00.000Z")
    from set_orch.fleet import relay_backfill as rb
    ti_single = {"questions": [{"header": "Ship", "question": "Ship?"}]}
    ti_multi = {"questions": [{"header": "Q1", "question": "Q1?"}, {"header": "Q2", "question": "Q2?"}]}
    for idx, entry in enumerate((
        _ask_result("2026-08-28T10:50:00.000Z", {"Ship?": "Yes"}),
        _ask_result("2026-08-28T10:50:00.000Z", {"Ship?": "Yes [via discord]"}),
        _ask_result("2026-08-28T10:50:00.000Z", {"Ship?": "Yes"}, with_tur=False, old_wording=True),
        _ask_result("2026-08-28T10:50:00.000Z", {"Q1?": "A [via auto-answer]", "Q2?": "B"}),
        _human("2026-08-28T10:50:00.000Z", rb.answer_line(ti_single, ["Yes"], ["discord"])),
        _human("2026-08-28T10:50:00.000Z", rb.answer_line(ti_multi, ["A", "B"], ["auto-answer", None])),
    )):
        case_dir = tmp_path / f"person-{idx}"
        case_dir.mkdir()
        log = _log(case_dir, [_agent_says("2026-08-28T10:40:00.000Z"), entry])
        st = read_state(log, now=now, record=_record("idle", age_seconds=1))
        assert st.last_human_input_age == pytest.approx(600, abs=2)


def test_b418_auto_answer_and_non_question_results_do_not_count_as_person(tmp_path):
    """B-418: an auto-answer decider reply (`[via auto-answer]`), a decider continuation,
    an errored tool result, or an ordinary Bash/Read output quoting answer text must NEVER
    count as a person writing into the session."""
    now = _epoch("2026-08-28T11:00:00.000Z")
    quoted_read = {
        "type": "user",
        "timestamp": "2026-08-28T10:55:00.000Z",
        "toolUseResult": {"type": "text", "file": {"filePath": "test.py"}},
        "message": {
            "role": "user",
            "content": [{"type": "tool_result", "content": 'Your questions have been answered: "Q?"="Yes".'}],
        },
    }
    decider_cont = _human(
        "2026-08-28T10:55:00.000Z",
        "The auto-answer chose this next step on the owner's behalf, from his standing rules. Continue with this instruction: run tests",
    )
    from set_orch.fleet import relay_backfill as rb
    ti_single = {"questions": [{"header": "Ship", "question": "Ship?"}]}
    ti_multi = {"questions": [{"header": "Q1", "question": "Q1?"}, {"header": "Q2", "question": "Q2?"}]}
    for idx, entry in enumerate((
        _ask_result("2026-08-28T10:55:00.000Z", {"Ship?": "TEAL [via auto-answer]"}),
        _ask_result("2026-08-28T10:55:00.000Z", {"Q1?": "A [via auto-answer]", "Q2?": "B [via auto-answer]"}),
        _ask_result("2026-08-28T10:55:00.000Z", {"Ship?": "TEAL [via auto-answer]"}, with_tur=False),
        _ask_result("2026-08-28T10:55:00.000Z", {"Ship?": "Yes"}, is_error=True),
        _human("2026-08-28T10:55:00.000Z", rb.answer_line(ti_single, ["TEAL"], ["auto-answer"])),
        _human("2026-08-28T10:55:00.000Z", rb.answer_line(ti_multi, ["A", "B"], ["auto-answer", "auto-answer"])),
        quoted_read,
        decider_cont,
    )):
        # With no earlier human turn: stays None
        none_dir = tmp_path / f"none-{idx}"
        none_dir.mkdir()
        log_none = _log(none_dir, [_agent_says("2026-08-28T10:40:00.000Z"), entry])
        st_none = read_state(log_none, now=now, record=_record("idle", age_seconds=1))
        assert st_none.last_human_input_age is None

        # With an earlier human turn at 10:00: keeps 3600s, never reset to 300s
        prev_dir = tmp_path / f"prev-{idx}"
        prev_dir.mkdir()
        log_prev = _log(prev_dir, [_human("2026-08-28T10:00:00.000Z"), entry])
        st_prev = read_state(log_prev, now=now, record=_record("idle", age_seconds=1))
        assert st_prev.last_human_input_age == pytest.approx(3600, abs=2)
