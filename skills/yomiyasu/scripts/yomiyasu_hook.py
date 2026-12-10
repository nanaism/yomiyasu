#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Optional local hooks. Installation only prints configuration; never edits it."""

from __future__ import annotations
import sys
sys.dont_write_bytecode = True
import json
import os
from pathlib import Path
from collections.abc import Callable
from types import FrameType, ModuleType
from typing import NoReturn

__version__ = "3.5.1"
_EVENTS = ("UserPromptExpansion", "UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop", "SessionEnd")
_BUDGETS = {"UserPromptExpansion": 4, "UserPromptSubmit": 4, "PreToolUse": 7,
            "PostToolUse": 7, "Stop": 20, "SessionEnd": 0.8}
_LIMITS = {"max_stop_blocks": 2, "max_runs": 3, "deadline_min": 30}
_MAX_INPUT = 4 * 1024 * 1024
_MAX_TEXT = 2 * 1024 * 1024
_HELP = """使い方: yomiyasu_hook.py --host claude-code|codex [--state-dir DIR] [--words フォルダ | --no-words]
       yomiyasu_hook.py --print-config claude-code|codex
       yomiyasu_hook.py --version

任意のフックです。利用者が Claude Code か Codex の設定ファイルに貼ったときだけ、ホストが決まった時点で呼びます。
登録した原稿（yomiyasu_check.py start）について、返答の終わりに最終稿が検査記録と合うかを確かめ、合わなければ作業を
続けさせます。登録した原稿に関係する投稿で、本文が検査記録と照合できないときは止めます。読みやすさの合格や、意味が
保たれたかは判定しません。登録していない原稿には何もしません。

引数:
  --host claude-code|codex  フックとして動きます。ホストのイベントの JSON を標準入力から読みます。
  --state-dir DIR           登録を探す状態フォルダ。省くと環境変数 YOMIYASU_STATE_DIR（空白だけの値と ${ を
                            含む値は使いません）、git の最上位（なければ作業ディレクトリ）の .yomiyasu/ の順に探します。
                            Claude Code では、環境変数 CLAUDE_PROJECT_DIR のプロジェクトの .yomiyasu/ も探します。
  --words フォルダ          語の一覧（allow.txt と flag.txt。flag-patterns.txt も置けます）のフォルダ。フックは lint を
                            動かさないので、続けさせるときや止めるときに案内する yomiyasu_check.py run のコマンドに
                            --words と絶対パスを付けます。
                            一覧を読めないときは付けず、check が作った状態フォルダの hook-errors.log に1行残します。
  --no-words                案内する yomiyasu_check.py run のコマンドに --no-words を付けます（--words と一緒には使えず、
                            両方あればどちらも付けません）。どちらも省くと、run が自分で .yomiyasu-words/ を探します。
  --print-config claude-code|codex
                            設定に貼る JSON の例（このスクリプトの絶対パス入り）を出します。設定ファイルには書き込みません。
  --version                 バージョンを表示して終わります。
  -h, --help                このヘルプを表示して終わります。

終了コード:
  0  フックとして呼ばれたとき（--host）は、いつも0です。入力や引数が違っても、登録がなくても、内部の誤りでも、
     ホストの作業を止めないよう何も出さずに終わります（知らない引数も無視します）。作業を続けさせるときと投稿を
     止めるときは、終了コードではなく標準出力の JSON で伝えます。内部の誤りは、check が作った状態フォルダが
     あれば、その hook-errors.log に1行残します。-h、--version、--print-config も0です。
  2  --print-config の値がないか、claude-code でも codex でもない（標準エラーに使える値を出します）。"""
_PRINT_CONFIG_ERROR = "--print-config には claude-code か codex を渡してください。"


def _absolute_path(value: str) -> str:
    # Keep Windows drive-relative resolution without following symlinks. The
    # unregistered fast path must not import the check or visibility modules.
    return os.path.abspath(value)  # noqa: PTH100 -- Path.absolute() is incomplete before Python 3.12


def _options(argv: list[str]) -> dict | None:
    # No argparse (or check) on the unregistered fast path. Invalid flags are silent.
    result = {}
    index = 0
    while index < len(argv):
        key = argv[index]
        if key in ("--version", "-h", "--help"):
            result[key] = True
            index += 1
        elif key in ("--host", "--state-dir", "--print-config", "--words") and index + 1 < len(argv):
            result[key] = argv[index + 1]
            index += 2
        elif key == "--no-words":
            result[key] = True
            index += 1
        elif key == "--print-config":
            # A missing value is reported by main (exit 2); --print-config is never in a host's settings.
            result[key] = None
            index += 1
        else:
            return None
    return result


def _path_matches(probe: Callable[[], bool]) -> bool:
    """Keep Boolean probes false on I/O errors without importing the check module."""
    try:
        return probe()
    except OSError:
        return False


def _project_state(cwd: str) -> str:
    current = Path(cwd)
    while True:
        if _path_matches((current / '.git').exists):
            return str(current / '.yomiyasu')
        parent = current.parent
        if parent == current:
            return str(Path(cwd) / '.yomiyasu')
        current = parent


def _home_path(value: str) -> str:
    """A leading ~ in --state-dir or YOMIYASU_STATE_DIR becomes the home folder (same rule as check._home_path).

    Only "~" alone and "~/" (also "~\\" on Windows) are expanded, with os.path.expanduser. "~user/x" and "~x" are kept.
    When the home folder cannot be found (the result still starts with ~, or expanduser raised), the value is kept,
    as before (a path relative to cwd). A home folder that is empty, blank or only a root ("/", or "C:\\" on Windows)
    also counts as not found: with HOME set to "", expanduser turns "~/x" into "/x" and "~" into "/", and the state
    folder must not land at the filesystem root (HOME="/" gives the same results, so the two cannot be told apart).
    """
    if isinstance(value, str) and (value == "~" or value[:2] in ("~/", "~" + os.sep)):
        try:
            configured = (os.environ.get("USERPROFILE", os.environ.get("HOMEDRIVE", "") + os.environ.get("HOMEPATH", ""))
                          if os.name == "nt" else os.environ.get("HOME"))
            if configured is not None and not os.path.splitdrive(configured)[1].strip().strip("/" + os.sep):
                return value
            home = str(Path.home())
            expanded = home + value[1:]
        except Exception:
            return value
        if (not home.startswith("~") and os.path.splitdrive(home)[1].strip().strip("/" + os.sep)
                and not expanded.startswith("~")):
            return expanded
    return value


def _state_given(option: str | None) -> bool:
    """The first state folder came from --state-dir or YOMIYASU_STATE_DIR (same test as _states and check)."""
    env = os.environ.get("YOMIYASU_STATE_DIR", "")
    return bool(option) or bool(env.strip() and "${" not in env)


def _states(cwd: str, host: str, option: str | None) -> list[str]:
    candidates = []
    env = os.environ.get("YOMIYASU_STATE_DIR", "")
    for value in (option, env if env.strip() and "${" not in env else None):
        if value:
            candidates.append(_absolute_path(str(Path(cwd) / _home_path(value))))
    candidates.append(_project_state(cwd))
    project = os.environ.get("CLAUDE_PROJECT_DIR")
    if host == "claude-code" and project and "${" not in project:
        candidates.append(_project_state(_absolute_path(project)))
    result, seen = [], set()
    for path in candidates:
        key = os.path.normcase(os.path.realpath(path))
        if key not in seen:
            seen.add(key)
            result.append(path)
    return result


def _invocation(data: dict, host: str, event: str) -> str | None:
    if event == "UserPromptExpansion" and host == "claude-code":
        if data.get("command_name") in ("yomiyasu", "yomiyasu:yomiyasu"):
            args = data.get("command_args")
            return args if isinstance(args, str) else None
    if event == "UserPromptSubmit":
        prompt = data.get("prompt")
        if not isinstance(prompt, str):
            return None
        prompt = prompt.lstrip()
        if host == "claude-code":
            for command in ("/yomiyasu:yomiyasu", "/yomiyasu"):
                if prompt.startswith(command) and len(prompt) > len(command) and prompt[len(command)].isspace():
                    return prompt[len(command):]
        else:
            for word in prompt.split():
                if word in ("$yomiyasu", "$yomiyasu:yomiyasu"):
                    return prompt
    return None


def _config(host: str) -> dict:
    import shlex
    path = os.path.realpath(__file__)
    events = ["UserPromptExpansion", "UserPromptSubmit", "PreToolUse", "Stop", "SessionEnd"] if host == "claude-code" else [
        "UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop", "SessionEnd"]
    hooks = {}
    for event in events:
        timeout = {"UserPromptExpansion": 5, "UserPromptSubmit": 5, "PreToolUse": 10,
                   "PostToolUse": 10, "Stop": 30, "SessionEnd": 1 if host == "claude-code" else 2}[event]
        handler = {"type": "command", "timeout": timeout}
        if host == "claude-code":
            handler.update(command=sys.executable, args=["-B", path, "--host", host])
        else:
            handler["command"] = shlex.join([sys.executable, "-B", path, "--host", host])
        row = {"hooks": [handler]}
        if event == "UserPromptExpansion":
            row["matcher"] = "^(yomiyasu|yomiyasu:yomiyasu)$"
        elif event == "PreToolUse":
            row["matcher"] = "^(Bash|mcp__.*)$" if host == "claude-code" else "^Bash$|^mcp__.*"
        elif event == "PostToolUse":
            row["matcher"] = "^Bash$"
        hooks[event] = [row]
    return {"hooks": hooks} if host == "claude-code" else {
        "description": "yomiyasu の任意のフック（登録した原稿だけを対象にする）", "hooks": hooks}


def _iso() -> str:
    import datetime
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _expired(entry: dict) -> bool:
    return entry["deadline"] < _iso()


def _log(entry: dict, event: str, result: str, started: float, stop_active: bool | None = None) -> None:
    import time
    row = {"at": _iso(), "event": event, "result": result, "ms": int((time.monotonic() - started) * 1000)}
    # The only input flag retained. Never retain any prompt or tool arguments.
    if stop_active is not None:
        row["stop_hook_active"] = bool(stop_active)
    entry["log"].append(row)
    entry["log"] = entry["log"][-50:]


def _error_log(states: list[str], event: str, error: BaseException) -> None:
    import stat
    import time
    import traceback
    for state in states:
        if not _path_matches(Path(state).is_dir):
            continue
        # A folder without .gitignore and state.json was not set up by check (for example a .yomiyasu/
        # made by an agent before run). Writing the log there would show it in git status.
        if not any(_path_matches((Path(state) / name).exists) or _path_matches((Path(state) / name).is_symlink) for name in ('.gitignore', 'state.json')):
            return
        try:
            frames = traceback.extract_tb(error.__traceback__)
            location = "yomiyasu_hook.py:0"
            if frames:
                location = "{}:{}".format(Path(frames[-1].filename).name, frames[-1].lineno)
            # The event and exception class are from our own code, not from input text.
            event = event if event in _EVENTS else "unknown"
            kind = type(error).__name__
            if not kind.isidentifier():
                kind = "Exception"
            line = "{} {} {} {}\n".format(_iso(), event, kind, location).encode("ascii", "backslashreplace")
            path = Path(state) / 'hook-errors.log'
            if _path_matches(Path(path).is_symlink):
                continue
            flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
            fd = os.open(path, flags, 0o600)
            with os.fdopen(fd, "r+b") as stream:
                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    continue
                if os.name == "posix":
                    Path(path).chmod(0o600)
                data = stream.read(65537)
                if len(data) + len(line) > 65536:
                    data = data[len(data) // 2:]
                    data = data.partition(b'\n')[2]
                stream.seek(0)
                stream.write(data + line)
                stream.truncate()
        except BaseException:
            pass
        return


def _read_text(path: str) -> bytes:
    if not os.path.isfile(path):  # noqa: PTH113 -- probe the given string as is, so 'x.md/' is not a file as in 3.0.0
        raise ValueError("text_file")
    with open(path, "rb") as stream:  # noqa: PTH123 -- open the given string as is, so 'x.md/' fails as in 3.0.0
        data = stream.read(_MAX_TEXT + 1)
    if len(data) > _MAX_TEXT:
        raise ValueError("text_size")
    data.decode("utf-8-sig")
    return data


def _paths(args: str, cwd: str) -> list[str]:
    """The manuscript is the first existing text file named in the request (one file only).

    Later names (the final, notes or references) are not registered, so unrelated work is not held.
    """
    import re
    import shlex
    try:
        words = shlex.split(args)
    except ValueError:
        words = args.split()
    candidates = []
    for word in words:
        position = args.find(word)
        candidates.append((position if position >= 0 else len(args), word))
    for match in re.finditer(r'''[^\s"'「」（）()]+\.(?:md|markdown|txt|text|rst|adoc|html?)''', args):
        candidates.append((match.start(), match.group(0)))
    seen = set()
    # sorted is stable: at the same position the shlex word comes first.
    for position, word in sorted(candidates, key=lambda item: item[0]):
        word = word[1:] if word.startswith("@") else word
        if not word:
            continue
        path = _absolute_path(str(Path(cwd) / word))
        key = _place(path)
        # A word that cannot name a file here (a lone surrogate) is skipped; later words are still tried.
        if key is None or key in seen:
            continue
        seen.add(key)
        try:
            _read_text(path)
        except (OSError, ValueError):
            continue
        return [path]
    return []


def _place(path: str) -> str | None:
    """The compared form of a path, or None when it cannot name a file on this system.

    A lone surrogate from JSON (such as '\\ud800') cannot be encoded for the file system, and realpath then
    raises UnicodeEncodeError (Python 3.14). Callers treat None as matching nothing.
    """
    try:
        return os.path.normcase(os.path.realpath(path))
    except ValueError:
        return None


def _project_root(path: str) -> str:
    current = Path(path)
    while True:
        if _path_matches((current / '.git').exists):
            return str(current)
        parent = current.parent
        if parent == current:
            return path
        current = parent


def _same_project(entry: dict, cwd: str) -> bool:
    """An unbound registration is bound only from its own project (cwd equal to or under the project root).

    A state folder shared through --state-dir or YOMIYASU_STATE_DIR must not reach other projects' sessions.
    """
    recorded = entry.get("cwd")
    if not isinstance(recorded, str) or not Path(recorded).is_absolute():
        return False
    root = _place(_project_root(recorded))
    here = _place(cwd)
    if root is None or here is None:
        return False
    return here == root or here.startswith(root.rstrip(os.sep) + os.sep)


def _shown(path: str, cwd: str) -> str:
    try:
        relative = os.path.relpath(path, cwd)
        if relative != os.pardir and not relative.startswith(os.pardir + os.sep):
            return relative
    except ValueError:
        pass
    return path


def _mine(entry: dict, host: str, session: str) -> bool:
    return entry['status'] != 'ended' and entry['host'] == host and entry['session_id'] == session


def _limit_label(entry: dict) -> str:
    return {"deadline": "期限{}分".format(entry["limits"]["deadline_min"]),
            "run_limit": "run {}回まで".format(entry["limits"]["max_runs"])}.get(
                entry["status_reason"], "続けさせる回数の上限")


def _notice(entry: dict, cwd: str, state: str | None = None) -> str:
    return ("yomiyasu: 原稿 {}（実行ID {}）は未確認で終わりました（{}）。最終稿は検査記録と照合できていません。"
            "投稿する前に、yomiyasu_check.py verify で確かめてください。").format(
                _shown(entry['targets']['source']['path'], cwd), entry['run_id'], _limit_label(entry)) + (
                    _state_note(_state_arguments(state, cwd), 'verify') if state is not None else '')


def _state_arguments(state: str, cwd: str) -> str:
    """案内する yomiyasu_check.py のコマンドに付ける --state-dir の引数（先頭に空白）。

    登録を見つけた状態フォルダが、同じ作業ディレクトリで --state-dir を省いた check が選ぶフォルダ（環境変数
    YOMIYASU_STATE_DIR、git の最上位の .yomiyasu/ の順。_states の先頭と同じ）と違うときだけ付ける。同じときと、
    比べられないときは空の文字列（3.4.1 と同じ案内）。空白を含むパスも1つの引数になるよう引用符で囲む。
    """
    import shlex
    placed = _place(state)
    if placed is None or placed == _place(_states(cwd, '', None)[0]):
        return ''
    return ' --state-dir ' + shlex.quote(state)


def _state_note(arguments: str, commands: str) -> str:
    """名前だけを書いた案内のあとに足す文（--state-dir の引数があるときだけ）。"""
    return "yomiyasu_check.py の {} には{}を付けてください。".format(commands, arguments + ' ') if arguments else ''


class WordsOptionError(ValueError):
    """--words と --no-words を両方受けた（hook-errors.log には型の名前だけを残す）。"""


def _words_arguments(check: ModuleType, options: dict, cwd: str, states: list[str], event: str) -> str:
    """案内する check run のコマンドに付ける語の一覧の引数（先頭に空白。付けないときは空の文字列）。
    --words は check と同じ決まりで探して読み、読めなければ付けずに hook-errors.log に残す（終了コードは0のまま）。"""
    import shlex
    if '--words' in options and options.get('--no-words'):
        _error_log(states, event, WordsOptionError('words_and_no_words'))
        return ''
    if options.get('--no-words'):
        return ' --no-words'
    if '--words' not in options:
        return ''
    try:
        check.resolve_words(cwd, options['--words'])
    except check.WordsError as error:
        _error_log(states, event, error)
        return ''
    folder = _absolute_path(str(Path(cwd) / check._home_path(options['--words'])))
    return ' --words ' + shlex.quote(folder)


def _words_note(words: str) -> str:
    """run の名前だけを書いた案内のあとに足す文（語の一覧の引数があるときだけ）。"""
    return "yomiyasu_check.py run には{}を付けてください。".format(words + ' ') if words else ''


def _no_words() -> str:
    return ''


def _reason(entry: dict, final: str, v: dict, cwd: str, words: Callable[[], str] = _no_words, state: str | None = None,
            replaced: bool = False) -> str:
    import shlex
    source = shlex.quote(_shown(entry['targets']['source']['path'], cwd))
    final = shlex.quote(_shown(final, cwd))
    prefix = "yomiyasu（実行ID {}）: ".format(entry['run_id'])
    tail = "実行できない場合は、完了報告の「実行しなかった検査」に書いてください。"
    # 登録を見つけた状態フォルダが既定と違うときだけ、run と verify に --state-dir を付ける（同じなら空）
    places = _state_arguments(state, cwd) if state is not None else ''
    note = _state_note(places, 'run と verify')
    if v['status'] == 'no_record':
        # 語の一覧の引数は、案内する run のコマンドの中に付ける
        verify = "yomiyasu_check.py verify --final {}{}".format(final, places) if places else "verify"
        message = ("登録した原稿 {} の最終稿 {} に、検査記録がありません。yomiyasu_check.py run --source {} --final {}{}{} "
                   "を実行し、そのあと {} を実行してください。").format(source, final, source, final, words(), places, verify) + tail
    elif v['status'] == 'final_changed' and replaced:
        # 登録した原文が今のファイルと違うと、run は原文が変わったとして止まる。run をくり返させず、start で登録し直させる
        message = ("最終稿 {} が、最後に検査した本文と違います。原稿 {} も、登録したときの原文から変わっているので、"
                   "このままの run はこの登録につながりません。yomiyasu_check.py start --source {}{} で登録し直し、"
                   "そのあと run と verify を実行してください。").format(final, source, source, places) + (
                       _words_note(words()) + note + tail)
    elif v['status'] == 'final_changed':
        message = ("最終稿 {} が、最後に検査した本文と違います（検査のあとに書き換えがありました）。run をもう一度実行し、"
                   "そのあと verify を実行してください。").format(final) + _words_note(words()) + note + tail
    elif v['status'] == 'incomplete':
        names = [name for name in ('lint', 'diff', 'materials') if any(
            p['code'] in ('missing_check', 'check_target') and p['detail'].startswith(name) for p in v['problems'])]
        message = ("検査記録に {} の結果がありません。run をもう一度実行してください。".format('、'.join(names))
                   + _words_note(words()) + note + tail)
    elif v['status'] == 'tool_changed':
        message = "記録のあとで検査スクリプトが変わりました。run をもう一度実行してください。" + _words_note(words()) + note + tail
    else:
        # These verify messages are fixed text, never report excerpts or exception messages.
        message = "最終稿 {}: {}".format(final, v['message']) + note
    return prefix + message + "\n（yomiyasu のフックが続けさせるのは、あと {} 回までです。）".format(
        max(0, entry['limits']['max_stop_blocks'] - entry['counters']['stop_blocks']))


def _source_text_changed(check: ModuleType, target: dict, path: str) -> bool | None:
    """パスのファイルが、登録した原文（target）とバイト列も本文も違うか（check の _registered_text の逆）。読めないときは None。"""
    import hashlib
    try:
        data = _read_text(path)
    except (OSError, ValueError):
        return None
    return hashlib.sha256(data).hexdigest() != target['sha256'] and check.text_sha256_of(data) != target['text_sha256']


def _still_registered(check: ModuleType, state: str, entry: dict, path: str) -> bool:
    """同じ原稿をもう一度頼まれたとき、この登録のままにするか（偽なら登録し直す）。

    登録し直すのは、照合を終えた登録（checked か unverified）で、原稿の中身が登録した原文と違い、しかもその実行が
    原稿のパスを最終稿にしていない（原文を直接直していない）ときだけ。照合の途中の登録（active）と、原文を直接直す
    形の登録は、原稿の違いがエージェントの書き換えかもしれないので、3.4.1 と同じく登録し直さない。
    """
    if entry['status'] == 'active' or not _source_text_changed(check, entry['targets']['source'], path):
        return True
    placed = _place(path)
    finals = [entry['targets']['final']] + sorted(check.run_known_texts(state, entry['run_id'])[1])
    return any(final is not None and _place(final) == placed for final in finals)


def _source_replaced(check: ModuleType, entry: dict, final: str) -> bool:
    """登録した原文のパスのファイルが、登録したときの原文と違うか（原文を直接直す形は除く。run が原文の変化で止まる形）。"""
    path = entry['targets']['source']['path']
    placed = _place(path)
    if placed is None or placed == _place(final):
        return False
    return bool(_source_text_changed(check, entry['targets']['source'], path))


def _stop(check: ModuleType, state: str, entry: dict, data: dict, host: str, session: str, cwd: str, started: float, budget: float, words: Callable[[], str] = _no_words) -> dict:
    import hashlib
    response = {}
    def change(current: dict) -> bool | None:
        if not _mine(current, host, session):
            return False
        if current['status'] == 'unverified':
            if current['notified']:
                return False
            response['systemMessage'] = _notice(current, cwd, state)
            current['notified'] = True
            _log(current, 'Stop', 'unverified:' + current['status_reason'], started, data.get('stop_hook_active', False))
            return
        final = current['targets']['final'] or check.latest_final_path(state, current['run_id'])
        source = current['targets']['source']
        if final is None:
            if not os.path.isfile(source['path']):  # noqa: PTH113 -- probe the given string as is, so 'x.md/' is not a file as in 3.0.0
                _log(current, 'Stop', 'source_missing', started)
                return
            with open(source['path'], 'rb') as stream:  # noqa: PTH123 -- open the given string as is, so 'x.md/' fails as in 3.0.0
                unchanged = hashlib.sha256(stream.read()).hexdigest() == source['sha256']
            if unchanged:
                return False
            final = source['path']
        if not os.path.isfile(final):  # noqa: PTH113 -- probe the given string as is, so 'x.md/' is not a file as in 3.0.0
            _log(current, 'Stop', 'final_missing', started)
            return
        v = check.verify_quick(state, final_path=final, run_id=current['run_id'], since=current['created_at'])
        if v['status'] == 'executed':
            # verify が読んだあとに最終稿が書き換わったら、照合した本文のハッシュで checked を残さない。読み直す前に
            # 消えたときは照合の前と同じ final_missing（読めないときの誤りは verify と同じに上へ伝える）。読み直した
            # あと登録を書くまでの書き換えは防げない
            if not os.path.isfile(final):  # noqa: PTH113 -- probe the given string as is, so 'x.md/' is not a file as in 3.0.0
                _log(current, 'Stop', 'final_missing', started)
                return
            with open(final, 'rb') as stream:  # noqa: PTH123 -- open the given string as is, so 'x.md/' fails as in 3.0.0
                if hashlib.sha256(stream.read()).hexdigest() != v['final_sha256']:
                    v = dict(v, status='final_changed')
        if v['status'] == 'executed':
            current['status'], current['status_reason'] = 'checked', None
            current['verified'] = {key: v[key] for key in ('attempt', 'final_sha256', 'text_sha256')}
            current['verified']['at'] = _iso()
            _log(current, 'Stop', 'checked', started, data.get('stop_hook_active', False))
            return
        current['status'] = 'active'
        reason = 'deadline' if _expired(current) else (
            'stop_limit' if current['counters']['stop_blocks'] >= current['limits']['max_stop_blocks'] else None)
        if reason:
            current['status'], current['status_reason'] = 'unverified', reason
            if not current['notified']:
                response['systemMessage'] = _notice(current, cwd, state)
                current['notified'] = True
            _log(current, 'Stop', 'unverified:' + reason, started, data.get('stop_hook_active', False))
        else:
            current['counters']['stop_blocks'] += 1
            replaced = v['status'] == 'final_changed' and _source_replaced(check, current, final)
            response.update(decision='block', reason=_reason(current, final, v, cwd, words, state, replaced))
            _log(current, 'Stop', 'block:' + v['status'], started, data.get('stop_hook_active', False))
    check.armed_update(state, entry['run_id'], change, budget)
    return response


def _bash_command(value: object) -> str:
    import shlex
    if isinstance(value, str):
        return value
    if isinstance(value, list) and all(isinstance(word, str) for word in value):
        if len(value) >= 3 and value[1] in ('-c', '-lc'):
            return value[2]
        return shlex.join(value)
    return ''


def _shell_segments(command: str) -> list[str]:
    """Split only outside quotes/substitutions; keep heredoc text with its command.

    This is a delimiter scanner, not a shell evaluator. shlex below still parses arguments.
    """
    import re
    result, pending = [], []
    start, index, quote, escaped = 0, 0, None, False
    substitutions = []
    while index < len(command):
        char = command[index]
        if escaped:
            escaped = False
            index += 1
            continue
        if char == '\\' and quote != "'":
            escaped = True
            index += 1
            continue
        if quote in ("'", '`'):
            if char == quote:
                quote = None
            index += 1
            continue
        if command.startswith('$(', index):
            substitutions.append([1, quote])
            quote = None
            index += 2
            continue
        if quote == '"':
            if char == '"':
                quote = None
            index += 1
            continue
        if char in ("'", '"', '`'):
            quote = char
            index += 1
            continue
        if substitutions:
            if char == '(':
                substitutions[-1][0] += 1
            elif char == ')':
                substitutions[-1][0] -= 1
                if substitutions[-1][0] == 0:
                    quote = substitutions.pop()[1]
            index += 1
            continue
        if command.startswith('<<', index):
            match = re.match(r'''<<(-?)\s*(["']?)([A-Za-z_][A-Za-z0-9_]*)\2''', command[index:])
            if match:
                pending.append((match.group(3), bool(match.group(1))))
                index += match.end()
                continue
        if char == '\n' and pending:
            end = index + 1
            for delimiter, tabs in pending:
                pattern = r'(?m)^' + (r'\t*' if tabs else '') + re.escape(delimiter) + r'\r?$'
                match = re.search(pattern, command[end:])
                if not match:
                    end = len(command)
                    break
                end += match.end()
                if end < len(command) and command[end] == '\n':
                    end += 1
            result.append(command[start:end])
            start = index = end
            pending = []
            continue
        if char in (';', '|', '\n') or command.startswith('&&', index):
            # A pending heredoc is attached at its newline, including its body.
            if not pending:
                result.append(command[start:index])
                index += 2 if command[index:index + 2] in ('&&', '||') else 1
                start = index
                continue
        index += 1
    if start < len(command):
        result.append(command[start:])
    return result


def _bodies(data: dict, cwd: str) -> list[tuple[bytes | None, str | None, str]]:
    """Yield (bytes or None, path or None, original command). Never execute shell text."""
    import re
    import shlex
    name, tool = data.get('tool_name'), data.get('tool_input')
    if not isinstance(name, str) or not isinstance(tool, dict):
        return []
    bodies = []
    # A lone surrogate (JSON "\ud800") stays as bytes that are not UTF-8, so that field alone cannot match a
    # registered draft (_related skips it) while the other fields are still checked.
    if name.startswith('mcp__'):
        def scan(value: dict, depth: int) -> None:
            for key, item in value.items():
                if key in ('body', 'text', 'content', 'description', 'message', 'notes') and isinstance(item, str):
                    bodies.append((item.encode('utf-8', 'surrogatepass'), None, ''))
                elif isinstance(item, dict) and depth < 2:
                    scan(item, depth + 1)
        scan(tool, 1)
        return bodies
    if name != 'Bash':
        return []
    command = _bash_command(tool.get('command'))
    for context in _shell_segments(command):
        unsafe = any(mark in context for mark in ('$(', '`', '<<'))
        try:
            lexer = shlex.shlex(context, posix=True, punctuation_chars=True)
            lexer.whitespace_split = True
            lexer.commenters = ''
            words = list(lexer)
        except ValueError:
            words = context.split()
            unsafe = True
        # The first gh word, also by absolute path (/opt/homebrew/bin/gh) or gh.exe.
        names = [os.path.basename(word.replace('\\', '/')) for word in words]  # noqa: PTH119 -- 'gh/' is not the gh command, as in 3.0.0
        found = [n for n, word in enumerate(names) if word in ('gh', 'gh.exe')]
        if not found:
            continue
        words = words[found[0] + 1:]
        api = bool(words and words[0] == 'api')
        public = len(words) >= 2 and ((words[0] == 'pr' and words[1] in ('create', 'edit', 'comment', 'review'))
                  or (words[0] == 'issue' and words[1] in ('create', 'edit', 'comment'))
                  or (words[0] == 'release' and words[1] in ('create', 'edit')))
        if not api and not public:
            continue
        if unsafe:
            bodies.append((None, None, context))
            continue
        flags = {'--body': False, '-b': False, '--body-file': True, '-F': True}
        if words[0] == 'release':
            flags = {'--notes': False, '-n': False, '--notes-file': True, '-F': True}
        if api:
            flags = {'-f': False, '--raw-field': False, '-F': True, '--field': True, '--input': True}
        index = 1 if api else 2
        while index < len(words):
            word = words[index]
            flag, equal, value = word.partition('=')
            if flag not in flags:
                index += 1
                continue
            if not equal:
                index += 1
                value = words[index] if index < len(words) else ''
            file_arg = flags[flag]
            if api:
                if flag == '--input':
                    bodies.append((None, None, context))
                    index += 1
                    continue
                key, sep, field = value.partition('=')
                if key not in ('body', 'text', 'notes') or not sep:
                    index += 1
                    continue
                value = field
                file_arg = file_arg and value.startswith('@')
                if file_arg:
                    value = value[1:]
            if file_arg:
                path = _absolute_path(str(Path(cwd) / value)) if value and value != '-' else None
                try:
                    raw = _read_text(path) if path else None
                except (OSError, ValueError):
                    raw = None
                bodies.append((raw, path, context))
            else:
                bodies.append((value.encode('utf-8', 'surrogatepass'), None, context))
            index += 1
    return bodies


def _related(check: ModuleType, state: str, entry: dict, body: bytes | None, path: str | None, command: str) -> bool:
    known, paths = check.run_known_texts(state, entry['run_id'])
    source = entry['targets']['source']
    paths.add(source['path'])
    known.add(source['text_sha256'])
    final = entry['targets']['final'] or check.latest_final_path(state, entry['run_id'])
    if final:
        paths.add(final)
    # A path that cannot name a file (None from _place) matches no registered path; its body is None, so it is
    # judged below like any other unreadable body file, and the other bodies are still checked.
    placed = _place(path) if path else None
    if placed is not None:
        # export は実行IDごとのフォルダ（exports/<実行ID>/）に書く。ほかの登録の写しをこの登録の投稿と見ない
        exports = _place(str(Path(state) / 'exports' / entry['run_id']))
        if placed in {_place(p) for p in paths} - {None} or (exports is not None and placed.startswith(exports + os.sep)):
            return True
    if body is None:
        for p in paths:
            if any(value and value in command for value in (p, os.path.relpath(p, entry['_cwd']), Path(p).name)):
                return True
        return False
    for p in paths:
        try:
            known.add(check.text_sha256_of(_read_text(p)))
        except (OSError, ValueError):
            pass
    try:
        return check.text_sha256_of(body) in known
    except UnicodeError:
        return False


def _pretool(check: ModuleType, state: str, entry: dict, bodies: list[tuple[bytes | None, str | None, str]], host: str, session: str, cwd: str, started: float, budget: float, words: Callable[[], str] = _no_words) -> dict:
    response = {}
    def change(current: dict) -> bool | None:
        if not _mine(current, host, session):
            return False
        for body, path, command in bodies:
            # Pass cwd only in memory; never persist this helper field.
            related_entry = dict(current, _cwd=cwd)
            if not _related(check, state, related_entry, body, path, command):
                continue
            if body is None:
                status = 'unextractable'
                decision = 'ask' if host == 'claude-code' else 'deny'
                reason = ("yomiyasu（実行ID {}）: 投稿の本文を取り出せないため、登録した原稿 {} の検査記録と照らせません。"
                          "export の写しを --body-file に渡してください。").format(
                              current['run_id'], _shown(current['targets']['source']['path'], cwd)) + _state_note(
                                  _state_arguments(state, cwd), 'export')
            else:
                v = check.verify_quick(state, final_bytes=body, run_id=current['run_id'], since=current['created_at'])
                if v['status'] == 'executed':
                    continue
                # Keep successful body matching (including copies and line-ending differences).
                # Only refine a failure's reason when the file is a registered final.
                placed = _place(path) if path else None
                if placed is not None:
                    finals = (current['targets']['final'], check.latest_final_path(state, current['run_id']))
                    if any(final and placed == _place(final) for final in finals):
                        v = check.verify_quick(state, final_path=path, final_bytes=body,
                                               run_id=current['run_id'], since=current['created_at'])
                        if v['status'] == 'executed':
                            continue
                status, decision = v['status'], 'deny'
                final = current['targets']['final'] or check.latest_final_path(state, current['run_id']) or current['targets']['source']['path']
                places = _state_arguments(state, cwd)
                reason = ("yomiyasu（実行ID {}）: 投稿しようとしている本文は、登録した原稿 {} の検査記録と照合できていません（{}）。"
                          "yomiyasu_check.py run と verify を実行し、yomiyasu_check.py export --final {}{} で書き出した写しを "
                          "--body-file に渡してください。照合できないときは、投稿せずに未確認として利用者に伝えてください。").format(
                              current['run_id'], _shown(current['targets']['source']['path'], cwd), status, _shown(final, cwd), places)
                reason += _words_note(words()) + _state_note(places, 'run と verify')
            response.update(hookSpecificOutput={'hookEventName': 'PreToolUse', 'permissionDecision': decision,
                                               'permissionDecisionReason': reason})
            _log(current, 'PreToolUse', decision + ':' + status, started)
            return
        return False
    check.armed_update(state, entry['run_id'], change, budget)
    return response


def _process(check: ModuleType, states: list[str], invocation: str | None, data: dict, host: str, event: str, cwd: str, started: float, budget: float, processing: list[tuple[str, str]], default_place: bool = False,
             options: dict | None = None) -> str:
    import time
    session = data['session_id']
    # 案内する check run のコマンドに付ける語の一覧の引数（--words、--no-words を受けたときだけ）。案内の文を作るときだけ
    # 一覧を読み、読めない一覧を hook-errors.log に残すのも1回だけにする
    found = []
    def words() -> str:
        if not found:
            found.append(_words_arguments(check, options or {}, cwd, states, event))
        return found[0]
    registrations, combined = [], {}
    def remaining() -> None:
        if time.monotonic() >= budget:
            raise TimeoutError('hook_budget')
    if invocation is not None:
        for path in _paths(invocation, cwd):
            remaining()
            placed = _place(path)
            # 同じパスの自分の登録があっても、照合を終えた登録の原文が今の原稿と違えば、新しい頼みとして登録し直す
            # （start_run が同じ状態フォルダの前の登録を superseded にする。ほかの候補のフォルダの登録は終えられないので、
            # 今までどおり登録し直さない）
            existing = [e for state in states for e in check.armed_entries(state)
                        if _mine(e, host, session) and placed is not None and _place(e['targets']['source']['path']) == placed
                        and (state != states[0] or _still_registered(check, state, e, path))]
            if existing:
                continue
            # First candidate follows --state-dir, environment, project priority. A project .yomiyasu/
            # that already exists gets the same .gitignore and state.json as run (check._ensure_state).
            entry = check.start_run(states[0], path, session=session, host=host,
                                    by='hook:' + host + ':' + event, cwd=cwd, default_place=default_place)
            registrations.append(("yomiyasu の管理: 原稿 {} を登録しました（実行ID {}。上限: 続けさせる2回、run 3回、30分）。"
                                  "この原稿を yomiyasu_check.py run の --source に渡すと、記録がこの登録につながります。"
                                  "返答を終えるときに、最終稿が検査記録と合うかをフックが確かめます。").format(
                                      _shown(path, cwd), entry['run_id']) + _words_note(words())
                                  + _state_note(_state_arguments(states[0], cwd), 'run と verify'))
    bodies = _bodies(data, cwd) if event == 'PreToolUse' else []
    for state in states:
        remaining()
        entries = check.armed_entries(state)
        # Readers skip invalid records; the hook reports only the exception type.
        folder = Path(state) / 'armed'
        if _path_matches(Path(folder).is_dir):
            valid = {e['run_id'] + '.json' for e in entries}
            if any(path.name.endswith('.json') and path.name not in valid for path in Path(folder).iterdir()):
                _error_log([state], event, ValueError('armed_record'))
        for entry in entries:
            remaining()
            if entry['status'] == 'ended':
                continue
            if event != 'SessionEnd' and entry['session_id'] in (None, session) and entry['host'] in (None, host) and (entry['session_id'] is None or entry['host'] is None) and not _expired(entry) and (entry['session_id'] is not None or _same_project(entry, cwd)):
                processing[:] = [(state, entry['run_id'])]
                def bind(current: dict) -> bool | None:
                    if current['session_id'] not in (None, session) or current['status'] == 'ended' or current['host'] not in (None, host) or _expired(current) or (current['session_id'] is None and not _same_project(current, cwd)):
                        return False
                    current['session_id'], current['host'], current['bound_at'] = session, host, _iso()
                    _log(current, event, 'bound', started)
                entry = check.armed_update(state, entry['run_id'], bind, budget)
                processing[:] = []
            if not _mine(entry, host, session):
                continue
            processing[:] = [(state, entry['run_id'])]
            if event == 'SessionEnd':
                def finish(current: dict) -> bool | None:
                    if not _mine(current, host, session):
                        return False
                    current['status'], current['status_reason'] = 'ended', 'session_end'
                    _log(current, event, 'ended:session_end', started)
                check.armed_update(state, entry['run_id'], finish, budget)
            elif event == 'Stop':
                response = _stop(check, state, entry, data, host, session, cwd, started, budget, words)
                for key, value in response.items():
                    if key in ('reason', 'systemMessage') and key in combined:
                        combined[key] += '\n' + value
                    else:
                        combined[key] = value
            elif event == 'PreToolUse' and bodies:
                response = _pretool(check, state, entry, bodies, host, session, cwd, started, budget, words)
                if response:
                    old = combined.get('hookSpecificOutput')
                    new = response['hookSpecificOutput']
                    if old:
                        old['permissionDecisionReason'] += '\n' + new['permissionDecisionReason']
                        if new['permissionDecision'] == 'deny':
                            old['permissionDecision'] = 'deny'
                    else:
                        combined = response
            processing[:] = []
    remaining()
    if registrations:
        return '\n'.join(registrations)
    return json.dumps(combined, ensure_ascii=True) if combined else ''


class _SilentStream(object):
    # check's public hook helpers are quiet; also contain diagnostics from a broken import.
    def write(self, text: str) -> int:
        return len(text)

    def flush(self) -> None:
        pass


def main(argv: list[str] | None = None) -> int:
    states, event = [], 'unknown'
    processing = []
    try:
        options = _options(sys.argv[1:] if argv is None else argv)
        if options is None:
            return 0
        output = ''
        if options.get('--version'):
            output = 'yomiyasu_hook.py ' + __version__
        elif options.get('-h') or options.get('--help'):
            output = _HELP
        elif options.get('--print-config') in ('claude-code', 'codex'):
            output = json.dumps(_config(options['--print-config']), ensure_ascii=True, indent=2)
        elif '--print-config' in options:
            # Only a person runs --print-config (it is never in a host's settings), so a wrong value is a usage error.
            reconfigure = getattr(sys.stderr, 'reconfigure', None)
            if callable(reconfigure):
                reconfigure(encoding='utf-8', newline='\n')
            sys.stderr.write(_PRINT_CONFIG_ERROR + '\n')
            return 2
        else:
            host = options.get('--host')
            if host not in ('claude-code', 'codex'):
                return 0
            raw = sys.stdin.buffer.read(_MAX_INPUT + 1)
            if len(raw) > _MAX_INPUT:
                return 0
            try:
                data = json.loads(raw.decode('utf-8'))
            except (ValueError, UnicodeError):
                return 0
            if not isinstance(data, dict) or not isinstance(data.get('session_id'), str) or not data['session_id'].strip():
                return 0
            event = data.get('hook_event_name')
            if event not in _EVENTS or (host == 'claude-code' and event == 'PostToolUse') or (host == 'codex' and event == 'UserPromptExpansion'):
                return 0
            cwd = data.get('cwd')
            if not isinstance(cwd, str) or not Path(cwd).is_absolute() or not _path_matches(Path(cwd).is_dir):
                return 0
            states = _states(cwd, host, options.get('--state-dir'))
            invocation = _invocation(data, host, event)
            if invocation is None and not any(_path_matches((Path(state) / 'armed').is_dir) for state in states):
                return 0
            # The unregistered path has not imported the check module.
            import time
            import importlib.util
            started = time.monotonic()
            budget = started + _BUDGETS[event]
            import signal
            timer = hasattr(signal, 'setitimer') and hasattr(signal, 'SIGALRM')
            previous = None
            def deadline_reached(number: int, frame: FrameType | None) -> NoReturn:
                raise TimeoutError('hook_budget')
            try:
                if timer:
                    previous = signal.signal(signal.SIGALRM, deadline_reached)
                    signal.setitimer(signal.ITIMER_REAL, max(0.001, budget - time.monotonic()))
                spec = importlib.util.spec_from_file_location('_yomiyasu_hook_check',
                    str(Path(os.path.realpath(__file__)).with_name('yomiyasu_check.py')))
                if spec is None or spec.loader is None:
                    raise ImportError('cannot load yomiyasu_check.py')
                import contextlib
                check = importlib.util.module_from_spec(spec)
                with contextlib.redirect_stdout(_SilentStream()), contextlib.redirect_stderr(_SilentStream()):
                    spec.loader.exec_module(check)
                    output = _process(check, states, invocation, data, host, event, cwd, started, budget, processing,
                                      default_place=not _state_given(options.get('--state-dir')), options=options)
            finally:
                if timer and previous is not None:
                    signal.setitimer(signal.ITIMER_REAL, 0)
                    signal.signal(signal.SIGALRM, previous)
        if output:
            reconfigure = getattr(sys.stdout, 'reconfigure', None)
            if callable(reconfigure):
                # The registration message is plain text with the draft's name. A name with bytes that are not
                # UTF-8 (a lone surrogate such as '\udcff') is written as an escape instead of failing the hook.
                # Write '\n' on every OS (Windows would otherwise write '\r\n').
                reconfigure(encoding='utf-8', errors='backslashreplace', newline='\n')
            sys.stdout.write(output + '\n')
            sys.stdout.flush()
    except BaseException as error:
        if isinstance(error, TimeoutError) and processing and time.monotonic() >= budget:
            # The normal update has unwound and released its lock, and the alarm is off.
            # Best effort only: never wait on another writer beyond this short deadline.
            try:
                state, run_id = processing[0]
                with contextlib.redirect_stdout(_SilentStream()), contextlib.redirect_stderr(_SilentStream()):
                    check.armed_update(state, run_id, lambda entry: _log(entry, event, 'timeout', started),
                                       time.monotonic() + 0.2)
            except BaseException:
                pass
        _error_log(states, event, error)
        # A closed host pipe must not cause another flush error at interpreter exit.
        sys.stdout = _SilentStream()
        sys.stderr = _SilentStream()
    return 0


if __name__ == '__main__':
    sys.exit(main())
