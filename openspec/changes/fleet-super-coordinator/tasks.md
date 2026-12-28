# Tasks: fleet-super-coordinator

- [x] 1.1 CORE: sorting and answering in `fleet/capture.py`, the route [REQ: the-text-stays-the-owner-s]
- [x] 1.2 WEB: the panel, dictation, sending [REQ: one-input-for-every-project]
- [x] 1.3 Tests on both sides [REQ: a-part-reaches-the-project-s-lead]
- [x] 1.4 Live: real sentences sorted, a question answered, the panel in the browser [REQ: a-question-about-the-fleet-is-answered-in-place]
  2026-12-28: 2 to 8 s each. The first try found the alias defect described in the design.
- [x] 1.5 Live: an agent started and a text typed to it [REQ: a-part-reaches-the-project-s-lead]
  2026-12-28, a throwaway agent: it began after 4 s, and answered both lines that were typed to it later. Two tries
  before that failed and changed the design: a lead without a seat could not be reached over the bus, and an agent
  that the screen started with a goal stood at an empty prompt.
- [ ] 1.6 Dictation with a real microphone, by the owner [REQ: one-input-for-every-project]
- [x] 1.7 Two `sonnet` reviews of the diff, findings fixed
  Fifteen findings, seven of them critical: text called sent that no agent had, a half-written line in the terminal,
  dictation lost or sent twice, and a cut that turned "do not delete" into "delete".
