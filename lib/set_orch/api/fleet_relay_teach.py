"""Question-relay Details and Teach (fleet-relay-teach).

`GET  /api/fleet/question-relay/{call_id}/detail` — what a waiting call asks and what it waits for.
`POST /api/fleet/question-relay/{call_id}/teach`  — answer it now and record a project rule.

The question's text comes only from the auto-answer decider's private pending record: the
relay's own waiting record deliberately carries no question text (three relay tests hold that),
so a call the decider never saw can be read in outline but not taught. Logs carry the call id
and outcomes, never a question, an answer or a rule.
"""
from __future__ import annotations

import logging
import time
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

logger = logging.getLogger(__name__)

router = APIRouter()


class TeachItem(BaseModel):
    #: 0-based question index within the call.
    index: int
    explanation: str = ""


class RememberBody(BaseModel):
    #: The rules an Allow + remember answer carries (relay-permission-remember). Loosely
    #: typed on purpose: a malformed rule must reach `check_rules`, which answers with a
    #: fixed reason word the panel can show — a pydantic shape error could not.
    rules: List[Any] = []


class AnswerBody(BaseModel):
    answers: List[str]
    #: Questions whose answer is also taught as a project rule (fleet-relay-board).
    teach: List[TeachItem] = []
    #: Rules to store with an Allow on a permission prompt (relay-permission-remember).
    remember: Optional[RememberBody] = None


class TeachBody(BaseModel):
    answer: str
    explanation: str = ""


def _detail(call_id: str) -> Dict[str, Any]:
    from ..fleet import auto_answer as aa
    from ..fleet import auto_answer_worker as aw
    from ..fleet import question_relay as qr
    from ..fleet import relay_teach as rt

    waiting = rt.find_waiting(call_id)
    if waiting is None:
        raise HTTPException(status_code=404, detail="no question with that id is waiting on the relay")
    now = time.time()
    started = waiting.get("started")
    pending = aw.read_pending(qr.state_dir(), call_id)
    cwd = str(waiting.get("cwd") or (pending or {}).get("cwd") or "")
    decider: Optional[Dict[str, Any]] = None
    if pending is not None:
        decider = {
            "state": "cancelled" if pending.get("cancelled") else pending.get("state"),
            "method": pending.get("method"),
            "seconds_left": (max(0.0, pending["write_at"] - now)
                             if pending.get("state") == "proposed" and not pending.get("cancelled")
                             and isinstance(pending.get("write_at"), (int, float)) else None),
            "questions": [{
                "key": q.get("key"), "question": q.get("question") or "", "options": q.get("options") or [],
                "multi": q.get("multi") is True,
                "outcome": q.get("outcome"), "reason": q.get("reason") or "",
                "choice": q.get("choice"), "tier": q.get("tier"), "confidence": q.get("confidence"),
                "note": q.get("note") or "",
                # relay-decider-citations: every reference, the failed ones too — a failed
                # citation is shown marked, never dropped — with its class and, read now and
                # never stored, the line it sits on.
                "references": [aa.citation_view(r, cwd, aw._shown_path)
                               for r in q.get("references") or [] if isinstance(r, dict)],
            } for q in pending.get("questions") or []],
        }
    why_not = rt.teachable(waiting)
    # fleet-relay-board: a several-question call is taught question by question through the
    # answer route; the single-call `/teach` route still refuses it (`rt.teach`).
    if why_not == rt.SEVERAL_QUESTIONS:
        why_not = None
    if why_not is None and (decider is None or not decider["questions"]):
        why_not = ("the decider has no record of this call, so its text is not kept here — "
                   "answer it on the channel or in the terminal")
    if waiting.get("release_requested"):
        waits_for = "release"
    elif decider and decider["seconds_left"] is not None:
        waits_for = "countdown"
    else:
        waits_for = "answer"
    first = (decider or {}).get("questions") or [{}]
    out = {
        "id": call_id, "session_id": waiting.get("session_id"), "project": waiting.get("project"),
        "root": cwd or None,
        "kind": waiting.get("kind") or "question", "questions": waiting.get("questions"),
        "seconds": (now - started) if isinstance(started, (int, float)) else None,
        "release_requested": bool(waiting.get("release_requested")),
        "waits_for": waits_for,
        "decider": decider,
        "teach": {"allowed": why_not is None, "reason": why_not or "",
                  "prefill": first[0].get("choice") or ""},
    }
    if (waiting.get("kind") or "") == qr.KIND_PERMISSION:
        # relay-permission-remember: the kept rules fill the panel's input. The sidecar is
        # gone once the call ends, and the field is only for a permission call.
        rec = qr.read_remember(call_id)
        rules = rec.get("rules") if isinstance(rec, dict) else None
        out["remember_rules"] = rules if isinstance(rules, list) else []
        out["remember_derived"] = bool(isinstance(rec, dict) and rec.get("derived"))
    return out


@router.get("/api/fleet/question-relay/{call_id}/detail")
def question_relay_detail(call_id: str) -> Dict[str, Any]:
    return _detail(call_id)


@router.post("/api/fleet/question-relay/{call_id}/teach")
def question_relay_teach(call_id: str, body: TeachBody) -> Dict[str, Any]:
    """Answer the call now as the operator, then append the rule to the project's taught-rules
    file in its main worktree and commit that file alone (design D2–D4)."""
    from ..fleet import auto_answer_worker as aw
    from ..fleet import question_relay as qr
    from ..fleet import relay_teach as rt

    detail = _detail(call_id)
    if not detail["teach"]["allowed"]:
        raise HTTPException(status_code=409, detail=detail["teach"]["reason"])
    if not body.answer.strip():
        raise HTTPException(status_code=422, detail="the answer is empty")
    pending = aw.read_pending(qr.state_dir(), call_id) or {}
    question = (detail["decider"]["questions"][0].get("question") or "") if detail["decider"] else ""
    waiting = rt.find_waiting(call_id)
    res = rt.teach(call_id, body.answer, body.explanation, question=question,
                   cwd=str((waiting or {}).get("cwd") or pending.get("cwd") or ""), waiting=waiting)
    logger.info("fleet api: relay teach %s — answered=%s written=%s commit=%s",
                qr._safe_id(call_id)[-12:], res.answered, res.written, res.commit.sha or "none")
    return res.as_dict()


@router.post("/api/fleet/question-relay/{call_id}/answer")
def question_relay_answer(call_id: str, body: AnswerBody) -> Dict[str, Any]:
    """The operator's own answer, in their own words, to every question of a waiting call
    (fleet-relay-answer-own). Written to the relay's answer store, like the chat bridge does."""
    from ..fleet import question_relay as qr
    from ..fleet import relay_teach as rt

    waiting = rt.find_waiting(call_id)
    if waiting is None:
        raise HTTPException(status_code=404, detail="the question is no longer waiting on the relay")
    remember_payload: Optional[Dict[str, Any]] = None
    if body.remember is not None:
        # relay-permission-remember: checked BEFORE anything is written, so a refused rule
        # leaves no answer behind and the panel can show the reason word.
        if (waiting.get("kind") or "") != qr.KIND_PERMISSION:
            raise HTTPException(status_code=422, detail="rule-not-permission")
        given = [a.strip() for a in body.answers if isinstance(a, str)]
        if given != [qr.PERMISSION_OPTIONS[0]]:
            raise HTTPException(status_code=422, detail="rule-not-allow")
        rec = qr.read_remember(call_id)
        if not rec or not rec.get("tool"):
            # Without the prompt's tool name the rule cannot be checked, and the hook would
            # drop it anyway: refuse here so the panel never reports it as sent. Its own
            # word: "names another tool" would be a false reason for a missing sidecar (a
            # hook started before this capability shipped keeps none).
            raise HTTPException(status_code=422, detail="rule-unavailable")
        reason = qr.check_rules(body.remember.rules, rec["tool"],
                                [] if rec.get("derived") else (rec.get("rules") or []))
        if reason is not None:
            raise HTTPException(status_code=422, detail=reason)
        remember_payload = {"rules": [{"toolName": r["toolName"], "ruleContent": r.get("ruleContent", "")}
                                      for r in body.remember.rules]}
    if waiting.get("kind") == "permission":
        # D4 (fleet-relay-answer-own) kept free text out: the runtime reads only the two fixed
        # answers. fleet-relay-permission-buttons lets exactly those two through, as the board's
        # Allow / Deny buttons — the operator's own press, never the decider's, never taught.
        given = [a.strip() for a in body.answers if isinstance(a, str)]
        if body.teach or len(given) != 1 or given[0] not in qr.PERMISSION_OPTIONS:
            raise HTTPException(status_code=409, detail="a permission prompt is answered with Allow or Deny")
        body = AnswerBody(answers=given, remember=body.remember)
    taught: Optional[Dict[str, Any]] = None
    items = []
    if body.teach:
        from ..fleet import auto_answer_worker as aw
        pending = aw.read_pending(qr.state_dir(), call_id) or {}
        questions = pending.get("questions") or []
        for t in body.teach:
            if not (0 <= t.index < len(questions) and t.index < len(body.answers)):
                raise HTTPException(status_code=422, detail=f"no question {t.index + 1} to teach")
            text = str(questions[t.index].get("question") or "")
            if not text:
                raise HTTPException(status_code=409, detail="the decider has no record of that question's text")
            items.append((text, body.answers[t.index], t.explanation))
    # `call_id`: the write refuses when the session's waiting call is no longer this one, so
    # an answer — and above all a rule — never lands on a prompt the operator did not see.
    why = qr.deliver_answers(str(waiting.get("session_id") or ""), body.answers,
                             remember=remember_payload, call_id=call_id)
    if why is not None:
        raise HTTPException(status_code=409, detail=why)
    logger.info("fleet api: own answer to %s — %d answer(s), %d taught, %d rule(s)",
                qr._safe_id(call_id)[-12:], len(body.answers), len(items),
                len((remember_payload or {}).get("rules") or []))
    if items:
        taught = rt.teach_rules(call_id, str(waiting.get("cwd") or ""), items).as_dict()
    return {"answered": True, "count": len(body.answers), "teach": taught}
