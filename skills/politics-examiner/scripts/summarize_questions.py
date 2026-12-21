"""Count unique Politics questions and concept coverage; never write records."""

import json
import math
import sys
from pathlib import Path


def summarize(payload):
    rows = payload.get('questions') if isinstance(payload, dict) else payload
    if not isinstance(rows, list) or not rows:
        raise ValueError('Input must contain a non-empty question list.')
    unique = {}
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ValueError(f'Row {i}: expected an object.')
        source = row.get('source_id')
        number = row.get('number')
        year = row.get('year')
        kind = row.get('source_kind')
        status = row.get('concept_status')
        concepts = row.get('concepts', [])
        points = row.get('points')
        if not isinstance(source, str) or not source.strip():
            raise ValueError(f'Row {i}: source_id is required.')
        if isinstance(number, bool) or not isinstance(number, (int, str)) or not str(number).strip():
            raise ValueError(f'Row {i}: an original whole-question number is required.')
        number = str(number).strip()
        if number.isdecimal():
            number = str(int(number))
        if year is not None and (type(year) is not int or year <= 0):
            raise ValueError(f'Row {i}: year must be an integer or null.')
        if not isinstance(kind, str) or kind not in {'真题', '练习', '原创'}:
            raise ValueError(f'Row {i}: unknown source_kind.')
        if not isinstance(status, str) or status not in {'可判断', '待核'}:
            raise ValueError(f'Row {i}: unknown concept_status.')
        if not isinstance(concepts, list) or any(not isinstance(c, str) or not c.strip() for c in concepts):
            raise ValueError(f'Row {i}: concepts must be a list of non-empty strings.')
        if points is not None and (type(points) not in {int, float} or not math.isfinite(points) or points <= 0):
            raise ValueError(f'Row {i}: unknown points must be null; known points must be positive.')
        key = (source.strip(), year, number)
        item = unique.setdefault(key, {'source_id': key[0], 'year': year, 'number': number,
                                      'source_kind': kind, 'concept_status': status, 'points': None,
                                      'concepts': set(), 'input_rows': []})
        if item['source_kind'] != kind or item['concept_status'] != status:
            raise ValueError(f'Row {i}: conflicting metadata for {key}.')
        if points is not None:
            if item['points'] is not None and item['points'] != points:
                raise ValueError(f'Row {i}: conflicting points for {key}.')
            item['points'] = points
        item['concepts'].update(c.strip() for c in concepts)
        item['input_rows'].append(i)

    return _summarize_items(list(unique.values()))


def _summarize_items(items):
    coverage = {}
    row_count = sum(len(item['input_rows']) for item in items)
    kinds = sorted({item['source_kind'] for item in items})
    for item in items:
        if item['concept_status'] != '可判断':
            continue
        for concept in item['concepts']:
            coverage.setdefault(concept, []).append(item)
    result = {
        'input_rows': row_count,
        'unique_questions': len(items),
        'duplicate_rows': row_count - len(items),
        'counts_by_source_kind': {kind: sum(q['source_kind'] == kind for q in items) for kind in ['真题', '练习', '原创']},
        'pending_concept_questions': sum(q['concept_status'] == '待核' for q in items),
        'untagged_judged_questions': sum(q['concept_status'] == '可判断' and not q['concepts'] for q in items),
        'observed_years': sorted({q['year'] for q in items if q['year'] is not None}),
        'known_points_total': sum(q['points'] for q in items if q['points'] is not None),
        'unknown_points_questions': sum(q['points'] is None for q in items),
        'concepts': [],
        'questions': [],
        'scope_note': 'Counts describe only the supplied set. Observed years do not imply complete papers. Concept coverage overlaps; do not add it as a total.'
    }
    for concept, members in sorted(coverage.items(), key=lambda pair: (-len(pair[1]), pair[0])):
        result['concepts'].append({'concept': concept, 'question_count': len(members),
                                   'years': sorted({q['year'] for q in members if q['year'] is not None}),
                                   'questions': [{k: q[k] for k in ['source_id', 'year', 'number']} for q in members]})
    for item in items:
        result['questions'].append({**item, 'concepts': sorted(item['concepts'])})
    if len(kinds) > 1:
        # 按来源分组时保留原行号，跨类型的同一题身份冲突已在分组前拦截。
        result['scope_note'] = ('Mixed sources. Top-level counts pool all kinds. '
                                'Use by_source_kind for exam-only statistics. ' + result['scope_note'])
        result['by_source_kind'] = {
            kind: _summarize_items([item for item in items if item['source_kind'] == kind])
            for kind in kinds
        }
    return result


def main():
    if len(sys.argv) != 2:
        raise ValueError('Usage: summarize_questions.py <input.json|->')
    raw = sys.stdin.read() if sys.argv[1] == '-' else Path(sys.argv[1]).read_text(encoding='utf-8-sig')
    result = summarize(json.loads(raw))
    if result['duplicate_rows']:
        print(f"[INFO] Merged {result['duplicate_rows']} duplicate rows by source, year and number.", file=sys.stderr)
    if 'by_source_kind' in result:
        print('[WARN] Mixed sources. For exam frequency use by_source_kind, not the pooled counts.', file=sys.stderr)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError) as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        sys.exit(1)
