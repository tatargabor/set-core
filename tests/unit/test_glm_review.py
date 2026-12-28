"""change glm-commit-reviewer: cursor, evidence check, no-approval, no-skip on credit loss.

Uses a real temporary git repository and a fake reader; GLM itself is never called.
"""

from __future__ import annotations

import json
import subprocess

from set_orch import glm_read, glm_review as gr


def cfg(**values):
    def get(key, project=None, default=None):
        return values.get(key, default)
    return get


def git(root, *a):
    return subprocess.run(["git", "-C", str(root), *a], check=True, capture_output=True, text=True).stdout.strip()


def make_repo(tmp_path, n=3):
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "config", "user.email", "t@example.invalid")
    git(tmp_path, "config", "user.name", "t")
    shas = []
    for i in range(n):
        (tmp_path / "a.py").write_text("\n".join(f"line_{j} = {j}" for j in range(i + 1)) + "\n")
        git(tmp_path, "add", "a.py")
        git(tmp_path, "commit", "-q", "-m", f"c{i}")
        shas.append(git(tmp_path, "rev-parse", "HEAD"))
    return shas


def reader_with(answers):
    seen = []

    def reader(question, paths, **kw):
        seen.append(question)
        a = answers[len(seen) - 1]
        return a if isinstance(a, glm_read.ReadResult) else glm_read.ReadResult(0, a)
    reader.seen = seen
    return reader


OPT = {"glm_review.projects": "p"}


def run(tmp_path, reader, since=None, **extra):
    return gr.review_project("p", str(tmp_path), since=since, get=cfg(**OPT, **extra), reader=reader)


def test_project_not_listed_reads_nothing(tmp_path):
    make_repo(tmp_path)
    rep = gr.review_project("p", str(tmp_path), get=cfg(), reader=reader_with([]))
    assert rep.state == "not-listed" and not (tmp_path / ".set").exists()


def test_denied_project_is_skipped_on_glm_and_allowed_on_agy(tmp_path):
    make_repo(tmp_path)
    rep = gr.review_project("p", str(tmp_path), get=cfg(**OPT, **{"bulk_model.provider": "glm", "glm_read.deny": "p"}),
                            reader=reader_with([]))
    assert rep.state == "denied" and not (tmp_path / ".set").exists()
    rep_agy = gr.review_project("p", str(tmp_path), get=cfg(**OPT, **{"bulk_model.provider": "agy", "glm_read.deny": "p"}),
                                reader=reader_with([]))
    assert rep_agy.state == "no-cursor-set"


def test_first_run_sets_cursor_to_head_and_reads_nothing(tmp_path):
    shas = make_repo(tmp_path)
    rd = reader_with([])
    rep = run(tmp_path, rd)
    assert rep.state == "no-cursor-set" and rd.seen == []
    assert (tmp_path / ".set/glm-review/cursor").read_text().strip() == shas[-1]


def test_new_commits_read_oldest_first_cursor_ends_at_newest(tmp_path):
    shas = make_repo(tmp_path)
    rd = reader_with(["END", "END"])
    rep = run(tmp_path, rd, since=shas[0])
    assert rep.commits == 2
    assert shas[1] in rd.seen[0] and shas[2] in rd.seen[1]
    assert (tmp_path / ".set/glm-review/cursor").read_text().strip() == shas[2]


def test_cursor_not_ancestor_stops_and_changes_nothing(tmp_path):
    make_repo(tmp_path)
    rep = run(tmp_path, reader_with([]), since="0" * 40)
    assert rep.state == "error" and not (tmp_path / ".set").exists()


def test_quote_in_diff_is_kept_invented_quote_is_dropped(tmp_path):
    shas = make_repo(tmp_path)
    good = json.dumps({"file": "a.py", "line": 2, "claim": "c", "quote": "line_1 = 1"})
    bad = json.dumps({"file": "a.py", "line": 9, "claim": "c2", "quote": "never_in_diff()"})
    rep = run(tmp_path, reader_with([f"text\n{good}\n{bad}\nEND\n"]), since=shas[0], **{"glm_review.max_commits": 1})
    assert (rep.findings, rep.dropped) == (1, 1)
    recs = [json.loads(l) for l in (tmp_path / ".set/glm-review/findings.jsonl").read_text().splitlines()]
    assert len(recs) == 1 and recs[0]["quote"] == "line_1 = 1" and recs[0]["sha"] == shas[1]


def test_clean_read_writes_only_a_read_marker_without_approval_fields(tmp_path):
    shas = make_repo(tmp_path)
    run(tmp_path, reader_with(["END"]), since=shas[1])
    marker = json.loads((tmp_path / ".set/glm-review/reads.jsonl").read_text().splitlines()[0])
    assert marker["state"] == "read" and marker["findings"] == 0
    assert not (tmp_path / ".set/glm-review/findings.jsonl").exists()
    assert not {"pass", "approved", "go", "verdict", "ok"} & set(marker)


def test_credit_loss_keeps_cursor_at_last_read_commit(tmp_path):
    shas = make_repo(tmp_path, 4)
    nocredit = glm_read.ReadResult(glm_read.EXIT_NO_CREDIT, "")
    rep = run(tmp_path, reader_with(["END", nocredit]), since=shas[0])
    assert rep.code == glm_read.EXIT_NO_CREDIT and rep.commits == 1
    assert (tmp_path / ".set/glm-review/cursor").read_text().strip() == shas[1]
    rd = reader_with(["END", "END"])
    run(tmp_path, rd)
    assert shas[2] in rd.seen[0]


def test_failed_read_does_not_skip_the_commit(tmp_path):
    shas = make_repo(tmp_path)
    rep = run(tmp_path, reader_with([glm_read.ReadResult(1, "")]), since=shas[0])
    assert rep.state == "error"
    assert not (tmp_path / ".set/glm-review/cursor").exists()


def test_triage_marks_only_after_an_answer(tmp_path):
    state = tmp_path / ".set/glm-review"
    state.mkdir(parents=True)
    rec = {"sha": "a" * 40, "file": "x", "line": 1, "claim": "c", "quote": "q"}
    rec["id"] = gr.finding_id(rec)
    (state / "findings.jsonl").write_text(json.dumps(rec) + "\n")
    seen = []
    fid = rec["id"]

    def fail(args, **kw):
        seen.append(args[0])
        return subprocess.CompletedProcess(args, 1, "", "")

    def ok(args, **kw):
        seen.append(args[0])
        return subprocess.CompletedProcess(args, 0, f"{fid} | real | title | why", "")

    assert gr.triage(str(tmp_path), run=fail).code == 1 and len(gr.untriaged(str(tmp_path))) == 1
    assert gr.triage(str(tmp_path), run=ok).code == 0 and gr.untriaged(str(tmp_path)) == []
    assert set(seen) == {"set-verdict"}


def _marker(tmp_path):
    return json.loads((tmp_path / ".set/glm-review/reads.jsonl").read_text().splitlines()[0])


def test_prose_answer_is_unparsed_not_a_clean_read(tmp_path):
    shas = make_repo(tmp_path)
    run(tmp_path, reader_with(["Looks fine, approved, PASS"]), since=shas[1])
    m = _marker(tmp_path)
    assert m["state"] == "read-unparsed" and not {"pass", "approved", "go", "verdict", "ok"} & set(m)


def test_answer_without_end_is_incomplete_but_findings_kept(tmp_path):
    shas = make_repo(tmp_path)
    good = json.dumps({"file": "a.py", "line": 3, "claim": "c", "quote": "line_2 = 2"})
    run(tmp_path, reader_with([f"- {good}"]), since=shas[1])
    assert _marker(tmp_path)["state"] == "read-incomplete" and _marker(tmp_path)["findings"] == 1


def test_empty_cursor_file_is_an_error_not_a_first_run(tmp_path):
    make_repo(tmp_path)
    (tmp_path / ".set/glm-review").mkdir(parents=True)
    (tmp_path / ".set/glm-review/cursor").write_text("")
    rep = run(tmp_path, reader_with([]))
    assert rep.state == "error" and (tmp_path / ".set/glm-review/cursor").read_text() == ""


def test_quote_from_another_file_or_context_line_is_dropped(tmp_path):
    shas = make_repo(tmp_path)
    other = json.dumps({"file": "nope.py", "line": 1, "claim": "c", "quote": "line_2 = 2"})
    ctx = json.dumps({"file": "a.py", "line": 1, "claim": "c", "quote": "line_0 = 0"})
    rep = run(tmp_path, reader_with([f"{other}\n{ctx}\nEND"]), since=shas[1])
    assert rep.findings == 0 and rep.dropped == 2


def test_merge_commit_gets_its_own_marker_and_no_read(tmp_path):
    shas = make_repo(tmp_path, 1)
    git(tmp_path, "checkout", "-q", "-b", "side")
    (tmp_path / "b.py").write_text("x = 1\n")
    git(tmp_path, "add", "b.py")
    git(tmp_path, "commit", "-q", "-m", "side")
    git(tmp_path, "checkout", "-q", "main")
    (tmp_path / "c.py").write_text("y = 1\n")
    git(tmp_path, "add", "c.py")
    git(tmp_path, "commit", "-q", "-m", "main2")
    git(tmp_path, "merge", "-q", "--no-ff", "-m", "merge", "side")
    rd = reader_with(["END", "END", "END"])
    run(tmp_path, rd, since=shas[0])
    states = [json.loads(l)["state"] for l in (tmp_path / ".set/glm-review/reads.jsonl").read_text().splitlines()]
    assert states.count("merge-not-read") == 1 and len(rd.seen) == 2


def test_added_line_starting_with_plus_signs_is_evidence():
    by = gr.diff_by_file("diff --git a/x b/x\n--- a/x\n+++ b/x\n@@ -1 +1 @@\n+++count;\n")
    assert gr.quote_in_diff("++count;", "x", by)


def test_configured_missing_branch_is_an_error(tmp_path):
    make_repo(tmp_path)
    rep = run(tmp_path, reader_with([]), since="HEAD", **{"glm_review.branch": "nope"})
    assert rep.state == "error"


def test_triage_partial_answer_marks_only_answered_ids(tmp_path):
    state = tmp_path / ".set/glm-review"
    state.mkdir(parents=True)
    recs = []
    for n in (1, 2):
        r = {"sha": "a" * 40, "file": "x", "line": n, "claim": f"c{n}", "quote": "q"}
        r["id"] = gr.finding_id(r)
        recs.append(r)
    (state / "findings.jsonl").write_text("\n".join(json.dumps(r) for r in recs) + "\n")
    ans = lambda args, **kw: subprocess.CompletedProcess(args, 0, f"{recs[0]['id']} | unsure | t | w", "")
    gr.triage(str(tmp_path), run=ans)
    assert [r["id"] for r in gr.untriaged(str(tmp_path))] == [recs[1]["id"]]


def test_triage_dry_run_sends_nothing(tmp_path):
    state = tmp_path / ".set/glm-review"
    state.mkdir(parents=True)
    r = {"sha": "a" * 40, "file": "x", "line": 1, "claim": "c", "quote": "q"}
    r["id"] = gr.finding_id(r)
    (state / "findings.jsonl").write_text(json.dumps(r) + "\n")
    boom = lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not run"))
    assert gr.triage(str(tmp_path), run=boom, dry_run=True).findings == 1
