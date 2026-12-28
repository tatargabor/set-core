# Tasks: worker-lead-consultation

- [x] 1.1 `lead_of`, `_ask_the_lead` [REQ: an-undecided-question-of-a-worker-is-read-from-its-lead-s-conversation]
- [x] 1.2 Tests in `tests/unit/test_auto_answer_lead.py` [REQ: an-undecided-question-of-a-worker-is-read-from-its-lead-s-conversation]
- [x] 1.3 Live: a question only the lead's conversation answers, asked as its worker [REQ: an-undecided-question-of-a-worker-is-read-from-its-lead-s-conversation]

  2026-12-28: a question only the lead's conversation settles was answered in 16 s with the person's words quoted.
  The first reading was a stub in that run, the second was real. An earlier run found that a decision about an `agy`
  session did not see the person's older lines; they are in the prompt now (`auto_answer.py`).
- [x] 1.4 A `sonnet` review of the diff, findings fixed

  Two critical findings: a lead in another project brought that project's rules as authority, and its words here.
  The reading is now limited to the same repository and to checked quotes of the person. Four warnings fixed.
- [x] 1.5 Only the person's words count: the summary of a compaction and the lines the framework types are left out [REQ: an-undecided-question-of-a-worker-is-read-from-its-lead-s-conversation]
  Found by the verification before archiving; both defects were older than this change and held for every automatic answer.
