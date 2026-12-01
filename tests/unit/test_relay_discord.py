"""relay-discord-bridge: the answer rules, the post/poll/notify commands and setup.

No network: a fake Discord holds messages, reactions and replies in memory; the config is a
dict. The relay's state dir is a tmp dir, so the answer files and post records are real files.
"""
from __future__ import annotations

import argparse
import io
import json
import logging
import os
import stat
from pathlib import Path

import pytest

from set_orch.fleet import relay_discord as rd

CHANNEL, ME, BOT, STRANGER = "1111111111", "2222222222", "9999999999", "3333333333"
GUILD = "4444444444"
FORUM = "5555555555"
NOW = 1_800_000_000.0
QUESTION = "Should the zebra-banner-7Q ship today?"


class Store(dict):
    """A dict that is also called like `local_config.get`, and written like `set_value`."""

    def __call__(self, key, project=None, default=None):
        return dict.get(self, key, default)

    def set_value(self, key, value, project=None):
        self[key] = value


def config(**over):
    # The bridge's own tests pin log mode: they hold its reply-under-the-post behaviour, which board
    # mode (the default since relay-discord-card-board) must leave unchanged. Board tests: board_config().
    s = Store({rd.KEY_CHANNEL: CHANNEL, rd.KEY_ALLOWED: json.dumps([ME]), rd.KEY_BOT_ID: BOT,
               rd.KEY_MODE: "log"})
    s.update(over)
    return s


class FakeDiscord(rd.Discord):
    def __init__(self, fail_after=None):
        super().__init__("t", sleep=lambda s: None)
        self.next_id, self.messages, self.reactions, self.sent = 5_000_000_000, {}, {}, []
        self.fail_after = fail_after
        self.gone = set()
        self.calls, self.pinned, self.no_manage = [], set(), False
        self.threads, self.tags, self.no_manage_channels, self.bad_tags = {}, [], False, set()

    def _new(self, channel, content, ref=None, author=BOT):
        self.next_id += 1
        mid = str(self.next_id)
        self.messages[mid] = {"id": mid, "content": content, "author": {"id": author}, "channel_id": channel,
                              **({"message_reference": {"message_id": ref}} if ref else {})}
        return self.messages[mid]

    def send(self, channel_id, content, reply_to=None):
        if self.fail_after is not None and len(self.sent) >= self.fail_after:
            raise rd.DiscordError(503, "POST /channels/<id>/messages")
        self.sent.append((content, reply_to))
        return self._new(channel_id, content, reply_to)

    def react(self, channel_id, message_id, emoji):
        self.reactions.setdefault(message_id, {}).setdefault(emoji, [])
        if BOT not in self.reactions[message_id][emoji]:
            self.reactions[message_id][emoji].append(BOT)

    def user_reacts(self, message_id, emoji, user=ME):
        self.reactions.setdefault(message_id, {}).setdefault(emoji, []).append(user)

    def user_replies(self, message_id, text, user=ME):
        return self._new(CHANNEL, text, message_id, author=user)

    def message(self, channel_id, message_id):
        if message_id in self.gone:
            raise rd.DiscordError(404, "GET")
        m = dict(self.messages[message_id])
        m["reactions"] = [{"emoji": {"name": e}, "count": len(us), "me": BOT in us}
                          for e, us in self.reactions.get(message_id, {}).items()]
        return m

    def reactors(self, channel_id, message_id, emoji):
        return list(self.reactions.get(message_id, {}).get(emoji, []))

    def messages_after(self, channel_id, after, pages=rd.REPLY_PAGES):
        return [m for k, m in sorted(self.messages.items(), key=lambda kv: int(kv[0]))
                if int(k) > int(after) and m.get("channel_id") in (None, channel_id)]

    def me(self):
        return {"id": BOT, "username": "relay-bot"}

    def channel(self, channel_id):
        if channel_id == FORUM:
            return {"id": channel_id, "guild_id": GUILD, "type": 15, "available_tags": list(self.tags)}
        return {"id": channel_id, "guild_id": GUILD, "type": 0}

    # forum mode (relay-discord-forum-board)
    def start_post(self, forum_id, name, embed=None, content="", tags=None):
        self.calls.append(("start_post", forum_id))
        if tags and any(t in self.bad_tags for t in tags):
            raise rd.DiscordError(400, "POST /channels/<id>/threads")
        m = self._new(None, content)
        m["channel_id"] = m["id"]                     # the starter has the thread's id
        if embed is not None:
            m["embeds"] = [embed]
        self.threads[m["id"]] = {"name": name, "forum": forum_id, "tags": list(tags or []),
                                 "archived": False, "locked": False}
        return {"id": m["id"], "name": name}

    def close_post(self, thread_id, name, lock=True):
        self.calls.append(("close", thread_id, lock))
        t = self.threads.get(thread_id)
        if t is None:
            return "gone"
        locked = lock and not self.no_manage
        t.update(name=name, archived=True, locked=locked)
        return "locked" if locked else "archived"

    def forum_tags(self, forum_id):
        return list(self.tags)

    def add_forum_tag(self, forum_id, name, existing):
        self.calls.append(("add_tag", name))
        if self.no_manage_channels:
            raise rd.DiscordError(403, "PATCH")
        self.next_id += 1
        self.tags.append({"id": str(self.next_id), "name": name})
        return list(self.tags)

    def user_posts_in(self, thread_id, text, user=ME):
        return self._new(thread_id, text, None, author=user)

    # board mode (relay-discord-card-board): cards, edits, deletes, pins — with the refusals a
    # bot without Manage Messages meets, and a call log so a test can count requests.
    def send_card(self, channel_id, embed):
        if self.fail_after is not None and len(self.sent) >= self.fail_after:
            raise rd.DiscordError(503, "POST /channels/<id>/messages")
        self.sent.append(("<card>", None))
        m = self._new(channel_id, "")
        m["embeds"] = [embed]
        return m

    def edit_card(self, channel_id, message_id, embed):
        self.calls.append(("edit", message_id))
        if message_id not in self.messages:
            raise rd.DiscordError(404, "PATCH")
        self.messages[message_id]["embeds"] = [embed]

    def edit_text(self, channel_id, message_id, content):
        self.calls.append(("edit", message_id))
        if message_id not in self.messages:
            raise rd.DiscordError(404, "PATCH")
        self.messages[message_id]["content"] = content

    def delete(self, channel_id, message_id):
        self.calls.append(("delete", message_id))
        m = self.messages.get(message_id)
        if m is None:
            return False
        if m["author"]["id"] != BOT and self.no_manage:
            raise rd.DiscordError(403, "DELETE")
        del self.messages[message_id]
        self.gone.add(message_id)
        return True

    def pin(self, channel_id, message_id):
        self.calls.append(("pin", message_id))
        if self.no_manage:
            raise rd.DiscordError(403, "PUT")
        self.pinned.add(message_id)


def envelope(tmp_path, options=("Yes", "No"), multi=False, n=1, cid="relay-abcd1234-0000beef"):
    return json.dumps({"questions": [{
        "id": cid, "key": f"Q{i}", "question": QUESTION,
        "optionsList": list(options), "multi": multi, "audience": "DEV",
        "source": "demo-project · abcd1234", "valasz_tar": str(tmp_path / "answers")}
        for i in range(1, n + 1)]})


def world(tmp_path, d=None, get=None, now=NOW):
    return rd.World(get=get if get is not None else config(), client=d or FakeDiscord(), base=tmp_path, now=lambda: now)


def waiting(tmp_path, cid="relay-abcd1234-0000beef"):
    (tmp_path / "waiting").mkdir(exist_ok=True)
    (tmp_path / "waiting" / "abcd1234-sess.json").write_text(json.dumps({"id": cid}))


def posted(tmp_path, **kw):
    d = FakeDiscord()
    w = world(tmp_path, d)
    assert rd.post(envelope(tmp_path, **kw), "ask", w) == 0
    rec = rd.load_records(tmp_path)[0]
    return d, w, rec


# ----------------------------------------------------------------------------- the rules

def test_one_reaction_answers_a_single_question():
    """AC-5."""
    v = rd.decide(["Yes", "No"], False, {"2️⃣": [BOT, ME]}, [], [ME], BOT)
    assert (v.state, v.text) == ("answer", "No")


def test_a_numbered_reply_with_a_note():
    """AC-6."""
    v = rd.decide(["Yes", "No"], False, {}, [{"author": ME, "text": "1, but only after the review"}], [ME])
    assert (v.state, v.text) == ("answer", "Yes — but only after the review")


def test_free_text_is_verbatim_and_a_year_is_not_an_option_number():
    """AC-7."""
    for text in ("Neither: wait for the design call", "2026-tól mehet", "7 is not an option"):
        v = rd.decide(["Yes", "No"], False, {}, [{"author": ME, "text": text}], [ME])
        assert (v.state, v.text) == ("answer", text)


def test_the_last_reply_wins():
    v = rd.decide(["Yes", "No"], False, {"1️⃣": [ME]},
                  [{"author": ME, "text": "1"}, {"author": ME, "text": "No, later"}], [ME])
    assert v.text == "No, later"


def test_multi_select_waits_for_the_tick():
    """AC-8."""
    opts = ["A", "B", "C"]
    assert rd.decide(opts, True, {"1️⃣": [ME], "3️⃣": [ME]}, [], [ME]).state == "wait"
    v = rd.decide(opts, True, {"1️⃣": [ME], "3️⃣": [ME], "✅": [ME]}, [{"author": ME, "text": "and D"}], [ME])
    assert (v.state, v.text) == ("answer", "A · C · and D")
    assert rd.decide(opts, True, {"✅": [ME]}, [], [ME]).state == "unclear"


def test_two_reactions_on_a_single_question_are_not_an_answer():
    """AC-9."""
    assert rd.decide(["Yes", "No"], False, {"1️⃣": [ME], "2️⃣": [ME]}, [], [ME]).state == "unclear"


def test_a_stranger_and_the_bot_do_not_count():
    """AC-4."""
    assert rd.decide(["Yes", "No"], False, {"1️⃣": [STRANGER, BOT]},
                     [{"author": STRANGER, "text": "Yes"}], [ME], BOT).state == "wait"


def test_the_cross_defers_everything():
    assert rd.decide(["Yes", "No"], False, {"1️⃣": [ME], "❌": [ME]},
                     [{"author": ME, "text": "1"}], [ME]).state == "defer"


def test_message_text_numbers_the_options_and_stays_under_the_limit():
    e = json.loads(envelope(Path("/tmp"), options=[f"opt{i}" for i in range(7)]))["questions"][0]
    e["question"] = "x" * 5000
    text = rd.message_text(e, "permission")
    assert len(text) <= rd.MESSAGE_LIMIT and "permission prompt" in text and "demo-project" in text
    assert "1️⃣ opt0" in text and "5️⃣ opt4" in text and "6. opt5" in text and "7. opt6" in text


# ----------------------------------------------------------------------------- post / notify

def test_a_two_option_question_is_posted(tmp_path):
    """AC-1."""
    d, _, rec = posted(tmp_path)
    content, ref = d.sent[0]
    assert QUESTION in content and "question" in content and "1️⃣ Yes" in content and ref is None
    assert set(d.reactions[rec["message_id"]]) == {"1️⃣", "2️⃣", "❌"}
    assert rec["state"] == "open" and rec["options"] == ["Yes", "No"]
    assert stat.S_IMODE(os.stat(rd.record_path(rec["id"], rec["key"], tmp_path)).st_mode) == 0o600


def test_reactions_are_spaced_out(tmp_path):
    d = FakeDiscord()
    slept = []
    d.sleep = slept.append
    assert rd.post(envelope(tmp_path), "ask", world(tmp_path, d)) == 0
    assert slept == [rd.REACTION_GAP_S] * 2, "three reactions, two gaps"


def test_a_multi_select_post_gets_the_tick(tmp_path):
    d, _, rec = posted(tmp_path, options=("A", "B"), multi=True)
    assert "✅" in d.reactions[rec["message_id"]]


def test_discord_unreachable_means_non_zero_and_no_record_for_the_failed_question(tmp_path, caplog):
    """AC-2."""
    w = world(tmp_path, FakeDiscord(fail_after=1))
    with caplog.at_level(logging.INFO):
        assert rd.post(envelope(tmp_path, n=2), "ask", w) == 3
    assert [r["key"] for r in rd.load_records(tmp_path)] == ["Q1"]
    assert "Q2" in caplog.text and "503" in caplog.text and QUESTION not in caplog.text


@pytest.mark.parametrize("gap", [rd.KEY_CHANNEL, rd.KEY_ALLOWED])
def test_not_configured_posts_nothing_and_names_the_gap(tmp_path, capsys, gap):
    """AC-3."""
    get = config(**{gap: ""})
    d = FakeDiscord()
    assert rd.post(envelope(tmp_path), "ask", world(tmp_path, d, get)) == 2
    assert d.sent == [] and gap in capsys.readouterr().err


def test_a_missing_token_is_named(tmp_path, monkeypatch):
    monkeypatch.setattr(rd, "token_path", lambda: tmp_path / "none.token")
    assert any("token" in g for g in rd.missing(config()))


def test_notify_posts_one_plain_message(tmp_path):
    """AC-17."""
    d = FakeDiscord()
    env = json.dumps({"kind": "notification", "agent": "demo-project · abcd1234", "message": "needs you"})
    assert rd.notify(env, world(tmp_path, d)) == 0
    assert len(d.sent) == 1 and "demo-project · abcd1234" in d.sent[0][0] and d.reactions == {}


# ----------------------------------------------------------------------------- poll

def test_an_allowed_reaction_writes_the_answer_and_acknowledges(tmp_path):
    """AC-10."""
    d, w, rec = posted(tmp_path)
    waiting(tmp_path)
    d.user_reacts(rec["message_id"], "1️⃣")
    assert rd.poll(w) == {"answered": 1}
    path = rd.answer_path(rec)
    assert json.loads(path.read_text()) == {"valasz": "Yes", "forras": "discord", "hogyan": "reaction"}
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert rd.RECORDED in d.reactions[rec["message_id"]]
    assert d.sent[-1][1] == rec["message_id"] and "Yes" in d.sent[-1][0]
    assert rd.load_records(tmp_path)[0]["state"] == "answered"
    assert rd.poll(w) == {}, "an answered post is never written again"


def test_a_stranger_reaction_writes_nothing(tmp_path):
    d, w, rec = posted(tmp_path)
    waiting(tmp_path)
    d.user_reacts(rec["message_id"], "1️⃣", user=STRANGER)
    assert rd.poll(w) == {"wait": 1} and not rd.answer_path(rec).exists()


def test_the_fleet_answered_first(tmp_path):
    """AC-11."""
    d, w, rec = posted(tmp_path)
    waiting(tmp_path)
    rd.answer_path(rec).parent.mkdir(parents=True, exist_ok=True)
    rd.answer_path(rec).write_text(json.dumps({"valasz": "from the fleet"}))
    d.user_reacts(rec["message_id"], "2️⃣")
    assert rd.poll(w) == {"answered-elsewhere": 1}
    assert json.loads(rd.answer_path(rec).read_text()) == {"valasz": "from the fleet"}
    assert "elsewhere" in d.sent[-1][0]


def test_answered_at_the_terminal_closes_after_the_grace(tmp_path):
    """AC-12."""
    d, _, rec = posted(tmp_path)
    (tmp_path / "waiting").mkdir()
    assert rd.poll(world(tmp_path, d, now=NOW + 30)) == {"wait": 1}, "inside the grace it stays open"
    assert rd.poll(world(tmp_path, d, now=NOW + rd.GRACE_S + 1)) == {"closed": 1}
    assert "Closed" in d.sent[-1][0] and not rd.answer_path(rec).exists()


def test_an_unreadable_waiting_folder_closes_nothing(tmp_path):
    """AC-13."""
    d, _, rec = posted(tmp_path)
    (tmp_path / "waiting").mkdir()
    (tmp_path / "waiting" / "x.json").write_text("not json")
    assert rd.waiting_ids(tmp_path) is None
    assert rd.poll(world(tmp_path, d, now=NOW + 3600)) == {"wait": 1}


def test_a_reply_answers_and_two_reactions_are_said_once(tmp_path):
    d, w, rec = posted(tmp_path)
    waiting(tmp_path)
    d.user_reacts(rec["message_id"], "1️⃣")
    d.user_reacts(rec["message_id"], "2️⃣")
    assert rd.poll(w) == {"unclear": 1} and "Not taken" in d.sent[-1][0]
    n = len(d.sent)
    assert rd.poll(w) == {"unclear": 1} and len(d.sent) == n, "the warning is posted once"
    d.user_replies(rec["message_id"], "2, after lunch")
    assert rd.poll(w) == {"answered": 1}
    assert json.loads(rd.answer_path(rec).read_text())["valasz"] == "No — after lunch"


def test_a_deleted_post_is_closed(tmp_path):
    d, w, rec = posted(tmp_path)
    waiting(tmp_path)
    d.gone.add(rec["message_id"])
    assert rd.poll(w) == {"closed": 1}


def test_logs_carry_ids_never_text(tmp_path, caplog):
    """AC-16."""
    with caplog.at_level(logging.INFO, logger="set_orch"):
        d, w, rec = posted(tmp_path)
        waiting(tmp_path)
        d.user_replies(rec["message_id"], "the secret-answer-7Q")
        rd.poll(w)
    assert rec["id"] in caplog.text and "answer written" in caplog.text
    assert "zebra" not in caplog.text and "secret-answer" not in caplog.text and "Yes" not in caplog.text


def test_old_records_are_pruned(tmp_path):
    d, w, rec = posted(tmp_path)
    rd._end(rec, "closed", w)
    rd.prune(tmp_path, NOW + rd.RETENTION_S + 10)
    assert rd.load_records(tmp_path) == []


# ----------------------------------------------------------------------------- transport

def test_the_client_retries_once_on_429_and_reports_status_only(caplog):
    calls = []

    def opener(req, timeout):
        calls.append(req.full_url)
        if len(calls) == 1:
            return 429, b'{"retry_after": 0.01}', {}
        return 403, b'{"message": "Missing Access"}', {}

    client = rd.Discord("tok", opener=opener, sleep=lambda s: None)
    with pytest.raises(rd.DiscordError) as exc, caplog.at_level(logging.WARNING):
        client.channel("123456789012")
    assert exc.value.status == 403 and len(calls) == 2
    assert "123456789012" not in caplog.text and "tok" not in caplog.text


# ----------------------------------------------------------------------------- setup

def run_setup(tmp_path, get, **kw):
    args = argparse.Namespace(channel=CHANNEL, allow=[ME], token_stdin=True, replace=False, remove=False)
    for k, v in kw.items():
        setattr(args, k, v)
    out, calls = [], []
    stdin = io.StringIO("bot-token-value\n")
    old = rd.sys.stdin
    rd.sys.stdin = stdin
    try:
        code = rd.setup(args, rd.World(get=get, client=FakeDiscord(), base=tmp_path),
                        set_value=get.set_value, systemctl=lambda cmd, **k: calls.append(cmd),
                        out=out.append, token_file=tmp_path / "cfg" / rd.TOKEN_NAME, units=tmp_path / "units")
    finally:
        rd.sys.stdin = old
    return code, "\n".join(out), calls


def test_first_setup_behind_the_auto_answer(tmp_path):
    """AC-14: the relay command is the auto-answer outbound, so the bridge goes behind it."""
    get = Store({"question_relay.command": "/usr/local/bin/set-auto-answer", "question_relay.audience": "DEV"})
    code, out, calls = run_setup(tmp_path, get)
    assert code == 0, out
    token = tmp_path / "cfg" / rd.TOKEN_NAME
    assert token.read_text().strip() == "bot-token-value" and stat.S_IMODE(os.stat(token).st_mode) == 0o600
    assert get[rd.KEY_AA_FORWARD].endswith("set-relay-discord post")
    assert get["question_relay.command"] == "/usr/local/bin/set-auto-answer"
    assert get["question_relay.notify_command"].endswith("set-relay-discord notify")
    assert get[rd.KEY_CHANNEL] == CHANNEL and json.loads(get[rd.KEY_ALLOWED]) == [ME] and get[rd.KEY_BOT_ID] == BOT
    assert (tmp_path / "units" / "set-relay-discord.timer").exists()
    assert ["systemctl", "--user", "enable", "--now", "set-relay-discord.timer"] in calls
    assert "bot-token-value" not in out and "token works" in out and "can see the channel" in out


def test_first_setup_puts_the_decider_in_front_when_nothing_is_configured(tmp_path, monkeypatch):
    monkeypatch.setattr(rd, "auto_answer_command", lambda: "/opt/set/bin/set-auto-answer")
    get = Store()
    code, out, _ = run_setup(tmp_path, get)
    assert code == 0, out
    assert get["question_relay.command"] == "/opt/set/bin/set-auto-answer"
    assert get[rd.KEY_AA_FORWARD].endswith("set-relay-discord post")
    assert get["question_relay.target"] == "command"


def test_setup_without_systemd_says_how_to_poll(tmp_path):
    get = Store({"question_relay.command": "set-auto-answer"})
    args = argparse.Namespace(channel=CHANNEL, allow=[ME], token_stdin=False, replace=False, remove=False)
    (tmp_path / "cfg").mkdir()
    (tmp_path / "cfg" / rd.TOKEN_NAME).write_text("tok\n")

    def no_systemctl(cmd, **k):
        raise FileNotFoundError("systemctl")

    out = []
    code = rd.setup(args, rd.World(get=get, client=FakeDiscord(), base=tmp_path), set_value=get.set_value,
                    systemctl=no_systemctl, out=out.append, token_file=tmp_path / "cfg" / rd.TOKEN_NAME,
                    units=tmp_path / "units")
    assert code == 0 and any("cron" in line and "poll" in line for line in out)


def test_first_setup_as_the_relay_command(tmp_path, monkeypatch):
    monkeypatch.setattr(rd, "auto_answer_command", lambda: None)
    get = Store()
    code, out, _ = run_setup(tmp_path, get)
    assert code == 0, out
    assert get["question_relay.command"].endswith("set-relay-discord post")
    assert get["question_relay.target"] == "command" and get["question_relay.audience"] == "DEV"


def test_another_bridge_is_not_replaced_without_the_flag(tmp_path):
    """AC-15."""
    get = Store({"question_relay.command": "set-auto-answer", rd.KEY_AA_FORWARD: "node other-bridge.mjs be"})
    code, out, calls = run_setup(tmp_path, get)
    assert code == 2 and get[rd.KEY_AA_FORWARD] == "node other-bridge.mjs be"
    assert "node other-bridge.mjs be" in out and "--replace" in out and calls == []
    code, out, _ = run_setup(tmp_path, get, replace=True)
    assert code == 0 and get[rd.KEY_AA_FORWARD].endswith("set-relay-discord post")
    assert json.loads(get[rd.KEY_PREVIOUS])[rd.KEY_AA_FORWARD] == "node other-bridge.mjs be"
    code, out, _ = run_setup(tmp_path, get, remove=True, token_stdin=False)
    assert code == 0 and get[rd.KEY_AA_FORWARD] == "node other-bridge.mjs be"
    assert not (tmp_path / "units" / "set-relay-discord.timer").exists()


# ----------------------------------------------------------------------------- review fixes (2026-11-25)

def test_remove_on_a_fresh_machine_unsets_everything_setup_set(tmp_path, monkeypatch):
    """A fresh machine had no previous values; --remove must not leave the relay posting with no timer."""
    monkeypatch.setattr(rd, "auto_answer_command", lambda: "/opt/set/bin/set-auto-answer")
    get = Store()
    assert run_setup(tmp_path, get)[0] == 0
    code, out, _ = run_setup(tmp_path, get, remove=True, token_stdin=False)
    assert code == 0, out
    for key in ("question_relay.command", "question_relay.target", rd.KEY_AA_FORWARD,
                "question_relay.notify_command", "question_relay.audience"):
        assert get(key) is None, key


def test_a_second_setup_keeps_the_value_from_before_the_first(tmp_path):
    get = Store({"question_relay.command": "set-auto-answer", rd.KEY_AA_FORWARD: "node other-bridge.mjs be"})
    assert run_setup(tmp_path, get, replace=True)[0] == 0
    assert run_setup(tmp_path, get, replace=True)[0] == 0
    run_setup(tmp_path, get, remove=True, token_stdin=False)
    assert get(rd.KEY_AA_FORWARD) == "node other-bridge.mjs be"


def test_a_pasted_bot_prefix_is_stripped(tmp_path):
    get = Store({"question_relay.command": "set-auto-answer"})
    args = argparse.Namespace(channel=CHANNEL, allow=[ME], token_stdin=True, replace=False, remove=False)
    old = rd.sys.stdin
    rd.sys.stdin = io.StringIO("Bot abc.def\n")
    try:
        rd.setup(args, rd.World(get=get, client=FakeDiscord(), base=tmp_path), set_value=get.set_value,
                 systemctl=lambda cmd, **k: None, out=lambda s: None,
                 token_file=tmp_path / "cfg" / rd.TOKEN_NAME, units=tmp_path / "units")
    finally:
        rd.sys.stdin = old
    assert (tmp_path / "cfg" / rd.TOKEN_NAME).read_text().strip() == "abc.def"


def test_a_missing_waiting_folder_closes_nothing(tmp_path):
    """A different state dir under the timer must never read as 'nothing waits'."""
    d, _, rec = posted(tmp_path)
    assert not (tmp_path / "waiting").exists()
    assert rd.waiting_ids(tmp_path) is None
    assert rd.poll(world(tmp_path, d, now=NOW + 3600)) == {"wait": 1}


def test_the_answer_file_is_linked_whole_and_never_overwritten(tmp_path):
    d, w, rec = posted(tmp_path)
    assert rd.write_answer(rec, "first") is True
    assert rd.write_answer(rec, "second") is False
    assert json.loads(rd.answer_path(rec).read_text())["valasz"] == "first"
    assert [p.name for p in rd.answer_path(rec).parent.iterdir()] == [rd.answer_path(rec).name], "no temp left"


def test_keycaps_match_with_or_without_the_selector_and_custom_emoji_never(tmp_path):
    d, w, rec = posted(tmp_path)
    waiting(tmp_path)
    d.user_reacts(rec["message_id"], "2⃣")          # 2⃣ without U+FE0F
    custom = d.reactions[rec["message_id"]].setdefault("1", [])
    custom.append(ME)                                     # a custom emoji named "1"
    real_message = d.message

    def message(c, m):
        out = real_message(c, m)
        for r in out["reactions"]:
            if r["emoji"]["name"] == "1":
                r["emoji"]["id"] = "777777777777"
        return out

    d.message = message
    assert rd.poll(w) == {"answered": 1}
    assert json.loads(rd.answer_path(rec).read_text())["valasz"] == "No"


def test_one_bad_record_does_not_stop_the_others(tmp_path):
    d, w, rec = posted(tmp_path)
    waiting(tmp_path)
    rd._private_write(rd.posts_dir(tmp_path) / "broken.json", {"id": "relay-broken", "state": "open"})
    d.user_reacts(rec["message_id"], "1️⃣")
    assert rd.poll(w) == {"bad-record": 1, "answered": 1}


def test_a_refused_token_fails_the_poll(tmp_path):
    d, w, rec = posted(tmp_path)
    waiting(tmp_path)

    def refused(*a, **k):
        raise rd.DiscordError(401, "GET")

    d.messages_after = refused
    d.message = refused
    counts = rd.poll(w)
    assert counts.get("auth-failed") and rd.poll_exit(counts) == 1
    assert rd.poll_exit({"answered": 1, "wait": 2}) == 0


def test_a_retried_envelope_is_not_posted_twice(tmp_path):
    d, w, rec = posted(tmp_path)
    n = len(d.sent)
    assert rd.post(envelope(tmp_path), "ask", w) == 0
    assert len(d.sent) == n


def test_an_empty_reply_says_the_intent_is_off_once(tmp_path):
    d, w, rec = posted(tmp_path)
    waiting(tmp_path)
    d.user_replies(rec["message_id"], "")
    rd.poll(w)
    rd.poll(w)
    assert sum("Message Content" in c for c, _ in d.sent) == 1


def test_the_timer_unit_carries_the_relay_env():
    units = rd.unit_texts("/x/set-relay-discord poll", env={"SET_QUESTION_RELAY_DIR": "/s", "HOME": "/h"})
    assert 'Environment="SET_QUESTION_RELAY_DIR=/s"' in units["set-relay-discord.service"]
    assert "HOME" not in units["set-relay-discord.service"]
    assert "OnActiveSec=30" in units["set-relay-discord.timer"]


def test_a_burst_of_429_gets_three_tries():
    calls = []

    def opener(req, timeout):
        calls.append(1)
        return (429, b'{"retry_after": 0.01}', {}) if len(calls) < 3 else (200, b'{"id": "1"}', {})

    assert rd.Discord("t", opener=opener, sleep=lambda s: None).me() == {"id": "1"} and len(calls) == 3


# ------------------------------------------------------------- late answers (B-269)

def _late_world(tmp_path, d, agents, typed, now):
    records = tmp_path / "records"
    records.mkdir(exist_ok=True)
    (records / "123.json").write_text(json.dumps({"sessionId": "abcd1234-the-full-session-id"}))
    return rd.World(get=config(), client=d, base=tmp_path, now=lambda: now,
                    fleet=lambda: agents, records=records,
                    type_line=lambda label, line: typed.append((label, line)))


def test_a_free_text_reply_after_the_release_reaches_the_session(tmp_path):
    """B-269 AC-1: the question was released, the owner replied anyway — the answer is
    handed to the session's terminal, not dropped with 'would reach nobody'."""
    d, _, rec = posted(tmp_path)
    (tmp_path / "waiting").mkdir()                      # no waiting record: released
    d.user_replies(rec["message_id"], "Do it tomorrow, after the backup")
    typed = []
    w = _late_world(tmp_path, d, [{"pid": 123, "label": "term-7"}], typed, NOW + rd.GRACE_S + 1)
    assert rd.poll(w) == {"answered-late": 1}
    assert typed and typed[0][0] == "term-7"
    assert "Do it tomorrow, after the backup" in typed[0][1] and "[via discord]" in typed[0][1]
    assert "Handed to the session" in d.sent[-1][0]
    r = rd.load_records(tmp_path)[0]
    assert r["state"] == "answered" and r["how"] == "late"
    assert r["late"]["delivered"]["label"] == "term-7"
    assert not rd.answer_path(rec).exists(), "the ended call is never answered afterwards"


def test_a_late_answer_is_held_and_retried_until_the_session_is_reachable(tmp_path):
    """B-269 AC-2: no live terminal → kept, Discord told once, the next poll delivers."""
    d, _, rec = posted(tmp_path)
    (tmp_path / "waiting").mkdir()
    d.user_replies(rec["message_id"], "ship it")
    typed = []
    w_gone = _late_world(tmp_path, d, [], typed, NOW + rd.GRACE_S + 1)
    assert rd.poll(w_gone) == {"late-held": 1}
    assert not typed and "kept" in d.sent[-1][0].lower()
    r = rd.load_records(tmp_path)[0]
    assert r["state"] == "open" and r["late"]["text"] == "ship it"
    n = len(d.sent)
    assert rd.poll(w_gone) == {"late-held": 1} and len(d.sent) == n, "the kept notice is said once"
    w_back = _late_world(tmp_path, d, [{"pid": 123, "label": "term-3"}], typed, NOW + rd.GRACE_S + 120)
    assert rd.poll(w_back) == {"answered-late": 1}
    assert typed and typed[0][0] == "term-3"


def test_a_channel_message_is_shape_logged_and_acknowledged_once(tmp_path, caplog):
    """B-269 AC-3: a non-thread answer shape is never silent — logged by shape, acknowledged
    on the post once, and no answer is written from it."""
    d, w, rec = posted(tmp_path)
    waiting(tmp_path)
    d._new(CHANNEL, "an answer typed straight into the channel", None, author=ME)
    with caplog.at_level(logging.WARNING, logger="set_orch.fleet.relay_discord"):
        assert rd.poll(w) == {"wait": 1}
    assert any("not a reply" in r.message for r in caplog.records)
    assert any("2222222222" in r.message and "length" in r.message for r in caplog.records), "shape only"
    assert not any("typed straight into" in r.message for r in caplog.records), "never the text"
    assert "not taken" in d.sent[-1][0] and not rd.answer_path(rec).exists()
    n = len(d.sent)
    assert rd.poll(w) == {"wait": 1} and len(d.sent) == n, "the notice is posted once"


# ------------------------------------------------------------- provenance (B-243)

def test_a_provenance_marked_answer_is_distinguishable():
    from set_orch.fleet import question_relay as qr
    tool_input = {"questions": [{"question": "A?", "options": []}, {"question": "B?", "options": []}]}
    out = qr.answer_output(tool_input, ["Yes", "No"], ["discord", None])
    answers = out["hookSpecificOutput"]["updatedInput"]["answers"]
    assert answers["A?"] == "Yes [via discord]"
    assert answers["B?"] == "No"


# ============================================================================= board mode
# relay-discord-card-board: one card per open question, state shown by editing it, ended
# cards deleted after a linger, one header per board channel, notifications off the board.

def board_config(**over):
    s = config(**over)
    del s[rd.KEY_MODE]          # unset = board, the default
    return s


def board_world(tmp_path, d, now=NOW, get=None, **kw):
    return rd.World(get=get if get is not None else board_config(), client=d, base=tmp_path,
                    now=lambda: now, **kw)


def board_posted(tmp_path, get=None, **kw):
    d = FakeDiscord()
    w = board_world(tmp_path, d, get=get)
    assert rd.post(envelope(tmp_path, **kw), "ask", w) == 0
    recs = sorted(rd.load_records(tmp_path), key=lambda r: r["key"])
    return d, w, recs[0]


def card(d, rec):
    return d.messages[rec["message_id"]]["embeds"][0]


def replies_posted(d):
    return [s for s in d.sent if s[1] is not None]


def header(tmp_path, d):
    st = rd.load_board(tmp_path)["channels"][CHANNEL]
    return st, d.messages.get(st["header_id"])


def test_mode_defaults_to_board_and_only_exact_log_is_log():
    """1.1"""
    assert rd.mode(Store()) == "board"
    assert rd.mode(Store({rd.KEY_MODE: "log"})) == "log"
    assert rd.mode(Store({rd.KEY_MODE: " LOG "})) == "log"
    assert rd.mode(Store({rd.KEY_MODE: "cards"})) == "board"
    assert rd.rec_mode({}) == "log", "a record from before board mode was a plain message"
    assert rd.rec_mode({"mode": "board"}) == "board"


def test_seconds_reads_non_negative_numbers_with_a_default():
    """1.3"""
    assert rd.seconds(Store(), rd.KEY_LINGER, 120.0) == 120.0
    assert rd.seconds(Store({rd.KEY_LINGER: "0"}), rd.KEY_LINGER, 120.0) == 0.0
    assert rd.seconds(Store({rd.KEY_LINGER: "45"}), rd.KEY_LINGER, 120.0) == 45.0
    assert rd.seconds(Store({rd.KEY_LINGER: "-3"}), rd.KEY_LINGER, 120.0) == 120.0
    assert rd.seconds(Store({rd.KEY_LINGER: "soon"}), rd.KEY_LINGER, 120.0) == 120.0


def test_the_board_state_is_never_read_as_a_post(tmp_path):
    """1.2"""
    board_posted(tmp_path)
    assert rd.board_path(tmp_path).exists()
    assert all("channels" not in r for r in rd.load_records(tmp_path))
    assert len(rd.load_records(tmp_path)) == 1


def test_a_two_option_question_becomes_a_card(tmp_path):
    """AC-1, AC-4: unset mode → a card with title, question, options, footer; reactions; board record."""
    d, w, rec = board_posted(tmp_path)
    msg = d.messages[rec["message_id"]]
    assert msg["content"] == "" and len(msg["embeds"]) == 1
    e = msg["embeds"][0]
    assert "demo-project" in e["title"] and "question" in e["title"]
    assert QUESTION in e["description"] and "1️⃣ Yes" in e["description"] and "2️⃣ No" in e["description"]
    assert e["footer"]["text"] == "relay-abcd1234-0000beef#Q1"
    assert set(d.reactions[rec["message_id"]]) == {"1️⃣", "2️⃣", "❌"}
    assert rec["mode"] == "board" and rec["state"] == "open"
    assert not replies_posted(d)


def test_a_very_long_question_is_cut_and_keeps_options_and_footer(tmp_path):
    """AC-5"""
    long_q = "x" * 6000
    env = json.loads(envelope(tmp_path))
    env["questions"][0]["question"] = long_q
    d = FakeDiscord()
    assert rd.post(json.dumps(env), "ask", board_world(tmp_path, d)) == 0
    e = card(d, rd.load_records(tmp_path)[0])
    assert len(e["description"]) <= rd.EMBED_DESC_LIMIT
    assert "…" in e["description"] and "2️⃣ No" in e["description"]
    assert e["footer"]["text"].endswith("#Q1")


def test_a_log_post_keeps_log_handling_after_the_switch_to_board(tmp_path):
    """AC-3: the record's own mode decides; new questions are cards."""
    d, w_log, rec = posted(tmp_path)               # log mode (config() pins it)
    waiting(tmp_path)
    d.user_reacts(rec["message_id"], "❌")
    w_board = board_world(tmp_path, d)
    assert rd.poll(w_board) == {"defer": 1}
    assert "Left for later" in replies_posted(d)[-1][0], "the log post still gets its reply"
    env = json.loads(envelope(tmp_path))
    env["questions"][0]["key"] = "Q9"
    assert rd.post(json.dumps(env), "ask", w_board) == 0
    new = [r for r in rd.load_records(tmp_path) if r["key"] == "Q9"][0]
    assert new["mode"] == "board" and d.messages[new["message_id"]]["embeds"]


def test_deferred_edits_the_card_and_a_removed_cross_reopens_it(tmp_path):
    """AC-6"""
    d, w, rec = board_posted(tmp_path)
    waiting(tmp_path)
    d.user_reacts(rec["message_id"], "❌")
    assert rd.poll(w) == {"defer": 1}
    assert "Left for later" in card(d, rec)["description"]
    assert card(d, rec)["color"] == rd.CARD_COLOURS["defer"]
    assert not replies_posted(d)
    d.reactions[rec["message_id"]]["❌"].remove(ME)
    rd.poll(w)
    assert "Left for later" not in card(d, rec)["description"]
    assert card(d, rec)["color"] == rd.CARD_COLOURS["open"]


def test_recorded_edits_the_card_and_posts_no_reply(tmp_path):
    """AC-7"""
    d, w, rec = board_posted(tmp_path)
    waiting(tmp_path)
    d.user_reacts(rec["message_id"], "2️⃣")
    assert rd.poll(w)["answered"] == 1
    assert json.loads(rd.answer_path(rec).read_text())["valasz"] == "No"
    e = card(d, rec)
    assert "Recorded (reaction): No" in e["description"] and e["color"] == rd.CARD_COLOURS["recorded"]
    assert BOT in d.reactions[rec["message_id"]][rd.RECORDED]
    assert not replies_posted(d)


def test_an_unchanged_card_costs_no_edit(tmp_path):
    """AC-8"""
    d, w, rec = board_posted(tmp_path)
    waiting(tmp_path)
    d.user_reacts(rec["message_id"], "❌")
    rd.poll(w)
    edits = [c for c in d.calls if c == ("edit", rec["message_id"])]
    assert len(edits) == 1
    rd.poll(w)
    rd.poll(w)
    assert [c for c in d.calls if c == ("edit", rec["message_id"])] == edits


def test_a_recorded_card_lingers_then_goes_with_its_reply(tmp_path):
    """AC-9"""
    d, w, rec = board_posted(tmp_path)
    waiting(tmp_path)
    reply = d.user_replies(rec["message_id"], "1, after lunch")
    assert rd.poll(w)["answered"] == 1
    assert rec["message_id"] in d.messages
    rd.poll(board_world(tmp_path, d, now=NOW + 60))
    assert rec["message_id"] in d.messages, "still inside the linger"
    counts = rd.poll(board_world(tmp_path, d, now=NOW + 121))
    assert counts.get("deleted") == 1
    assert rec["message_id"] not in d.messages and reply["id"] not in d.messages
    assert rd.load_records(tmp_path)[0]["deleted"] == NOW + 121


def test_linger_zero_deletes_in_the_same_poll(tmp_path):
    d, w, rec = board_posted(tmp_path, get=board_config(**{rd.KEY_LINGER: "0"}))
    waiting(tmp_path)
    d.user_reacts(rec["message_id"], "1️⃣")
    w0 = board_world(tmp_path, d, get=board_config(**{rd.KEY_LINGER: "0"}))
    assert rd.poll(w0) == {"answered": 1, "deleted": 1}
    assert rec["message_id"] not in d.messages


def test_answered_at_the_terminal_closes_then_deletes(tmp_path):
    """AC-10"""
    d, w, rec = board_posted(tmp_path)
    (tmp_path / "waiting").mkdir()                   # no waiting record: the call ended
    t = NOW + rd.GRACE_S + 1
    assert rd.poll(board_world(tmp_path, d, now=t)) == {"closed": 1}
    assert "Closed" in card(d, rec)["description"] and not replies_posted(d)
    rd.poll(board_world(tmp_path, d, now=t + 119))
    assert rec["message_id"] in d.messages
    rd.poll(board_world(tmp_path, d, now=t + 121))
    assert rec["message_id"] not in d.messages


def test_a_card_already_gone_counts_as_deleted(tmp_path):
    d, w, rec = board_posted(tmp_path)
    waiting(tmp_path)
    d.user_reacts(rec["message_id"], "1️⃣")
    rd.poll(w)
    del d.messages[rec["message_id"]]                 # somebody deleted it by hand
    assert rd.poll(board_world(tmp_path, d, now=NOW + 200)).get("deleted") == 1
    assert rd.load_records(tmp_path)[0].get("deleted")


def test_without_manage_messages_the_card_goes_and_the_reply_stays(tmp_path, caplog):
    """AC-11"""
    d, w, rec = board_posted(tmp_path)
    d.no_manage = True
    waiting(tmp_path)
    reply = d.user_replies(rec["message_id"], "2")
    rd.poll(w)
    with caplog.at_level(logging.WARNING, logger="set_orch.fleet.relay_discord"):
        counts = rd.poll(board_world(tmp_path, d, now=NOW + 121))
    assert counts.get("deleted") == 1
    assert rec["message_id"] not in d.messages and reply["id"] in d.messages
    assert rd.load_board(tmp_path)["channels"][CHANNEL]["replies_refused"] is True
    assert sum("may not delete replies" in r.message for r in caplog.records) == 1
    lines = []
    rd.status(board_world(tmp_path, d), out=lines.append,
              systemctl=lambda *a, **k: argparse.Namespace(stdout="active\n"))
    assert any("refused: deleting replies" in ln for ln in lines)


def _board_late_world(tmp_path, d, agents, typed, now):
    records = tmp_path / "records"
    records.mkdir(exist_ok=True)
    (records / "123.json").write_text(json.dumps({"sessionId": "abcd1234-the-full-session-id"}))
    return board_world(tmp_path, d, now=now, fleet=lambda: agents, records=records,
                       type_line=lambda label, line: typed.append((label, line)))


def test_a_held_late_answer_keeps_its_card_until_delivered(tmp_path):
    """AC-12"""
    d, w, rec = board_posted(tmp_path)
    (tmp_path / "waiting").mkdir()
    d.user_replies(rec["message_id"], "ship it")
    typed = []
    t = NOW + rd.GRACE_S + 1
    assert rd.poll(_board_late_world(tmp_path, d, [], typed, t)) == {"late-held": 1}
    assert "kept" in card(d, rec)["description"]
    rd.poll(_board_late_world(tmp_path, d, [], typed, t + 3600))
    assert rec["message_id"] in d.messages, "a held answer stays on the board"
    back = [{"pid": 123, "label": "term-3"}]
    assert rd.poll(_board_late_world(tmp_path, d, back, typed, t + 3700))["answered-late"] == 1
    assert "Handed to the session" in card(d, rec)["description"] and not replies_posted(d)
    rd.poll(_board_late_world(tmp_path, d, back, typed, t + 3700 + 121))
    assert rec["message_id"] not in d.messages


def test_the_header_lists_two_open_cards_with_jump_links_and_is_pinned(tmp_path):
    """AC-13"""
    d, w, rec = board_posted(tmp_path, n=2)
    st, msg = header(tmp_path, d)
    lines = msg["content"].splitlines()
    assert "Open questions: 2" in lines[0] and len(lines) == 3
    for r in rd.load_records(tmp_path):
        assert f"https://discord.com/channels/{GUILD}/{CHANNEL}/{r['message_id']}" in msg["content"]
    assert st["header_id"] in d.pinned and st["pinned"] is True


def test_the_header_says_no_open_questions_after_the_last_card(tmp_path):
    """AC-14"""
    d, w, rec = board_posted(tmp_path)
    waiting(tmp_path)
    d.user_reacts(rec["message_id"], "1️⃣")
    rd.poll(w)
    _, msg = header(tmp_path, d)
    assert "No open questions" in msg["content"], "the header counts open cards: it drops when the card ENDS"
    rd.poll(board_world(tmp_path, d, now=NOW + 121))
    st, msg = header(tmp_path, d)
    assert "No open questions" in msg["content"]
    assert ("edit", st["header_id"]) in d.calls
    assert sum(1 for c in d.calls if c[0] == "pin") == 1, "a pinned header is pinned once, not at every edit"


def test_a_deleted_header_is_posted_again_at_the_next_change(tmp_path):
    """AC-15"""
    d, w, rec = board_posted(tmp_path)
    st, _ = header(tmp_path, d)
    old = st["header_id"]
    del d.messages[old]
    env = json.loads(envelope(tmp_path))
    env["questions"][0]["key"] = "Q2"
    assert rd.post(json.dumps(env), "ask", w) == 0
    st2, msg = header(tmp_path, d)
    assert st2["header_id"] != old and "Open questions: 2" in msg["content"]
    assert st2["header_id"] in d.pinned


def test_an_unchanged_header_is_not_edited(tmp_path):
    d, w, rec = board_posted(tmp_path)
    waiting(tmp_path)
    st, _ = header(tmp_path, d)
    rd.poll(w)
    rd.poll(w)
    assert ("edit", st["header_id"]) not in d.calls


def test_a_refused_pin_is_said_once_and_shown_in_status(tmp_path, caplog):
    d = FakeDiscord()
    d.no_manage = True
    w = board_world(tmp_path, d)
    with caplog.at_level(logging.WARNING, logger="set_orch.fleet.relay_discord"):
        assert rd.post(envelope(tmp_path), "ask", w) == 0
        waiting(tmp_path)
        rd.poll(w)
    assert sum("is not pinned" in r.message for r in caplog.records) == 1
    assert sum(1 for c in d.calls if c[0] == "pin") == 1
    lines = []
    rd.status(w, out=lines.append, systemctl=lambda *a, **k: argparse.Namespace(stdout="active\n"))
    assert any("refused: pinning" in ln for ln in lines)


def test_a_notification_on_the_board_expires(tmp_path):
    """AC-16"""
    d = FakeDiscord()
    w = board_world(tmp_path, d)
    assert rd.notify(json.dumps({"kind": "notification", "agent": "demo", "message": "stuck"}), w) == 0
    mid = d.sent and max(d.messages, key=int)
    assert mid in d.messages
    rd.poll(board_world(tmp_path, d, now=NOW + 3599))
    assert mid in d.messages
    assert rd.poll(board_world(tmp_path, d, now=NOW + 3601)).get("notification-expired") == 1
    assert mid not in d.messages and rd.load_board(tmp_path)["notifications"] == []


def test_a_notification_channel_keeps_notifications(tmp_path):
    """AC-17"""
    d = FakeDiscord()
    get = board_config(**{rd.KEY_NOTIFY_CHANNEL: "7777777777"})
    sent_to = []
    orig = d.send
    d.send = lambda ch, content, reply_to=None: (sent_to.append(ch), orig(ch, content, reply_to))[1]
    assert rd.notify(json.dumps({"agent": "demo", "message": "stuck"}), board_world(tmp_path, d, get=get)) == 0
    assert sent_to == ["7777777777"]
    assert rd.load_board(tmp_path)["notifications"] == []
    mid = max(d.messages, key=int)
    rd.poll(board_world(tmp_path, d, now=NOW + 99999, get=get))
    assert mid in d.messages


def test_status_names_the_board_without_question_text(tmp_path):
    """AC-18"""
    d, w, rec = board_posted(tmp_path)
    lines = []
    rd.status(w, out=lines.append, systemctl=lambda *a, **k: argparse.Namespace(stdout="active\n"))
    text = "\n".join(lines)
    assert "mode: board" in text
    assert "board: 1 open card(s), 0 waiting for deletion" in text
    assert f"board channel {CHANNEL}: header pinned" in text
    assert QUESTION not in text


def test_a_loose_channel_message_is_noted_on_the_card_not_replied(tmp_path):
    d, w, rec = board_posted(tmp_path)
    waiting(tmp_path)
    d._new(CHANNEL, "typed into the channel", None, author=ME)
    rd.poll(w)
    assert "not taken" in card(d, rec)["description"] and not replies_posted(d)


def test_board_logs_carry_no_question_text(tmp_path, caplog):
    """5.3: post, answer, delete — the question and the answer never reach the log."""
    with caplog.at_level(logging.DEBUG, logger="set_orch.fleet.relay_discord"):
        d, w, rec = board_posted(tmp_path)
        waiting(tmp_path)
        d.user_replies(rec["message_id"], "zebra-answer-55")
        rd.poll(w)
        rd.poll(board_world(tmp_path, d, now=NOW + 121))
    blob = "\n".join(r.getMessage() for r in caplog.records)
    assert "card deleted" in blob
    assert QUESTION not in blob and "zebra-answer-55" not in blob


def test_setup_records_the_guild_for_the_header_links(tmp_path):
    """4.4"""
    get = Store({"question_relay.command": "/usr/local/bin/set-auto-answer", "question_relay.audience": "DEV"})
    code, out, _ = run_setup(tmp_path, get)
    assert code == 0, out
    assert get[rd.KEY_GUILD] == GUILD


# ----------------------------------------------------------------------------- review fixes (6.2)

def test_a_reply_in_the_linger_leaves_with_the_card(tmp_path):
    """Review W1: a "thanks" posted after the answer, before the sweep, is deleted with the card."""
    d, w, rec = board_posted(tmp_path)
    waiting(tmp_path)
    d.user_reacts(rec["message_id"], "1️⃣")
    rd.poll(w)
    late = d.user_replies(rec["message_id"], "thanks")
    rd.poll(board_world(tmp_path, d, now=NOW + 30))
    rd.poll(board_world(tmp_path, d, now=NOW + 121))
    assert rec["message_id"] not in d.messages and late["id"] not in d.messages


def test_a_reply_delete_that_fails_is_retried_and_the_card_not_marked_deleted(tmp_path):
    """Review W2: 429/5xx on a reply → kept for the next poll, never abandoned."""
    d, w, rec = board_posted(tmp_path)
    waiting(tmp_path)
    reply = d.user_replies(rec["message_id"], "2")
    rd.poll(w)
    real = d.delete
    d.delete = lambda ch, mid: (_ for _ in ()).throw(rd.DiscordError(503, "DELETE")) if mid == reply["id"] else real(ch, mid)
    assert rd.poll(board_world(tmp_path, d, now=NOW + 121)).get("delete-failed") == 1
    r = rd.load_records(tmp_path)[0]
    assert not r.get("deleted") and r["reply_ids"] == [reply["id"]]
    d.delete = real
    assert rd.poll(board_world(tmp_path, d, now=NOW + 181)).get("deleted") == 1
    assert reply["id"] not in d.messages


def test_an_unreadable_board_is_not_overwritten(tmp_path, caplog):
    """Review W3: a corrupt board.json is left for a person, never reset (that would orphan the header)."""
    d, w, rec = board_posted(tmp_path)
    rd.board_path(tmp_path).write_text("{ half a file")
    waiting(tmp_path)
    d.user_reacts(rec["message_id"], "1️⃣")
    with caplog.at_level(logging.WARNING, logger="set_orch.fleet.relay_discord"):
        rd.poll(w)
        rd.poll(board_world(tmp_path, d, now=NOW + 121))       # the sweep saves the board → refused
    assert rec["message_id"] not in d.messages, "the card still goes"
    assert rd.board_path(tmp_path).read_text() == "{ half a file"
    assert any("not overwritten" in r.message for r in caplog.records)
    assert not list(rd.board_path(tmp_path).parent.glob("*.tmp")), "no temp file left behind"


def test_the_board_lock_is_exclusive_and_bounded(tmp_path, monkeypatch):
    """Review W4/W5: one board writer at a time; a held lock delays, then is said and passed."""
    import fcntl
    monkeypatch.setattr(rd, "BOARD_LOCK_WAIT_S", 0.3)
    path = rd.board_path(tmp_path).with_name("board.lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        with rd._BoardLock(tmp_path) as got:
            assert got is False
        d = FakeDiscord()
        assert rd.notify(json.dumps({"agent": "demo", "message": "x"}), board_world(tmp_path, d)) == 0
        assert len(rd.load_board(tmp_path)["notifications"]) == 1, "the append is not lost"
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
    with rd._BoardLock(tmp_path) as got:
        assert got is True


class Recorder:
    """An opener that records each request and answers from a script of (status, body)."""

    def __init__(self, *answers):
        self.answers, self.reqs = list(answers), []

    def __call__(self, req, timeout):
        self.reqs.append((req.get_method(), req.full_url.replace(rd.API, ""),
                          json.loads(req.data) if req.data else None))
        status, body = self.answers.pop(0) if self.answers else (204, b"")
        return status, body, {}


def test_the_board_rest_calls_hit_the_right_routes_with_the_right_bodies():
    """Review W7: the fake replaces these methods, so the real routes and payloads are held here."""
    rec = Recorder((200, b'{"id": "77"}'), (200, b"{}"), (200, b"{}"), (204, b""), (404, b"{}"), (204, b""))
    d = rd.Discord("t", opener=rec, sleep=lambda s: None)
    assert d.send_card(CHANNEL, {"title": "x"})["id"] == "77"
    d.edit_card(CHANNEL, "77", {"title": "y"})
    d.edit_text(CHANNEL, "78", "header")
    assert d.delete(CHANNEL, "77") is True
    assert d.delete(CHANNEL, "77") is False, "404 on delete is the goal, not an error"
    d.pin(CHANNEL, "78")
    assert rec.reqs == [
        ("POST", f"/channels/{CHANNEL}/messages", {"content": "", "embeds": [{"title": "x"}], "allowed_mentions": {"parse": []}}),
        ("PATCH", f"/channels/{CHANNEL}/messages/77", {"embeds": [{"title": "y"}]}),
        ("PATCH", f"/channels/{CHANNEL}/messages/78", {"content": "header", "allowed_mentions": {"parse": []}}),
        ("DELETE", f"/channels/{CHANNEL}/messages/77", None),
        ("DELETE", f"/channels/{CHANNEL}/messages/77", None),
        ("PUT", f"/channels/{CHANNEL}/messages/pins/78", None),
    ]


def test_pin_falls_back_to_the_older_route():
    rec = Recorder((404, b"{}"), (204, b""))
    rd.Discord("t", opener=rec, sleep=lambda s: None).pin(CHANNEL, "78")
    assert [r[1] for r in rec.reqs] == [f"/channels/{CHANNEL}/messages/pins/78", f"/channels/{CHANNEL}/pins/78"]


def test_a_pin_that_keeps_failing_stops_after_a_few_tries(tmp_path):
    d = FakeDiscord()
    d.pin = lambda ch, mid: (d.calls.append(("pin", mid)), (_ for _ in ()).throw(rd.DiscordError(500, "PUT")))
    w = board_world(tmp_path, d)
    assert rd.post(envelope(tmp_path), "ask", w) == 0
    waiting(tmp_path)
    for i in range(6):
        rd.poll(board_world(tmp_path, d, now=NOW + i))
    assert sum(1 for c in d.calls if c[0] == "pin") == rd.PIN_TRIES
    assert rd.load_board(tmp_path)["channels"][CHANNEL]["pin_refused"] is True


def test_a_record_without_mode_is_polled_as_a_log_post(tmp_path):
    """A post from before board mode, polled on a board-mode machine: replies, no card edits."""
    d, _, rec = posted(tmp_path)
    path = rd.record_path(rec["id"], rec["key"], tmp_path)
    data = json.loads(path.read_text())
    data.pop("mode")
    path.write_text(json.dumps(data))
    waiting(tmp_path)
    d.user_reacts(rec["message_id"], "1️⃣")
    assert rd.poll(board_world(tmp_path, d)) == {"answered": 1}
    assert "Recorded" in replies_posted(d)[-1][0]
    assert not any(c[0] == "edit" for c in d.calls)


def test_an_answer_with_markdown_does_not_break_the_card():
    rec = {"id": "c", "key": "Q1", "options": ["a"], "question": "q", "card_state": "recorded",
           "card_detail": {"text": "**bold**\nsecond line", "how": "reply"}}
    desc = rd.card_embed(rec)["description"]
    assert "\\*\\*bold\\*\\* second line" in desc


def test_board_answered_elsewhere_edits_the_card_and_it_leaves(tmp_path):
    """Verify finding 1: the fleet answered first → the card says so, no reply, gone after the linger."""
    d, w, rec = board_posted(tmp_path)
    waiting(tmp_path)
    rd.answer_path(rec).parent.mkdir(parents=True, exist_ok=True)
    rd.answer_path(rec).write_text(json.dumps({"valasz": "from the fleet"}))
    d.user_reacts(rec["message_id"], "2️⃣")
    assert rd.poll(w)["answered-elsewhere"] == 1
    assert "Answered elsewhere" in card(d, rec)["description"] and not replies_posted(d)
    assert json.loads(rd.answer_path(rec).read_text())["valasz"] == "from the fleet"
    rd.poll(board_world(tmp_path, d, now=NOW + 121))
    assert rec["message_id"] not in d.messages


def test_board_two_reactions_show_unclear_on_the_card(tmp_path):
    """Verify finding 3: 'not taken as an answer' on a single-select card, by editing it."""
    d, w, rec = board_posted(tmp_path)
    waiting(tmp_path)
    d.user_reacts(rec["message_id"], "1️⃣")
    d.user_reacts(rec["message_id"], "2️⃣")
    assert rd.poll(w) == {"unclear": 1}
    e = card(d, rec)
    assert "Not taken as an answer: more than one option" in e["description"]
    assert e["color"] == rd.CARD_COLOURS["unclear"] and not replies_posted(d)



# ============================================================================= forum mode
# relay-discord-forum-board: one forum post per question, every message in it answers,
# ended posts renamed, archived and locked.

def forum_config(**over):
    return config(**{rd.KEY_MODE: "forum", rd.KEY_CHANNEL: FORUM, **over})


def forum_posted(tmp_path, d=None, get=None, **kw):
    d = d or FakeDiscord()
    w = board_world(tmp_path, d, get=get or forum_config())
    assert rd.post(envelope(tmp_path, **kw), "ask", w) == 0
    recs = sorted(rd.load_records(tmp_path), key=lambda r: r["key"])
    return d, w, recs[0]


def forum_world(tmp_path, d, now=NOW, get=None, **kw):
    return board_world(tmp_path, d, now=now, get=get or forum_config(), **kw)


def test_forum_mode_is_taken_as_written():
    """AC-12 (mode)"""
    assert rd.mode(Store({rd.KEY_MODE: "forum"})) == "forum"
    assert rd.rec_mode({"mode": "forum"}) == "forum" and rd.carded({"mode": "forum"})
    assert not rd.carded({})


def test_a_question_becomes_a_forum_post(tmp_path):
    """AC-3, AC-12, AC-5"""
    d, w, rec = forum_posted(tmp_path)
    assert len(d.threads) == 1
    tid, t = next(iter(d.threads.items()))
    assert t["name"] == QUESTION and t["forum"] == FORUM
    assert d.messages[tid]["embeds"][0]["footer"]["text"].endswith("#Q1") and d.messages[tid]["content"] == ""
    assert set(d.reactions[tid]) == {"1️⃣", "2️⃣", "❌"}
    assert rec["mode"] == "forum" and rec["channel_id"] == rec["message_id"] == tid and rec["forum_id"] == FORUM
    assert [x["name"] for x in d.tags] == ["demo-project"] and t["tags"] == [d.tags[0]["id"]]
    assert not any(c[0] == "pin" for c in d.calls), "no header in forum mode"
    assert "channels" in rd.load_board(tmp_path) and rd.load_board(tmp_path)["channels"] == {}


def test_a_long_question_title_is_cut(tmp_path):
    """AC-4"""
    env = json.loads(envelope(tmp_path))
    env["questions"][0]["question"] = "word " * 60
    d = FakeDiscord()
    assert rd.post(json.dumps(env), "ask", forum_world(tmp_path, d)) == 0
    t = next(iter(d.threads.values()))
    assert len(t["name"]) == 100 and t["name"].endswith("…")
    assert ("word " * 60).strip() in d.messages[next(iter(d.threads))]["embeds"][0]["description"]


def test_an_existing_tag_is_reused(tmp_path):
    d = FakeDiscord()
    d.tags.append({"id": "8888888888", "name": "demo-project"})
    forum_posted(tmp_path, d)
    env = json.loads(envelope(tmp_path))
    env["questions"][0]["key"] = "Q2"
    assert rd.post(json.dumps(env), "ask", forum_world(tmp_path, d)) == 0
    assert not any(c[0] == "add_tag" for c in d.calls)
    assert all(t["tags"] == ["8888888888"] for t in d.threads.values())


def test_refused_tags_leave_the_post_untagged(tmp_path, caplog):
    """AC-6"""
    d = FakeDiscord()
    d.no_manage_channels = True
    with caplog.at_level(logging.WARNING, logger="set_orch.fleet.relay_discord"):
        d, w, rec = forum_posted(tmp_path, d)
        env = json.loads(envelope(tmp_path))
        env["questions"][0]["key"] = "Q2"
        assert rd.post(json.dumps(env), "ask", w) == 0
    assert all(t["tags"] == [] for t in d.threads.values())
    assert sum("may not add tags" in r.message for r in caplog.records) == 1
    assert sum(1 for c in d.calls if c[0] == "add_tag") == 1, "refused once, not asked again"
    lines = []
    rd.status(w, out=lines.append, systemctl=lambda *a, **k: argparse.Namespace(stdout="active\n"))
    assert any("refused: adding tags" in ln for ln in lines)


def test_a_plain_message_in_the_post_answers(tmp_path):
    """AC-7"""
    d, w, rec = forum_posted(tmp_path)
    waiting(tmp_path)
    d.user_posts_in(rec["channel_id"], "2, after lunch")
    assert rd.poll(w)["answered"] == 1
    assert json.loads(rd.answer_path(rec).read_text())["valasz"] == "No — after lunch"
    assert "Recorded" in d.messages[rec["message_id"]]["embeds"][0]["description"]
    assert not replies_posted(d)


def test_a_message_in_another_post_does_not_answer_this_one(tmp_path):
    d, w, rec = forum_posted(tmp_path, n=2)
    other = [r for r in rd.load_records(tmp_path) if r["key"] == "Q2"][0]
    waiting(tmp_path)
    d.user_posts_in(other["channel_id"], "1")
    counts = rd.poll(w)
    assert counts == {"answered": 1, "wait": 1}
    assert not rd.answer_path(rec).exists() and rd.answer_path(other).exists()


def test_an_answered_post_is_renamed_archived_and_locked_after_the_linger(tmp_path):
    """AC-8"""
    d, w, rec = forum_posted(tmp_path)
    waiting(tmp_path)
    d.user_reacts(rec["message_id"], "1️⃣")
    rd.poll(w)
    assert d.threads[rec["channel_id"]]["archived"] is False, "the final state shows during the linger"
    counts = rd.poll(forum_world(tmp_path, d, now=NOW + 121))
    assert counts.get("archived") == 1
    t = d.threads[rec["channel_id"]]
    assert t["archived"] and t["locked"] and t["name"] == f"✅ {QUESTION}"
    r = rd.load_records(tmp_path)[0]
    assert r["archived"] == NOW + 121 and r["deleted"]
    assert rec["message_id"] in d.messages, "a forum post is archived, never deleted"
    rd.poll(forum_world(tmp_path, d, now=NOW + 300))
    assert sum(1 for c in d.calls if c[0] == "close") == 1


def test_a_closed_post_is_marked_with_a_lock(tmp_path):
    d, w, rec = forum_posted(tmp_path)
    (tmp_path / "waiting").mkdir()
    t = NOW + rd.GRACE_S + 1
    rd.poll(forum_world(tmp_path, d, now=t))
    rd.poll(forum_world(tmp_path, d, now=t + 121))
    assert d.threads[rec["channel_id"]]["name"].startswith("🔒 ")


def test_a_refused_lock_archives_unlocked(tmp_path, caplog):
    """AC-9"""
    d, w, rec = forum_posted(tmp_path)
    d.no_manage = True
    waiting(tmp_path)
    d.user_reacts(rec["message_id"], "1️⃣")
    rd.poll(w)
    with caplog.at_level(logging.WARNING, logger="set_orch.fleet.relay_discord"):
        rd.poll(forum_world(tmp_path, d, now=NOW + 121))
    t = d.threads[rec["channel_id"]]
    assert t["archived"] and not t["locked"]
    assert sum("may not lock posts" in r.message for r in caplog.records) == 1
    lines = []
    rd.status(w, out=lines.append, systemctl=lambda *a, **k: argparse.Namespace(stdout="active\n"))
    assert any("refused: locking posts" in ln for ln in lines)


def test_a_held_late_answer_keeps_its_post_open(tmp_path):
    d, w, rec = forum_posted(tmp_path)
    (tmp_path / "waiting").mkdir()
    d.user_posts_in(rec["channel_id"], "ship it")
    records = tmp_path / "records"
    records.mkdir()
    lw = forum_world(tmp_path, d, now=NOW + 3600, fleet=lambda: [], records=records, type_line=lambda *a: None)
    assert rd.poll(lw) == {"late-held": 1}
    assert d.threads[rec["channel_id"]]["archived"] is False


def test_a_forum_notification_is_a_post_archived_after_the_ttl(tmp_path):
    """AC-10"""
    d = FakeDiscord()
    assert rd.notify(json.dumps({"agent": "demo", "message": "stuck"}), forum_world(tmp_path, d)) == 0
    tid, t = next(iter(d.threads.items()))
    assert t["name"] == "🔔 demo" and "stuck" in d.messages[tid]["content"]
    rd.poll(forum_world(tmp_path, d, now=NOW + 3599))
    assert not t["archived"]
    assert rd.poll(forum_world(tmp_path, d, now=NOW + 3601)).get("notification-expired") == 1
    assert t["archived"] and rd.load_board(tmp_path)["notifications"] == []


def test_status_names_the_forum_without_question_text(tmp_path):
    """AC-11"""
    d, w, rec = forum_posted(tmp_path)
    lines = []
    rd.status(w, out=lines.append, systemctl=lambda *a, **k: argparse.Namespace(stdout="active\n"))
    text = "\n".join(lines)
    assert "mode: forum" in text and "forum: 1 open post(s), 0 waiting for archiving" in text
    assert "board:" not in text and QUESTION not in text
    assert "stays in the channel" not in text, "forum review #6: the log-mode sentence is not said of a forum"


def test_setup_picks_forum_mode_for_a_forum_channel(tmp_path):
    """AC-1"""
    get = Store({"question_relay.command": "/usr/local/bin/set-auto-answer", "question_relay.audience": "DEV"})
    code, out, _ = run_setup(tmp_path, get, channel=FORUM)
    assert code == 0, out
    assert get[rd.KEY_MODE] == "forum" and "is a forum" in out


def test_setup_moves_forum_mode_off_a_text_channel(tmp_path):
    """AC-2"""
    get = Store({"question_relay.command": "/usr/local/bin/set-auto-answer", "question_relay.audience": "DEV",
                 rd.KEY_MODE: "forum"})
    code, out, _ = run_setup(tmp_path, get)
    assert code == 0, out
    assert get[rd.KEY_MODE] == "board" and "not a forum" in out


def test_setup_keeps_log_mode_on_a_text_channel(tmp_path):
    get = Store({"question_relay.command": "/usr/local/bin/set-auto-answer", "question_relay.audience": "DEV",
                 rd.KEY_MODE: "log"})
    code, out, _ = run_setup(tmp_path, get)
    assert code == 0 and get[rd.KEY_MODE] == "log"


def test_the_forum_rest_calls_hit_the_right_routes_with_the_right_bodies():
    """1.2: the fake replaces these methods, so the real routes and payloads are held here."""
    rec = Recorder((201, b'{"id": "90", "name": "q"}'), (200, b"{}"), (403, b"{}"), (200, b"{}"), (404, b"{}"),
                   (200, b'{"available_tags": [{"id": "1", "name": "a"}, {"id": "2", "name": "b"}]}'))
    d = rd.Discord("t", opener=rec, sleep=lambda s: None)
    assert d.start_post(FORUM, "q", {"title": "x"}, tags=["7"])["id"] == "90"
    assert d.close_post("90", "✅ q") == "locked"
    assert d.close_post("91", "✅ q") == "archived", "a refused lock archives without it"
    assert d.close_post("92", "🔒 q") == "gone"
    tags = d.add_forum_tag(FORUM, "b", [{"id": "1", "name": "a", "moderated": False}])
    assert [t["name"] for t in tags] == ["a", "b"]
    assert rec.reqs[0] == ("POST", f"/channels/{FORUM}/threads",
                           {"name": "q", "auto_archive_duration": 10080, "applied_tags": ["7"],
                            "message": {"content": "", "allowed_mentions": {"parse": []}, "embeds": [{"title": "x"}]}})
    assert rec.reqs[1] == ("PATCH", "/channels/90", {"name": "✅ q", "archived": True, "locked": True})
    assert rec.reqs[2] == ("PATCH", "/channels/91", {"name": "✅ q", "archived": True, "locked": True})
    assert rec.reqs[3] == ("PATCH", "/channels/91", {"name": "✅ q", "archived": True})
    assert rec.reqs[4] == ("PATCH", "/channels/92", {"name": "🔒 q", "archived": True, "locked": True})
    assert rec.reqs[5] == ("PATCH", f"/channels/{FORUM}",
                           {"available_tags": [{"id": "1", "name": "a", "moderated": False}, {"name": "b"}]})



# ----------------------------------------------------------------------------- forum review fixes

def test_a_stale_tag_never_fails_the_post(tmp_path, caplog):
    """Forum review #1: a deleted/moderated tag → the post goes out untagged, the cache forgets it."""
    d, w, rec = forum_posted(tmp_path)
    tag = d.tags[0]["id"]
    d.bad_tags.add(tag)
    env = json.loads(envelope(tmp_path))
    env["questions"][0]["key"] = "Q2"
    with caplog.at_level(logging.WARNING, logger="set_orch.fleet.relay_discord"):
        assert rd.post(json.dumps(env), "ask", w) == 0
    new = [r for r in rd.load_records(tmp_path) if r["key"] == "Q2"][0]
    assert d.threads[new["channel_id"]]["tags"] == []
    assert "demo-project" not in (rd.load_board(tmp_path)["forums"][FORUM].get("tags") or {})
    assert any("project tag was refused" in r.message for r in caplog.records)


def test_an_archived_post_is_reopened_for_its_final_edit():
    """Forum review #2: a 400 on the card edit of a forum post → unarchive once, edit again."""
    rec = Recorder((400, b"{}"), (200, b"{}"), (200, b"{}"))
    d = rd.Discord("t", opener=rec, sleep=lambda s: None)
    r = {"id": "c", "key": "Q1", "mode": "forum", "channel_id": "90", "message_id": "90", "options": ["a"],
         "question": "q", "card_state": "closed"}
    w = rd.World(get=Store(), client=d, base=None)
    import unittest.mock as um
    with um.patch.object(rd, "save_record"):
        rd._show(d, r, w)
    assert [q[0] + " " + q[1] for q in rec.reqs] == ["PATCH /channels/90/messages/90", "PATCH /channels/90",
                                                    "PATCH /channels/90/messages/90"]
    assert rec.reqs[1][2] == {"archived": False}


def test_close_post_reopens_an_archived_post_and_a_second_refusal_raises():
    rec = Recorder((400, b"{}"), (200, b"{}"), (200, b"{}"))
    d = rd.Discord("t", opener=rec, sleep=lambda s: None)
    assert d.close_post("90", "✅ q") == "locked"
    assert rec.reqs[1] == ("PATCH", "/channels/90", {"archived": False})
    rec2 = Recorder((403, b"{}"), (403, b"{}"))
    with pytest.raises(rd.DiscordError):
        rd.Discord("t", opener=rec2, sleep=lambda s: None).close_post("91", "✅ q")
    rec3 = Recorder((200, b"{}"))
    rd.Discord("t", opener=rec3, sleep=lambda s: None).close_post("92", "✅ q", lock=False)
    assert rec3.reqs == [("PATCH", "/channels/92", {"name": "✅ q", "archived": True})]


def test_an_unarchived_record_is_not_pruned_at_seven_days(tmp_path):
    """Forum review #3: the prune keeps a post that never left the board."""
    d, w, rec = forum_posted(tmp_path)
    path = rd.record_path(rec["id"], rec["key"], tmp_path)
    data = json.loads(path.read_text())
    data.update(state="answered", ended=NOW)
    path.write_text(json.dumps(data))
    rd.prune(tmp_path, NOW + rd.RETENTION_S + 10)
    assert path.exists()
    data["deleted"] = NOW + 1
    path.write_text(json.dumps(data))
    rd.prune(tmp_path, NOW + rd.RETENTION_S + 10)
    assert not path.exists()


def test_once_the_lock_is_refused_archiving_does_not_ask_for_it_again(tmp_path):
    """Forum review #8"""
    d, w, rec = forum_posted(tmp_path, n=2)
    d.no_manage = True
    waiting(tmp_path)
    for r in rd.load_records(tmp_path):
        d.user_reacts(r["message_id"], "1️⃣")
    rd.poll(w)
    rd.poll(forum_world(tmp_path, d, now=NOW + 121))
    closes = [c for c in d.calls if c[0] == "close"]
    assert len(closes) == 2 and [c[2] for c in closes] == [True, False]


def test_board_cards_and_forum_posts_in_one_poll(tmp_path):
    """A board card and a forum post open at once: each answer reaches its own record."""
    d = FakeDiscord()
    assert rd.post(envelope(tmp_path), "ask", board_world(tmp_path, d)) == 0
    env = json.loads(envelope(tmp_path))
    env["questions"][0]["key"] = "Q2"
    assert rd.post(json.dumps(env), "ask", forum_world(tmp_path, d)) == 0
    recs = {r["key"]: r for r in rd.load_records(tmp_path)}
    waiting(tmp_path)
    d.user_replies(recs["Q1"]["message_id"], "1")
    d.user_posts_in(recs["Q2"]["channel_id"], "2")
    assert rd.poll(forum_world(tmp_path, d)) == {"answered": 2}
    assert json.loads(rd.answer_path(recs["Q1"]).read_text())["valasz"] == "Yes"
    assert json.loads(rd.answer_path(recs["Q2"]).read_text())["valasz"] == "No"


def test_a_forum_notification_body_through_the_real_route():
    rec = Recorder((201, b'{"id": "93"}'))
    rd.Discord("t", opener=rec, sleep=lambda s: None).start_post(FORUM, "🔔 demo", content="hi")
    assert rec.reqs[0][2] == {"name": "🔔 demo", "auto_archive_duration": 10080,
                              "message": {"content": "hi", "allowed_mentions": {"parse": []}}}


def test_the_forum_tag_match_ignores_case(tmp_path):
    d = FakeDiscord()
    d.tags.append({"id": "8888888888", "name": "Demo-Project"})
    forum_posted(tmp_path, d)
    assert not any(c[0] == "add_tag" for c in d.calls)



def test_a_post_title_keeps_the_decider_mark_not_its_banner():
    """Measured on the first live forum post: the name was the decider's banner, on every post."""
    banner = "🔴 YOU DECIDE — the auto-answer will not answer this (never auto-answered: marker [no-auto])\n\n"
    assert rd.post_title(banner + "[no-auto] Ship the zebra today?") == "🔴 Ship the zebra today?"
    auto = "🤖 AUTO — «Yes» will be answered at 23:40 unless you answer first\n\n"
    assert rd.post_title(auto + "Merge it?") == "🤖 Merge it?"
    assert rd.post_title("Plain question\nsecond line") == "Plain question second line"
    assert len(rd.post_title(banner + "x" * 300)) == 100


def test_the_project_tag_name_is_cut_to_twenty():
    """Verify W1"""
    assert rd.project_of("a-very-long-project-name-indeed · abcd1234") == "a-very-long-project-"
    assert len(rd.project_of("x" * 40)) == 20


def test_a_full_forum_gets_no_new_tag_and_says_so_once(tmp_path, caplog):
    """Verify W2: 20 tags already → no add, untagged post, one warning, status names it."""
    d = FakeDiscord()
    d.tags.extend({"id": str(7_000_000_000 + i), "name": f"p{i}"} for i in range(rd.FORUM_TAG_MAX))
    with caplog.at_level(logging.WARNING, logger="set_orch.fleet.relay_discord"):
        d, w, rec = forum_posted(tmp_path, d)
        env = json.loads(envelope(tmp_path))
        env["questions"][0]["key"] = "Q2"
        assert rd.post(json.dumps(env), "ask", w) == 0
    assert not any(c[0] == "add_tag" for c in d.calls)
    assert all(t["tags"] == [] for t in d.threads.values())
    assert sum("already has" in r.message for r in caplog.records) == 1
    lines = []
    rd.status(w, out=lines.append, systemctl=lambda *a, **k: argparse.Namespace(stdout="active\n"))
    assert any("forum full" in ln for ln in lines)


def test_a_post_deleted_by_hand_counts_as_done(tmp_path):
    """Verify W3: a gone post at archive time is done, counted apart."""
    d, w, rec = forum_posted(tmp_path)
    waiting(tmp_path)
    d.user_reacts(rec["message_id"], "1️⃣")
    rd.poll(w)
    del d.threads[rec["channel_id"]]
    counts = rd.poll(forum_world(tmp_path, d, now=NOW + 121))
    assert counts.get("archive-gone") == 1 and "archived" not in counts
    r = rd.load_records(tmp_path)[0]
    assert r["deleted"] and r["archive_result"] == "gone"
    rd.poll(forum_world(tmp_path, d, now=NOW + 300))
    assert sum(1 for c in d.calls if c[0] == "close") == 1


# ------------------------------------------------------- released inside the grace (B-296)

SESSION = "abcd1234-the-full-session-id"
RELEASED_CID = rd.qr.call_id(SESSION, "toolu_released")


def _park(tmp_path, tool_use_id="toolu_released"):
    (tmp_path / "parked").mkdir(exist_ok=True)
    (tmp_path / "parked" / "abcd1234.json").write_text(json.dumps({
        "session_id": SESSION, "tool_use_id": tool_use_id, "tool_input": {}, "parked": NOW}))


def test_an_answer_inside_the_grace_after_the_release_is_delivered_late(tmp_path):
    """B-296: the fleet released the call 20 s after the post; the owner reacted 19 s later.
    The answer is not written for a hook that stopped reading, and no "Recorded" is claimed:
    it takes the late path, like any answer to a call that no longer waits."""
    d, _, rec = posted(tmp_path, cid=RELEASED_CID)
    (tmp_path / "waiting").mkdir()                      # the hook cleared its waiting record
    _park(tmp_path)                                     # ... and parked the released call
    d.user_reacts(rec["message_id"], "1️⃣")
    typed = []
    w = _late_world(tmp_path, d, [{"pid": 123, "label": "term-7"}], typed, NOW + 39)
    assert rd.poll(w) == {"answered-late": 1}
    assert not rd.answer_path(rec).exists(), "nothing reads an answer file of a released call"
    assert typed and typed[0][0] == "term-7" and "Yes" in typed[0][1]
    assert not any("Recorded" in m[0] for m in d.sent)


def test_inside_the_grace_an_unparked_call_stays_live(tmp_path):
    """The grace's own case: the post exists, the hook has not written waiting/ yet. A parked
    record of ANOTHER call of the session does not make this one released."""
    d, w, rec = posted(tmp_path, cid=RELEASED_CID)
    (tmp_path / "waiting").mkdir()
    _park(tmp_path, tool_use_id="toolu_an_older_call")
    d.user_reacts(rec["message_id"], "1️⃣")
    assert rd.poll(world(tmp_path, d, now=NOW + 39)) == {"answered": 1}
    assert json.loads(rd.answer_path(rec).read_text())["valasz"] == "Yes"


def test_a_pulled_in_call_is_live_even_while_still_parked(tmp_path):
    """A switch-on pulls the parked call in under the same call id; waiting/ outranks parked/."""
    d, w, rec = posted(tmp_path, cid=RELEASED_CID)
    waiting(tmp_path, cid=RELEASED_CID)
    _park(tmp_path)
    d.user_reacts(rec["message_id"], "2️⃣")
    assert rd.poll(world(tmp_path, d, now=NOW + 39)) == {"answered": 1}
    assert json.loads(rd.answer_path(rec).read_text())["valasz"] == "No"


def test_unreadable_parked_records_change_nothing(tmp_path):
    (tmp_path / "parked").mkdir()
    (tmp_path / "parked" / "x.json").write_text("{not json")
    assert rd.released_ids(tmp_path) == set()
