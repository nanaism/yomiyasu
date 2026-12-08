"""v3.5.0: フックの照合と案内の3つの直し（文はすべて合成。ホストや外への投稿は使わない）。

1. Stop の照合の途中で最終稿が書き換わったら、verify が読んだ本文のハッシュで checked を残さない。照合のあと
   読み直す前に最終稿が消えたときは、照合の前に消えていたときと同じ final_missing にする。
2. 登録を見つけた状態フォルダが、--state-dir を省いた check が選ぶフォルダと違うときは、案内する run、verify、
   export のコマンドに --state-dir を付ける（空白を含むパスは引用符で囲む）。同じときは 3.4.1 と同じ案内。
3. 投稿の本文のファイルが書き出しの写しかを比べる範囲を、その登録の実行IDのフォルダ（exports/<実行ID>/）に絞る。
   ほかの登録の写しを投稿しても、未検査の別の登録を理由に止めない。
4. 同じセッションで、利用者が原文を直してからもう一度同じ原文を頼むと、照合を終えた登録（checked）の原文が今の原文と
   違うので、フックが登録し直す（前の登録は superseded）。頼み直さずに原文だけが変わったときは、run の誤りの文と
   Stop の案内が start（使っている --state-dir を含む）を示す。照合の途中の登録と、原文を直接直す形の登録は、
   今までどおり登録し直さない。
"""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import time
import unittest
from unittest import mock

from test_v200_check_start import ManagedCase, ROOT, CHECK

HOOK = ROOT / 'scripts' / 'yomiyasu_hook.py'
HOSTS = ('claude-code', 'codex')


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, str(path))
    module = importlib.util.module_from_spec(spec)
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        spec.loader.exec_module(module)
    return module


def _between(text, head, tail):
    start = text.index(head) + len(head)
    return text[start:text.index(tail, start)]


class StopRereadTests(ManagedCase):
    """1. 照合のあとに最終稿を読み直してハッシュを比べる（フックの関数をこのプロセスで呼ぶ）。"""

    def stop(self, mutate=None):
        hook = _load(HOOK, '_v350_hook')
        check = _load(CHECK, '_v350_check')
        original = check._verification
        calls = []

        def verification(*args, **kwargs):
            result = original(*args, **kwargs)
            if mutate is not None and not calls:
                mutate()
            calls.append(1)
            return result

        check._verification = verification
        data = dict(hook_event_name='Stop', session_id='A', cwd=str(self.root))
        started = time.monotonic()
        with mock.patch.dict(os.environ, self.env, clear=True):
            output = hook._process(check, [str(self.state)], None, data, 'claude-code', 'Stop', str(self.root),
                                   started, started + 20, [])
        self.assertEqual(len(calls), 1)
        return output

    def registered(self):
        run_id = self.start('--session', 'A', '--host', 'claude-code', '--final', str(self.final))['run_id']
        self.run_check()
        return run_id

    def test_rewritten_during_verify_is_not_checked(self):
        run_id = self.registered()
        output = self.stop(lambda: self.final.write_bytes('照合の途中で書き換えた最終稿です。\n'.encode('utf-8')))
        response = json.loads(output)
        self.assertEqual(response['decision'], 'block')
        self.assertIn('最後に検査した本文と違います', response['reason'])
        entry = self.entry(run_id)
        self.assertNotEqual(entry['status'], 'checked')
        self.assertIsNone(entry['verified'])
        self.assertEqual(entry['log'][-1]['result'], 'block:final_changed')
        self.assertEqual(entry['counters']['stop_blocks'], 1)
        cli = json.loads(self.cli('verify', '--final', str(self.final), '--json', code=1).stdout)
        self.assertEqual(cli['status'], 'final_changed')

    def test_removed_before_reread_is_not_checked(self):
        run_id = self.registered()
        self.assertEqual(self.stop(self.final.unlink), '')
        entry = self.entry(run_id)
        self.assertNotEqual(entry['status'], 'checked')
        self.assertIsNone(entry['verified'])
        self.assertEqual(entry['log'][-1]['result'], 'final_missing')
        self.assertEqual(entry['counters']['stop_blocks'], 0)

    def test_unreadable_on_reread_is_not_checked(self):
        run_id = self.registered()
        real = open

        def failing(path, *args, **kwargs):
            if isinstance(path, str) and path == str(self.final) and calls:
                raise PermissionError('reread')
            return real(path, *args, **kwargs)

        calls = []
        # verify が読んだあとの読み直しだけを失敗させる。誤りは上へ伝わり、登録は書かない（main が hook-errors.log に残す）
        with mock.patch('builtins.open', failing):
            with self.assertRaises(PermissionError):
                self.stop(lambda: calls.append(1))
        entry = self.entry(run_id)
        self.assertNotEqual(entry['status'], 'checked')
        self.assertIsNone(entry['verified'])

    def test_unchanged_final_is_checked_as_before(self):
        run_id = self.registered()
        self.assertEqual(self.stop(), '')
        entry = self.entry(run_id)
        self.assertEqual(entry['status'], 'checked')
        import hashlib
        self.assertEqual(entry['verified']['final_sha256'], hashlib.sha256(self.final.read_bytes()).hexdigest())
        self.assertEqual(entry['log'][-1]['result'], 'checked')

    def test_rewritten_back_to_same_bytes_is_checked(self):
        # 書き戻して同じバイト列なら、照合した本文と同じなので checked のまま
        run_id = self.registered()
        data = self.final.read_bytes()
        self.assertEqual(self.stop(lambda: self.final.write_bytes(data)), '')
        self.assertEqual(self.entry(run_id)['status'], 'checked')


class StateDirGuideTests(ManagedCase):
    """2. 案内のコマンドに、登録を見つけた状態フォルダを付ける。"""

    def setUp(self):
        super().setUp()
        (self.root / '.git').mkdir()
        self.env.pop('YOMIYASU_STATE_DIR')
        self.custom = self.root / 'private state'

    def hook(self, event='Stop', host='claude-code', state=None, env=None, **data):
        payload = dict(hook_event_name=event, session_id='A', cwd=str(self.root))
        payload.update(data)
        args = [sys.executable, '-B', str(HOOK), '--host', host]
        if state is not None:
            args += ['--state-dir', str(state)]
        result = subprocess.run(args, input=json.dumps(payload).encode('utf-8'), cwd=str(self.root),
                                env=env or self.env, capture_output=True, timeout=25)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, b'')
        return result.stdout.decode('utf-8')

    def entry_in(self, state, run_id):
        return json.loads((Path(state) / 'armed' / (run_id + '.json')).read_text(encoding='utf-8'))

    def test_space_in_state_dir_without_environment(self):
        for host in HOSTS:
            with self.subTest(host=host):
                self.final.write_bytes('担当者が原稿を確認しました。\n'.encode('utf-8'))
                run_id = self.start('--session', 'A', '--host', host, '--final', str(self.final),
                                    '--state-dir', str(self.custom))['run_id']
                quoted = shlex.quote(str(self.custom))
                self.assertIn(' ', quoted)
                reason = json.loads(self.hook(host=host, state=self.custom))['reason']
                run = _between(reason, 'yomiyasu_check.py run ', ' を実行し')
                verify = _between(reason, 'そのあと yomiyasu_check.py verify ', ' を実行してください')
                self.assertEqual(run, '--source draft.md --final final.md --state-dir ' + quoted)
                self.assertEqual(verify, '--final final.md --state-dir ' + quoted)
                # 案内どおりに run と verify を実行すると、次の Stop は checked を残す
                self.cli('run', *shlex.split(run))
                self.cli('verify', *shlex.split(verify))
                self.assertEqual(self.hook(host=host, state=self.custom), '')
                self.assertEqual(self.entry_in(self.custom, run_id)['status'], 'checked')
                self.assertFalse((self.root / '.yomiyasu').exists())
                # 書き換えたあとの案内（名前だけのコマンド）には、付ける引数を文で足す
                self.final.write_bytes('検査のあとで変えた最終稿。\n'.encode('utf-8'))
                reason = json.loads(self.hook(host=host, state=self.custom))['reason']
                self.assertIn('最後に検査した本文と違います', reason)
                self.assertIn('yomiyasu_check.py の run と verify には --state-dir {} を付けてください。'.format(quoted),
                              reason)
                self.cli('end', '--source', str(self.source), '--state-dir', str(self.custom))

    def test_default_state_keeps_the_old_guide(self):
        # 既定の状態フォルダ（git の最上位の .yomiyasu/）なら、--state-dir を付けて呼んでも案内は 3.4.1 と同じ
        self.start('--session', 'A', '--host', 'codex', '--final', str(self.final))
        for option in (None, self.root / '.yomiyasu'):
            reason = json.loads(self.hook(host='codex', state=option))['reason']
            self.assertNotIn('--state-dir', reason)
            self.assertIn('yomiyasu_check.py run --source draft.md --final final.md を実行し、そのあと verify を実行して',
                          reason)
        self.cli('end', '--source', str(self.source))
        # 環境変数で決まる状態フォルダに登録したときも付けない（--state-dir を省いた run が同じフォルダを選ぶ）
        env = dict(self.env, YOMIYASU_STATE_DIR=str(self.root / 'env state'))
        self.cli_env(env, 'start', '--source', str(self.source), '--final', str(self.final), '--session', 'A',
                     '--host', 'codex', '--json')
        reason = json.loads(self.hook(host='codex', state=self.custom, env=env))['reason']
        self.assertNotIn('--state-dir', reason)
        self.assertIn('yomiyasu_check.py run --source draft.md --final final.md を実行し、そのあと verify を実行して',
                      reason)

    def cli_env(self, env, *args, code=0):
        result = subprocess.run([sys.executable, '-B', str(CHECK)] + list(args), cwd=str(self.root), env=env,
                                capture_output=True, text=True, encoding='utf-8', timeout=30)
        self.assertEqual(result.returncode, code, result.stderr + result.stdout)
        return result

    def test_later_candidate_names_the_folder_it_was_found_in(self):
        # 候補は --state-dir、環境変数、git の最上位の .yomiyasu/ の順。3番目に登録があるとき、その場所を案内する
        project = self.root / '.yomiyasu'
        env = dict(self.env, YOMIYASU_STATE_DIR=str(self.root / 'env state'))
        self.start('--session', 'A', '--host', 'codex', '--final', str(self.final), '--state-dir', str(project))
        reason = json.loads(self.hook(host='codex', state=self.custom, env=env))['reason']
        quoted = shlex.quote(str(project))
        run = _between(reason, 'yomiyasu_check.py run ', ' を実行し')
        self.assertEqual(run, '--source draft.md --final final.md --state-dir ' + quoted)
        self.cli_env(env, 'run', *shlex.split(run))
        self.assertEqual(self.hook(host='codex', state=self.custom, env=env), '')

    def test_words_argument_comes_before_state_dir(self):
        self.start('--session', 'A', '--host', 'codex', '--final', str(self.final), '--state-dir', str(self.custom))
        args = [sys.executable, '-B', str(HOOK), '--host', 'codex', '--state-dir', str(self.custom), '--no-words']
        payload = dict(hook_event_name='Stop', session_id='A', cwd=str(self.root))
        result = subprocess.run(args, input=json.dumps(payload).encode('utf-8'), cwd=str(self.root), env=self.env,
                                capture_output=True, timeout=25)
        reason = json.loads(result.stdout.decode('utf-8'))['reason']
        self.assertIn('--final final.md --no-words --state-dir ' + shlex.quote(str(self.custom)) + ' を実行し', reason)

    def test_publication_and_registration_guides(self):
        quoted = shlex.quote(str(self.custom))
        run_id = self.start('--session', 'A', '--host', 'codex', '--final', str(self.final),
                            '--state-dir', str(self.custom))['run_id']
        decision = json.loads(self.hook('PreToolUse', 'codex', state=self.custom, tool_name='Bash',
                                        tool_input={'command': 'gh pr create --body-file final.md'}))['hookSpecificOutput']
        self.assertEqual(decision['permissionDecision'], 'deny')
        reason = decision['permissionDecisionReason']
        export = _between(reason, 'yomiyasu_check.py export ', ' で書き出した')
        self.assertEqual(export, '--final final.md --state-dir ' + quoted)
        self.assertIn('yomiyasu_check.py の run と verify には --state-dir {} を付けてください。'.format(quoted), reason)
        self.cli('run', '--source', str(self.source), '--final', str(self.final), '--state-dir', str(self.custom))
        path = json.loads(self.cli('export', *shlex.split(export), '--json').stdout)['export_path']
        self.assertTrue(Path(path).is_file())
        self.assertEqual(self.hook('PreToolUse', 'codex', state=self.custom, tool_name='Bash',
                                   tool_input={'command': 'gh pr create --body-file ' + shlex.quote(path)}), '')
        # 本文を取り出せない投稿の案内（export だけを名前で書く）
        decision = json.loads(self.hook('PreToolUse', 'codex', state=self.custom, tool_name='Bash',
                                        tool_input={'command': 'gh pr create --body "$(cat final.md)"'}))
        self.assertIn('yomiyasu_check.py の export には --state-dir {} を付けてください。'.format(quoted),
                      decision['hookSpecificOutput']['permissionDecisionReason'])
        # 未確認で終わった知らせ
        self.final.write_bytes('検査のあとで変えた最終稿。\n'.encode('utf-8'))
        record = self.custom / 'armed' / (run_id + '.json')
        entry = json.loads(record.read_text(encoding='utf-8'))
        entry['counters']['stop_blocks'] = entry['limits']['max_stop_blocks']
        record.write_bytes(json.dumps(entry).encode('utf-8'))
        message = json.loads(self.hook(host='codex', state=self.custom))['systemMessage']
        self.assertIn('yomiyasu_check.py の verify には --state-dir {} を付けてください。'.format(quoted), message)
        self.cli('end', '--source', str(self.source), '--state-dir', str(self.custom))
        # フックが登録したときの知らせ（登録は --state-dir の場所に書く）
        output = self.hook('UserPromptSubmit', 'claude-code', state=self.custom, prompt='/yomiyasu draft.md')
        self.assertIn('原稿 draft.md を登録しました', output)
        self.assertIn('yomiyasu_check.py の run と verify には --state-dir {} を付けてください。'.format(quoted), output)
        output = self.hook('UserPromptSubmit', 'claude-code', session_id='B', prompt='/yomiyasu draft.md')
        self.assertNotIn('--state-dir', output)


class ExportScopeTests(ManagedCase):
    """3. 書き出しの写しは、その実行IDのフォルダの中だけをその登録の写しとみる。"""

    def pre(self, command, host):
        payload = dict(hook_event_name='PreToolUse', session_id='A', cwd=str(self.root), tool_name='Bash',
                       tool_input={'command': command})
        result = subprocess.run([sys.executable, '-B', str(HOOK), '--host', host],
                                input=json.dumps(payload).encode('utf-8'), cwd=str(self.root), env=self.env,
                                capture_output=True, timeout=25)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.decode('utf-8')

    def test_other_registration_does_not_deny_a_checked_export(self):
        other_source = self.root / 'b.md'
        other_final = self.root / 'b-final.md'
        other_source.write_bytes('別の原稿は来週に届きます。\n'.encode('utf-8'))
        other_final.write_bytes('別の原稿が来週に届きます。\n'.encode('utf-8'))
        for host in HOSTS:
            with self.subTest(host=host):
                # 照合した原稿を A2、未検査の原稿を A にする（exports/A は exports/A2 の頭と同じ文字列）
                self.start('--session', 'A', '--host', host, '--final', str(self.final), '--run-id', 'A2-' + host)
                self.run_check()
                export = json.loads(self.cli('export', '--final', str(self.final), '--json').stdout)['export_path']
                command = 'gh pr create --body-file ' + shlex.quote(export)
                self.assertEqual(self.pre(command, host), '')
                self.cli('start', '--source', str(other_source), '--final', str(other_final), '--session', 'A',
                         '--host', host, '--run-id', 'A-' + host)
                self.assertEqual(self.pre(command, host), '')
                decision = json.loads(self.pre('gh pr create --body-file b-final.md', host))['hookSpecificOutput']
                self.assertEqual(decision['permissionDecision'], 'deny')
                self.assertIn('実行ID A-' + host, decision['permissionDecisionReason'])
                self.assertIn('（no_record）', decision['permissionDecisionReason'])
                # 写しを未検査の原稿の本文にした（別の写しを同じ名前の場所に置いた）ときは、本文のハッシュで今までどおり止める
                copy = self.root / 'copy-of-b.md'
                copy.write_bytes(other_final.read_bytes())
                decision = json.loads(self.pre('gh pr create --body-file copy-of-b.md', host))['hookSpecificOutput']
                self.assertEqual(decision['permissionDecision'], 'deny')
                self.cli('end', '--run-id', 'A-' + host)
                self.cli('end', '--run-id', 'A2-' + host)

    def test_own_export_still_matches_by_folder(self):
        # 写しのあとで最終稿を書き換えても、自分の実行IDのフォルダの写しは今までどおり照らして通す
        self.start('--session', 'A', '--host', 'codex', '--final', str(self.final), '--run-id', 'A')
        self.run_check()
        export = json.loads(self.cli('export', '--final', str(self.final), '--json').stdout)['export_path']
        self.assertIn(os.sep + 'exports' + os.sep + 'A' + os.sep, export)
        self.final.write_bytes('検査のあとで変えた最終稿。\n'.encode('utf-8'))
        self.assertEqual(self.pre('gh pr create --body-file ' + shlex.quote(export), 'codex'), '')


class ReinvokeTests(ManagedCase):
    """4. 原文を直してからの頼み直しと、頼み直さずに原文だけが変わったときの案内。"""

    PROMPTS = {'claude-code': '/yomiyasu draft.md', 'codex': '$yomiyasu draft.md'}

    def setUp(self):
        super().setUp()
        (self.root / '.git').mkdir()
        self.env.pop('YOMIYASU_STATE_DIR')
        self.custom = self.root / 'private state'

    def hook(self, event, host, state=None, **data):
        payload = dict(hook_event_name=event, session_id='A', cwd=str(self.root))
        payload.update(data)
        args = [sys.executable, '-B', str(HOOK), '--host', host]
        if state is not None:
            args += ['--state-dir', str(state)]
        result = subprocess.run(args, input=json.dumps(payload).encode('utf-8'), cwd=str(self.root), env=self.env,
                                capture_output=True, timeout=25)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, b'')
        return result.stdout.decode('utf-8')

    def ask(self, host, state=None):
        """名前を出して頼む。登録したときはその実行ID、しなかったときは None。"""
        output = self.hook('UserPromptSubmit', host, state, prompt=self.PROMPTS[host])
        if not output:
            return None
        self.assertIn('原稿 draft.md を登録しました', output)
        return _between(output, '（実行ID ', '。')

    def entries(self, state=None):
        folder = Path(state or self.state) / 'armed'
        return {path.stem: json.loads(path.read_bytes().decode('utf-8')) for path in folder.glob('*.json')}

    def finish(self, host, state=None):
        """run、verify、Stop を済ませる（Stop は何も出さない）。"""
        extra = ['--state-dir', str(state)] if state is not None else []
        self.cli('run', '--no-words', '--source', 'draft.md', '--final', 'final.md', *extra)
        self.cli('verify', '--final', 'final.md', *extra)
        self.assertEqual(self.hook('Stop', host, state), '')

    def change(self):
        self.source.write_bytes('担当者は来週に原稿を確認します。\n'.encode('utf-8'))
        self.final.write_bytes('担当者が来週に原稿を確認します。\n'.encode('utf-8'))

    def test_request_again_after_check_registers_the_changed_source(self):
        for host in HOSTS:
            with self.subTest(host=host):
                self.source.write_bytes('担当者は原稿を確認しました。\n'.encode('utf-8'))
                self.final.write_bytes('担当者が原稿を確認しました。\n'.encode('utf-8'))
                first = self.ask(host)
                self.assertIsNotNone(first)
                self.finish(host)
                self.assertEqual(self.entries()[first]['status'], 'checked')
                # 中身が同じ原文なら、今までどおり登録し直さない
                self.assertIsNone(self.ask(host))
                self.change()
                second = self.ask(host)
                self.assertIsNotNone(second)
                self.assertNotEqual(second, first)
                entries = self.entries()
                self.assertEqual((entries[first]['status'], entries[first]['status_reason']), ('ended', 'superseded'))
                self.assertEqual(entries[second]['status'], 'active')
                # 頼み直したあとの run は新しい登録につながり、Stop は照合を済ませる
                result = self.cli('run', '--no-words', '--source', 'draft.md', '--final', 'final.md')
                self.assertIn('run=' + second + ' attempt=1 ', result.stdout)
                self.cli('verify', '--final', 'final.md')
                self.assertEqual(self.hook('Stop', host), '')
                entry = self.entries()[second]
                self.assertEqual(entry['status'], 'checked')
                self.assertEqual([item['result'] for item in entry['log']], ['started', 'checked'])
                self.cli('end', '--run-id', second)

    def test_changed_source_without_request_guides_start(self):
        for host in HOSTS:
            for state in (None, self.custom):
                with self.subTest(host=host, state=state):
                    self.source.write_bytes('担当者は原稿を確認しました。\n'.encode('utf-8'))
                    self.final.write_bytes('担当者が原稿を確認しました。\n'.encode('utf-8'))
                    extra = ['--state-dir', str(state)] if state is not None else []
                    first = self.ask(host, state)
                    self.finish(host, state)
                    self.change()
                    self.assertEqual(self.hook('UserPromptSubmit', host, state, prompt='直したので、もう一度お願いします'),
                                     '')
                    # run は原文が変わったとして止まる。フックが照合する登録なので --new-run は勧めない
                    error = self.cli('run', '--no-words', '--source', 'draft.md', '--final', 'final.md', *extra,
                                     code=2).stderr
                    self.assertIn('原文が、登録したとき（実行ID {}）から変わっています。'.format(first), error)
                    self.assertIn('start で登録し直してください。', error)
                    self.assertIn('--new-run を付けた検査はこの登録につながらず、照合が済みません。', error)
                    self.assertNotIn('--new-run を付けてください', error)
                    note = 'yomiyasu_check.py の start には --state-dir {} を付けてください。'
                    if state is None:
                        self.assertNotIn('--state-dir', error)
                    else:
                        self.assertIn(note.format(shlex.quote(str(state))), error)
                    self.cli('verify', '--final', 'final.md', *extra, code=1)
                    # Stop は run をくり返させず、start を案内する
                    reason = json.loads(self.hook('Stop', host, state))['reason']
                    self.assertNotIn('run をもう一度', reason)
                    start = _between(reason, 'yomiyasu_check.py start ', ' で登録し直し')
                    expected = '--source draft.md' + (' --state-dir ' + shlex.quote(str(state)) if state else '')
                    self.assertEqual(start, expected)
                    self.cli('start', *shlex.split(start))
                    self.cli('run', '--no-words', '--source', 'draft.md', '--final', 'final.md', *extra)
                    self.cli('verify', '--final', 'final.md', *extra)
                    self.assertEqual(self.hook('Stop', host, state), '')
                    entries = self.entries(state)
                    self.assertEqual((entries[first]['status'], entries[first]['status_reason']), ('ended', 'superseded'))
                    (second,) = [key for key, entry in entries.items() if entry['status'] != 'ended']
                    self.assertEqual(entries[second]['status'], 'checked')
                    # 案内の start は、使っている状態フォルダに登録する（ほかの場所の登録では、ここで照合が済まない）
                    self.assertEqual([item['result'] for item in entries[second]['log']], ['started', 'bound', 'checked'])
                    self.cli('end', '--run-id', second, *extra)

    def test_registration_outside_the_hook_keeps_the_new_run_guide(self):
        # セッションにつながっていない登録（start だけ）は、3.5.0 の文のまま --new-run も案内する
        for state in (None, self.custom):
            with self.subTest(state=state):
                extra = ['--state-dir', str(state)] if state is not None else []
                self.source.write_bytes('担当者は原稿を確認しました。\n'.encode('utf-8'))
                run_id = json.loads(self.cli('start', '--source', 'draft.md', '--json', *extra).stdout)['run_id']
                self.change()
                error = self.cli('run', '--no-words', '--source', 'draft.md', '--final', 'final.md', *extra,
                                 code=2).stderr
                place = ('yomiyasu_check.py の start には --state-dir {} を付けてください。'.format(shlex.quote(str(state)))
                         if state is not None else '')
                self.assertIn('原文が、登録したとき（実行ID {}）から変わっています。変わった原文の検査を前の登録につなげない'
                              'ため、検査を実行しませんでした。この原文で検査するときは、start で登録し直してください。{}'
                              '登録と関係なく検査するときは --new-run を付けてください。'.format(run_id, place), error)
                self.cli('run', '--no-words', '--new-run', '--source', 'draft.md', '--final', 'final.md', *extra)
                self.cli('end', '--run-id', run_id, *extra)

    def test_active_and_in_place_registrations_are_kept(self):
        host = 'claude-code'
        first = self.ask(host)
        # 照合の途中の登録は、原稿が変わっていても登録し直さない（エージェントが原文を直接直している途中かもしれない）
        self.source.write_bytes('担当者が原稿を確かめました。\n'.encode('utf-8'))
        self.assertIsNone(self.ask(host))
        self.cli('run', '--no-words', '--source', 'draft.md', '--final', 'draft.md')
        self.cli('verify', '--final', 'draft.md')
        self.assertEqual(self.hook('Stop', host), '')
        self.assertEqual(self.entries()[first]['status'], 'checked')
        # 原文を直接直した形は、照合を終えたあとも、原稿の違いが検査した最終稿なので登録し直さない
        self.assertIsNone(self.ask(host))
        self.assertEqual(list(self.entries()), [first])
        # そのあと書き換えても、案内は今までどおり run（start は案内しない）
        self.source.write_bytes('担当者が原稿をもう一度確かめました。\n'.encode('utf-8'))
        reason = json.loads(self.hook('Stop', host))['reason']
        self.assertIn('run をもう一度実行し', reason)
        self.assertNotIn('start --source', reason)

    def test_unverified_registration_is_replaced_by_a_new_request(self):
        # 未確認で終えた登録も、照合を終えた登録として、原文が変われば登録し直す
        host = 'codex'
        first = self.ask(host)
        self.update(first, status='unverified', status_reason='stop_limit', notified=True)
        self.assertIsNone(self.ask(host))
        self.change()
        second = self.ask(host)
        self.assertIsNotNone(second)
        self.assertEqual(self.entries()[first]['status_reason'], 'superseded')


    def test_registration_in_a_later_candidate_is_kept(self):
        # 登録が2番目の候補（git の最上位の .yomiyasu/）にあると、フックは前の登録を終えられないので登録し直さない
        host = 'claude-code'
        run_id = self.start('--session', 'A', '--host', host)['run_id']
        self.cli('run', '--no-words', '--source', 'draft.md', '--final', 'final.md')
        self.cli('verify', '--final', 'final.md')
        self.assertEqual(self.hook('Stop', host, self.custom), '')
        self.assertEqual(self.entry(run_id)['status'], 'checked')
        self.change()
        self.assertIsNone(self.ask(host, self.custom))
        self.assertFalse(self.custom.exists())
        self.assertEqual(list(self.entries()), [run_id])

if __name__ == '__main__':
    unittest.main()
