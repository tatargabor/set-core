# Tasks: advisor-tool

- [x] 1.1 `bin/set-advisor` and its line in `install.sh` [REQ: an-agent-can-ask-a-stronger-model-one-question]
- [x] 1.2 Tests in `tests/unit/test_set_advisor.py` [REQ: the-advisor-can-only-read-inside-the-repository-for-a-bounded-time]
- [x] 1.3 The rule, the capability guide and the capability table [REQ: an-agent-can-ask-a-stronger-model-one-question]
- [x] 1.4 Live: one real question about this repository, the answer checked against the code [REQ: an-agent-can-ask-a-stronger-model-one-question]

  2026-12-28: a design question about the work column, two files named. Answered in 39 s. Its main claim was
  checked in the code and holds: `arrange` already orders the groups by name, and `place()` reorders them.
  Asked again with `--restricted`: one input the key counter of `drafts.py` got wrong, which was right and is fixed.
