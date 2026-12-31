"""Run: python -X utf8 scripts/test_review.py. Uses synthetic temporary data only."""
import argparse
import contextlib
import datetime as dt
import io
import json
import tempfile
import shutil
import uuid
from pathlib import Path
from unittest.mock import patch

import review as r


def rejected(call):
    try:
        call()
    except (ValueError, OSError):
        return
    raise AssertionError('expected rejection')


@contextlib.contextmanager
def test_directory():
    # Default ACL inheritance is needed in the Windows sandbox (mkdtemp uses 0700).
    directory = Path(tempfile.gettempdir()) / ('vocab-regression-' + uuid.uuid4().hex)
    directory.mkdir()
    try:
        yield directory
    finally:
        shutil.rmtree(directory)


def check_first_pass_scheduling(directory):
    """A correct first pass moves the schedule only when the word is due and not yet graded that day."""
    def run(name, words, steps):
        r.DATA_DIR = directory / ('schedule-' + name)
        r.VOCAB_PATH, r.LOG_PATH = r.DATA_DIR / 'vocab.csv', r.DATA_DIR / 'review_log.csv'
        r.write_csv(r.VOCAB_PATH, r.VOCAB_FIELDS, [r.default_row({'meaning': '例子', **word}) for word in words])
        r.write_csv(r.LOG_PATH, r.LOG_FIELDS, [])
        history = []
        for day, session, grades in steps:
            clock = dt.datetime(2026, 1, day, 12, 0, tzinfo=dt.timezone.utc)
            output = io.StringIO()
            with patch.object(r, '_utc_now', return_value=clock), contextlib.redirect_stdout(output):
                r.apply_grades([dict(word=word, result=result, session_id=session) for word, result in grades.items()])
            rows = {row['word']: (row['level'], row['review_count'], row['next_review']) for row in r.load_vocab()}
            history.append((rows, output.getvalue()))
        return history

    fuzzy = {'word': 'alpha', 'level': '模糊', 'next_review': '2026-01-02'}
    fresh = {'word': 'alpha', 'level': '新词', 'next_review': '2026-01-02'}
    good, bad = {'alpha': 'mastered'}, {'alpha': 'missed'}

    # A second session on the same day is logged and counted but does not advance again.
    history = run('same-day', [fuzzy], [(2, 'morning', good), (2, 'evening', good)])
    assert history[0][0]['alpha'] == ('基本掌握', '1', '2026-01-06')
    assert history[1][0]['alpha'] == ('基本掌握', '2', '2026-01-06')
    assert len(r.load_log()) == 2
    assert '等级和到期日不变' not in history[0][1]
    assert '等级和到期日不变：今天已记过首轮' in history[1][1]

    # A correct answer before the due date keeps level and due date.
    history = run('early', [dict(fuzzy, next_review='2026-01-10')], [(2, 's1', good)])
    assert history[0][0]['alpha'] == ('模糊', '1', '2026-01-10')
    assert len(r.load_log()) == 1
    assert '等级和到期日不变：未到期' in history[0][1]

    # Three consecutive days: the second day is early, the third is due.
    history = run('daily', [fresh], [(day, f's{day}', good) for day in (2, 3, 4)])
    assert [rows['alpha'][0] for rows, _ in history] == ['模糊', '模糊', '基本掌握']

    # A miss always takes effect, even after a correct first pass on the same day.
    history = run('late-miss', [fuzzy], [(2, 'morning', good), (2, 'evening', bad)])
    assert history[-1][0]['alpha'] == ('模糊', '2', '2026-01-03')

    # Replaying the same session on a later day is still rejected.
    run('replay', [fuzzy], [(2, 's1', good)])
    before = r.VOCAB_PATH.read_bytes(), r.LOG_PATH.read_bytes()
    with patch.object(r, '_utc_now', return_value=dt.datetime(2026, 1, 6, 12, 0, tzinfo=dt.timezone.utc)):
        rejected(lambda: r.apply_grades([dict(word='alpha', result='mastered', session_id='s1')]))
    assert (r.VOCAB_PATH.read_bytes(), r.LOG_PATH.read_bytes()) == before

    # One word already graded today does not block the rest of an evening batch.
    trio = [dict(fuzzy, word=word) for word in ('alpha', 'beta', 'gamma')]
    history = run('mixed-batch', trio, [(2, 'morning', good), (2, 'evening', {'alpha': 'mastered', 'beta': 'mastered', 'gamma': 'missed'})])
    assert history[-1][0] == {
        'alpha': ('基本掌握', '2', '2026-01-06'),
        'beta': ('基本掌握', '1', '2026-01-06'),
        'gamma': ('模糊', '1', '2026-01-03'),
    }

    # Reviewing exactly on each due date advances one level per review.
    history = run('on-due', [fresh], [(2, 's1', good), (4, 's2', good), (8, 's3', good)])
    assert [rows['alpha'] for rows, _ in history] == [
        ('模糊', '1', '2026-01-04'), ('基本掌握', '2', '2026-01-08'), ('已熟练', '3', '2026-01-17'),
    ]

    # Logs seeded by migrate-v2 are history, not today's first pass.
    run('seeded', [dict(fuzzy, review_count='1')], [])
    with patch.object(r, '_utc_now', return_value=dt.datetime(2026, 1, 2, 12, 0, tzinfo=dt.timezone.utc)):
        r.cmd_migrate_v2(argparse.Namespace(seed_missing_logs=True))
        r.apply_grades([dict(word='alpha', result='mastered', session_id='s1')])
    row = r.load_vocab()[0]
    assert (row['level'], row['review_count'], row['next_review']) == ('基本掌握', '2', '2026-01-06')


def main():
    with test_directory() as directory:
        r.DATA_DIR = Path(directory)
        r.VOCAB_PATH = r.DATA_DIR / 'vocab.csv'
        r.LOG_PATH = r.DATA_DIR / 'review_log.csv'
        def reset():
            r.write_csv(r.VOCAB_PATH, r.VOCAB_FIELDS, [r.default_row({'word': word, 'meaning': '例子', 'level': '模糊'}) for word in ('alpha', 'beta')])
            r.write_csv(r.LOG_PATH, r.LOG_FIELDS, [])
        def state():
            return r.VOCAB_PATH.read_bytes(), r.LOG_PATH.read_bytes()
        grades = [dict(word='alpha', result='mastered', session_id='test'), dict(word='beta', result='missed', session_id='test')]
        reset()
        r.apply_grades(grades)
        rows = r.load_vocab()
        assert [x['review_count'] for x in rows] == ['1', '1']
        assert [x['level'] for x in rows] == ['基本掌握', '模糊']
        before = state()
        rejected(lambda: r.apply_grades(grades))
        assert state() == before
        r.apply_grades([dict(word='beta', result='mastered', session_id='test', phase='repair')])
        assert r.VOCAB_PATH.read_bytes() == before[0]
        assert len(r.load_log()) == 3
        before = state()
        rejected(lambda: r.apply_grades([dict(word='alpha', result='mastered', session_id='test', phase='repair')]))
        rejected(lambda: r.apply_grades([dict(word='beta', result='mastered', session_id='test', phase='repair')]))
        assert state() == before
        for invalid in (
            dict(word='unknown', result='missed'),
            dict(word='beta', result='invalid'),
            dict(word='beta', result='missed', phase='invalid'),
            dict(word='beta', result='missed', quiz_type='spelling'),
            dict(word='beta', result='missed', session_id=5),
            dict(word='beta', result='missed', unknown='x'),
            dict(word='beta', result='missed', phase='repair'),
        ):
            reset()
            before = state()
            rejected(lambda: r.apply_grades([grades[0], invalid]))
            assert state() == before and not (r.DATA_DIR / '.grade-pending').exists()
        reset()
        before = state()
        rejected(lambda: r.apply_grades([grades[0], grades[0]]))
        assert state() == before

        # The public JSONL interface uses the same engine, including complete validation.
        batch = r.DATA_DIR / 'grades.jsonl'
        batch.write_text('\n'.join(json.dumps(x) for x in grades), encoding='utf-8')
        r.cmd_grade_batch(argparse.Namespace(input=str(batch)))
        assert len(r.load_log()) == 2

        # Interrupt the second replacement; recovery restores the byte-identical pair.
        reset()
        before = state()
        real_replace = r.os.replace
        def fail_log(source, target):
            if Path(target) == r.LOG_PATH:
                raise OSError('simulated second-file interruption')
            return real_replace(source, target)
        with patch.object(r.os, 'replace', fail_log):
            rejected(lambda: r.apply_grades(grades))
        assert r.VOCAB_PATH.read_bytes() != before[0]
        rejected(lambda: r.load_vocab())
        rejected(lambda: r.apply_grades(grades))
        r.recover_grade(argparse.Namespace())
        assert state() == before
        r.apply_grades(grades)
        assert len(r.load_log()) == 2

        # A complete commit interrupted at cleanup is accepted without duplicate grading.
        reset()
        with patch.object(r.shutil, 'rmtree', side_effect=OSError('cleanup interrupted')):
            rejected(lambda: r.apply_grades(grades))
        committed = state()
        r.recover_grade(argparse.Namespace())
        assert state() == committed
        rejected(lambda: r.apply_grades(grades))

        # External changes are never overwritten during recovery.
        reset()
        with patch.object(r.os, 'replace', fail_log):
            rejected(lambda: r.apply_grades(grades))
        r.LOG_PATH.write_bytes(r.LOG_PATH.read_bytes() + b'\n')
        changed = state()
        rejected(lambda: r.recover_grade(argparse.Namespace()))
        assert state() == changed

        # Issue #6 (vocab): missing review_log.csv must NOT be auto-created by validate/due/select/stats/init
        half_dir = Path(directory) / 'half-missing'
        orig_dir, orig_vp, orig_lp = r.DATA_DIR, r.VOCAB_PATH, r.LOG_PATH
        try:
            r.DATA_DIR, r.VOCAB_PATH, r.LOG_PATH = half_dir, half_dir / 'vocab.csv', half_dir / 'review_log.csv'
            reset()
            r.apply_grades([dict(word='alpha', result='mastered', session_id='s1')])
            r.LOG_PATH.unlink()
            assert not r.LOG_PATH.exists()
            assert r.cmd_validate(argparse.Namespace()) == 1
            assert not r.LOG_PATH.exists(), 'validate created replacement review_log.csv!'
            rejected(lambda: r.cmd_due(argparse.Namespace(limit=0, format='json')))
            rejected(lambda: r.cmd_select(argparse.Namespace(daily=False, added_date=None, due_only=False, level=None, count=0, format='json')))
            rejected(lambda: r.cmd_stats(argparse.Namespace(recent=0, format='json')))
            rejected(lambda: r.cmd_init(argparse.Namespace()))
            rejected(lambda: r.apply_grades([dict(word='alpha', result='mastered', session_id='s1')]))
            assert not r.LOG_PATH.exists()
            # Uninitialized directory: validate returns 1 without creating files
            empty_dir = Path(directory) / 'brand-new-empty'
            r.DATA_DIR, r.VOCAB_PATH, r.LOG_PATH = empty_dir, empty_dir / 'vocab.csv', empty_dir / 'review_log.csv'
            assert r.cmd_validate(argparse.Namespace()) == 1
            assert not empty_dir.exists()

            # Issue #6 P2 (vocab): empty error_type stays empty instead of copying card tags
            p2_dir = Path(directory) / 'empty-error-type'
            r.DATA_DIR, r.VOCAB_PATH, r.LOG_PATH = p2_dir, p2_dir / 'vocab.csv', p2_dir / 'review_log.csv'
            r.write_csv(r.VOCAB_PATH, r.VOCAB_FIELDS, [r.default_row({
                'word': 'issue', 'meaning': '问题；发行', 'level': '新词', 'error_types': '熟词僻义|搭配',
            })])
            r.write_csv(r.LOG_PATH, r.LOG_FIELDS, [])
            r.apply_grades([dict(word='issue', session_id='s2', result='uncertain', answer='问题？', error_type='')])
            assert r.load_log()[0]['error_type'] == ''
            stats_buf = io.StringIO()
            with contextlib.redirect_stdout(stats_buf):
                r.cmd_stats(argparse.Namespace(recent=10, format='json'))
            assert json.loads(stats_buf.getvalue())['recent_problem_error_types'] == {}

            # Issue #6-FU2: header-only log with review_count > 0 must fail validate and reject replay,
            # while brand-new word (review_count=0) still grades and explicit --seed-missing-logs establishes baseline
            hl_dir = Path(directory) / 'header-only'
            r.DATA_DIR, r.VOCAB_PATH, r.LOG_PATH = hl_dir, hl_dir / 'vocab.csv', hl_dir / 'review_log.csv'
            r.write_csv(r.VOCAB_PATH, r.VOCAB_FIELDS, [
                r.default_row({'word': 'issue', 'meaning': '问题', 'level': '新词'}),
                r.default_row({'word': 'fresh', 'meaning': '新鲜的', 'level': '新词'}),
            ])
            r.write_csv(r.LOG_PATH, r.LOG_FIELDS, [])
            header_only_bytes = r.LOG_PATH.read_bytes()
            r.apply_grades([dict(word='issue', session_id='s1', result='mastered')])
            assert r.load_vocab()[0]['review_count'] == '1'
            r.LOG_PATH.write_bytes(header_only_bytes)
            assert r.cmd_validate(argparse.Namespace()) == 1
            rejected(lambda: r.apply_grades([dict(word='issue', session_id='s1', result='mastered')]))
            # New word with review_count=0 still grades normally
            r.apply_grades([dict(word='fresh', session_id='s-fresh', result='mastered')])
            assert [x['review_count'] for x in r.load_vocab()] == ['1', '1']
            # Explicit --seed-missing-logs reconciles legacy baseline so validate passes and s2 succeeds
            r.cmd_migrate_v2(argparse.Namespace(seed_missing_logs=True))
            assert r.cmd_validate(argparse.Namespace()) == 0
            r.apply_grades([dict(word='issue', session_id='s2', result='mastered')])
            assert r.load_vocab()[0]['review_count'] == '2'

            # Issue #13: workspace timezone controls added_date, grade timestamp, default session_id, next_review, updated_date
            for tz_name, fixed_utc, expected_day, expected_next in (
                ('Pacific/Kiritimati', dt.datetime(2026, 12, 22, 12, 0, tzinfo=dt.timezone.utc), '2026-12-23', '2026-12-25'),
                ('Etc/GMT+12', dt.datetime(2026, 12, 23, 5, 0, tzinfo=dt.timezone.utc), '2026-12-22', '2026-12-24'),
            ):
                tz_dir = Path(directory) / ('tz-' + tz_name.replace('/', '_'))
                r.DATA_DIR, r.VOCAB_PATH, r.LOG_PATH = tz_dir, tz_dir / 'vocab.csv', tz_dir / 'review_log.csv'
                tz_prof = Path(directory) / ('prof-' + tz_name.replace('/', '_') + '.json')
                tz_prof.write_text(json.dumps({'enabled_subjects': ['vocab'], 'timezone': tz_name, 'paths': {'vocab_dir': str(tz_dir)}}), encoding='utf-8')
                in_j = Path(directory) / ('in-' + tz_name.replace('/', '_') + '.jsonl')
                in_j.write_text(
                    json.dumps({'word': 'audit', 'meaning': '审核'}) + '\n'
                    + json.dumps({'word': 'pinned', 'meaning': '固定', 'added_date': '2026-01-05', 'next_review': '2026-01-05'}) + '\n',
                    encoding='utf-8',
                )
                with patch.dict(r.os.environ, {'KAOYAN_PROFILE': str(tz_prof)}, clear=False), patch.object(r, '_utc_now', return_value=fixed_utc):
                    r.cmd_upsert(argparse.Namespace(input=str(in_j), dry_run=False))
                    r.apply_grades([dict(word='audit', result='mastered')])
                    rows_tz = {x['word']: x for x in r.load_vocab()}
                    logs_tz = r.load_log()
                assert rows_tz['audit']['added_date'] == expected_day, (tz_name, rows_tz['audit'])
                assert rows_tz['audit']['updated_date'] == expected_day, (tz_name, rows_tz['audit'])
                assert rows_tz['audit']['next_review'] == expected_next, (tz_name, rows_tz['audit'])
                assert rows_tz['pinned']['added_date'] == '2026-01-05'
                assert logs_tz[0]['timestamp'].startswith(expected_day)
                assert logs_tz[0]['session_id'] == f'{expected_day}-default'

            # Corrupt review_log.csv fails validate (missing session_id, invalid quiz_type, invalid phase)
            corrupt_dir = Path(directory) / 'corrupt-log'
            r.DATA_DIR, r.VOCAB_PATH, r.LOG_PATH = corrupt_dir, corrupt_dir / 'vocab.csv', corrupt_dir / 'review_log.csv'
            for bad_log_row in (
                {'timestamp': '2026-10-01T10:00:00', 'session_id': '', 'word': 'alpha', 'quiz_type': 'meaning', 'phase': 'first', 'result': 'mastered'},
                {'timestamp': '2026-10-01T10:00:00', 'session_id': 's1', 'word': 'alpha', 'quiz_type': 'BOGUS', 'phase': 'first', 'result': 'mastered'},
                {'timestamp': '2026-10-01T10:00:00', 'session_id': 's1', 'word': 'alpha', 'quiz_type': 'meaning', 'phase': 'BOGUS', 'result': 'mastered'},
            ):
                r.write_csv(r.VOCAB_PATH, r.VOCAB_FIELDS, [r.default_row({'word': 'alpha', 'meaning': '测试', 'level': '新词'})])
                r.write_csv(r.LOG_PATH, r.LOG_FIELDS, [bad_log_row])
                assert r.cmd_validate(argparse.Namespace()) == 1, f'corrupt log should fail validate: {bad_log_row}'

            # Mismatched vocab.csv header rejected by upsert without modifying vocab.csv
            hdr_dir = Path(directory) / 'bad-header'
            r.DATA_DIR, r.VOCAB_PATH, r.LOG_PATH = hdr_dir, hdr_dir / 'vocab.csv', hdr_dir / 'review_log.csv'
            hdr_dir.mkdir(parents=True, exist_ok=True)
            bad_vocab_content = 'wrong_col1,wrong_col2\nfoo,bar\n'
            r.VOCAB_PATH.write_text(bad_vocab_content, encoding='utf-8')
            r.write_csv(r.LOG_PATH, r.LOG_FIELDS, [])
            ok_in = Path(directory) / 'ok-word.jsonl'
            ok_in.write_text(json.dumps({'word': 'gamma', 'meaning': '伽马'}) + '\n', encoding='utf-8')
            rejected(lambda: r.cmd_upsert(argparse.Namespace(input=str(ok_in), dry_run=False)))
            rejected(lambda: r.cmd_upsert(argparse.Namespace(input=str(ok_in), dry_run=True)))
            assert r.VOCAB_PATH.read_text(encoding='utf-8') == bad_vocab_content

            # Invalid level / next_review / review_count / non-dict JSONL rejected by upsert atomically
            val_dir = Path(directory) / 'upsert-validate'
            r.DATA_DIR, r.VOCAB_PATH, r.LOG_PATH = val_dir, val_dir / 'vocab.csv', val_dir / 'review_log.csv'
            r.write_csv(r.VOCAB_PATH, r.VOCAB_FIELDS, [r.default_row({'word': 'seed', 'meaning': '种子'})])
            r.write_csv(r.LOG_PATH, r.LOG_FIELDS, [])
            seed_bytes = r.VOCAB_PATH.read_bytes()
            for bad_line in (
                json.dumps(['not', 'a', 'dict']),
                json.dumps({'word': 'x1', 'level': '不存在等级'}, ensure_ascii=False),
                json.dumps({'word': 'x2', 'next_review': '2026-13-45'}),
                json.dumps({'word': 'x3', 'review_count': -1}),
                json.dumps({'word': 'x4', 'review_count': 'abc'}),
                json.dumps({'word': 'x5', 'review_count': True}),
            ):
                bad_in = Path(directory) / 'bad-upsert.jsonl'
                bad_in.write_text(json.dumps({'word': 'good', 'meaning': 'ok'}) + '\n' + bad_line + '\n', encoding='utf-8')
                rejected(lambda: r.cmd_upsert(argparse.Namespace(input=str(bad_in), dry_run=False)))
                assert r.VOCAB_PATH.read_bytes() == seed_bytes

            # CLI checks: negative --limit / --recent rejected, --help under bad KAOYAN_PROFILE succeeds,
            # non-dict profile.json rejected cleanly, and 6-process concurrent upsert preserves 6/6 words
            import os
            import subprocess
            import sys
            script = Path(__file__).with_name('review.py')
            cli_dir = Path(directory) / 'cli-checks'
            base_env = {k: v for k, v in os.environ.items() if not k.startswith('KAOYAN_')}
            base_env['PYTHONUTF8'] = '1'
            cli_env = dict(base_env, KAOYAN_VOCAB_DATA_DIR=str(cli_dir), KAOYAN_PROFILE_POINTER=str(Path(directory) / 'no-ptr.json'))
            assert subprocess.run([sys.executable, '-B', str(script), 'init'], env=cli_env, capture_output=True).returncode == 0
            for neg_args in (['due', '--limit', '-1'], ['cram', '--limit', '-1'], ['stats', '--recent', '-1']):
                nr = subprocess.run([sys.executable, '-B', str(script), *neg_args], env=cli_env, capture_output=True, text=True, encoding='utf-8')
                assert nr.returncode == 2, f'{neg_args}: rc={nr.returncode} err={nr.stderr}'
            hr = subprocess.run(
                [sys.executable, '-B', str(script), '--help'],
                env=dict(base_env, KAOYAN_PROFILE=str(Path(directory) / 'missing-prof.json')),
                capture_output=True, text=True, encoding='utf-8',
            )
            assert hr.returncode == 0, hr.stderr
            for idx, payload in enumerate(([], {'schema': 'kaoyan-skills-profile-v1', 'paths': ['bad']})):
                bp = Path(directory) / f'bad-vocab-prof-{idx}.json'
                bp.write_text(json.dumps(payload), encoding='utf-8')
                pr = subprocess.run(
                    [sys.executable, '-B', str(script), 'stats'],
                    env=dict(base_env, KAOYAN_PROFILE=str(bp)),
                    capture_output=True, text=True, encoding='utf-8',
                )
                assert pr.returncode != 0 and 'AttributeError' not in pr.stderr, pr.stderr

            # Concurrent 6-process upsert
            procs = []
            for idx in range(1, 7):
                wf = Path(directory) / f'conc-w-{idx}.jsonl'
                wf.write_text(json.dumps({'word': f'concword{idx}', 'meaning': f'义{idx}'}, ensure_ascii=False) + '\n', encoding='utf-8')
                procs.append(subprocess.Popen(
                    [sys.executable, '-B', str(script), 'upsert', '--input', str(wf)],
                    env=cli_env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8',
                ))
            for proc in procs:
                out_s, err_s = proc.communicate(timeout=30)
                assert proc.returncode == 0, out_s + err_s
            r.DATA_DIR, r.VOCAB_PATH, r.LOG_PATH = cli_dir, cli_dir / 'vocab.csv', cli_dir / 'review_log.csv'
            assert len(r.load_vocab()) == 6
            check_first_pass_scheduling(Path(directory))
        finally:
            r.DATA_DIR, r.VOCAB_PATH, r.LOG_PATH = orig_dir, orig_vp, orig_lp
    print('PASS: batch validation, duplicate/repair rules, due/same-day scheduling, JSONL, rollback, committed recovery, external conflict, half-missing/header-only protection, empty error_type, timezone, corrupt-log/header/upsert/limit/profile/concurrency')


if __name__ == '__main__':
    with contextlib.redirect_stdout(io.StringIO()) as output:
        main()
    print(output.getvalue().splitlines()[-1])
