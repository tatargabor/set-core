"""The digest builder — fixture transcripts, no model, no store.

OpenSpec change thread-ledger-find, tasks 1.1/1.2: person prompts by promptSource,
the dictation hand-over, the last text of each agent turn, edited paths, commits at
command position (the heredoc wrong pattern is a fixture), the end state, per-item
caps and the whole-digest cap.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from set_orch.threads import digest as dg

NOW = time.time()


def _ts(days: float = 1.0) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(NOW - days * 86400))


def r_user(text: str, days: float = 1.0, source: str = "typed") -> dict:
    record = {"type": "user", "timestamp": _ts(days),
              "message": {"role": "user", "content": text}}
    if source is not None:
        record["promptSource"] = source
    return record


def r_assistant_text(text: str, days: float = 1.0) -> dict:
    return {"type": "assistant", "timestamp": _ts(days),
            "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}


def r_tool_use(name: str, tool_input: dict, days: float = 1.0,
               tool_id: str = "t1") -> dict:
    return {"type": "assistant", "timestamp": _ts(days),
            "message": {"role": "assistant", "content": [
                {"type": "tool_use", "id": tool_id, "name": name, "input": tool_input}]}}


def r_tool_result(text: str, days: float = 1.0, tool_id: str = "t1") -> dict:
    return {"type": "user", "timestamp": _ts(days),
            "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": tool_id, "content": text}]}}


def write(tmp_path: Path, name: str, records) -> Path:
    path = tmp_path / f"{name}.jsonl"
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records),
                    encoding="utf-8")
    return path


def person_session() -> list:
    """Two typed prompts, an agent turn between them, one edited file."""
    return [
        r_user("please fix the login flow", 2),
        r_assistant_text("looking into it", 2),
        r_tool_use("Edit", {"file_path": "src/login.ts", "old_string": "a", "new_string": "b"}, 2),
        r_tool_result("edited", 2),
        r_assistant_text("the login flow is fixed now", 1.9),
        r_user("thanks, also add tests", 1.8),
        r_assistant_text("tests added", 1.8),
    ]


# --------------------------------------------------------------------------- #
# what a digest holds
# --------------------------------------------------------------------------- #

def test_a_person_session_reduces_to_prompts_turns_files_and_end_state(tmp_path):
    d = dg.build_digest(write(tmp_path, "s1", person_session()))
    assert d is not None
    assert d.typed_prompts == 2 and d.dictated == 0
    assert "PERSON: please fix the login flow" in d.text
    assert "PERSON: thanks, also add tests" in d.text
    assert "src/login.ts" in d.text
    assert "tests added" in d.text            # the closing text of the last turn
    assert "looking into it" not in d.text    # an EARLIER text block of the same turn
    assert d.ended == "after agent text"
    assert d.first_ts is not None and d.last_ts is not None


def test_a_queued_prompt_counts_and_an_sdk_prompt_does_not(tmp_path):
    records = [r_user("queued question", 2, source="queued"),
               r_assistant_text("answer", 2),
               r_user("sdk question", 1, source="sdk")]
    d = dg.build_digest(write(tmp_path, "s2", records))
    assert d.typed_prompts == 1
    assert "queued question" in d.text
    assert "sdk question" not in d.text


def test_an_sdk_only_transcript_builds_no_digest(tmp_path):
    """AC-3: a headless run has no person in it — no digest, so the finder never
    selects it."""
    records = [r_user("carry on", 2, source="sdk"),
               r_assistant_text("working", 2),
               r_user("more", 1, source="sdk")]
    assert dg.build_digest(write(tmp_path, "s3", records)) is None


# --------------------------------------------------------------------------- #
# the dictation hand-over (AC-1)
# --------------------------------------------------------------------------- #

DICTATION = "please order more packing foam for the workshop"


def dictation_session() -> list:
    return [
        r_user("hello", 2),
        r_assistant_text("hi", 2),
        r_tool_use("Bash", {"command": "set-copilot stop --print"}, 1.5, "d1"),
        r_tool_result("[set-copilot] capturing\n" + DICTATION + "\n[done]", 1.5, "d1"),
        r_assistant_text("heard you", 1.5),
    ]


def test_a_dictated_prompt_is_carried_as_dictated(tmp_path):
    d = dg.build_digest(write(tmp_path, "s4", dictation_session()))
    assert d is not None and d.dictated == 1
    assert "PERSON (dictated): " + DICTATION in d.text
    # the bracket lines of the hand-over are dropped, not quoted
    assert "[set-copilot]" not in d.text


def test_an_ordinary_bash_result_is_not_a_dictation(tmp_path):
    records = [r_user("run the tests", 2),
               r_tool_use("Bash", {"command": "pytest"}, 2),
               r_tool_result("3 passed", 2),
               r_user("good", 2)]
    d = dg.build_digest(write(tmp_path, "s5", records))
    assert d.dictated == 0 and "3 passed" not in d.text


# --------------------------------------------------------------------------- #
# commits at command position (AC-2)
# --------------------------------------------------------------------------- #

def test_a_heredoc_body_containing_git_commit_lists_no_commit(tmp_path):
    """AC-2: a command that writes a file whose text contains the words `git commit`
    is not a commit — the wrong pattern of the first prototype, held as a fixture."""
    command = ("cat > fixture.sh <<'EOF'\ngit commit -m \"not a real subject here\"\nEOF\n"
               "echo done")
    records = [r_user("write the fixture", 2),
               r_tool_use("Bash", {"command": command}, 2),
               r_tool_result("", 2),
               r_user("done", 2)]
    d = dg.build_digest(write(tmp_path, "s6", records))
    assert "COMMITS MADE: none" in d.text
    assert "not a real subject" not in d.text


def test_a_quoted_mention_of_git_commit_lists_no_commit(tmp_path):
    records = [r_user("check the docs", 2),
               r_tool_use("Bash", {"command": 'echo "remember to run git commit later"'}, 2),
               r_tool_result("", 2),
               r_user("ok", 2)]
    d = dg.build_digest(write(tmp_path, "s7", records))
    assert "COMMITS MADE: none" in d.text


def test_git_dash_c_commit_at_command_position_yields_the_subject(tmp_path):
    records = [r_user("ship it", 2),
               r_tool_use("Bash", {"command": 'git -C /x/acme-app commit -m "subject here"'
                                            " --allow-empty"}, 2),
               r_tool_result("", 2),
               r_user("good", 2)]
    d = dg.build_digest(write(tmp_path, "s8", records))
    assert "COMMITS MADE: subject here" in d.text


def test_a_commit_after_a_separator_counts_and_a_subagent_record_does_not(tmp_path):
    command = "make build && git commit -m 'release the built bundle'"
    records = [
        r_user("build and ship", 2),
        {"type": "assistant", "timestamp": _ts(2), "isSidechain": True,
         "message": {"role": "assistant", "content": [
             {"type": "tool_use", "id": "side1", "name": "Bash",
              "input": {"command": "git commit -m \"sidechain commit subject\""}}]}},
        r_tool_use("Bash", {"command": command}, 2),
        r_tool_result("", 2),
        r_user("done", 2),
    ]
    d = dg.build_digest(write(tmp_path, "s9", records))
    assert "release the built bundle" in d.text
    assert "sidechain" not in d.text            # subagent records are left out


# --------------------------------------------------------------------------- #
# commit detection — the review round's wrong inputs
# --------------------------------------------------------------------------- #

def test_a_separator_inside_a_quoted_string_is_not_a_command_separator(tmp_path):
    """The wrong pattern held: quoted spans were not blanked before the commit
    pattern, so `echo "x; git commit -m foo"` and a multi-line `-m "…\ngit commit…"`
    were read as commits."""
    command = ('echo "x; git commit -m not a real subject here"\n'
               'printf "header text\n; git commit -m also not real\nfooter"\n'
               'echo done')
    records = [r_user("check the output", 2),
               r_tool_use("Bash", {"command": command}, 2),
               r_tool_result("", 2),
               r_user("ok", 2)]
    d = dg.build_digest(write(tmp_path, "s-qa", records))
    assert "COMMITS MADE: none" in d.text
    assert "not a real subject" not in d.text


def test_a_commit_message_from_a_heredoc_takes_the_bodys_first_line(tmp_path):
    """The wrong pattern held: `git commit -m "$(cat <<'EOF'…)"` yielded the subject
    `$(cat ` — the command text, not the message."""
    command = ("git commit -m \"$(cat <<'EOF'\n"
               "release the brass lantern now\n"
               "\n"
               "a longer body line that is not the subject\n"
               "EOF\n"
               ")\"\n"
               "echo done")
    records = [r_user("ship it", 2),
               r_tool_use("Bash", {"command": command}, 2),
               r_tool_result("", 2),
               r_user("good", 2)]
    d = dg.build_digest(write(tmp_path, "s-qb", records))
    assert "COMMITS MADE: release the brass lantern now" in d.text
    assert "$(cat " not in d.text


def test_a_here_string_is_not_a_heredoc_opener(tmp_path):
    """The wrong pattern held: a bare-word here-string `cat <<<WORD` read as `<<`
    plus the tag WORD (the match starting at the SECOND `<`), so the following lines
    were swallowed as a heredoc body — and a real commit on the next line vanished
    from the digest. The earlier `<<<"$x"` fixture never matched the old pattern
    either way, so it could not fail; the bare-word form could and did."""
    records = [r_user("print and ship", 2),
               r_tool_use("Bash", {"command": 'cat <<<HEREDOCTAG\n'
                            'git commit -m "first subject after a here string"\n'
                            'echo done'}, 2, "h1"),
               r_tool_result("", 2, "h1"),
               r_tool_use("Bash", {"command": "cat <<<'HEREDOCTAG'\n"
                            'git commit -m "second subject after a quoted here string"\n'
                            'echo done'}, 2, "h2"),
               r_tool_result("", 2, "h2"),
               r_user("ok", 2)]
    d = dg.build_digest(write(tmp_path, "s-qc", records))
    assert "first subject after a here string" in d.text
    assert "second subject after a quoted here string" in d.text


def test_commit_tree_and_commit_graph_are_not_commits(tmp_path):
    """The wrong pattern held: `commit\\b` matched at the hyphen of `commit-tree`,
    so a tree or graph write was counted as a commit."""
    command = "git commit-tree HEAD^{tree} -m x\n git commit-graph write\ntrue"
    records = [r_user("write the tree", 2),
               r_tool_use("Bash", {"command": command}, 2),
               r_tool_result("", 2),
               r_user("done", 2)]
    d = dg.build_digest(write(tmp_path, "s-qd", records))
    assert "COMMITS MADE: none" in d.text


# --------------------------------------------------------------------------- #
# the second review round's wrong inputs
# --------------------------------------------------------------------------- #

def _commits_of(tmp_path, name, command) -> "dg.Digest":
    records = [r_user("ship it", 2),
               r_tool_use("Bash", {"command": command}, 2),
               r_tool_result("", 2),
               r_user("good", 2)]
    return dg.build_digest(write(tmp_path, name, records))


def test_a_quoted_dash_c_path_hides_no_commit(tmp_path):
    """The wrong pattern held: quoted spans were blanked with SPACES — itself a
    separator — so a quoted shell word fell apart and the commit vanished. The
    filler is `_`, a non-separator of the same length. The quoted `-C` path is the
    review's own fixture; the quoted assignment VALUE is the form that still fails
    under a space filler (the assignment's `\\S+` cannot span the blanked span)."""
    d = _commits_of(tmp_path, "s-r1", 'git -C "/x/acme-app" commit -m "subject here"')
    assert "COMMITS MADE: subject here" in d.text
    d = _commits_of(tmp_path, "s-r1b",
                    'OWNER="quoted value" git commit -m "subject after a quoted var"')
    assert "COMMITS MADE: subject after a quoted var" in d.text


def test_an_apostrophe_inside_a_shell_comment_blanks_only_the_comment(tmp_path):
    """The wrong pattern held: `#` was not a comment, so the apostrophe in
    `# don't forget` flipped the quote state and the REAL commit on the next line
    was blanked away with the rest of the command."""
    d = _commits_of(tmp_path, "s-r2",
                    "echo ok  # don't forget the notes\n"
                    'git commit -m "subject after a commented line"')
    assert "COMMITS MADE: subject after a commented line" in d.text


def test_a_commit_after_then_is_at_command_position(tmp_path):
    d = _commits_of(tmp_path, "s-r3",
                    'if true; then git commit -m "subject in the then branch"; fi')
    assert "COMMITS MADE: subject in the then branch" in d.text


def test_a_commit_after_do_is_at_command_position(tmp_path):
    d = _commits_of(tmp_path, "s-r4",
                    'for i in 1 2; do git commit -m "subject inside the loop"; done')
    assert "COMMITS MADE: subject inside the loop" in d.text


def test_a_commit_after_else_is_at_command_position(tmp_path):
    d = _commits_of(tmp_path, "s-r5",
                    'if false; then echo no; '
                    'else git commit -m "subject in the else branch"; fi')
    assert "COMMITS MADE: subject in the else branch" in d.text


def test_a_commit_after_leading_name_value_assignments_is_at_command_position(tmp_path):
    d = _commits_of(tmp_path, "s-r6",
                    "CI_RUN=1 OWNER=acme git commit -m \"subject after assignments\"")
    assert "COMMITS MADE: subject after assignments" in d.text


def test_a_commit_with_a_dash_c_option_before_the_verb_is_counted(tmp_path):
    d = _commits_of(tmp_path, "s-r7",
                    'git -c core.hooksPath=/dev/null commit -m "subject with a config"')
    assert "COMMITS MADE: subject with a config" in d.text


def test_a_commit_with_dash_c_path_and_dash_c_config_options_is_counted(tmp_path):
    d = _commits_of(tmp_path, "s-r8",
                    'git -C /x/acme-app -c core.hooksPath=/dev/null commit '
                    '-m "subject with both options"')
    assert "COMMITS MADE: subject with both options" in d.text


def test_the_subject_comes_from_the_dash_m_after_the_commit_not_anywhere(tmp_path):
    """The wrong pattern held: the subject was the first `-m` ANYWHERE in the
    command, so `grep -m 5 x; git commit -m "real subject"` yielded `5 x; git
    commit -m ` — grep's argument, not the commit's."""
    d = _commits_of(tmp_path, "s-r9", 'grep -m 5 x; git commit -m "real subject"')
    assert "COMMITS MADE: real subject" in d.text
    assert "5 x" not in d.text


def test_digest_header_cuts_a_file_path_at_200(tmp_path):
    """The wrong pattern held: nothing capped a file path in the digest header lines
    — a 300 character path went in whole. (The subject's own `[:200]` was dead code —
    every subject is already capped at 120 by the parser — and its half of this test
    could not fail, so both are gone.)"""
    long_path = "src/" + "d" * 320 + ".ts"
    records = [r_user("write and ship", 2),
               r_tool_use("Write", {"file_path": long_path, "content": "x"}, 2),
               r_user("done", 2)]
    d = dg.build_digest(write(tmp_path, "s-qe", records))
    files_line = next(l for l in d.text.split("\n") if l.startswith("FILES"))
    assert long_path not in files_line
    assert long_path[:200] in files_line


# --------------------------------------------------------------------------- #
# caps
# --------------------------------------------------------------------------- #

def test_a_pasted_document_is_capped_per_prompt(tmp_path):
    pasted = "fillerword " * 20000
    records = [r_user(pasted, 2), r_assistant_text("seen", 2), r_user("and now", 2)]
    d = dg.build_digest(write(tmp_path, "s10", records))
    person_line = next(l for l in d.text.split("\n") if l.startswith("[") and "PERSON" in l)
    assert len(person_line) < 2600


def test_the_whole_digest_is_capped_with_a_left_out_line(tmp_path):
    records = []
    for i in range(400):
        records.append(r_user(f"prompt number {i} " + "x" * 400, 3))
        records.append(r_assistant_text(f"turn {i} " + "y" * 400, 3))
    d = dg.build_digest(write(tmp_path, "s11", records), digest_chars=20000)
    assert len(d.text) <= 20000
    assert "items left out" in d.text
    assert d.text.startswith("SESSION ")       # the header lines are kept whole


# --------------------------------------------------------------------------- #
# the end state
# --------------------------------------------------------------------------- #

def test_the_end_state_names_the_unsettled_tool(tmp_path):
    records = [r_user("go", 2), r_assistant_text("working", 2),
               r_tool_use("Bash", {"command": "pytest"}, 2)]
    d = dg.build_digest(write(tmp_path, "s12", records))
    assert d.ended == "cut off inside tool Bash"


def test_a_tool_result_settles_the_end_state(tmp_path):
    records = [r_user("go", 2), r_tool_use("Bash", {"command": "pytest"}, 2),
               r_tool_result("ok", 2), r_assistant_text("done", 2)]
    d = dg.build_digest(write(tmp_path, "s13", records))
    assert d.ended == "after agent text"


# --------------------------------------------------------------------------- #
# third review round, fixed by hand (2026-12-07)
# --------------------------------------------------------------------------- #

def _commit_of(command):
    """None when the command holds no commit at command position, else its subject."""
    from set_orch.threads import digest as _d
    stripped = _d.strip_heredocs(command)
    match = _d.COMMIT_AT.search(_d.blank_quotes(stripped))
    if match is None:
        return None
    return _d._commit_subject(command, stripped, match.end()) or "(no subject)"


def test_a_git_dir_option_with_an_equals_sign_does_not_hide_the_commit():
    assert _commit_of('git --git-dir=/x/.git --work-tree=/x commit -m "subject one here"') \
        == "subject one here"
    assert _commit_of('git --git-dir /x/.git commit -m "subject two here"') == "subject two here"
    assert _commit_of('git -C /x -c user.name=a commit -m "subject three"') == "subject three"


def test_a_flag_does_not_swallow_the_verb_so_log_commit_is_not_a_commit():
    """Wrong pattern: every option took the next word as its argument, so the verb of
    `git --no-pager log commit` was eaten and the trailing word read as the verb."""
    assert _commit_of("git --no-pager log commit") is None
    assert _commit_of("git -p show commit") is None
    assert _commit_of('git --no-pager commit -m "a real subject"') == "a real subject"


def test_the_word_do_in_prose_is_not_a_command_position():
    assert _commit_of("echo to do git commit -m nothing") is None
    assert _commit_of('for f in a b; do git commit -m "loop subject"; done') == "loop subject"
    assert _commit_of('if true\nthen git commit -m "then subject"\nfi') == "then subject"


def test_a_message_flag_of_a_later_command_is_not_the_commit_subject():
    """Wrong pattern: the `-m` search ran to the end of the whole command line."""
    assert _commit_of('git commit -F msg.txt && git tag -m "release 1.2 tag"') == "(no subject)"
    assert _commit_of("git commit --amend --no-edit; grep -m 5 needle file") == "(no subject)"
    assert _commit_of('git commit -m "kept; with a separator inside" && echo done') \
        == "kept; with a separator inside"


# --------------------------------------------------------------------------- #
# a shortened digest keeps the person's words (thread-ledger-asks, group 4)
# --------------------------------------------------------------------------- #

def _long_session(n: int = 120, middle_prompt: str = "pay attention to the cellar door") -> list:
    records = []
    for i in range(n):
        records.append(r_user(f"prompt {i} " + "x" * 100, 3))
        records.append(r_assistant_text(f"turn {i} " + "y" * 600, 3))
        if i == n // 2:
            records.append(r_user(middle_prompt, 3))
    return records


def test_a_short_prompt_in_the_middle_of_a_long_session_is_kept_whole(tmp_path):
    prompt = "pay attention to the cellar door\nand check the second lock"
    d = dg.build_digest(write(tmp_path, "m1", _long_session(middle_prompt=prompt)),
                        digest_chars=30000)
    assert "PERSON: pay attention to the cellar door and check the second lock" in d.text
    assert "items left out" in d.text            # agent texts were left out to make room
    assert len(d.text) <= 30000
    assert d.person_cut == 0
    # every person's line is still there: only agent lines were left out
    assert all(f"prompt {i} " in d.text for i in range(120))


def test_the_agent_lines_nearest_the_middle_go_first(tmp_path):
    d = dg.build_digest(write(tmp_path, "m2", _long_session()), digest_chars=60000)
    assert "turn 0 " in d.text and "turn 119 " in d.text
    assert "turn 60 " not in d.text


def test_a_run_of_consecutive_left_out_lines_is_one_marker_and_two_runs_are_two():
    def agent(n):
        return dg._Item("A", dg.AGENT_HEAD, f"a{n} " + "z" * 200, 400)

    def person(n):
        return dg._Item("P", f"[t{n}] PERSON: ", f"p{n}", 2500)
    # P A A A P A P  - the three agents in a row are one run, the last agent another
    items = [person(0), agent(1), agent(2), agent(3), person(4), agent(5), person(6)]
    def markers(text):
        return [l for l in text.split("\n") if "items left out" in l]
    # the three agents nearest the middle go first, and they are ONE run
    three = len("\n".join(dg._render(items, {1, 2, 3}, None)))
    text, cut = dg._fit_items(items, three)
    assert cut == 0
    assert markers(text) == ["[... 3 items left out ...]"]
    # one more agent must go and it stands apart: two runs, two markers
    four = len("\n".join(dg._render(items, {1, 2, 3, 5}, None)))
    text, cut = dg._fit_items(items, four)
    assert cut == 0
    assert markers(text) == ["[... 3 items left out ...]", "[... 1 items left out ...]"]
    assert all(f"[t{n}] PERSON: p{n}" in text.split("\n") for n in (0, 4, 6))
    # a forced shape: drop the three in a row and the last one separately
    forced = dg._render(items, {1, 2, 3, 5}, None)
    assert [l for l in forced if "left out" in l] == [
        "[... 3 items left out ...]", "[... 1 items left out ...]"]


def test_a_dictation_longer_than_the_whole_digest_carries_its_beginning_and_a_marker(tmp_path):
    said = " ".join(f"word{i}" for i in range(1200))        # ~ 9 700 characters
    records = [r_user("start the job", 2), r_assistant_text("ok", 2),
               r_tool_use("Bash", {"command": "set-copilot stop --print"}, 2, "d1"),
               r_tool_result(said, 2, "d1"), r_assistant_text("noted", 2)]
    d = dg.build_digest(write(tmp_path, "m3", records), digest_chars=1500)
    assert len(d.text) <= 1500
    line = next(l for l in d.text.split("\n") if "PERSON (dictated):" in l)
    assert "word0 word1 word2" in line
    marker = re.search(r"\[cut: (\d+) characters\]$", line)
    assert marker is not None
    kept = line.split("PERSON (dictated): ", 1)[1][:-len(marker.group(0)) - 1]
    assert int(marker.group(1)) == len(said) - len(kept)
    assert said.startswith(kept)
    assert d.person_cut == 1
    assert d.dictated == 1
    assert "\n" not in line


def test_a_typed_prompt_of_3000_characters_is_cut_at_2500_with_the_marker(tmp_path):
    text = "q" * 3000
    d = dg.build_digest(write(tmp_path, "m4", [r_user(text, 2), r_assistant_text("a", 2),
                                               r_user("second", 2)]))
    line = next(l for l in d.text.split("\n") if "PERSON: q" in l)
    assert line.endswith("q" * 2500 + " [cut: 500 characters]")
    assert d.person_cut == 1


def test_a_digest_under_the_budget_is_what_it_always_was(tmp_path):
    records = [r_user("please fix the login flow", 2), r_assistant_text("looking into it", 2),
               r_user("and the logout too", 2), r_assistant_text("done", 2)]
    d = dg.build_digest(write(tmp_path, "m5", records))
    lines = d.text.split("\n")
    assert lines[3:] == [
        f"[{_ts(2)[:16]}] PERSON: please fix the login flow",
        "AGENT (closing text of the turn): looking into it",
        f"[{_ts(2)[:16]}] PERSON: and the logout too",
        "AGENT (closing text of the turn): done"]
    assert d.person_cut == 0


def test_the_900_character_tail_of_an_agent_text_carries_no_marker(tmp_path):
    records = [r_user("go on", 2), r_assistant_text("w" * 2000, 2), r_user("again", 2)]
    d = dg.build_digest(write(tmp_path, "m6", records))
    line = next(l for l in d.text.split("\n") if l.startswith("AGENT"))
    assert line == "AGENT (closing text of the turn): " + "w" * 900
    assert d.person_cut == 0


def test_a_cut_person_line_keeps_its_label_and_stays_one_line(tmp_path):
    records = []
    for i in range(30):
        records.append(r_user(f"p{i} " + "word " * 400, 3))
        records.append(r_assistant_text("a" * 300, 3))
    d = dg.build_digest(write(tmp_path, "m7", records), digest_chars=6000)
    assert len(d.text) <= 6000
    person = [l for l in d.text.split("\n") if "PERSON" in l]
    assert person and all(re.match(r"^\[[^\]]*\] PERSON: p\d+ ", l) for l in person)
    assert d.person_cut == 30                # every prompt is cut or left out
    assert all("[cut: " in l for l in person)


def _count_session(n, text_of, tmp_path, name):
    records = []
    for i in range(n):
        records.append(r_user(text_of(i), 3))
        records.append(r_assistant_text(f"agent turn {i}", 3))
    return write(tmp_path, name, records)


def test_when_the_floor_does_not_fit_whole_person_lines_go_and_no_agent_line_stays(tmp_path):
    n = 40
    path = _count_session(n, lambda i: f"long prompt {i} " + "w" * 500, tmp_path, "m8")
    d = dg.build_digest(path, digest_chars=3000)
    assert len(d.text) <= 3000
    assert "AGENT" not in d.text
    assert "items left out" in d.text
    # every prompt is longer than the floor, so every one is cut or left out
    assert d.person_cut == n
    kept = [l for l in d.text.split("\n") if "PERSON:" in l]
    assert kept and all(len(l.split("PERSON: ", 1)[1].split(" [cut:")[0]) == dg.PERSON_FLOOR
                        for l in kept)
    assert len(kept) < n


def test_short_person_lines_stay_whole_and_the_left_out_ones_are_counted(tmp_path):
    n = 300
    path = _count_session(n, lambda i: f"prompt {i}", tmp_path, "m9")
    d = dg.build_digest(path, digest_chars=3000)
    assert "AGENT" not in d.text
    whole = [l for l in d.text.split("\n") if "PERSON:" in l]
    assert all("[cut:" not in l for l in whole)
    assert d.person_cut == n - len(whole) > 0


def test_a_budget_of_zero_or_smaller_than_the_header_does_not_crash(tmp_path):
    path = _count_session(5, lambda i: f"prompt {i} " + "z" * 300, tmp_path, "m10")
    for chars in (0, 10):
        d = dg.build_digest(path, digest_chars=chars)
        assert d.person_cut == 5
        assert "AGENT" not in d.text and "PERSON" not in d.text
    text, cut = dg._fit_items([dg._Item("P", "[t] PERSON: ", "abc", 2500)], 0)
    assert cut == 1 and "left out" in text


def test_both_caps_on_one_line_report_the_total_left_out(tmp_path):
    text = "q" * 3000
    records = [r_user(text, 3), r_assistant_text("a" * 800, 3), r_user("next prompt here", 3)]
    d = dg.build_digest(write(tmp_path, "m11", records), digest_chars=700)
    line = next(l for l in d.text.split("\n") if "PERSON: q" in l)
    marker = re.search(r" \[cut: (\d+) characters\]$", line)
    kept = line.split("PERSON: ", 1)[1][:marker.start() - len(line.split("PERSON: ", 1)[0]) - len("PERSON: ")]
    assert len(kept) < 2500                       # the size budget cut further than the cap
    assert int(marker.group(1)) == 3000 - len(kept)


def test_a_person_who_typed_the_marker_is_not_counted_as_cut(tmp_path):
    records = [r_user("first thing to do [cut: 5 characters]", 2), r_assistant_text("ok", 2),
               r_user("second thing [cut: 9 characters]", 2)]
    d = dg.build_digest(write(tmp_path, "m12", records))
    assert d.person_cut == 0
