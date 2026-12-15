import importlib.util
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import authentic_user as au
import history_backtest as ht


def survey(when, value, industry='train', tags=()):
    return dict(industry=industry, date=when, score=value, tags=list(tags))


def archive(history, quotes=()):
    return dict(L2_attitude=dict(nps_history=history, verbatims=list(quotes)))


def observe(history, quotes=(), phase='holdout'):
    return ht.observation(au.records_from(archive(history, quotes)), phase, ht.Counter())


HISTORY = [survey('2026-01-01', 10), survey('2026-06-24', 0)]
TARGET = survey('2026-07-01', 8)


class History(unittest.TestCase):
    def test_industry_and_target_order_without_future_substitution(self):
        air = [survey(r['date'], 7, 'airplane') for r in HISTORY]
        self.assertIsNone(observe(HISTORY + air + [TARGET]))  # lexical tie, no airplane response
        self.assertIsNone(observe(HISTORY + [TARGET, survey(TARGET['date'], 10),
                                             survey('2026-07-02', 0)]))
        x, result = observe(HISTORY + [survey('2026-07-02', 10), TARGET, TARGET])
        self.assertEqual((result, x['latest'], x['mode']), (8, 'detractor', 'detractor'))
        self.assertEqual(x['trajectory']['latest'], 0)
        self.assertTrue(x['challenge'])

    def test_cutoff_and_gap(self):
        self.assertIsNone(observe(HISTORY + [survey('2026-06-25', 10), TARGET]))
        self.assertIsNone(observe(HISTORY + [survey('2026-09-30T16:00:00Z', 10)]))
        self.assertIsNone(observe([HISTORY[1], HISTORY[1], TARGET]))
        a = observe(HISTORY + [TARGET])[0]
        b, target = observe(HISTORY + [survey('2026-06-30T16:00:00Z', 0, tags=['leak'])],
                            [dict(TARGET, text='secret')])
        self.assertEqual((a, 0), (b, target))
        self.assertNotIn('date', au.canonical(a))

    def test_ambiguous_and_duplicate_history(self):
        conflict = [survey('2026-06-24', 9), survey('2026-06-24', 0, tags=['other'])]
        x = observe(HISTORY + conflict + [TARGET])[0]
        self.assertEqual((x['latest'], x['mode'], x['trajectory']['mean']), ('unknown', 'promoter', 10))
        self.assertNotIn('latest', x['trajectory'])
        self.assertEqual(x['trajectory']['changes'], 0)
        self.assertEqual(observe(HISTORY + conflict[1:] + [TARGET])[0]['trajectory']['n'], 2)

    def test_training_uses_latest_unambiguous_window(self):
        train = [survey(d, n) for d, n in [('2023-01-01', 8), ('2023-10-01', 7),
                 ('2024-04-01', 0), ('2025-07-01', 8), ('2025-10-01', 9), ('2025-10-01', 10)]]
        x, y = observe(train, phase='train')
        self.assertEqual((y, x['trajectory']['latest']), (8, 0))

    def test_abstention_in_denominator_and_no_fake_balance(self):
        r = ht.summarize(['promoter', 'passive'], ['unknown', 'passive'])
        self.assertEqual((r['accuracy'], r['coverage'], r['balanced']), (.5, .5, None))

    @unittest.skipUnless(all(importlib.util.find_spec(k) for k in ('sklearn', 'numpy', 'scipy', 'threadpoolctl')),
                         'optional offline analysis libraries')
    def test_phase_boundary_seals_and_non_overwrite(self):
        with TemporaryDirectory() as d:
            tmp = Path(d)
            store = tmp/'archives_v2027'
            store.mkdir()
            trial = tmp/'trial'
            counts = ht.Counter()
            for i in range(400):
                name = 'example'+str(i)
                phase = ht.partition(name)[1]
                if counts[phase] == 9:
                    continue
                first = ht.WINDOWS[phase][0][0]
                val = (9, 7, 0)[counts[phase] % 3]
                counts[phase] += 1
                rows = [survey('2023-02-02', val), survey('2023-03-01', val), survey(first, val)]
                text = '可见内容' if phase == 'train' else '不准拟合保留词表'
                data = archive(rows, [dict(rows[0], text=text)])
                ht.save(store/(name+'.json'), dict(data, buyer_id=name))
            ht.save(tmp/'excluded.json', {'ids': ['example0']})
            stats = ht.prepare(tmp, trial, [tmp/'excluded.json'])
            self.assertEqual(stats['excluded_found'], 1)
            locked = [trial/'targets'/(p+'.jsonl') for p in ht.PHASES[1:]]
            parked = [p.rename(p.with_suffix('.locked')) for p in locked]
            seal = ht.fit(trial)
            self.assertEqual(seal['diagnostics']['columns']['memory'], 6)
            for p, q in zip(parked, locked):
                p.rename(q)
            pred = trial/'predictions'/'holdout.jsonl'
            original = pred.read_bytes()
            pred.write_bytes(original + b'\n')
            with patch.object(ht, 'labels', side_effect=AssertionError('premature disclosure')):
                with self.assertRaises(au.InputError):
                    ht.score(trial)
            pred.write_bytes(original)
            result = ht.score(trial)
            self.assertFalse(result['holdout'])
            report = au.read_object(trial/'report.json')['holdout']['panels']['all']
            self.assertEqual(report['memory_minus']['latest']['ci95_pp'], [0, 0])
            self.assertEqual(report['memory_minus']['tags']['win'], report['n'] - max(report['actual'].values()))
            with self.assertRaises(au.InputError):
                ht.score(trial)
            with self.assertRaises(FileExistsError):
                ht.prepare(tmp, trial, [tmp/'excluded.json'])

    def test_reject_duplicate_or_wrong_partition(self):
        with TemporaryDirectory() as d:
            tmp = Path(d)
            case, phase = ht.partition('example')
            for p, n in ((phase, 2), (next(a for a in ht.PHASES if a != phase), 1)):
                sha = ht.store_rows(tmp, 'visible', p, [{'case': case}]*n)
                with self.assertRaises(au.InputError):
                    ht.read_rows(tmp, 'visible', p, sha)


if __name__ == '__main__':
    unittest.main()
