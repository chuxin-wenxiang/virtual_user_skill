#!/usr/bin/env python3
"""Local time-forward ablation, separate from host responses and skill validation."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import statistics
import warnings

import attitude_baseline as ab
import authentic_user as au
import record_selection as selection

PHASES = ('train', 'development', 'holdout')
LABELS = ('promoter', 'passive', 'detractor')
MODELS = ('tags', 'trajectory', 'memory')
METHODS = LABELS + ('latest', 'mode') + MODELS
SEED = 20261215
QUESTION = ('请估计预先留出的下一条{industry}NPS记录的评价类别：推荐、观望还是不推荐；证据不足可未知。'
            '另列什么条件可能改变态度，不把条件成立当作已发生，也不把评价当作实际购买或推荐行为。')
WINDOWS = {
    'train': [(f'{year}-{month:02}-01', f'{year + (month == 10)}-{(month+2)%12+1:02}-01')
              for year in (2025, 2024) for month in (10, 7, 4, 1)],
    'development': [('2026-01-01', '2026-07-01')],
    'holdout': [('2026-07-01', '2026-10-01')],
}


def require(ok, message):
    if not ok:
        raise au.InputError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat()


def programs():
    here = Path(__file__).resolve()
    return {p.name: digest(p.read_bytes()) for p in
            (here, *(here.with_name(name+'.py') for name in
                     ('authentic_user', 'attitude_baseline', 'record_selection', 'source_registry')))}


def partition(person):
    case = digest(('v2027-history-v1|' + person).encode())
    bucket = int(case[:16], 16) % 100
    return case, ('train' if bucket < 50 else 'development' if bucket < 65 else 'holdout')


def scored(rows):
    return [r for r in rows if r['kind'] == 'survey' and r['score'] is not None]


def choose_history(records, cutoff):
    before = [r for r in records if au.date_value(r['date']) < cutoff]
    times = defaultdict(set)
    for r in scored(before):
        times[r['industry']].add(au.date_value(r['date']))
    allowed = [k for k, stamps in times.items()
               if len(stamps) >= 2 and cutoff - max(stamps) >= timedelta(days=7)]
    if not allowed:
        return None
    code = min(allowed, key=lambda k: (-len(times[k]), -max(times[k]).timestamp(), k))
    pool = [r for r in before if r['industry'] == code]
    evidence, _ = selection.select(pool, QUESTION.format(industry=au.INDUSTRIES[code]), 24, 40000)
    return code, evidence


def target(records, code, start, end):
    observations = defaultdict(set)
    for r in scored(records):
        when = au.date_value(r['date'])
        if r['industry'] == code and start <= when < end:
            observations[when].add(r['score'])
    if not observations:
        return 'no_followup', None
    first = observations[min(observations)]
    if len(first) != 1:
        return 'ambiguous_first', None
    return 'paired', next(iter(first))


def features(code, evidence, cutoff):
    base = ab.card(evidence, code)
    trail = base['trajectory']
    valid = [t['scores'][0] for t in trail if len(t['scores']) == 1]
    cats = [ab.segment(v) for v in valid]
    counts = Counter(cats)
    mode = next((c for c in reversed(cats) if counts[c] == max(counts.values())), 'unknown')
    trajectory = {'n': len(valid), 'changes': base['category_changes'],
                  'latest='+base['direction']: 1}
    for pos, name in ((-1, 'latest'), (-2, 'previous')):
        if len(trail) >= -pos and len(trail[pos]['scores']) == 1:
            trajectory[name] = trail[pos]['scores'][0]
        else:
            trajectory[name+'_unknown'] = 1
    if trail and base['latest_score'] is not None:
        trajectory['lag_days'] = (cutoff-au.date_value(base['latest_date'])).total_seconds()/86400
    if valid:
        trajectory.update(mean=statistics.mean(valid), variance=statistics.pvariance(valid))
        trajectory.update({'share='+k: counts[k]/len(valid) for k in LABELS})
    tags = Counter('tag='+tag for r in evidence for tag in r.get('tags', []))
    tags['industry='+code] = 1
    return {'industry': code, 'latest': base['direction'], 'mode': mode,
            'challenge': len(counts) > 1 or base['direction'] in LABELS[1:],
            'tags': dict(tags), 'trajectory': trajectory,
            'text': '\n'.join(r['text'] for r in evidence if r['kind'] == 'verbatim')}


def observation(records, phase, stats):
    # Train may fall back to an earlier complete quarter. No sector substitution.
    reason = 'ineligible'
    for start, end in WINDOWS[phase]:
        cutoff = au.date_value(start)
        history = choose_history(records, cutoff)
        if history is None:
            continue
        code, evidence = history
        status, value = target(records, code, cutoff, au.date_value(end))
        stats['windows_'+status] += 1
        if status == 'paired':
            stats['users_paired'] += 1
            return features(code, evidence, cutoff), value
        if reason == 'ineligible' or status == 'ambiguous_first':
            reason = status
    stats['users_'+reason] += 1
    return None


def save(path, obj):
    au.write_new(path, au.canonical(obj)+'\n')


def store_rows(root, area, phase, data):
    path = root / area / (phase+'.jsonl')
    body = ''.join(au.canonical(row)+'\n' for row in data)
    au.write_new(path, body)
    return digest(body.encode())


def read_rows(root, area, phase, expected):
    data = (root / area / (phase+'.jsonl')).read_bytes()
    require(digest(data) == expected, 'Data changed after sealing')
    result = {}
    for line in data.splitlines():
        item = json.loads(line)
        case = item.pop('case')
        require(case not in result and len(case) == 64 and
                int(case[:16], 16) % 100 in dict(train=range(50), development=range(50, 65),
                                                holdout=range(65, 100))[phase],
                'Duplicate or misplaced case')
        result[case] = item
    return result


def prepare(profiles, root, exclusions):
    blocked = set()
    for path in exclusions:
        ids = au.read_object(path).get('ids')
        require(isinstance(ids, list) and all(isinstance(i, str) and i.strip() == i for i in ids),
                'Exclusion file must contain a string ids array')
        blocked.update(ids)
    files = sorted((profiles / 'archives_v2027').glob('*.json'))
    require(files, 'Missing core archives')
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    for area in ('visible', 'targets'):
        (root / area).mkdir(mode=0o700)
    snapshot = hashlib.sha256()
    stats = {p: Counter() for p in PHASES}
    pairs = {p: [] for p in PHASES}
    found = set()
    for path in files:
        if path.stem in blocked:
            found.add(path.stem)
            continue
        case, phase = partition(path.stem)
        data, tier = au.load_archive(profiles, path.stem)
        require(tier == 'core', 'Only core profiles are eligible')
        records = au.records_from(data)
        snapshot.update((case+digest(au.canonical(records).encode())).encode())
        stats[phase]['users_total'] += 1
        pair = observation(records, phase, stats[phase])
        if pair:
            pairs[phase].append((case, *pair))
    manifest = {'schema': 'v2027-history-v1', 'programs': programs(), 'created': now(),
                'records_sha256': snapshot.hexdigest(), 'files': len(files),
                'exclusions': len(blocked), 'excluded_found': len(found),
                'excluded_sha256': digest(au.canonical(sorted(blocked)).encode()),
                'stats': stats, 'visible': {}, 'targets': {}}
    for phase, items in pairs.items():
        manifest['visible'][phase] = store_rows(root, 'visible', phase,
            ({'case': k, **x} for k, x, y in sorted(items)))
        manifest['targets'][phase] = store_rows(root, 'targets', phase,
            ({'case': k, 'score': y} for k, x, y in sorted(items)))
    save(root / 'manifest.json', manifest)
    return {'files': len(files), 'excluded_found': len(found), 'stats': stats}


def inputs(root):
    m = au.read_object(root / 'manifest.json')
    require(m['schema'] == 'v2027-history-v1' and m['programs'] == programs(),
            'Wrong experiment or code version')
    visible = {}
    seen = set()
    for p in PHASES:
        rows = read_rows(root, 'visible', p, m['visible'][p])
        require(rows and len(rows) == m['stats'][p]['users_paired'] and seen.isdisjoint(rows),
                'Empty, missing or overlapping cohorts')
        visible[p] = rows
        seen.update(rows)
    return m, visible


def labels(root, m, phase, cases):
    table = read_rows(root, 'targets', phase, m['targets'][phase])
    require(table.keys() == cases.keys() and all(type(t['score']) is int and 0 <= t['score'] <= 10
                                                for t in table.values()), 'Invalid target linkage')
    return [table[k]['score'] for k in cases]


def predict(rows, training_labels):
    import numpy as np
    import scipy
    from scipy.sparse import hstack
    import sklearn
    from sklearn.exceptions import ConvergenceWarning
    from sklearn.feature_extraction import DictVectorizer
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler
    from threadpoolctl import threadpool_limits

    require(set(training_labels) == set(LABELS), 'Need all three training classes')
    versions = {'numpy': np.__version__, 'scipy': scipy.__version__, 'sklearn': sklearn.__version__}
    train = rows['train']
    test = rows['development'] + rows['holdout']
    predictions = [{**{c: c for c in LABELS}, 'latest': r['latest'], 'mode': r['mode']} for r in test]
    matrices = []
    diagnostics = {'versions': versions, 'columns': {}, 'iterations': {}}
    with threadpool_limits(limits=1), warnings.catch_warnings():
        warnings.simplefilter('error', ConvergenceWarning)
        for model in MODELS:
            if model == 'memory':
                vector = TfidfVectorizer(analyzer='char', ngram_range=(2, 4), min_df=3, max_features=12000)
                x = vector.fit_transform(r['text'] for r in train)
                z = vector.transform(r['text'] for r in test)
            else:
                vector = DictVectorizer()
                scale = StandardScaler(with_mean=False)
                x = scale.fit_transform(vector.fit_transform(r[model] for r in train))
                z = scale.transform(vector.transform(r[model] for r in test))
            matrices.append((x, z))
            diagnostics['columns'][model] = x.shape[1]
            clf = LogisticRegression(C=1, solver='lbfgs', max_iter=2000, random_state=SEED)
            clf.fit(hstack([a for a, _ in matrices], format='csr'), training_labels)
            diagnostics['iterations'][model] = int(max(clf.n_iter_))
            guesses = clf.predict(hstack([b for _, b in matrices], format='csr'))
            for record, value in zip(predictions, guesses, strict=True):
                record[model] = str(value)
    return diagnostics, predictions


def fit(root):
    m, visible = inputs(root)
    y = [ab.segment(s) for s in labels(root, m, 'train', visible['train'])]
    diagnostics, pred = predict({p: list(c.values()) for p, c in visible.items()}, y)
    (root / 'predictions').mkdir(mode=0o700)
    seal = {'manifest': digest(au.canonical(m).encode()), 'diagnostics': diagnostics, 'sha256': {}}
    start = 0
    for phase in PHASES[1:]:
        stop = start + len(visible[phase])
        seal['sha256'][phase] = store_rows(root, 'predictions', phase,
            ({'case': k, **p} for k, p in zip(visible[phase], pred[start:stop], strict=True)))
        start = stop
    seal['sealed_at'] = now()
    save(root / 'prediction-seal.json', seal)
    return seal


def summarize(truth, guesses):
    recall = {}
    n = len(truth)
    for label in LABELS:
        total = truth.count(label)
        correct = sum(g == t == label for g, t in zip(guesses, truth, strict=True))
        recall[label] = correct/total if total else None
    hits = sum(t == g for t, g in zip(truth, guesses, strict=True))
    return {'hits': hits, 'accuracy': hits/n, 'coverage': 1 - guesses.count('unknown')/n,
            'predicted': dict(Counter(guesses)), 'recall': recall,
            'balanced': None if None in recall.values() else statistics.mean(recall.values())}


def paired(truth, predictions):
    import numpy as np
    # For paired accuracy, the {-1, 0, 1} histogram is sufficient for user bootstrap.
    # Keep the same user draws across methods, in memory-bounded blocks.
    correct = np.array([[r[k] == t for k in METHODS] for r, t in zip(predictions, truth, strict=True)], dtype=int)
    delta = correct[:, -1:] - correct[:, :-1]
    generator = np.random.default_rng(SEED)
    draws = np.concatenate([delta[generator.integers(0, len(truth), size=(100, len(truth)))].mean(axis=1)
                            for _ in range(50)])
    intervals = np.percentile(draws, [2.5, 97.5], axis=0)
    return {method: {'win': int(sum(col > 0)), 'loss': int(sum(col < 0)), 'tie': int(sum(col == 0)),
                     'delta_pp': float(col.mean()*100), 'ci95_pp': (intervals[:, i]*100).tolist()}
            for i, (method, col) in enumerate(zip(METHODS[:-1], delta.T, strict=True))}


def panel(rows):
    if not rows:
        return {'n': 0}
    truth = [ab.segment(s) for _, s, _ in rows]
    predictions = [p for _, _, p in rows]
    return {'n': len(rows), 'actual': dict(Counter(truth)),
            'methods': {k: summarize(truth, [p[k] for p in predictions]) for k in METHODS},
            'memory_minus': paired(truth, predictions)}


def evaluate(rows):
    predicates = {'all': lambda r, s: True, 'nonzero': lambda r, s: s != 0,
                  'challenge': lambda r, s: r['challenge'],
                  'stable': lambda r, s: r['latest'] == ab.segment(s),
                  'changed': lambda r, s: r['latest'] in LABELS and r['latest'] != ab.segment(s),
                  'latest_unknown': lambda r, s: r['latest'] == 'unknown'}
    panels = {name: panel([row for row in rows if check(*row[:2])]) for name, check in predicates.items()}
    main = panels['all']
    methods = main['methods']
    comparisons = main['memory_minus']
    signal = (comparisons['tags']['delta_pp'] >= 10 and methods['memory']['balanced'] is not None
              and all(comparisons[k]['ci95_pp'][0] > 0 and
                      methods['memory']['balanced'] >= methods[k]['balanced']
                      for k in ('tags', 'latest', 'promoter')))
    return {'panels': panels, 'meets_offline_threshold': signal}


def score(root):
    m, visible = inputs(root)
    seal = au.read_object(root / 'prediction-seal.json')
    require(seal['manifest'] == digest(au.canonical(m).encode()), 'Input manifest changed')
    preds = {}
    for phase in PHASES[1:]:
        pred = read_rows(root, 'predictions', phase, seal['sha256'][phase])
        require(pred.keys() == visible[phase].keys() and
                all(set(p) == set(METHODS) and set(p.values()) <= {*LABELS, 'unknown'} for p in pred.values()),
                'Invalid or missing predictions')
        preds[phase] = pred
    # Both prediction files must verify before either label set is opened.
    report = {'seal': digest(au.canonical(seal).encode()), 'scored_at': now(), 'stats': m['stats'],
              'unit': 'one user', 'scope': 'offline information test only', 'bootstrap_draws': 5000}
    for phase in PHASES[1:]:
        cases = visible[phase]
        scores = labels(root, m, phase, cases)
        rows = [(cases[k], s, preds[phase][k]) for k, s in zip(cases, scores, strict=True)]
        report[phase] = evaluate(rows)
    save(root / 'report.json', report)
    return {p: report[p]['meets_offline_threshold'] for p in PHASES[1:]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    for action in ('prepare', 'fit', 'score'):
        cmd = sub.add_parser(action)
        cmd.add_argument('--trial', required=True, type=Path)
        if action == 'prepare':
            cmd.add_argument('--profiles-dir', required=True)
            cmd.add_argument('--exclude-file', type=Path, action='append', required=True)
    args = parser.parse_args()
    try:
        if args.action == 'prepare':
            result = prepare(au.resolve_root(args.profiles_dir), args.trial, args.exclude_file)
        else:
            result = (fit if args.action == 'fit' else score)(args.trial)
    except ImportError:
        parser.error('Offline analysis requires numpy, scipy, scikit-learn and threadpoolctl')
    except (au.InputError, OSError, ValueError, Warning) as exc:
        parser.error('Stopped without fallback. Check private input, code, seal and destination ('+
                     type(exc).__name__+')')
    print(au.canonical(result))


if __name__ == '__main__':
    main()
