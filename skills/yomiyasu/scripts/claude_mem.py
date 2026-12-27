# -*- coding: utf-8 -*-
"""Opt-in, disabled-by-default Claude-Mem (:37777 & MCP) memory bridge for yomiyasu.

Pure Python standard library implementation (``urllib.request`` only; zero new
runtime dependencies). Disabled by default (``enabled=False``,
``allow_save=False``, ``allow_remote=False``) so existing yomiyasu installs and
scripts execute zero startup work and zero network calls unless explicitly
opted in.
"""

from __future__ import annotations

import hashlib
import http.client
import ipaddress
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

DEFAULT_WORKER_URL = "http://127.0.0.1:37777"
USER_AGENT = "claude-mem-yomiyasu/0.1.0"
MAX_RESPONSE_BYTES = 1_048_576  # 1 MiB hard read cap
MAX_JSON_DEPTH = 64
MAX_JSON_INT_DIGITS = 4300
DEFAULT_TIMEOUT_SECONDS = 10.0
DEFAULT_MAX_SCAN_CHARS = 262_144
DEFAULT_MAX_SCAN_OPS = 1_048_576
DEFAULT_MAX_SCRUB_PASSES = 8
SEMANTIC_MIN_QUERY_CHARS = 20

LOCAL_MCP_COMMAND: tuple[str, ...] = ("npx", "-y", "claude-mem@17.18.1", "mcp")
HOSTED_MCP_URL = "https://cmem.ai/api/mcp"
HOSTED_OAUTH_REGISTER_URL = "https://cmem.ai/oauth/register"

_SECURITY_REFUSAL_ERRORS = frozenset(
    {
        "disabled",
        "invalid_token",
        "invalid_worker_url",
        "remote_worker_disallowed",
        "remote_https_required",
        "redirect_blocked",
        "response_too_large",
        "invalid_content_length",
        "truncated_response",
        "invalid_json",
    }
)

_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
_PROJECT_SLUG_RE = re.compile(r"[^a-z0-9-]+")

_TABLE_OBS_ID_RE = re.compile(r"^\s*\|\s*#(\d+)\s*\|")
_STRUCTURAL_OBS_ID_RE = re.compile(
    r"^\s*(?:#{1,6}\s*(?:Observation\s+)?|[-*+]\s+(?:\*\*)?(?:Observation\s+)?|"
    r"\d+\.\s+(?:\*\*)?(?:Observation\s+)?|\*\*(?:Observation\s+)?)#(\d+)\b(?!\s*Prompt)",
    re.IGNORECASE,
)
_USER_PROMPT_RE = re.compile(
    r"^\s*(?:#{1,6}\s*|[-*+]\s+)?(?:\*\*)?User\s+Prompt\s+#\d+\b",
    re.IGNORECASE,
)
_SECTION_BREAK_RE = re.compile(
    r"^\s*(?:#{1,6}\s+|---\s*$|\|\s*#\d+\s*\||Observation\s+#\d+\b)",
    re.IGNORECASE,
)

_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"-----BEGIN [0-9A-Z ]*PRIVATE KEY-----[\s\S]*?"
            r"(?:-----END [0-9A-Z ]*PRIVATE KEY-----|$)",
            re.IGNORECASE,
        ),
        "[REDACTED PRIVATE KEY]",
    ),
    (
        re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{6,}", re.IGNORECASE),
        "Bearer [REDACTED]",
    ),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{8,}\b", re.IGNORECASE), "[REDACTED]"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{12,}\b", re.IGNORECASE), "[REDACTED]"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{12,}\b", re.IGNORECASE), "[REDACTED]"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{16,}\b"), "[REDACTED]"),
    (re.compile(r"\bA[SK]IA[0-9A-Z]{16}\b"), "[REDACTED]"),
    (re.compile(r"\bxox[bpasr]-[0-9A-Za-z-]{10,}\b", re.IGNORECASE), "[REDACTED]"),
)

_SENSITIVE_KEY_RE = re.compile(
    r"(?:authorization|api[_-]?key|token|secret|pass(?:word|wd)?|"
    r"private[_-]?key|bearer|cookie|credential|x-claude-mem-token)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ScrubResult:
    """Result of linear-time ``<private>`` tag scrubbing."""

    text: str
    truncated: bool = False
    pass_exhausted: bool = False
    ops_used: int = 0


@dataclass
class ClaudeMemConfig:
    """Configuration for the opt-in Claude-Mem worker client.

    Disabled by default: ``enabled=False``, ``allow_save=False``, and
    ``allow_remote=False``.
    """

    enabled: bool = False
    worker_url: str = DEFAULT_WORKER_URL
    project: str = ""
    token: str = field(default="", repr=False)
    allow_save: bool = False
    allow_remote: bool = False
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    max_scan_chars: int = DEFAULT_MAX_SCAN_CHARS
    max_scan_ops: int = DEFAULT_MAX_SCAN_OPS
    max_scrub_passes: int = DEFAULT_MAX_SCRUB_PASSES
    locked_project: str = ""

    def __repr__(self) -> str:
        masked_token = "***" if self.token else ""
        return (
            "ClaudeMemConfig("
            f"enabled={self.enabled!r}, "
            f"worker_url={self.worker_url!r}, "
            f"project={self.project!r}, "
            f"token={masked_token!r}, "
            f"allow_save={self.allow_save!r}, "
            f"allow_remote={self.allow_remote!r}, "
            f"timeout_seconds={self.timeout_seconds!r}, "
            f"max_scan_chars={self.max_scan_chars!r}, "
            f"max_scan_ops={self.max_scan_ops!r}, "
            f"max_scrub_passes={self.max_scrub_passes!r}, "
            f"locked_project={self.locked_project!r})"
        )


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse all HTTP 3xx redirects without following them."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: object,
        code: int,
        msg: str,
        headers: http.client.HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        raise urllib.error.HTTPError(
            req.full_url,
            code,
            f"HTTP redirects are disabled ({code})",
            headers,
            None,
        )


def _truthy_env(value: str | None) -> bool:
    if value is None:
        return False
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _bounded_parse_int(raw: str) -> int:
    digits = raw.lstrip("+-")
    if len(digits) > MAX_JSON_INT_DIGITS:
        raise ValueError("JSON integer exceeds maximum allowed digits")
    return int(raw)


def _check_json_depth(value: object, max_depth: int = MAX_JSON_DEPTH) -> None:
    stack: list[tuple[object, int]] = [(value, 1)]
    while stack:
        current, depth = stack.pop()
        if depth > max_depth:
            raise RecursionError("JSON nesting exceeds maximum allowed depth")
        if isinstance(current, dict):
            for item in current.values():
                if isinstance(item, (dict, list)):
                    stack.append((item, depth + 1))
        elif isinstance(current, list):
            for item in current:
                if isinstance(item, (dict, list)):
                    stack.append((item, depth + 1))


def derive_project_id(workspace_dir: str | Path) -> str:
    """Derive a deterministic ``<basename>-<sha256_8>`` project identifier."""
    resolved = Path(workspace_dir).expanduser().resolve()
    raw_name = resolved.name.lower() or "workspace"
    slug = _PROJECT_SLUG_RE.sub("-", raw_name).strip("-") or "workspace"
    digest = hashlib.sha256(str(resolved).encode("utf-8")).hexdigest()[:8]
    return f"{slug[:48]}-{digest}"


def validate_project(project: str | None) -> str | None:
    """Validate project identifier; return stripped string or ``None`` if invalid."""
    if not isinstance(project, str):
        return None
    if _CTRL_RE.search(project):
        return None
    cleaned = project.strip()
    if not cleaned or len(cleaned) > 128:
        return None
    return cleaned


def is_loopback_host(hostname: str | None) -> bool:
    """Return True only for explicit loopback hosts (no decimal/hex/octal/percent tricks)."""
    if not hostname or "%" in hostname:
        return False
    host = hostname.strip().lower()
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    host = host.rstrip(".")
    if not host or "%" in host:
        return False
    if host == "localhost":
        return True
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        return addr.ipv4_mapped.is_loopback
    return addr.is_loopback


def validate_worker_url(
    raw_url: str | None,
    *,
    allow_remote: bool = False,
    has_token: bool = False,
) -> tuple[str | None, str | None]:
    """Validate ``worker_url`` per request.

    Returns ``(normalized_base_url, error_code)``.
    """
    err: str | None = None
    normalized: str | None = None
    if not isinstance(raw_url, str) or not raw_url.strip() or _CTRL_RE.search(raw_url):
        return None, "invalid_worker_url"
    try:
        parsed = urllib.parse.urlsplit(raw_url.strip())
    except ValueError:
        return None, "invalid_worker_url"

    scheme = parsed.scheme.lower()
    invalid_parts = (
        scheme not in {"http", "https"}
        or parsed.username is not None
        or parsed.password is not None
        or bool(parsed.query)
        or bool(parsed.fragment)
        or not parsed.netloc
        or "%" in parsed.netloc
        or not parsed.hostname
    )
    if invalid_parts:
        err = "invalid_worker_url"
    elif not is_loopback_host(parsed.hostname):
        if not allow_remote:
            err = "remote_worker_disallowed"
        elif scheme != "https" and (has_token or allow_remote):
            err = "remote_https_required"
    if err is None:
        normalized = urllib.parse.urlunsplit(
            (scheme, parsed.netloc, parsed.path.rstrip("/"), "", "")
        )
    return normalized, err


def _validate_token(raw_token: str | None) -> tuple[str, bool]:
    if not isinstance(raw_token, str):
        return "", True
    if _CTRL_RE.search(raw_token):
        return "", False
    return raw_token.strip(), True


def _is_ascii_ws(ch: str) -> bool:
    return ch in {" ", "\t", "\n", "\r", "\f"}


def _matches_private_boundary(
    text: str,
    pos: int,
    tag_len: int,
    *,
    allow_slash: bool,
) -> bool:
    if pos + tag_len >= len(text):
        return True
    nxt = text[pos + tag_len]
    if nxt == ">" or _is_ascii_ws(nxt):
        return True
    return allow_slash and nxt == "/"


def _check_nested_private_lt(text: str, pos: int) -> bool:
    tail = text[pos : pos + 10].lower()
    if tail.startswith("<private") and _matches_private_boundary(
        text, pos, 8, allow_slash=True
    ):
        return True
    return tail.startswith("</private") and _matches_private_boundary(
        text, pos, 9, allow_slash=False
    )


def _find_tag_end(
    text: str,
    start: int,
    ops: list[int],
    max_ops: int,
    *,
    allow_self_closing: bool,
) -> tuple[bool, bool, int, bool, bool]:
    """Scan a ``<private ...>`` or ``</private ...>`` tag respecting quotes.

    Breaks on a nested ``<private`` / ``</private`` boundary inside an unclosed
    opener header so nested tags cannot leak past an outer closer.
    Returns ``(op_capped, closed, next_pos, self_closing, hit_lt)``.
    """
    n = len(text)
    quote: str | None = None
    i = start
    prev_non_space = ""
    while i < n:
        ops[0] += 1
        if ops[0] > max_ops:
            return True, False, i, False, False
        ch = text[i]
        if quote is not None:
            if ch == quote:
                quote = None
        elif ch in {"'", '"'}:
            quote = ch
            prev_non_space = ch
        elif ch == ">":
            return (
                False,
                True,
                i + 1,
                allow_self_closing and prev_non_space == "/",
                False,
            )
        elif ch == "<" and _check_nested_private_lt(text, i):
            return False, False, i, False, True
        elif not _is_ascii_ws(ch):
            prev_non_space = ch
        i += 1
    return False, False, i, False, False


def _is_reconstructed(orig_index: list[int], start: int, end_exclusive: int) -> bool:
    if end_exclusive <= start:
        return False
    return (
        orig_index[end_exclusive - 1] - orig_index[start] != (end_exclusive - 1) - start
    )


def _append_range(
    chars_out: list[str],
    idx_out: list[int],
    text: str,
    orig_index: list[int],
    start: int,
    end: int,
) -> None:
    if start < 0 or end <= start:
        return
    chars_out.extend(text[start:end])
    idx_out.extend(orig_index[start:end])


def _handle_closer_tag(
    text: str,
    orig_index: list[int],
    lt: int,
    ops: list[int],
    max_ops: int,
    frames: list[bool],
    chars_out: list[str],
    idx_out: list[int],
    keep_start: int,
) -> tuple[bool, int, int, bool, bool]:
    op_capped, closed, tag_pos, _, _ = _find_tag_end(
        text, lt + 9, ops, max_ops, allow_self_closing=False
    )
    if op_capped:
        return True, len(text), keep_start, False, False
    removed = False
    removed_closed = False
    if closed:
        if not frames:
            _append_range(chars_out, idx_out, text, orig_index, keep_start, lt)
            keep_start = tag_pos
            removed = True
            removed_closed = True
        else:
            closer_reconstructed = _is_reconstructed(orig_index, lt, tag_pos)
            top_reconstructed = frames[-1]
            # Reconstructed </private> closers must never pop an original outer scope.
            if top_reconstructed or not closer_reconstructed:
                frames.pop()
                if not frames:
                    keep_start = tag_pos
                    removed = True
                    removed_closed = True
    return False, tag_pos, keep_start, removed, removed_closed


def _handle_opener_tag(
    text: str,
    orig_index: list[int],
    lt: int,
    ops: list[int],
    max_ops: int,
    frames: list[bool],
    chars_out: list[str],
    idx_out: list[int],
    keep_start: int,
) -> tuple[bool, int, int, bool, bool]:
    op_capped, closed, tag_pos, self_closing, hit_lt = _find_tag_end(
        text, lt + 8, ops, max_ops, allow_self_closing=True
    )
    if op_capped:
        return True, len(text), keep_start, False, False
    if closed:
        removed_closed = False
        if not frames:
            _append_range(chars_out, idx_out, text, orig_index, keep_start, lt)
        if not self_closing:
            frames.append(_is_reconstructed(orig_index, lt, tag_pos))
            keep_start = -1
        elif not frames:
            keep_start = tag_pos
            removed_closed = True
        return False, tag_pos, keep_start, True, removed_closed
    if not frames:
        _append_range(chars_out, idx_out, text, orig_index, keep_start, lt)
    if hit_lt:
        frames.append(_is_reconstructed(orig_index, lt, tag_pos))
        next_cursor = tag_pos
    else:
        next_cursor = len(text)
    return False, next_cursor, -1, True, False


def _single_pass_private_strip(
    text: str,
    orig_index: list[int],
    ops: list[int],
    max_ops: int,
) -> tuple[str, list[int], bool, bool, bool]:
    """Strip ``<private>...</private>`` blocks in linear time without regexes.

    Returns ``(stripped_text, next_orig_index, removed, removed_closed, op_capped)``.
    """
    n = len(text)
    chars_out: list[str] = []
    idx_out: list[int] = []
    frames: list[bool] = []
    keep_start = 0
    cursor = 0
    removed = False
    removed_closed = False

    while cursor < n:
        lt = text.find("<", cursor)
        if lt == -1:
            ops[0] += n - cursor
            if ops[0] > max_ops:
                return "", [], True, False, True
            break
        ops[0] += (lt - cursor) + 1
        if ops[0] > max_ops:
            return "", [], True, False, True

        next_ch = text[lt + 1] if lt + 1 < n else ""
        step_res: tuple[bool, int, int, bool, bool] | None = None
        if (
            next_ch == "/"
            and text[lt + 2 : lt + 9].lower() == "private"
            and _matches_private_boundary(text, lt, 9, allow_slash=False)
        ):
            step_res = _handle_closer_tag(
                text,
                orig_index,
                lt,
                ops,
                max_ops,
                frames,
                chars_out,
                idx_out,
                keep_start,
            )
        elif (
            next_ch in {"p", "P"}
            and text[lt + 1 : lt + 8].lower() == "private"
            and _matches_private_boundary(text, lt, 8, allow_slash=True)
        ):
            step_res = _handle_opener_tag(
                text,
                orig_index,
                lt,
                ops,
                max_ops,
                frames,
                chars_out,
                idx_out,
                keep_start,
            )

        if step_res is not None:
            op_capped, cursor, keep_start, step_removed, step_removed_closed = step_res
            if op_capped:
                return "", [], True, False, True
            removed = removed or step_removed
            removed_closed = removed_closed or step_removed_closed
            continue

        cursor = lt + 1

    if not frames and keep_start != -1:
        _append_range(chars_out, idx_out, text, orig_index, keep_start, n)
    elif frames:
        removed = True

    return "".join(chars_out), idx_out, removed, removed_closed, False


def scrub_private_tags(
    text: str,
    *,
    max_scan_chars: int = DEFAULT_MAX_SCAN_CHARS,
    max_scan_ops: int = DEFAULT_MAX_SCAN_OPS,
    max_passes: int = DEFAULT_MAX_SCRUB_PASSES,
) -> ScrubResult:
    """Linear-time, quote-aware ``<private>`` scrubber with fail-closed guards.

    Prevents reconstructed ``</private>`` closers from popping original outer
    scopes, breaks on nested ``<private`` / ``</private`` inside unclosed opener
    headers, enforces ``max_scan_chars`` and ``max_scan_ops`` (``truncated=True``
    with empty output), and fails closed (empty output, ``pass_exhausted=True``)
    if ``max_passes`` is exhausted.
    """
    if not text:
        return ScrubResult(text="")
    if max_scan_chars <= 0 or len(text) > max_scan_chars or max_scan_ops <= 0:
        return ScrubResult(text="", truncated=True, pass_exhausted=False, ops_used=0)
    if max_passes <= 0:
        return ScrubResult(text="", truncated=False, pass_exhausted=True, ops_used=0)

    current = text
    orig_index = list(range(len(text)))
    ops = [0]
    for _ in range(max_passes):
        stripped, next_idx, _, removed_closed, op_capped = _single_pass_private_strip(
            current, orig_index, ops, max_scan_ops
        )
        if op_capped:
            return ScrubResult(
                text="", truncated=True, pass_exhausted=False, ops_used=ops[0]
            )
        current = stripped
        orig_index = next_idx
        if not current or not removed_closed:
            return ScrubResult(text=current, ops_used=ops[0])

    _, _, still_removed, _, op_capped = _single_pass_private_strip(
        current, orig_index, ops, max_scan_ops
    )
    if op_capped:
        return ScrubResult(
            text="", truncated=True, pass_exhausted=False, ops_used=ops[0]
        )
    if still_removed:
        return ScrubResult(
            text="", truncated=False, pass_exhausted=True, ops_used=ops[0]
        )
    return ScrubResult(text=current, ops_used=ops[0])


def strip_private_tags(
    text: str,
    *,
    max_scan_chars: int = DEFAULT_MAX_SCAN_CHARS,
    max_scan_ops: int = DEFAULT_MAX_SCAN_OPS,
    max_passes: int = DEFAULT_MAX_SCRUB_PASSES,
) -> str:
    """Return scrubbed text, failing closed to ``""`` on truncation or exhaustion."""
    return scrub_private_tags(
        text,
        max_scan_chars=max_scan_chars,
        max_scan_ops=max_scan_ops,
        max_passes=max_passes,
    ).text


def redact_secrets(text: str) -> str:
    """Redact Bearer tokens, API keys, and PEM private key blocks."""
    if not text:
        return ""
    cleaned = text
    for pattern, replacement in _SECRET_PATTERNS:
        cleaned = pattern.sub(replacement, cleaned)
    return cleaned


def _scrub_and_redact_text(
    text: str,
    *,
    max_scan_chars: int = DEFAULT_MAX_SCAN_CHARS,
    max_scan_ops: int = DEFAULT_MAX_SCAN_OPS,
    max_passes: int = DEFAULT_MAX_SCRUB_PASSES,
) -> tuple[str, ScrubResult]:
    res = scrub_private_tags(
        text,
        max_scan_chars=max_scan_chars,
        max_scan_ops=max_scan_ops,
        max_passes=max_passes,
    )
    if res.truncated or res.pass_exhausted:
        return "", res
    return redact_secrets(res.text), res


def redact_metadata(
    metadata: Mapping[str, object] | None,
    *,
    max_scan_chars: int = DEFAULT_MAX_SCAN_CHARS,
    max_scan_ops: int = DEFAULT_MAX_SCAN_OPS,
    max_passes: int = DEFAULT_MAX_SCRUB_PASSES,
) -> tuple[dict[str, object], bool]:
    """Scrub ``<private>`` tags and redact secrets across metadata keys & values.

    Returns ``(sanitized_dict, aborted)`` where ``aborted`` is True if any field
    hits the scan cap or pass exhaustion.
    """
    if metadata is None:
        return {}, False
    budget = [max_scan_chars, max_scan_ops]
    return _sanitize_mapping(
        metadata,
        budget=budget,
        max_passes=max_passes,
    )


def _sanitize_value(
    value: object,
    *,
    budget: list[int],
    max_passes: int,
) -> tuple[object, bool]:
    if isinstance(value, str):
        cleaned, res = _scrub_and_redact_text(
            value,
            max_scan_chars=budget[0],
            max_scan_ops=budget[1],
            max_passes=max_passes,
        )
        budget[0] -= len(value)
        budget[1] -= res.ops_used
        if res.truncated or res.pass_exhausted or budget[0] < 0 or budget[1] < 0:
            return "", True
        return cleaned, False
    if isinstance(value, Mapping):
        return _sanitize_mapping(value, budget=budget, max_passes=max_passes)
    if isinstance(value, (list, tuple)):
        items: list[object] = []
        for elem in value:
            sanitized, aborted = _sanitize_value(
                elem,
                budget=budget,
                max_passes=max_passes,
            )
            if aborted:
                return [], True
            items.append(sanitized)
        return items, False
    return value, False


def _sanitize_mapping(
    mapping: Mapping[str, object],
    *,
    budget: list[int],
    max_passes: int,
) -> tuple[dict[str, object], bool]:
    out: dict[str, object] = {}
    for raw_key, val in mapping.items():
        key_str = str(raw_key)
        clean_key, key_res = _scrub_and_redact_text(
            key_str,
            max_scan_chars=budget[0],
            max_scan_ops=budget[1],
            max_passes=max_passes,
        )
        budget[0] -= len(key_str)
        budget[1] -= key_res.ops_used
        if (
            key_res.truncated
            or key_res.pass_exhausted
            or budget[0] < 0
            or budget[1] < 0
        ):
            return {}, True
        if _SENSITIVE_KEY_RE.search(key_str) or _SENSITIVE_KEY_RE.search(clean_key):
            out[clean_key or "[REDACTED_KEY]"] = "[REDACTED]"
            continue
        clean_val, aborted = _sanitize_value(
            val,
            budget=budget,
            max_passes=max_passes,
        )
        if aborted:
            return {}, True
        out[clean_key] = clean_val
    return out, False


def filter_project_rows(
    rows: Sequence[object], expected_project: str
) -> list[dict[str, object]]:
    """Defensively drop any row missing, nulling, or mismatching ``project``."""
    filtered: list[dict[str, object]] = []
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        row_project = row.get("project")
        if not isinstance(row_project, str) or row_project != expected_project:
            continue
        filtered.append(dict(row))
    return filtered


def _iter_timeline_texts(payload: Mapping[str, object]) -> list[str]:
    texts: list[str] = []
    content_items = payload.get("content")
    if isinstance(content_items, list):
        for item in content_items:
            if isinstance(item, Mapping):
                item_text = item.get("text")
                if isinstance(item_text, str):
                    texts.append(item_text)
    top_text = payload.get("text")
    if isinstance(top_text, str):
        texts.append(top_text)
    return texts


def _extract_observation_ids(text: str) -> list[int]:
    """Extract structural observation IDs while ignoring User Prompt & prose refs."""
    ids: list[int] = []
    seen: set[int] = set()
    in_user_prompt = False
    for line in text.splitlines():
        if _USER_PROMPT_RE.match(line):
            in_user_prompt = True
            continue
        if in_user_prompt:
            if not _SECTION_BREAK_RE.match(line):
                continue
            in_user_prompt = False
        match = _TABLE_OBS_ID_RE.match(line) or _STRUCTURAL_OBS_ID_RE.match(line)
        if not match:
            continue
        raw_digits = match.group(1)
        if len(raw_digits) > 20:
            continue
        obs_id = int(raw_digits)
        if obs_id > 0 and obs_id not in seen:
            seen.add(obs_id)
            ids.append(obs_id)
    return ids


def _extract_row_obs_id(row: Mapping[str, object]) -> int | None:
    raw = row.get("obs_id") if row.get("obs_id") is not None else row.get("id")
    if isinstance(raw, int) and not isinstance(raw, bool) and raw > 0:
        return raw
    return None


def _is_payload_refusal(payload: object) -> bool:
    if not isinstance(payload, Mapping):
        return False
    return (
        payload.get("isError") is True
        or payload.get("ok") is False
        or payload.get("success") is False
    )


def resolve_config(
    *,
    workspace_dir: str | Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> ClaudeMemConfig:
    """Build a disabled-by-default ``ClaudeMemConfig`` from environment variables."""
    env = os.environ if environ is None else environ
    enabled = _truthy_env(env.get("CLAUDE_MEM_ENABLED"))
    allow_save = _truthy_env(env.get("CLAUDE_MEM_ALLOW_SAVE"))
    allow_remote = _truthy_env(env.get("CLAUDE_MEM_ALLOW_REMOTE"))
    worker_url = (env.get("CLAUDE_MEM_WORKER_URL") or DEFAULT_WORKER_URL).strip()
    token = env.get("CLAUDE_MEM_TOKEN") or ""

    raw_env_project = env.get("CLAUDE_MEM_PROJECT")
    locked_project = ""
    project = ""
    if raw_env_project is not None:
        valid_env_project = validate_project(raw_env_project)
        locked_project = (
            valid_env_project if valid_env_project is not None else "__INVALID__"
        )
        project = valid_env_project or ""
    elif workspace_dir is not None:
        project = derive_project_id(workspace_dir)

    return ClaudeMemConfig(
        enabled=enabled,
        worker_url=worker_url,
        project=project,
        token=token,
        allow_save=allow_save,
        allow_remote=allow_remote,
        locked_project=locked_project,
    )


def build_mcp_preset(
    transport: Literal["stdio", "http"] = "stdio",
    *,
    project: str | None = None,
) -> dict[str, object]:
    """Return a pinned MCP server configuration snippet (opt-in only)."""
    if transport == "http":
        return {
            "mcpServers": {
                "claude-mem": {
                    "type": "http",
                    "url": HOSTED_MCP_URL,
                    "oauth": {
                        "registrationUrl": HOSTED_OAUTH_REGISTER_URL,
                        "pkce": True,
                    },
                }
            }
        }
    if transport != "stdio":
        raise ValueError(f"Unsupported MCP transport: {transport}")

    server_cfg: dict[str, object] = {
        "command": LOCAL_MCP_COMMAND[0],
        "args": list(LOCAL_MCP_COMMAND[1:]),
    }
    valid = validate_project(project)
    if valid is not None:
        server_cfg["env"] = {"CLAUDE_MEM_PROJECT": valid}
    return {"mcpServers": {"claude-mem": server_cfg}}


def _as_int(value: object, default: int = 0) -> int:
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    return default


def format_review_observation(
    report: Mapping[str, object],
    *,
    doc_type: str = "",
    source_name: str = "",
) -> tuple[str, str, dict[str, object]]:
    """Build a concise ``(title, text, metadata)`` payload from a yomiyasu report."""
    raw_doc_type = report.get("doc_type")
    effective_doc_type = (
        doc_type.strip()
        or (raw_doc_type.strip() if isinstance(raw_doc_type, str) else "")
        or "default"
    )
    raw_source = source_name.strip() or "draft"
    rule_penalty_score = _as_int(report.get("rule_penalty_score"), default=-1)
    candidate_count = _as_int(report.get("candidate_count"), default=0)
    meaning_risk_count = _as_int(report.get("meaning_risk_count"), default=0)
    findings = report.get("findings")
    findings_count = len(findings) if isinstance(findings, list) else candidate_count
    raw_status = report.get("status")
    status_label = (
        raw_status.strip()
        if isinstance(raw_status, str) and raw_status.strip()
        else ("clean" if report.get("no_rule_findings") is True else "checked")
    )

    title = f"yomiyasu review {raw_source} ({effective_doc_type})"
    parts: list[str] = [
        f"yomiyasu check on {raw_source} (doc_type={effective_doc_type}, status={status_label}):",
        f"findings={findings_count}, meaning_risks={meaning_risk_count}.",
    ]
    if rule_penalty_score >= 0:
        parts.append(f"rule_penalty_score={rule_penalty_score}.")

    metadata: dict[str, object] = {
        "source_name": raw_source,
        "doc_type": effective_doc_type,
        "status": status_label,
        "findings_count": findings_count,
        "meaning_risk_count": meaning_risk_count,
    }
    if rule_penalty_score >= 0:
        metadata["rule_penalty_score"] = rule_penalty_score
    return title, " ".join(parts), metadata


class ClaudeMemClient:
    """Hardened, opt-in client for the ``claude-mem`` ``:37777`` local worker."""

    def __init__(self, config: ClaudeMemConfig | None = None) -> None:
        self.config = config if config is not None else ClaudeMemConfig()

    def _effective_project(
        self, caller_project: str | None = None
    ) -> tuple[str | None, str | None]:
        if self.config.locked_project == "__INVALID__":
            return None, "invalid_project"
        if self.config.locked_project:
            if (
                caller_project is not None
                and caller_project.strip() != self.config.locked_project
            ):
                return None, "project_mismatch"
            return self.config.locked_project, None

        configured = validate_project(self.config.project)
        if configured is None:
            return None, "invalid_project"
        if caller_project is not None and caller_project.strip() != configured:
            return None, "project_mismatch"
        return configured, None

    def _revalidate_request_target(
        self,
        *,
        include_auth: bool,
    ) -> tuple[str | None, dict[str, str], str | None]:
        if not self.config.enabled:
            return None, {}, "disabled"

        token, token_ok = _validate_token(self.config.token)
        if not token_ok:
            return None, {}, "invalid_token"

        base_url, url_err = validate_worker_url(
            self.config.worker_url,
            allow_remote=self.config.allow_remote,
            has_token=bool(token),
        )
        if url_err is not None or base_url is None:
            return None, {}, url_err or "invalid_worker_url"

        headers: dict[str, str] = {
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }
        if include_auth and token:
            headers["X-Claude-Mem-Token"] = token
            headers["Authorization"] = f"Bearer {token}"
        return base_url, headers, None

    def _request_json(
        self,
        method: str,
        path_and_query: str,
        *,
        body: Mapping[str, object] | None = None,
        include_auth: bool = True,
    ) -> dict[str, object]:
        base_url, headers, err = self._revalidate_request_target(
            include_auth=include_auth
        )
        if err is not None or base_url is None:
            return {"ok": False, "offline": False, "error": err or "invalid_config"}

        url = f"{base_url}{path_and_query}"
        payload_bytes: bytes | None = None
        if body is not None:
            payload_bytes = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"

        req = urllib.request.Request(
            url,
            data=payload_bytes,
            headers=headers,
            method=method,
        )
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            _NoRedirectHandler(),
        )
        try:
            with opener.open(req, timeout=self.config.timeout_seconds) as resp:
                return self._decode_response(resp)
        except urllib.error.HTTPError as exc:
            status = exc.code
            if 300 <= status < 400:
                return {
                    "ok": False,
                    "offline": False,
                    "status": status,
                    "error": "redirect_blocked",
                }
            return {
                "ok": False,
                "offline": False,
                "status": status,
                "error": f"http_{status}",
            }
        except http.client.IncompleteRead:
            return {"ok": False, "offline": False, "error": "truncated_response"}
        except http.client.HTTPException:
            return {"ok": False, "offline": False, "error": "http_protocol_error"}
        except (urllib.error.URLError, TimeoutError, OSError):
            return {"ok": False, "offline": True, "error": "worker_offline"}

    def _parse_content_length(
        self, resp: http.client.HTTPResponse
    ) -> tuple[int | None, str | None]:
        headers = getattr(resp, "headers", None)
        if headers is None:
            return None, None
        if isinstance(headers, http.client.HTTPMessage):
            raw_values = [str(v) for v in headers.get_all("Content-Length", [])]
        elif isinstance(headers, Mapping):
            single = headers.get("Content-Length")
            raw_values = [str(single)] if single is not None else []
        else:
            return None, None
        if not raw_values:
            return None, None
        parsed_lengths: list[int] = []
        for raw_cl in raw_values:
            cleaned = raw_cl.strip()
            if (
                not cleaned
                or len(cleaned) > 64
                or not (cleaned.isascii() and cleaned.isdigit())
            ):
                return None, "invalid_content_length"
            normalized = cleaned.lstrip("0") or "0"
            if len(normalized) > 20:
                return None, "invalid_content_length"
            parsed_lengths.append(int(normalized))
        if len(set(parsed_lengths)) != 1:
            return None, "invalid_content_length"
        declared_len = parsed_lengths[0]
        if declared_len > MAX_RESPONSE_BYTES:
            return None, "response_too_large"
        return declared_len, None

    def _decode_response(self, resp: http.client.HTTPResponse) -> dict[str, object]:
        status = getattr(resp, "status", 200)
        declared_len, cl_err = self._parse_content_length(resp)
        if cl_err is not None:
            return {"ok": False, "offline": False, "status": status, "error": cl_err}

        raw = resp.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES:
            return {
                "ok": False,
                "offline": False,
                "status": status,
                "error": "response_too_large",
            }
        if declared_len is not None and len(raw) != declared_len:
            return {
                "ok": False,
                "offline": False,
                "status": status,
                "error": "truncated_response",
            }
        if not raw:
            return {"ok": True, "offline": False, "status": status, "data": {}}
        try:
            parsed = json.loads(raw.decode("utf-8"), parse_int=_bounded_parse_int)
            _check_json_depth(parsed, MAX_JSON_DEPTH)
        except (UnicodeDecodeError, json.JSONDecodeError, RecursionError, ValueError):
            return {
                "ok": False,
                "offline": False,
                "status": status,
                "error": "invalid_json",
            }
        return {"ok": True, "offline": False, "status": status, "data": parsed}

    # ------------------------------------------------------------------
    # Verified :37777 Routes
    # ------------------------------------------------------------------

    def health(self) -> dict[str, object]:
        """Call ``GET /api/health`` with zero auth headers."""
        res = self._request_json("GET", "/api/health", include_auth=False)
        if not res["ok"]:
            return res
        payload = res["data"]
        if _is_payload_refusal(payload) or not isinstance(payload, Mapping):
            return {
                "ok": False,
                "offline": False,
                "status": res["status"],
                "is_error": isinstance(payload, Mapping)
                and payload.get("isError") is True,
                "error": "health_error",
            }
        return {
            "ok": True,
            "offline": False,
            "status": res["status"],
            "health": dict(payload),
        }

    def search(
        self,
        query: str,
        *,
        limit: int = 10,
        obs_type: str | None = None,
        result_type: str | None = None,
        project: str | None = None,
    ) -> dict[str, object]:
        """Call ``GET /api/search?format=json`` with strict project isolation."""
        eff_project, proj_err = self._effective_project(project)
        if proj_err is not None or eff_project is None:
            return {
                "ok": False,
                "offline": False,
                "error": proj_err,
                "observations": [],
            }

        trimmed = (query or "").strip()
        if not trimmed:
            return {"ok": True, "offline": False, "empty": True, "observations": []}

        params: dict[str, str] = {
            "format": "json",
            "query": trimmed,
            "project": eff_project,
            "limit": str(max(1, min(limit, 50))),
        }
        if obs_type and obs_type.strip():
            params["obs_type"] = obs_type.strip()
        if result_type and result_type.strip():
            params["type"] = result_type.strip()

        qs = urllib.parse.urlencode(params)
        res = self._request_json("GET", f"/api/search?{qs}", include_auth=True)
        if not res["ok"]:
            return {**res, "observations": []}

        payload = res["data"]
        if _is_payload_refusal(payload) or not isinstance(payload, (list, Mapping)):
            return {
                "ok": False,
                "offline": False,
                "is_error": isinstance(payload, Mapping)
                and payload.get("isError") is True,
                "error": "search_error",
                "observations": [],
            }

        raw_rows: Sequence[object] = []
        if isinstance(payload, list):
            raw_rows = payload
        elif isinstance(payload, Mapping):
            if "observations" in payload:
                candidate = payload.get("observations")
            elif "results" in payload:
                candidate = payload.get("results")
            elif "items" in payload:
                candidate = payload.get("items")
            else:
                candidate = []
            if not isinstance(candidate, list):
                return {
                    "ok": False,
                    "offline": False,
                    "is_error": False,
                    "error": "malformed_response",
                    "observations": [],
                }
            raw_rows = candidate

        rows = filter_project_rows(raw_rows, eff_project)
        return {
            "ok": True,
            "offline": False,
            "project": eff_project,
            "observations": rows,
        }

    def _semantic_fallback(
        self,
        trimmed: str,
        *,
        limit: int,
        eff_project: str,
        semantic_error: object = None,
    ) -> dict[str, object]:
        fallback = self.search(trimmed, limit=limit, project=eff_project)
        obs_list = fallback.get("observations")
        rows = obs_list if isinstance(obs_list, list) else []
        obs_ids: list[int] = []
        for row in rows:
            if isinstance(row, Mapping):
                oid = _extract_row_obs_id(row)
                if oid is not None:
                    obs_ids.append(oid)
        out: dict[str, object] = {
            **fallback,
            "fallback": "search",
            "context": "",
            "count": len(rows),
            "observation_ids": obs_ids,
        }
        if semantic_error is not None:
            out["semantic_error"] = semantic_error
        return out

    def semantic_context(
        self,
        query: str,
        *,
        limit: int = 10,
        project: str | None = None,
    ) -> dict[str, object]:
        """Query ``POST /api/context/semantic`` for ``>= 20`` chars; fallback otherwise."""
        eff_project, proj_err = self._effective_project(project)
        if proj_err is not None or eff_project is None:
            return {
                "ok": False,
                "offline": False,
                "error": proj_err,
                "context": "",
                "count": 0,
                "observations": [],
                "observation_ids": [],
            }

        trimmed = (query or "").strip()
        if not trimmed:
            return {
                "ok": True,
                "offline": False,
                "empty": True,
                "context": "",
                "count": 0,
                "observations": [],
                "observation_ids": [],
            }

        if len(trimmed) < SEMANTIC_MIN_QUERY_CHARS:
            return self._semantic_fallback(
                trimmed, limit=limit, eff_project=eff_project
            )

        res = self._request_json(
            "POST",
            "/api/context/semantic",
            body={
                "q": trimmed,
                "project": eff_project,
                "limit": max(1, min(limit, 50)),
            },
            include_auth=True,
        )
        if not res["ok"]:
            err_code = res.get("error")
            if isinstance(err_code, str) and err_code in _SECURITY_REFUSAL_ERRORS:
                return {
                    **res,
                    "context": "",
                    "count": 0,
                    "observations": [],
                    "observation_ids": [],
                }
            return self._semantic_fallback(
                trimmed,
                limit=limit,
                eff_project=eff_project,
                semantic_error=err_code,
            )

        payload = res["data"]
        if not isinstance(payload, Mapping) or _is_payload_refusal(payload):
            return self._semantic_fallback(
                trimmed,
                limit=limit,
                eff_project=eff_project,
                semantic_error="semantic_error",
            )

        context_text = str(payload.get("context") or "")
        raw_count = payload.get("count")
        count = (
            raw_count
            if isinstance(raw_count, int) and not isinstance(raw_count, bool)
            else 0
        )
        raw_obs = payload.get("observations")
        rows = (
            filter_project_rows(raw_obs, eff_project)
            if isinstance(raw_obs, list)
            else []
        )
        extracted_ids = _extract_observation_ids(context_text)
        for row in rows:
            row_id = _extract_row_obs_id(row)
            if row_id is not None and row_id not in extracted_ids:
                extracted_ids.append(row_id)

        return {
            "ok": True,
            "offline": False,
            "project": eff_project,
            "context": context_text,
            "count": count,
            "observations": rows,
            "observation_ids": extracted_ids,
        }

    @staticmethod
    def _extract_timeline_payload(
        payload: object,
        eff_project: str,
    ) -> tuple[list[dict[str, object]], list[int]]:
        rows: list[dict[str, object]] = []
        obs_ids: list[int] = []
        if isinstance(payload, str):
            return rows, _extract_observation_ids(payload)
        if not isinstance(payload, Mapping):
            return rows, obs_ids

        raw_obs = payload.get("observations") or payload.get("items")
        if isinstance(raw_obs, list):
            rows = filter_project_rows(raw_obs, eff_project)
            for row in rows:
                row_id = _extract_row_obs_id(row)
                if row_id is not None and row_id not in obs_ids:
                    obs_ids.append(row_id)
        for text_chunk in _iter_timeline_texts(payload):
            for oid in _extract_observation_ids(text_chunk):
                if oid not in obs_ids:
                    obs_ids.append(oid)
        return rows, obs_ids

    def timeline(
        self,
        *,
        anchor: int | None = None,
        query: str | None = None,
        depth_before: int = 3,
        depth_after: int = 3,
        project: str | None = None,
    ) -> dict[str, object]:
        """Call ``GET /api/timeline`` enforcing ``anchor`` XOR ``query``."""
        eff_project, proj_err = self._effective_project(project)
        if proj_err is not None or eff_project is None:
            return {
                "ok": False,
                "offline": False,
                "error": proj_err,
                "observations": [],
                "observation_ids": [],
            }

        has_anchor = anchor is not None and not isinstance(anchor, bool) and anchor > 0
        trimmed_query = (query or "").strip() if query is not None else ""
        if has_anchor == bool(trimmed_query):
            return {
                "ok": False,
                "offline": False,
                "error": "anchor_xor_query_required",
                "observations": [],
                "observation_ids": [],
            }

        params: dict[str, str] = {
            "project": eff_project,
            "depth_before": str(max(0, min(depth_before, 20))),
            "depth_after": str(max(0, min(depth_after, 20))),
        }
        if has_anchor and anchor is not None:
            params["anchor"] = str(anchor)
        else:
            params["query"] = trimmed_query

        qs = urllib.parse.urlencode(params)
        res = self._request_json("GET", f"/api/timeline?{qs}", include_auth=True)
        if not res["ok"]:
            return {**res, "observations": [], "observation_ids": []}

        payload = res["data"]
        if _is_payload_refusal(payload) or not isinstance(payload, (str, Mapping)):
            return {
                "ok": False,
                "offline": False,
                "is_error": isinstance(payload, Mapping)
                and payload.get("isError") is True,
                "error": "timeline_error",
                "observations": [],
                "observation_ids": [],
            }

        rows, obs_ids = self._extract_timeline_payload(payload, eff_project)
        return {
            "ok": True,
            "offline": False,
            "project": eff_project,
            "observations": rows,
            "observation_ids": obs_ids,
        }

    def get_observations(
        self,
        ids: Sequence[int],
        *,
        project: str | None = None,
    ) -> dict[str, object]:
        """Call ``POST /api/observations/batch`` with ``countAccess: false``."""
        eff_project, proj_err = self._effective_project(project)
        if proj_err is not None or eff_project is None:
            return {
                "ok": False,
                "offline": False,
                "error": proj_err,
                "observations": [],
            }

        clean_ids = [
            i for i in ids if isinstance(i, int) and not isinstance(i, bool) and i > 0
        ]
        if not clean_ids:
            return {"ok": True, "offline": False, "empty": True, "observations": []}

        res = self._request_json(
            "POST",
            "/api/observations/batch",
            body={"ids": clean_ids, "project": eff_project, "countAccess": False},
            include_auth=True,
        )
        if not res["ok"]:
            return {**res, "observations": []}

        payload = res["data"]
        if _is_payload_refusal(payload) or not isinstance(payload, (list, Mapping)):
            return {
                "ok": False,
                "offline": False,
                "is_error": isinstance(payload, Mapping)
                and payload.get("isError") is True,
                "error": "batch_error",
                "observations": [],
            }

        raw_rows: Sequence[object] = []
        if isinstance(payload, list):
            raw_rows = payload
        elif isinstance(payload, Mapping):
            if "observations" in payload:
                candidate = payload.get("observations")
            elif "items" in payload:
                candidate = payload.get("items")
            elif "results" in payload:
                candidate = payload.get("results")
            else:
                candidate = []
            if not isinstance(candidate, list):
                return {
                    "ok": False,
                    "offline": False,
                    "is_error": False,
                    "error": "malformed_response",
                    "observations": [],
                }
            raw_rows = candidate

        requested_ids = set(clean_ids)
        project_rows = filter_project_rows(raw_rows, eff_project)
        verified_rows: list[dict[str, object]] = []
        for row in project_rows:
            row_id = _extract_row_obs_id(row)
            if row_id is not None and row_id in requested_ids:
                verified_rows.append(row)
        return {
            "ok": True,
            "offline": False,
            "project": eff_project,
            "observations": verified_rows,
        }

    def _prepare_save_body(
        self,
        text: str,
        title: str,
        obs_type: str,
        metadata: Mapping[str, object] | None,
        eff_project: str,
    ) -> tuple[dict[str, object] | None, dict[str, object] | None]:
        clean_text, text_res = _scrub_and_redact_text(
            text or "",
            max_scan_chars=self.config.max_scan_chars,
            max_scan_ops=self.config.max_scan_ops,
            max_passes=self.config.max_scrub_passes,
        )
        if text_res.truncated or text_res.pass_exhausted:
            return None, {
                "ok": False,
                "saved": False,
                "offline": False,
                "truncated": text_res.truncated,
                "pass_exhausted": text_res.pass_exhausted,
                "error": "private_scan_refused",
            }
        if not clean_text.strip():
            return None, {
                "ok": False,
                "saved": False,
                "offline": False,
                "error": "empty_after_redaction",
            }

        clean_title, title_res = _scrub_and_redact_text(
            title or "",
            max_scan_chars=self.config.max_scan_chars,
            max_scan_ops=self.config.max_scan_ops,
            max_passes=self.config.max_scrub_passes,
        )
        clean_meta, meta_aborted = redact_metadata(
            metadata,
            max_scan_chars=self.config.max_scan_chars,
            max_scan_ops=self.config.max_scan_ops,
            max_passes=self.config.max_scrub_passes,
        )
        if title_res.truncated or title_res.pass_exhausted or meta_aborted:
            return None, {
                "ok": False,
                "saved": False,
                "offline": False,
                "truncated": title_res.truncated or meta_aborted,
                "pass_exhausted": title_res.pass_exhausted,
                "error": "private_scan_refused",
            }

        body: dict[str, object] = {
            "text": clean_text.strip(),
            "title": clean_title.strip(),
            "type": obs_type.strip() or "discovery",
            "project": eff_project,
        }
        if clean_meta:
            body["metadata"] = clean_meta
        return body, None

    def save_memory(
        self,
        text: str,
        *,
        title: str = "",
        obs_type: str = "discovery",
        metadata: Mapping[str, object] | None = None,
        project: str | None = None,
    ) -> dict[str, object]:
        """Opt-in ``POST /api/memory/save`` with pre-flight scrubbing and redaction."""
        if not self.config.enabled:
            return {"ok": False, "saved": False, "offline": False, "error": "disabled"}
        if not self.config.allow_save:
            return {
                "ok": False,
                "saved": False,
                "offline": False,
                "error": "save_disabled",
            }

        eff_project, proj_err = self._effective_project(project)
        if proj_err is not None or eff_project is None:
            return {"ok": False, "saved": False, "offline": False, "error": proj_err}

        body, prep_err = self._prepare_save_body(
            text, title, obs_type, metadata, eff_project
        )
        if prep_err is not None or body is None:
            return prep_err or {
                "ok": False,
                "saved": False,
                "offline": False,
                "error": "invalid_payload",
            }

        res = self._request_json(
            "POST", "/api/memory/save", body=body, include_auth=True
        )
        return self._interpret_save_response(res, eff_project)

    @staticmethod
    def _interpret_save_response(
        res: dict[str, object], eff_project: str
    ) -> dict[str, object]:
        if not res["ok"]:
            return {**res, "saved": False}

        payload = res["data"]
        refused = not isinstance(payload, Mapping) or (
            _is_payload_refusal(payload) or payload.get("saved") is False
        )
        if refused:
            err_msg = (
                payload.get("error")
                if isinstance(payload, Mapping) and payload.get("error")
                else "save_refused"
            )
            return {
                "ok": False,
                "saved": False,
                "offline": False,
                "status": res["status"],
                "error": str(err_msg),
            }
        return {
            "ok": True,
            "saved": True,
            "offline": False,
            "status": res["status"],
            "project": eff_project,
            "response": dict(payload),
        }

    def recall(
        self,
        query: str,
        *,
        limit: int = 5,
        depth_before: int = 2,
        depth_after: int = 2,
        project: str | None = None,
    ) -> dict[str, object]:
        """Run 3-step progressive disclosure recall (semantic/search -> timeline -> batch)."""
        sem = self.semantic_context(query, limit=limit, project=project)
        if not sem.get("ok"):
            return sem

        raw_ids = sem.get("observation_ids")
        ids: list[int] = (
            [i for i in raw_ids if isinstance(i, int)]
            if isinstance(raw_ids, list)
            else []
        )
        if not ids:
            tl = self.timeline(
                query=query,
                depth_before=depth_before,
                depth_after=depth_after,
                project=project,
            )
            if tl.get("ok"):
                tl_ids = tl.get("observation_ids")
                if isinstance(tl_ids, list):
                    ids = [i for i in tl_ids if isinstance(i, int)]

        if not ids:
            return {
                "ok": True,
                "offline": False,
                "context": sem.get("context", ""),
                "observations": sem.get("observations", []),
            }

        batch = self.get_observations(ids[:limit], project=project)
        if not batch.get("ok"):
            return {**batch, "context": sem.get("context", "")}
        return {
            "ok": True,
            "offline": False,
            "context": sem.get("context", ""),
            "observations": batch.get("observations", []),
        }

    def record_review_summary(
        self,
        report: Mapping[str, object],
        *,
        doc_type: str = "",
        source_name: str = "",
        project: str | None = None,
    ) -> dict[str, object]:
        """Opt-in helper to save a sanitized yomiyasu check/lint review snapshot."""
        title, text, metadata = format_review_observation(
            report,
            doc_type=doc_type,
            source_name=source_name,
        )
        return self.save_memory(
            text,
            title=title,
            obs_type="discovery",
            metadata=metadata,
            project=project,
        )
