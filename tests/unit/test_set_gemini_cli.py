"""`set-gemini` as a caller of the resolver, and the check's three states.

Run as a subprocess, because what is being asserted is what an operator sees and
what the child process receives — neither of which an in-process import measures.

The `--check` states are measured against a stub gateway on loopback: the check
must classify by the gateway's ANSWER, and the stub lets each state be produced
on demand — unreachable, upstream key missing, local credential refused, healthy.
"""

import json
import os
import pathlib
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SET_GEMINI = ROOT / "bin" / "set-gemini"

TOKEN = "gw-tok-local-abcdefghijklmnop"
CONFIG = {
    "default": {"provider": "anthropic", "model": "sonnet"},
    "providers": {
        "anthropic": {"models": ["sonnet"], "requires_credential": False,
                      "default_model": "sonnet",
                      "credential": None, "env": {}, "args": []},
        "gemini": {
            "models": ["gemini-4-neon", "gemini-4-carbon", "gemini-3.8-flash"],
            "requires_credential": True,
            "default_model": "gemini-4-neon",
            "credential": {"token": TOKEN,
                           "base_url": "http://127.0.0.1:17646"},
            "env": {"CLAUDE_CODE_MAX_CONTEXT_TOKENS": "1000000"},
            "args": ["--autocompact", "800k"],
            "model_aliases": {"sonnet": "gemini-4-neon",
                              "haiku": "gemini-3.8-flash"},
        },
    },
    "projects": {},
}


@pytest.fixture
def cfgdir(tmp_path):
    d = tmp_path / "set-core"
    d.mkdir()
    p = d / "providers.json"
    p.write_text(json.dumps(CONFIG))
    p.chmod(0o600)
    return d


def run(cfgdir, *args, cwd=None):
    env = dict(os.environ, SET_CONFIG_DIR=str(cfgdir))
    return subprocess.run([str(SET_GEMINI), *args], capture_output=True, text=True,
                          env=env, cwd=str(cwd or ROOT))


def write_base_url(cfgdir, base_url):
    """Point the fixture's gemini credential at a given base URL."""
    p = cfgdir / "providers.json"
    cfg = json.loads(p.read_text())
    cfg["providers"]["gemini"]["credential"]["base_url"] = base_url
    p.write_text(json.dumps(cfg))


# -- the launcher as a resolver caller ---------------------------------------- #

def test_print_env_shows_the_resolved_environment(cfgdir):
    r = run(cfgdir, "--print-env")
    assert r.returncode == 0, r.stderr
    assert "ANTHROPIC_BASE_URL=http://127.0.0.1:17646" in r.stdout
    assert "--autocompact 800k" in r.stdout
    assert "CLAUDE_CODE_MAX_CONTEXT_TOKENS=1000000\n" in r.stdout


def test_print_env_masks_the_credential(cfgdir):
    r = run(cfgdir, "--print-env")
    assert TOKEN not in r.stdout
    assert "gw-tok" in r.stdout and f"({len(TOKEN)} chars)" in r.stdout


def test_print_env_names_the_keys_that_are_removed(cfgdir):
    r = run(cfgdir, "--print-env")
    for key in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL"):
        assert key in r.stdout.split("# unset:")[1]


def test_the_frame_switch_is_stated_and_names_the_endpoint_not_the_token(cfgdir):
    r = run(cfgdir, "--print-env")
    assert "gemini-4-neon @ http://127.0.0.1:17646" in r.stdout
    assert TOKEN not in r.stdout + r.stderr


def test_a_model_outside_the_catalogue_is_refused_before_anything_starts(cfgdir):
    r = run(cfgdir, "--model", "gemini-9", "--print-env")
    assert r.returncode == 1
    assert "does not list model 'gemini-9'" in r.stderr


def test_a_gateway_prefixed_model_is_refused_with_the_bare_form(cfgdir):
    r = run(cfgdir, "--model", "google/gemini-4-neon", "--print-env")
    assert r.returncode == 1
    assert "gateway prefix" in r.stderr and "'gemini-4-neon'" in r.stderr


def test_a_declared_but_unconfigured_provider_refuses_by_name(tmp_path):
    d = tmp_path / "set-core"
    d.mkdir()
    cfg = json.loads(json.dumps(CONFIG))
    cfg["providers"]["gemini"]["credential"] = None
    p = d / "providers.json"
    p.write_text(json.dumps(cfg))
    p.chmod(0o600)
    r = run(d, "--print-env")
    assert r.returncode == 1
    assert "requires a credential" in r.stderr and "'gemini'" in r.stderr


def test_an_alias_target_outside_the_catalogue_is_refused_at_load(tmp_path):
    d = tmp_path / "set-core"
    d.mkdir()
    cfg = json.loads(json.dumps(CONFIG))
    cfg["providers"]["gemini"]["model_aliases"]["sonnet"] = "gpt-6"
    p = d / "providers.json"
    p.write_text(json.dumps(cfg))
    p.chmod(0o600)
    r = run(d, "--print-env")
    assert r.returncode == 1
    assert "not in this provider's own catalogue" in r.stderr


# -- the check's three states, against a stub gateway -------------------------- #

class Stub:
    """A gateway stub that answers per test and records what it was sent."""

    def __init__(self, status, body):
        self.seen_headers = {}
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                outer.seen_headers["x-api-key"] = self.headers.get("x-api-key")
                outer.seen_headers["path"] = self.path
                payload = body.encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base_url(self):
        return f"http://127.0.0.1:{self.server.server_port}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def test_check_gateway_down_names_the_unit_and_not_the_key(cfgdir):
    # Port 1 on loopback: nothing listens there.
    write_base_url(cfgdir, "http://127.0.0.1:1")
    r = run(cfgdir, "--check")
    assert r.returncode == 1
    assert "unreachable at 127.0.0.1:1" in r.stderr
    assert "gemini-gateway.service" in r.stderr
    assert "GEMINI_API_KEY" not in r.stderr


def test_check_upstream_key_missing_names_the_credential_file(cfgdir):
    body = json.dumps({"type": "error", "error": {"type": "api_error",
        "message": "litellm.APIConnectionError: Missing Gemini API key. "
                   "Set the GEMINI_API_KEY or GOOGLE_API_KEY environment variable."}})
    stub = Stub(500, body)
    try:
        write_base_url(cfgdir, stub.base_url)
        r = run(cfgdir, "--check")
    finally:
        stub.close()
    assert r.returncode == 1, r.stderr
    assert "UPSTREAM key is missing" in r.stderr
    assert "Missing Gemini API key" in r.stderr
    assert str(cfgdir / "gemini-gateway" / "env") in r.stderr
    assert "unreachable" not in r.stderr
    assert "LOCAL credential" not in r.stderr


def test_check_sends_the_resolved_credential_to_the_gateway(cfgdir):
    body = json.dumps({"id": "msg_1", "type": "message",
                       "content": [{"type": "text", "text": "OK"}]})
    stub = Stub(200, body)
    try:
        write_base_url(cfgdir, stub.base_url)
        r = run(cfgdir, "--check")
    finally:
        stub.close()
    assert r.returncode == 0, r.stderr
    assert stub.seen_headers["x-api-key"] == TOKEN
    assert stub.seen_headers["path"] == "/v1/messages"
    assert "the path is live" in r.stderr


def test_check_local_credential_refused_is_its_own_state(cfgdir):
    stub = Stub(401, json.dumps({"error": {"message": "Invalid API key"}}))
    try:
        write_base_url(cfgdir, stub.base_url)
        r = run(cfgdir, "--check")
    finally:
        stub.close()
    assert r.returncode == 1, r.stderr
    assert "LOCAL credential" in r.stderr
    assert "providers" in r.stderr and "credential.token" in r.stderr
    assert "UPSTREAM key is missing" not in r.stderr


def test_check_upstream_billing_is_its_own_state_not_unknown(cfgdir):
    """Measured 2026-12-10 on the live path: a valid key + an empty prepayment
    balance arrives as HTTP 402 / "prepayment credits are depleted". Held as a
    test so the classifier never reports that state as unknown again."""
    body = json.dumps({"type": "error", "error": {"type": "api_error",
        "message": "litellm.PaymentRequiredError: GeminiException - "
                   "{\"error\": {\"code\": 402, \"message\": \"Your prepayment "
                   "credits are depleted. Please go to AI Studio at "
                   "https://ai.studio/projects to manage your project and billing.\"}}"}})
    stub = Stub(402, body)
    try:
        write_base_url(cfgdir, stub.base_url)
        r = run(cfgdir, "--check")
    finally:
        stub.close()
    assert r.returncode == 1, r.stderr
    assert "UPSTREAM key is VALID" in r.stderr
    assert "ai.studio/projects" in r.stderr
    assert "none of the known failures matched" not in r.stderr
    assert "UPSTREAM key is missing" not in r.stderr


def test_check_a_200_that_is_not_a_reply_is_reported_as_such(cfgdir):
    stub = Stub(200, json.dumps({"error": "surprise"}))
    try:
        write_base_url(cfgdir, stub.base_url)
        r = run(cfgdir, "--check")
    finally:
        stub.close()
    assert r.returncode == 1
    assert "not a message reply" in r.stderr
