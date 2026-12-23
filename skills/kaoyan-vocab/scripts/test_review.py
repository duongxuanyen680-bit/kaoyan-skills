"""Run: python -X utf8 scripts/test_review.py. Uses synthetic temporary data only."""
import argparse
import contextlib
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
            import datetime as dt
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
        finally:
            r.DATA_DIR, r.VOCAB_PATH, r.LOG_PATH = orig_dir, orig_vp, orig_lp
    print('PASS: batch validation, duplicate/repair rules, JSONL, rollback, committed recovery, external conflict, half-missing/header-only protection, empty error_type, timezone')


if __name__ == '__main__':
    with contextlib.redirect_stdout(io.StringIO()) as output:
        main()
    print(output.getvalue().splitlines()[-1])
