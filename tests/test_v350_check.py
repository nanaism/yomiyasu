"""3.5.0: issue #91 の、原稿の登録（start）と検査記録が食い違う4つの形の直し。

1. 登録のロックを持つ間は、ロックのファイルに OS の排他ロック（POSIX は fcntl.flock、Windows は msvcrt.locking）もかける。
   更新から10秒を超えたロックは、OS のロックを取れたとき（持っていたプロセスが終わっている）だけ消して取り直す。Stop の
   照合が10秒より長くロックを持っていても、end はロックを消さずに待ち、終えた登録を Stop が照合済みに戻さない。
2. start は、新しい登録を書き終えてから同じ原文の前の登録を終える。途中で書けなければ、その start が作ったものだけを消し、
   前の登録は有効なまま、同じ実行IDでやり直せる。
3. 同じパスで登録した原文が登録のあとに変わっていれば、run はその登録につながずに終了コード2で止める（--run-id で
   start の実行を指したときも、まだ記録のない実行は start の原文と照らす）。同じ中身の写し、改行の形だけの違い、
   原文を直接直す形は今までどおり登録につなぐ。
4. 上限の回数は、書き終えた記録と検査の途中の予約を分けて数える。書き終えた記録で上限に届けば今までどおり unverified に
   する。予約を含めたときだけ届くなら、この run だけを断り（reason=run_busy）、登録は変えない。

文はすべて合成。
"""
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v200_check_start import CHECK, ManagedCase  # noqa: E402

HOOK = CHECK.with_name('yomiyasu_hook.py')


def load(path: Path, name: str) -> object:
    saved = sys.dont_write_bytecode
    try:
        spec = importlib.util.spec_from_file_location(name, str(path))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = saved
    return module


check = load(CHECK, '_v350_check')

# 別のプロセスで登録のロックを取り、合図のファイルを書いて、もう1つの合図のファイルができるまで持つ（または落ちる）
HOLDER = '''
import importlib.util, os, sys, time
from pathlib import Path
spec = importlib.util.spec_from_file_location('_holder_check', sys.argv[1])
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)
state, run_id, ready, release, mode = sys.argv[2:7]
with check._ArmedLock(state, run_id):
    Path(ready).write_text('held')
    if mode == 'die':
        os._exit(9)
    while not Path(release).exists():
        time.sleep(0.02)
'''


class LockTests(unittest.TestCase):
    """1. 古く見えても使用中のロックは消さない。持っていたプロセスが落ちたロックは取り直せる。"""

    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='yomiyasu-v350-lock-')
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.state = self.root / 'state'
        (self.state / 'armed').mkdir(parents=True)
        self.run_id = '20261208T000000Z-0123456789ab'
        self.lock = self.state / 'armed' / (self.run_id + '.lock')

    def holder(self, mode: str) -> subprocess.Popen:
        ready, release = self.root / 'ready', self.root / 'release'
        process = subprocess.Popen([sys.executable, '-B', '-c', HOLDER, str(CHECK), str(self.state), self.run_id,
                                    str(ready), str(release), mode], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(lambda: process.poll() is None and process.kill())
        begin = time.monotonic()
        while not ready.exists() and process.poll() is None and time.monotonic() - begin < 20:
            time.sleep(0.02)
        self.assertTrue(ready.exists(), process.stderr.read() if process.poll() is not None else '')
        return process

    def age(self) -> None:
        old = time.time() - check._ARMED_STALE - 60
        os.utime(str(self.lock), (old, old))

    def test_old_looking_lock_of_a_living_process_is_not_removed(self):
        process = self.holder('hold')
        self.age()
        with self.assertRaises(TimeoutError):
            with check._ArmedLock(str(self.state), self.run_id, budget=time.monotonic() + 0.5):
                pass
        self.assertTrue(self.lock.exists())
        (self.root / 'release').write_bytes(b'go')
        process.communicate(timeout=20)
        self.assertEqual(process.returncode, 0)
        self.assertFalse(self.lock.exists())
        with check._ArmedLock(str(self.state), self.run_id, budget=time.monotonic() + 0.5):
            self.assertTrue(self.lock.exists())
        self.assertFalse(self.lock.exists())

    def test_lock_left_by_a_killed_process_is_taken_over(self):
        process = self.holder('die')
        process.communicate(timeout=20)
        self.assertEqual(process.returncode, 9)
        self.assertTrue(self.lock.exists())
        # 新しいうちは今までどおり待つ（作った直後で OS のロックをかける前のファイルと見分けない）
        with self.assertRaises(TimeoutError):
            with check._ArmedLock(str(self.state), self.run_id, budget=time.monotonic() + 0.3):
                pass
        self.age()
        # Windows では、落ちたプロセスのロックを OS が外すのが少し遅れることがあるので、締切は長めにする
        with check._ArmedLock(str(self.state), self.run_id, budget=time.monotonic() + 5):
            pass
        self.assertFalse(self.lock.exists())

    def test_os_lock_reports_a_lock_held_by_another_process(self):
        process = self.holder('hold')
        fd = os.open(str(self.lock), os.O_RDONLY)
        try:
            self.assertIs(check._os_lock(fd), False)
        finally:
            os.close(fd)
        (self.root / 'release').write_bytes(b'go')
        process.communicate(timeout=20)
        other = self.root / 'free.lock'
        other.write_bytes(b'')
        fd = os.open(str(other), os.O_RDONLY)
        try:
            self.assertIs(check._os_lock(fd), True)
        finally:
            check._os_unlock(fd)
            os.close(fd)

    def test_lock_that_cannot_be_locked_by_the_os_falls_back_to_age(self):
        """OS のロックをかけられないファイルシステムでは、3.4.1 と同じく古さだけで取り直す。"""
        self.lock.write_bytes(b'')
        self.age()
        with mock.patch.object(check, '_os_lock', lambda fd: None):
            with check._ArmedLock(str(self.state), self.run_id, budget=time.monotonic() + 0.5):
                self.assertTrue(self.lock.exists())
        self.assertFalse(self.lock.exists())


class StopEndTests(ManagedCase):
    """1. Stop の照合が10秒より長くロックを持つように見えても、end を待たせ、終えた登録を照合済みに戻さない。"""

    def test_end_during_a_long_stop_keeps_the_registration_ended(self):
        isolated = self.root / 'isolated'
        isolated.mkdir()
        for path in CHECK.parent.glob('*.py'):
            shutil.copyfile(str(path), str(isolated / path.name))
        holding, done = self.root / 'holding', self.root / 'end-done'
        # Stop の照合の途中で、ロックのファイルの更新を1分前にし（10秒より長く持っているのと同じ）、end が終わるか
        # 4秒たつまで照合を止める
        patch = (
            "\n_real_verify_quick = verify_quick\n"
            "def verify_quick(state, *args, **kwargs):\n"
            "    lock = Path(state, 'armed', kwargs['run_id'] + '.lock')\n"
            "    old = time.time() - 60\n"
            "    os.utime(str(lock), (old, old))\n"
            "    Path({holding!r}).write_bytes(b'x')\n"
            "    begin = time.monotonic()\n"
            "    while not Path({done!r}).exists() and time.monotonic() - begin < 4:\n"
            "        time.sleep(0.02)\n"
            "    return _real_verify_quick(state, *args, **kwargs)\n").format(holding=str(holding), done=str(done))
        script = isolated / 'yomiyasu_check.py'
        script.write_bytes((script.read_text(encoding='utf-8') + patch).encode('utf-8'))

        def cli(*args: str) -> subprocess.CompletedProcess:
            return subprocess.run([sys.executable, '-B', str(script)] + list(args), cwd=str(self.root), env=self.env,
                                  capture_output=True, text=True, encoding='utf-8', timeout=60)
        started = cli('start', '--source', str(self.source), '--final', str(self.final), '--session', 'A',
                      '--host', 'claude-code', '--json')
        self.assertEqual(started.returncode, 0, started.stderr)
        run_id = json.loads(started.stdout)['run_id']
        self.assertEqual(cli('run', '--source', str(self.source), '--final', str(self.final)).returncode, 0)
        stop = subprocess.Popen([sys.executable, '-B', str(isolated / 'yomiyasu_hook.py'), '--host', 'claude-code'],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                cwd=str(self.root), env=self.env)
        stop.stdin.write(json.dumps(dict(hook_event_name='Stop', session_id='A', cwd=str(self.root))).encode('utf-8'))
        stop.stdin.close()
        stop.stdin = None
        begin = time.monotonic()
        while not holding.exists() and stop.poll() is None and time.monotonic() - begin < 20:
            time.sleep(0.02)
        self.assertTrue(holding.exists())
        ended = cli('end', '--run-id', run_id)
        done.write_bytes(b'x')
        out, err = stop.communicate(timeout=30)
        self.assertEqual(stop.returncode, 0, err)
        self.assertEqual(ended.returncode, 0, ended.stderr)
        entry = self.entry(run_id)
        self.assertEqual((entry['status'], entry['status_reason']), ('ended', 'end_command'))
        results = [row['result'] for row in entry['log']]
        self.assertEqual(results[-2:], ['checked', 'ended:end_command'])
        self.assertEqual(list((self.state / 'armed').glob('*.lock')), [])


class StartSaveTests(ManagedCase):
    """2. 新しい登録を書けなくても、前の登録は有効なまま、同じ実行IDでやり直せる。"""

    def failing(self, name: str) -> object:
        real = check._write_atomic

        def write(path: str, data: bytes) -> None:
            if Path(path).name == name:
                raise OSError(28, 'No space left on device', path)
            real(path, data)
        return mock.patch.object(check, '_write_atomic', write)

    def entries(self) -> dict:
        return {entry['run_id']: (entry['status'], entry['status_reason']) for entry in check.armed_entries(str(self.state))}

    def test_failed_save_keeps_the_previous_registration_and_the_id(self):
        state, source = str(self.state), str(self.source)
        first = check.start_run(state, source, run_id='first', cwd=str(self.root))
        snapshot = self.state / first['targets']['source']['snapshot']
        for name in ('retry.json', 'start.json'):
            with self.subTest(failed=name):
                with self.failing(name), self.assertRaises(OSError):
                    check.start_run(state, source, run_id='retry', cwd=str(self.root))
                self.assertEqual(self.entries(), {'first': ('active', None)})
                self.assertFalse((self.state / 'runs' / 'retry').exists())
                self.assertFalse((self.state / 'armed' / 'retry.json').exists())
                self.assertEqual([p.name for p in (self.state / 'index' / 'starts').glob('*/*')],
                                 [p.name for p in (self.state / 'index' / 'starts').glob('*/*.first')])
                self.assertTrue(snapshot.exists())
                self.assertEqual(list((self.state / 'armed').glob('*.lock')), [])
        check.start_run(state, source, run_id='retry', cwd=str(self.root))
        self.assertEqual(self.entries(), {'first': ('ended', 'superseded'), 'retry': ('active', None)})
        self.assertEqual(len(list((self.state / 'index' / 'starts').glob('*/*'))), 2)

    def test_run_after_a_failed_start_links_to_the_previous_registration(self):
        state, source = str(self.state), str(self.source)
        check.start_run(state, source, run_id='first', cwd=str(self.root))
        with self.failing('retry.json'), self.assertRaises(OSError):
            check.start_run(state, source, run_id='retry', cwd=str(self.root))
        self.assertEqual(self.run_check()['run_id'], 'first')

    def test_failure_while_ending_the_previous_registration_rolls_back(self):
        state, source = str(self.state), str(self.source)
        check.start_run(state, source, run_id='first', cwd=str(self.root))

        def refuse(*args: object, **kwargs: object) -> dict:
            raise OSError(28, 'No space left on device')
        with mock.patch.object(check, 'armed_update', refuse), self.assertRaises(OSError):
            check.start_run(state, source, run_id='retry', cwd=str(self.root))
        self.assertEqual(self.entries(), {'first': ('active', None)})
        self.assertFalse((self.state / 'runs' / 'retry').exists())
        check.start_run(state, source, run_id='retry', cwd=str(self.root))
        self.assertEqual(self.entries(), {'first': ('ended', 'superseded'), 'retry': ('active', None)})


class ChangedSourceTests(ManagedCase):
    """3. 同じパスで差し替えた原文を、前の実行IDにつながない。"""

    def attempts(self, run_id: str) -> list:
        return sorted(p.name for p in (self.state / 'runs' / run_id).glob('attempt-*.json'))

    def test_changed_source_is_not_linked_with_or_without_run_id(self):
        for with_id in (False, True):
            with self.subTest(run_id=with_id):
                started = self.start()
                self.source.write_bytes('担当者は別の原稿を確認しました。\n'.encode('utf-8'))
                before = self.entry(started['run_id'])
                extra = ('--run-id', started['run_id']) if with_id else ()
                result = self.cli('run', '--source', str(self.source), '--final', str(self.final), *extra, code=2)
                self.assertEqual(result.stdout, '')
                self.assertIn('start で登録し直', result.stderr)
                if with_id:
                    self.assertIn('別の原文の実行IDです', result.stderr)
                else:
                    self.assertIn(started['run_id'], result.stderr)
                self.assertEqual(self.attempts(started['run_id']), [])
                self.assertEqual(self.entry(started['run_id']), before)
                self.source.write_bytes('担当者は原稿を確認しました。\n'.encode('utf-8'))

    def test_new_run_and_new_start_still_work_after_the_change(self):
        started = self.start()
        self.source.write_bytes('担当者は別の原稿を確認しました。\n'.encode('utf-8'))
        run = self.run_check('--new-run')
        self.assertNotEqual(run['run_id'], started['run_id'])
        self.assertEqual(self.entry(started['run_id'])['status'], 'active')
        again = self.start()
        self.assertEqual(self.run_check()['run_id'], again['run_id'])

    def test_same_text_copy_line_endings_and_in_place_still_link(self):
        started = self.start()
        copy = self.root / 'copy.md'
        copy.write_bytes(self.source.read_bytes())
        original = self.source
        self.source = copy
        self.assertEqual(self.run_check()['run_id'], started['run_id'])
        self.source = original
        # 改行の形だけを変えた原文（本文のハッシュが同じ）は、今までどおり同じ登録につなぐ
        self.source.write_bytes(self.source.read_bytes().replace(b'\n', b'\r\n'))
        self.assertEqual(self.run_check()['run_id'], started['run_id'])
        # 原文を直接直す形は、登録のときの写しを原文に使う（改行の形を変えた回の記録とは別の登録で試す）
        self.source.write_bytes('担当者は原稿を確認しました。\n'.encode('utf-8'))
        started = self.start()
        self.source.write_bytes('担当者が確認しました。\n'.encode('utf-8'))
        self.final = self.source
        run = self.run_check()
        self.assertEqual(run['run_id'], started['run_id'])
        record = json.loads(Path(run['record_path']).read_text(encoding='utf-8'))
        self.assertEqual(record['inputs']['source']['sha256'], started['source']['sha256'])

    def test_run_id_of_a_start_is_checked_against_its_source_before_any_record(self):
        started = self.start('--run-id', 'fixed')
        other = self.root / 'other.md'
        other.write_bytes('別の原稿です。\n'.encode('utf-8'))
        result = self.cli('run', '--source', str(other), '--final', str(self.final), '--run-id', 'fixed', code=2)
        self.assertIn('別の原文の実行IDです', result.stderr)
        self.assertEqual(self.attempts(started['run_id']), [])
        self.assertEqual(self.run_check('--run-id', 'fixed')['run_id'], 'fixed')


class RunCountTests(ManagedCase):
    """4. 書き終えた記録と、検査の途中の予約を分けて数える。"""

    def test_counts_split_records_and_fresh_reservations(self):
        folder = self.root / 'run'
        folder.mkdir()
        (folder / 'attempt-1.json').write_bytes(b'{}\n')
        (folder / 'attempt-2.json').write_bytes(b'')
        old = time.time() - check._RESERVATION_SECONDS - 60
        (folder / 'attempt-3.json').write_bytes(b'')
        os.utime(str(folder / 'attempt-3.json'), (old, old))
        self.assertEqual(check._managed_run_counts(str(folder)), (1, 1))
        self.assertEqual(check._managed_run_count(str(folder)), 2)

    def test_reservation_refuses_only_this_run(self):
        run_id = self.start('--max-runs', '1')['run_id']
        folder = self.state / 'runs' / run_id
        reservation = folder / 'attempt-1.json'
        reservation.touch()
        busy = self.run_check(code=1)
        self.assertEqual((busy['status'], busy['reason'], busy['next']), ('unverified', 'run_busy', 'rerun'))
        self.assertRegex(busy['status_line'], r'^yomiyasu-check: unverified via=run run=\S+ .* reason=run_busy$')
        self.assertIn('もう一度実行してください', busy['message'])
        entry = self.entry(run_id)
        self.assertEqual((entry['status'], entry['status_reason']), ('active', None))
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ['attempt-1.json', 'start.json'])
        text = self.cli('run', '--source', str(self.source), '--final', str(self.final), code=1).stdout
        self.assertIn('reason=run_busy', text)
        reservation.unlink()
        self.assertEqual(self.run_check()['status'], 'executed')
        limit = self.run_check(code=1)
        self.assertEqual(limit['reason'], 'run_limit')
        self.assertEqual(limit['next'], 'report_unverified')
        self.assertEqual(self.entry(run_id)['status_reason'], 'run_limit')

    def worker(self, release: Path, entered: Path, outcome: str) -> subprocess.Popen:
        """1つ目の run: 予約を取って検査に入ったところで止まり、release ができたら outcome のとおり続けるか落ちる。"""
        code = ("import importlib.util, sys, time\n"
                "from pathlib import Path\n"
                "spec = importlib.util.spec_from_file_location('_first_run', sys.argv[1])\n"
                "check = importlib.util.module_from_spec(spec)\n"
                "spec.loader.exec_module(check)\n"
                "real = check._run_checks\n"
                "def paused(*args, **kwargs):\n"
                "    Path(sys.argv[2]).write_text('in')\n"
                "    while not Path(sys.argv[3]).exists():\n"
                "        time.sleep(0.02)\n"
                "    if sys.argv[4] == 'fail':\n"
                "        raise RuntimeError('stopped')\n"
                "    return real(*args, **kwargs)\n"
                "check._run_checks = paused\n"
                "sys.exit(check.main(sys.argv[5:]))\n")
        process = subprocess.Popen([sys.executable, '-B', '-c', code, str(CHECK), str(entered), str(release), outcome,
                                    'run', '--source', str(self.source), '--final', str(self.final), '--json'],
                                   cwd=str(self.root), env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(lambda: process.poll() is None and process.kill())
        begin = time.monotonic()
        while not entered.exists() and process.poll() is None and time.monotonic() - begin < 30:
            time.sleep(0.02)
        self.assertTrue(entered.exists())
        return process

    def test_parallel_run_then_the_first_stops(self):
        run_id = self.start('--max-runs', '1')['run_id']
        release, entered = self.root / 'release', self.root / 'entered'
        first = self.worker(release, entered, 'fail')
        self.assertEqual(self.run_check(code=1)['reason'], 'run_busy')
        release.write_bytes(b'go')
        first.communicate(timeout=30)
        self.assertNotEqual(first.returncode, 0)
        folder = self.state / 'runs' / run_id
        self.assertEqual(list(folder.glob('attempt-*.json')), [])
        self.assertEqual(self.entry(run_id)['status'], 'active')
        self.assertEqual(self.run_check()['status'], 'executed')

    def test_parallel_run_then_the_first_finishes(self):
        run_id = self.start('--max-runs', '1')['run_id']
        release, entered = self.root / 'release', self.root / 'entered'
        first = self.worker(release, entered, 'pass')
        self.assertEqual(self.run_check(code=1)['reason'], 'run_busy')
        release.write_bytes(b'go')
        out, err = first.communicate(timeout=60)
        self.assertEqual(first.returncode, 0, err)
        self.assertEqual(json.loads(out)['status'], 'executed')
        records = [p for p in (self.state / 'runs' / run_id).glob('attempt-*.json')
                   if re.fullmatch(r'attempt-[0-9]+\.json', p.name) and p.read_bytes()]
        self.assertEqual(len(records), 1)
        verified = self.cli('verify', '--final', str(self.final), '--run-id', run_id, '--json')
        self.assertEqual(json.loads(verified.stdout)['status'], 'executed')
        self.assertEqual(self.run_check(code=1)['reason'], 'run_limit')


if __name__ == '__main__':
    unittest.main()
