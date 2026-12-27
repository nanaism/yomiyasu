# -*- coding: utf-8 -*-
"""Offline tests for the opt-in yomiyasu Claude-Mem (:37777 & MCP) bridge."""

from __future__ import annotations

import http.client
import json
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "skills" / "yomiyasu" / "scripts"))

from claude_mem import (
    HOSTED_MCP_URL,
    HOSTED_OAUTH_REGISTER_URL,
    LOCAL_MCP_COMMAND,
    MAX_RESPONSE_BYTES,
    USER_AGENT,
    ClaudeMemClient,
    ClaudeMemConfig,
    build_mcp_preset,
    derive_project_id,
    format_review_observation,
    is_loopback_host,
    redact_metadata,
    redact_secrets,
    resolve_config,
    scrub_private_tags,
    strip_private_tags,
    validate_worker_url,
)

MockHandler = Callable[
    [str, str, dict[str, str], bytes], tuple[int, dict[str, str], bytes]
]


class _RecordedRequest:
    def __init__(
        self,
        method: str,
        path: str,
        headers: dict[str, str],
        body: bytes,
    ) -> None:
        self.method = method
        self.path = path
        self.headers = headers
        self.body = body


class _MockWorkerState:
    def __init__(self) -> None:
        self.requests: list[_RecordedRequest] = []
        self.handler: MockHandler | None = None


def _start_mock_server() -> tuple[ThreadingHTTPServer, _MockWorkerState, str]:
    state = _MockWorkerState()

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def _handle(self, method: str) -> None:
            length = int(self.headers.get("Content-Length") or "0")
            body = self.rfile.read(length) if length > 0 else b""
            hdrs = {k.lower(): v for k, v in self.headers.items()}
            state.requests.append(_RecordedRequest(method, self.path, hdrs, body))

            if state.handler is not None:
                status, extra_headers, raw_body = state.handler(
                    method, self.path, hdrs, body
                )
            else:
                status, extra_headers, raw_body = 200, {}, b'{"ok": true}'

            self.send_response(status)
            for hk, hv in extra_headers.items():
                self.send_header(hk, hv)
            if raw_body is not None and "Content-Length" not in extra_headers:
                self.send_header("Content-Length", str(len(raw_body)))
            self.end_headers()
            if raw_body:
                self.wfile.write(raw_body)

        def do_GET(self) -> None:
            self._handle("GET")

        def do_POST(self) -> None:
            self._handle("POST")

    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host_raw, port = server.server_address[:2]
    host = host_raw.decode("ascii") if isinstance(host_raw, bytes) else str(host_raw)
    return server, state, f"http://{host}:{port}"


class ClaudeMemBridgeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="yomiyasu-cmem-")
        self.tmp_path = Path(self._tmp.name)
        self.server, self.state, self.base_url = _start_mock_server()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self._tmp.cleanup()

    def test_disabled_by_default_zero_http_calls_and_repr_hides_token(self) -> None:
        cfg = resolve_config(workspace_dir=self.tmp_path, environ={})
        self.assertIs(cfg.enabled, False)
        self.assertIs(cfg.allow_save, False)
        self.assertIs(cfg.allow_remote, False)

        cfg.token = "super-secret-tok"
        self.assertNotIn("super-secret-tok", repr(cfg))

        cfg.worker_url = self.base_url
        client = ClaudeMemClient(cfg)
        self.assertEqual(client.health()["error"], "disabled")
        self.assertEqual(client.search("anything")["error"], "disabled")
        self.assertEqual(
            client.semantic_context("a query longer than twenty chars")["error"],
            "disabled",
        )
        self.assertEqual(client.timeline(query="q")["error"], "disabled")
        self.assertEqual(client.get_observations([1])["error"], "disabled")
        self.assertEqual(client.save_memory("note")["error"], "disabled")
        self.assertEqual(
            client.record_review_summary({"candidate_count": 0})["error"],
            "disabled",
        )
        self.assertEqual(self.state.requests, [])

    def test_health_sends_zero_auth_headers_and_clean_user_agent(self) -> None:
        self.state.handler = lambda _m, _p, _h, _b: (200, {}, b'{"status": "ok"}')
        cfg = ClaudeMemConfig(
            enabled=True,
            worker_url=self.base_url,
            project="yomiyasu-proj",
            token="secret-tok-123",
        )
        client = ClaudeMemClient(cfg)
        res = client.health()
        self.assertIs(res["ok"], True)
        self.assertEqual(res["health"], {"status": "ok"})
        self.assertEqual(len(self.state.requests), 1)
        req = self.state.requests[0]
        self.assertEqual(req.headers.get("user-agent"), USER_AGENT)
        self.assertNotIn("authorization", req.headers)
        self.assertNotIn("x-claude-mem-token", req.headers)
        self.assertNotIn("origin", req.headers)
        self.assertNotIn("referer", req.headers)
        self.assertFalse(any(k.startswith("sec-fetch-") for k in req.headers))

        # health() must reject 200 OK refusal and non-dict payloads
        for bad_body in (
            b'{"isError": true}',
            b'{"ok": false}',
            b'{"success": false}',
            b'"malformed"',
            b"[1, 2]",
        ):
            self.state.handler = lambda _m, _p, _h, _b, rb=bad_body: (200, {}, rb)
            bad_res = client.health()
            self.assertIs(bad_res["ok"], False)
            self.assertEqual(bad_res["error"], "health_error")

    def test_authenticated_search_headers_and_distinct_type_params(self) -> None:
        self.state.handler = lambda _m, _p, _h, _b: (
            200,
            {},
            json.dumps(
                {
                    "observations": [
                        {"id": 1, "project": "p1", "title": "hit"},
                        {"id": 2, "project": "other", "title": "leak"},
                    ]
                }
            ).encode(),
        )
        client = ClaudeMemClient(
            ClaudeMemConfig(
                enabled=True, worker_url=self.base_url, project="p1", token="tok-abc"
            )
        )
        res = client.search("hit", obs_type="bugfix", result_type="observations")
        self.assertIs(res["ok"], True)
        obs = res["observations"]
        assert isinstance(obs, list)
        self.assertEqual([r["id"] for r in obs if isinstance(r, dict)], [1])
        req = self.state.requests[0]
        self.assertEqual(req.headers.get("x-claude-mem-token"), "tok-abc")
        self.assertEqual(req.headers.get("authorization"), "Bearer tok-abc")
        self.assertIn("obs_type=bugfix", req.path)
        self.assertIn("type=observations", req.path)

        # Reject 200 OK with isError: true / ok: false / success: false
        for err_body in (
            b'{"isError": true}',
            b'{"ok": false}',
            b'{"success": false}',
            b'"malformed"',
        ):
            self.state.handler = lambda _m, _p, _h, _b, rb=err_body: (200, {}, rb)
            err_res = client.search("hit")
            self.assertIs(err_res["ok"], False)
            self.assertEqual(err_res["observations"], [])

        # Reject non-list "observations" as malformed_response
        for bad_obs_body in (
            b'{"observations": "not-a-list"}',
            b'{"observations": {"id": 1}}',
            b'{"observations": null}',
            b'{"results": 123}',
        ):
            self.state.handler = lambda _m, _p, _h, _b, rb=bad_obs_body: (200, {}, rb)
            bad_obs_res = client.search("hit")
            self.assertIs(bad_obs_res["ok"], False)
            self.assertEqual(bad_obs_res["error"], "malformed_response")
            self.assertEqual(bad_obs_res["observations"], [])

    def test_semantic_20_codepoint_threshold_and_security_no_fallback(self) -> None:
        def _handler(
            _method: str, path: str, _hdrs: dict[str, str], _body: bytes
        ) -> tuple[int, dict[str, str], bytes]:
            if path.startswith("/api/search"):
                return (
                    200,
                    {},
                    json.dumps(
                        {
                            "observations": [
                                {"id": 10, "project": "proj-a", "title": "short match"},
                                {"id": 11, "project": "other-proj", "title": "leak"},
                            ]
                        }
                    ).encode(),
                )
            if path == "/api/context/semantic":
                payload = {
                    "context": (
                        "## User Prompt #99\n"
                        "**User Prompt #98**\n"
                        "User quoted line #444\n"
                        "See issue #42 in prose.\n"
                        "| #77 | 2026-12-26 | Real structural observation |\n"
                    ),
                    "count": 1,
                }
                return 200, {}, json.dumps(payload).encode()
            return 404, {}, b"{}"

        self.state.handler = _handler
        client = ClaudeMemClient(
            ClaudeMemConfig(enabled=True, worker_url=self.base_url, project="proj-a")
        )

        blank = client.semantic_context("   ")
        self.assertIs(blank["ok"], True)
        self.assertIs(blank["empty"], True)
        self.assertEqual(self.state.requests, [])

        # 19 code points -> fall back to /api/search?format=json without hitting semantic
        short_res = client.semantic_context("1234567890123456789")
        self.assertIs(short_res["ok"], True)
        self.assertEqual(short_res["fallback"], "search")
        short_obs = short_res["observations"]
        assert isinstance(short_obs, list)
        self.assertEqual([r["id"] for r in short_obs if isinstance(r, dict)], [10])
        self.assertTrue(
            self.state.requests[-1].path.startswith("/api/search?format=json")
        )

        # 20 Unicode code points -> POST /api/context/semantic with {"q": ...}
        self.state.requests.clear()
        twenty_jp = "あ" * 20
        long_res = client.semantic_context(twenty_jp)
        self.assertIs(long_res["ok"], True)
        self.assertEqual(long_res["count"], 1)
        self.assertIn("Real structural observation", str(long_res["context"]))
        self.assertEqual(long_res["observation_ids"], [77])
        self.assertEqual(self.state.requests[0].method, "POST")
        self.assertEqual(self.state.requests[0].path, "/api/context/semantic")
        sent = json.loads(self.state.requests[0].body.decode())
        self.assertEqual(sent["q"], twenty_jp)

        # Security refusal (302 redirect, >1 MiB) MUST return immediately with ZERO fallback
        self.state.requests.clear()
        self.state.handler = lambda _m, _p, _h, _b: (
            302,
            {"Location": f"{self.base_url}/api/health"},
            b"",
        )
        sec_redir = client.semantic_context("this query is over twenty characters")
        self.assertIs(sec_redir["ok"], False)
        self.assertEqual(sec_redir["error"], "redirect_blocked")
        self.assertNotIn("fallback", sec_redir)
        self.assertEqual(len(self.state.requests), 1)

        self.state.requests.clear()
        self.state.handler = lambda _m, _p, _h, _b: (
            200,
            {"Content-Length": str(MAX_RESPONSE_BYTES + 1)},
            b"",
        )
        sec_big = client.semantic_context("this query is over twenty characters")
        self.assertIs(sec_big["ok"], False)
        self.assertEqual(sec_big["error"], "response_too_large")
        self.assertNotIn("fallback", sec_big)
        self.assertEqual(len(self.state.requests), 1)

    def test_semantic_non_security_failure_falls_back_to_search(self) -> None:
        def _handler(
            _method: str, path: str, _hdrs: dict[str, str], _body: bytes
        ) -> tuple[int, dict[str, str], bytes]:
            if path == "/api/context/semantic":
                return 500, {}, b'{"error": "boom"}'
            return (
                200,
                {},
                json.dumps({"observations": [{"id": 5, "project": "proj-a"}]}).encode(),
            )

        self.state.handler = _handler
        client = ClaudeMemClient(
            ClaudeMemConfig(enabled=True, worker_url=self.base_url, project="proj-a")
        )
        res = client.semantic_context("this query is definitely twenty chars or longer")
        self.assertIs(res["ok"], True)
        self.assertEqual(res["fallback"], "search")
        obs = res["observations"]
        assert isinstance(obs, list)
        self.assertEqual([r["id"] for r in obs if isinstance(r, dict)], [5])

    def test_timeline_xor_is_error_and_id_parsing(self) -> None:
        client = ClaudeMemClient(
            ClaudeMemConfig(enabled=True, worker_url=self.base_url, project="proj-a")
        )

        both = client.timeline(anchor=1, query="q")
        self.assertIs(both["ok"], False)
        self.assertEqual(both["error"], "anchor_xor_query_required")
        neither = client.timeline()
        self.assertIs(neither["ok"], False)
        self.assertEqual(self.state.requests, [])

        # isError: true must fail closed before parsing any IDs
        self.state.handler = lambda _m, _p, _h, _b: (
            200,
            {},
            json.dumps(
                {
                    "isError": True,
                    "content": [{"type": "text", "text": "| #888 | should not parse |"}],
                }
            ).encode(),
        )
        err_res = client.timeline(anchor=50)
        self.assertIs(err_res["ok"], False)
        self.assertIs(err_res["is_error"], True)
        self.assertEqual(err_res["observation_ids"], [])

        # Valid timeline ignores User Prompt #<n>, bold **User Prompt #<n>**, and prose #<n>
        self.state.handler = lambda _m, _p, _h, _b: (
            200,
            {},
            json.dumps(
                {
                    "observations": [
                        {"id": 101, "project": "proj-a"},
                        {"obs_id": 104, "project": "proj-a"},
                        {"id": 102, "project": "other-proj"},
                        {"id": 103, "project": None},
                    ],
                    "content": [
                        {
                            "type": "text",
                            "text": (
                                "## User Prompt #999\n"
                                "Investigate issue #998 on line start:\n"
                                "#997 multiline prompt line\n"
                                "- #996 bullet inside prompt block\n"
                                "**User Prompt #995**\n"
                                "- #994 bullet inside bold prompt block\n"
                                "## Observations\n"
                                "Investigated bug #404 and PR #555 inline.\n"
                                "| #201 | 2026-12-26 | Structural row |\n"
                                f"| #{'9' * 25} | 2026-12-26 | Oversized ID ignored |\n"
                                "- #203 List item observation\n"
                                "### Observation #202: Structured heading\n"
                            ),
                        }
                    ],
                }
            ).encode(),
        )
        ok_res = client.timeline(query="bug")
        self.assertIs(ok_res["ok"], True)
        ok_obs = ok_res["observations"]
        assert isinstance(ok_obs, list)
        self.assertEqual(len(ok_obs), 2)
        self.assertEqual(ok_res["observation_ids"], [101, 104, 201, 203, 202])

    def test_observations_batch_sends_count_access_false_and_filters_rows(self) -> None:
        self.state.handler = lambda _m, _p, _h, _b: (
            200,
            {},
            json.dumps(
                {
                    "observations": [
                        {"id": 1, "project": "proj-a", "text": "ok"},
                        {"id": 2, "project": "proj-b", "text": "foreign"},
                        {"id": 3, "text": "missing project"},
                        {"id": 999, "project": "proj-a", "text": "unrequested"},
                        {"project": "proj-a", "text": "missing id"},
                    ]
                }
            ).encode(),
        )
        client = ClaudeMemClient(
            ClaudeMemConfig(enabled=True, worker_url=self.base_url, project="proj-a")
        )
        res = client.get_observations([1, 2, 3])
        self.assertIs(res["ok"], True)
        obs = res["observations"]
        assert isinstance(obs, list)
        self.assertEqual([r["id"] for r in obs if isinstance(r, dict)], [1])
        body = json.loads(self.state.requests[0].body.decode())
        self.assertIs(body["countAccess"], False)

    def test_save_memory_defaults_refusal_flags_and_redaction(self) -> None:
        client = ClaudeMemClient(
            ClaudeMemConfig(
                enabled=True,
                worker_url=self.base_url,
                project="proj-a",
                allow_save=False,
            )
        )
        self.assertEqual(client.save_memory("hello")["error"], "save_disabled")
        self.assertEqual(self.state.requests, [])

        client.config.allow_save = True
        self.assertEqual(
            client.save_memory("<private>secret</private>   ")["error"],
            "empty_after_redaction",
        )
        self.assertEqual(self.state.requests, [])

        for refusal_body in (
            b'{"success": false, "error": "quota"}',
            b'{"saved": false}',
            b'{"ok": false}',
            b'{"isError": true}',
        ):
            self.state.handler = lambda _m, _p, _h, _b, rb=refusal_body: (200, {}, rb)
            refused = client.save_memory("valid note")
            self.assertIs(refused["ok"], False)
            self.assertIs(refused["saved"], False)

        self.state.handler = lambda _m, _p, _h, _b: (
            200,
            {},
            b'{"success": true, "id": 42}',
        )
        saved = client.save_memory(
            "keep <private>hidden</private> token bearer abcdef123456 sk-proj-1234567890ab",
            title="Auth ghp_1234567890abcdef",
            metadata={
                "api_key": "AIzaSyA1234567890abcdefg",
                "note": "xoxb-1234567890-abcdef <private>secret</private>",
            },
        )
        self.assertIs(saved["ok"], True)
        self.assertIs(saved["saved"], True)
        posted = json.loads(self.state.requests[-1].body.decode())
        self.assertNotIn("hidden", posted["text"])
        self.assertNotIn("abcdef123456", posted["text"])
        self.assertNotIn("sk-proj-1234567890ab", posted["text"])
        self.assertNotIn("ghp_1234567890abcdef", posted["title"])
        self.assertEqual(posted["metadata"]["api_key"], "[REDACTED]")
        self.assertNotIn("xoxb-1234567890-abcdef", posted["metadata"]["note"])
        self.assertNotIn("secret", posted["metadata"]["note"])

    def test_private_scrubber_quotes_reconstructed_and_unmonkeypatched_caps(
        self,
    ) -> None:
        self.assertEqual(
            strip_private_tags('a<private attr="x>y">secret</private>b'), "ab"
        )
        self.assertEqual(
            strip_private_tags("a<private attr='1<2>3'>secret</private>b"), "ab"
        )
        self.assertEqual(
            strip_private_tags('a<private note="x/">secret</private>b'), "ab"
        )
        self.assertEqual(strip_private_tags('a<private note="x"/>b'), "ab")
        self.assertEqual(
            strip_private_tags("a<private>outer <private>inner</private> tail"), "a"
        )
        self.assertEqual(strip_private_tags("a<private attr='unclosed>tail"), "a")
        self.assertEqual(strip_private_tags("a</private>b"), "ab")
        self.assertEqual(
            strip_private_tags("<private <private>inner</private>>SECRET</private>"), ""
        )
        self.assertEqual(
            strip_private_tags("<private x='1'<private>2</private>>SECRET</private>"),
            "",
        )
        self.assertEqual(
            strip_private_tags(
                "<private>outer </priv<private>x</private>ate> LEAK</private>ok"
            ),
            "ok",
        )
        self.assertEqual(
            strip_private_tags("<private>outer </priv<private>x</private>ate> LEAK"),
            "",
        )
        self.assertEqual(
            strip_private_tags(
                "<priv<private>x</private>ate>inner </priv<private>y</private>ate> ok</private>"
            ),
            " ok",
        )

        exhausted = scrub_private_tags(
            "ok <priv<private>x</private>ate>secret</private>", max_passes=1
        )
        self.assertIs(exhausted.pass_exhausted, True)
        self.assertEqual(exhausted.text, "")

        op_capped = scrub_private_tags("abcdef", max_scan_ops=3)
        self.assertIs(op_capped.truncated, True)
        self.assertEqual(op_capped.text, "")

        # Real un-monkeypatched oversized inputs (600,000 chars) -> 0 HTTP calls
        default_client = ClaudeMemClient(
            ClaudeMemConfig(
                enabled=True,
                allow_save=True,
                worker_url=self.base_url,
                project="proj-a",
            )
        )
        oversized_cases: list[tuple[str, str, str, dict[str, object] | None]] = [
            ("text", "x" * 600_000, "ok", None),
            ("title", "valid body", "t" * 600_000, None),
            ("meta_key", "valid body", "ok", {"k" * 600_000: "v"}),
            ("meta_val", "valid body", "ok", {"k": "v" * 600_000}),
        ]
        for label, text_val, title_val, meta_val in oversized_cases:
            res = default_client.save_memory(
                text_val, title=title_val, metadata=meta_val
            )
            self.assertIs(res["ok"], False, label)
            self.assertIs(res["saved"], False, label)
            self.assertIs(res["truncated"], True, label)
            self.assertEqual(res["error"], "private_scan_refused", label)
        self.assertEqual(self.state.requests, [])

    def test_private_scrubber_linear_time_benchmark(self) -> None:
        malformed = "<private " * 5000 + "tail"
        t0 = time.monotonic()
        self.assertEqual(strip_private_tags(malformed), "")
        self.assertLess(time.monotonic() - t0, 0.25)

    def test_secret_redaction_and_metadata_patterns(self) -> None:
        sample = (
            "bearer tok123456 "
            "sk-ant-1234567890abcd "
            "github_pat_1234567890abcdef "
            "AKIAIOSFODNN7EXAMPLE "
            "-----BEGIN RSA PRIVATE KEY-----\nABC\n-----END RSA PRIVATE KEY-----"
        )
        redacted = redact_secrets(sample)
        for leak in (
            "tok123456",
            "sk-ant-1234567890abcd",
            "github_pat_1234567890abcdef",
            "AKIAIOSFODNN7EXAMPLE",
            "ABC",
        ):
            self.assertNotIn(leak, redacted)

        meta, aborted = redact_metadata(
            {
                "Authorization": "Bearer xyz12345",
                "nested": [{"k": "AIzaSyA1234567890abcdefg"}],
            }
        )
        self.assertIs(aborted, False)
        self.assertEqual(meta["Authorization"], "[REDACTED]")
        nested = meta["nested"]
        assert isinstance(nested, list)
        first_item = nested[0]
        assert isinstance(first_item, dict)
        self.assertEqual(first_item["k"], "[REDACTED]")

    def test_url_revalidation_loopback_remote_and_project_lock(self) -> None:
        self.assertIs(is_loopback_host("localhost"), True)
        self.assertIs(is_loopback_host("127.0.0.42"), True)
        self.assertIs(is_loopback_host("::1"), True)
        self.assertIs(is_loopback_host("::ffff:127.0.0.1"), True)
        self.assertIs(is_loopback_host("192.168.1.5"), False)
        self.assertIs(is_loopback_host("2130706433"), False)
        self.assertIs(is_loopback_host("127.0.0.1%2eexample.com"), False)
        self.assertIs(is_loopback_host("localhost%2eevil.com"), False)
        self.assertIs(is_loopback_host("[::1%2eexample.com]"), False)

        for pct_url in (
            "http://127.0.0.1%2eexample.com:37777",
            "http://localhost%2eevil.com:37777",
            "http://[::1%2eexample.com]:37777",
        ):
            self.assertEqual(validate_worker_url(pct_url)[1], "invalid_worker_url")
            pct_client = ClaudeMemClient(
                ClaudeMemConfig(enabled=True, worker_url=pct_url, project="proj-a")
            )
            self.assertEqual(pct_client.health()["error"], "invalid_worker_url")
        self.assertEqual(self.state.requests, [])

        self.assertEqual(
            validate_worker_url("http://user:pass@127.0.0.1:37777")[1],
            "invalid_worker_url",
        )
        self.assertEqual(
            validate_worker_url("http://127.0.0.1:37777?x=1")[1],
            "invalid_worker_url",
        )
        self.assertEqual(
            validate_worker_url("http://127.0.0.1:37777\n")[1],
            "invalid_worker_url",
        )
        self.assertEqual(
            validate_worker_url("http://example.com:37777", allow_remote=False)[1],
            "remote_worker_disallowed",
        )
        self.assertEqual(
            validate_worker_url(
                "http://example.com:37777", allow_remote=True, has_token=True
            )[1],
            "remote_https_required",
        )
        self.assertEqual(
            validate_worker_url(
                "https://mem.example.com/", allow_remote=True, has_token=True
            ),
            ("https://mem.example.com", None),
        )

        # Post-init mutation bypass resistance
        client = ClaudeMemClient(
            ClaudeMemConfig(enabled=True, worker_url=self.base_url, project="proj-a")
        )
        client.config.worker_url = "http://evil.example:37777"
        self.assertEqual(client.health()["error"], "remote_worker_disallowed")
        self.assertEqual(self.state.requests, [])

        # Project locking via CLAUDE_MEM_PROJECT cannot be overridden by caller
        locked_cfg = resolve_config(
            workspace_dir=self.tmp_path,
            environ={
                "CLAUDE_MEM_ENABLED": "1",
                "CLAUDE_MEM_PROJECT": "locked-proj",
                "CLAUDE_MEM_WORKER_URL": self.base_url,
            },
        )
        locked_client = ClaudeMemClient(locked_cfg)
        mismatch = locked_client.search("test", project="other-proj")
        self.assertIs(mismatch["ok"], False)
        self.assertEqual(mismatch["error"], "project_mismatch")
        self.assertEqual(self.state.requests, [])

        # Whitespace / CR-LF CLAUDE_MEM_PROJECT fails closed
        bad_cfg = resolve_config(
            workspace_dir=self.tmp_path,
            environ={
                "CLAUDE_MEM_ENABLED": "1",
                "CLAUDE_MEM_PROJECT": "   ",
                "CLAUDE_MEM_WORKER_URL": self.base_url,
            },
        )
        self.assertEqual(
            ClaudeMemClient(bad_cfg).search("test")["error"], "invalid_project"
        )

    def test_redirects_proxies_size_caps_and_json_limits(self) -> None:
        client = ClaudeMemClient(
            ClaudeMemConfig(enabled=True, worker_url=self.base_url, project="proj-a")
        )

        self.state.handler = lambda _m, _p, _h, _b: (
            302,
            {"Location": f"{self.base_url}/api/health"},
            b"",
        )
        redir = client.health()
        self.assertIs(redir["ok"], False)
        self.assertEqual(redir["error"], "redirect_blocked")

        # Env proxy ignored (ProxyHandler({}))
        with mock.patch.dict(
            "os.environ",
            {"HTTP_PROXY": "http://127.0.0.1:9", "http_proxy": "http://127.0.0.1:9"},
        ):
            self.state.handler = lambda _m, _p, _h, _b: (200, {}, b'{"status": "ok"}')
            self.assertIs(client.health()["ok"], True)

        # Content-Length leading-zero normalization
        padded_payload = json.dumps({"status": "ok", "pad": "x" * 46}).encode()
        self.assertEqual(len(padded_payload), 73)
        self.state.handler = lambda _m, _p, _h, _b: (
            200,
            {"Content-Length": ("0" * 21) + "73"},
            padded_payload,
        )
        padded_res = client.health()
        self.assertIs(padded_res["ok"], True)
        padded_health = padded_res["health"]
        assert isinstance(padded_health, dict)
        self.assertEqual(padded_health["status"], "ok")

        # Signed or non-digit Content-Length rejected
        self.state.handler = lambda _m, _p, _h, _b: (
            200,
            {"Content-Length": "+10"},
            b'{"ok": 1}',
        )
        self.assertEqual(client.health()["error"], "invalid_content_length")

        # >20 non-zero normalized digits rejected
        self.state.handler = lambda _m, _p, _h, _b: (
            200,
            {"Content-Length": "1" + ("0" * 20)},
            b"{}",
        )
        self.assertEqual(client.health()["error"], "invalid_content_length")

        # >1 MiB Content-Length refused
        self.state.handler = lambda _m, _p, _h, _b: (
            200,
            {"Content-Length": str(MAX_RESPONSE_BYTES + 1)},
            b"",
        )
        self.assertEqual(client.health()["error"], "response_too_large")

        # JSON depth > 64 rejected
        depth_65 = ("[" * 65) + "0" + ("]" * 65)
        self.state.handler = lambda _m, _p, _h, _b: (200, {}, depth_65.encode())
        self.assertEqual(client.health()["error"], "invalid_json")

        # Deeply nested JSON triggers RecursionError -> invalid_json
        deep = "[" * 100_000 + "]" * 100_000
        self.state.handler = lambda _m, _p, _h, _b: (200, {}, deep.encode())
        self.assertEqual(client.health()["error"], "invalid_json")

        # >4,300-digit integer triggers ValueError -> invalid_json (even if PYTHONINTMAXSTRDIGITS=0)
        huge_int = ('{"n": ' + ("9" * 4500) + "}").encode()
        self.state.handler = lambda _m, _p, _h, _b: (200, {}, huge_int)
        self.assertEqual(client.health()["error"], "invalid_json")

        if hasattr(sys, "get_int_max_str_digits"):
            prev_limit = sys.get_int_max_str_digits()
            try:
                sys.set_int_max_str_digits(0)
                self.assertEqual(client.health()["error"], "invalid_json")
            finally:
                sys.set_int_max_str_digits(prev_limit)

        # Conflicting duplicate Content-Length headers rejected via get_all()
        dup_headers = http.client.HTTPMessage()
        dup_headers.add_header("Content-Length", "10")
        dup_headers.add_header("Content-Length", "20")

        class _DupClResp:
            def __init__(self) -> None:
                self.status = 200
                self.headers = dup_headers

            def __enter__(self) -> object:
                return self

            def __exit__(self, *args: object) -> None:
                return None

            def read(self, _limit: int) -> bytes:
                return b'{"ok": true}'

        class _DupOpener:
            def open(self, _req: object, timeout: float = 1.0) -> _DupClResp:
                return _DupClResp()

        with mock.patch.object(
            urllib.request, "build_opener", return_value=_DupOpener()
        ):
            self.assertEqual(client.health()["error"], "invalid_content_length")

        # http.client.HTTPException (e.g. BadStatusLine) handled cleanly
        class _BadProtoOpener:
            def open(self, _req: object, timeout: float = 1.0) -> object:
                raise http.client.BadStatusLine("BAD")

        with mock.patch.object(
            urllib.request, "build_opener", return_value=_BadProtoOpener()
        ):
            proto_res = client.health()
            self.assertIs(proto_res["ok"], False)
            self.assertEqual(proto_res["error"], "http_protocol_error")

    def test_truncated_stream_offline_and_mcp_presets(self) -> None:
        class _TruncatedResp:
            def __init__(self) -> None:
                self.status = 200
                self.headers = {"Content-Length": "100"}

            def __enter__(self) -> object:
                return self

            def __exit__(self, *args: object) -> None:
                return None

            def read(self, _limit: int) -> bytes:
                return b'{"partial": true}'

        class _FakeOpener:
            def open(self, _req: object, timeout: float = 1.0) -> _TruncatedResp:
                return _TruncatedResp()

        with mock.patch.object(
            urllib.request, "build_opener", return_value=_FakeOpener()
        ):
            trunc_client = ClaudeMemClient(
                ClaudeMemConfig(enabled=True, project="proj-a")
            )
            self.assertEqual(trunc_client.health()["error"], "truncated_response")

        # Offline worker degradation
        dead_server, _, _ = _start_mock_server()
        _, dead_port = dead_server.server_address[:2]
        dead_server.shutdown()
        dead_server.server_close()

        offline_client = ClaudeMemClient(
            ClaudeMemConfig(
                enabled=True,
                worker_url=f"http://127.0.0.1:{dead_port}",
                project=derive_project_id(self.tmp_path),
                timeout_seconds=1.0,
            )
        )
        res = offline_client.health()
        self.assertIs(res["ok"], False)
        self.assertIs(res["offline"], True)

        stdio = build_mcp_preset("stdio", project="my-proj")
        stdio_servers = stdio["mcpServers"]
        assert isinstance(stdio_servers, dict)
        stdio_cfg = stdio_servers["claude-mem"]
        assert isinstance(stdio_cfg, dict)
        self.assertEqual(stdio_cfg["command"], LOCAL_MCP_COMMAND[0])
        self.assertEqual(stdio_cfg["args"], list(LOCAL_MCP_COMMAND[1:]))
        stdio_env = stdio_cfg["env"]
        assert isinstance(stdio_env, dict)
        self.assertEqual(stdio_env["CLAUDE_MEM_PROJECT"], "my-proj")

        http_preset = build_mcp_preset("http")
        http_servers = http_preset["mcpServers"]
        assert isinstance(http_servers, dict)
        http_cfg = http_servers["claude-mem"]
        assert isinstance(http_cfg, dict)
        self.assertEqual(http_cfg["url"], HOSTED_MCP_URL)
        http_oauth = http_cfg["oauth"]
        assert isinstance(http_oauth, dict)
        self.assertEqual(
            http_oauth["registrationUrl"], HOSTED_OAUTH_REGISTER_URL
        )

    def test_review_observation_bridge_and_progressive_recall(self) -> None:
        report: dict[str, object] = {
            "doc_type": "article",
            "rule_penalty_score": 92,
            "no_rule_findings": False,
            "candidate_count": 2,
            "meaning_risk_count": 1,
            "status": "checked",
            "findings": [{"rule": "ai_phrase"}, {"rule": "pause_comma"}],
        }
        title, text, meta = format_review_observation(
            report, source_name="draft.md"
        )
        self.assertIn("draft.md", title)
        self.assertIn("article", title)
        self.assertIn("findings=2", text)
        self.assertEqual(meta["rule_penalty_score"], 92)

        def _handler(
            _method: str, path: str, _hdrs: dict[str, str], _body: bytes
        ) -> tuple[int, dict[str, str], bytes]:
            if path == "/api/memory/save":
                return 200, {}, b'{"success": true, "id": 7}'
            if path == "/api/context/semantic":
                return (
                    200,
                    {},
                    json.dumps(
                        {"context": "| #7 | 2026-12-26 | yomiyasu |", "count": 1}
                    ).encode(),
                )
            if path == "/api/observations/batch":
                return (
                    200,
                    {},
                    json.dumps(
                        {
                            "observations": [
                                {"id": 7, "project": "p1", "title": "Detail"}
                            ]
                        }
                    ).encode(),
                )
            return 200, {}, b"{}"

        self.state.handler = _handler
        client = ClaudeMemClient(
            ClaudeMemConfig(
                enabled=True, allow_save=True, worker_url=self.base_url, project="p1"
            )
        )
        save_res = client.record_review_summary(report, source_name="draft.md")
        self.assertIs(save_res["ok"], True)
        self.assertIs(save_res["saved"], True)

        recall_res = client.recall("yomiyasu review summary over twenty chars")
        self.assertIs(recall_res["ok"], True)
        recall_obs = recall_res["observations"]
        assert isinstance(recall_obs, list)
        self.assertEqual([r["id"] for r in recall_obs if isinstance(r, dict)], [7])


if __name__ == "__main__":
    unittest.main()
