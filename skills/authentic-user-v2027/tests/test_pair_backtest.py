from pathlib import Path
import sys
import unittest
import importlib.util
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import pair_backtest as pb
import pair_controls as pc


def person(past, future, tag='规则', pool='core', sector='train', quarter=1):
    return {'pool':pool,'history':{'quotes':[past],'tags':[tag] if tag else [],'industry':sector},
            'outcome':{'target':[future],'quarter':quarter}}


class PairTests(unittest.TestCase):
    def test_sensitivity_strips_prompts_and_holds_tag_stream_fixed(self):
        item=person('非常满意 XYZ 价格：９０元，客服回复很快，时间合适。',
                    '特别好，取还车方便便宜，手续非常简单。')
        changed=pc.modified(item,limit=True)
        self.assertEqual(changed['history']['tags'],['规则'])
        self.assertEqual(len(changed['history']['quotes'][0]),10)
        self.assertEqual(len(changed['outcome']['target'][0]),10)
        self.assertNotIn('非常',changed['history']['quotes'][0])
        self.assertEqual(pc.overlap(set(),set()),0)

    @unittest.skipUnless(importlib.util.find_spec('numpy'),'optional permutation analysis')
    def test_pairing_resamples_respect_sectors(self):
        import numpy as np
        x,y=np.eye(2,768)
        vectors={'A':x,'B':y,'规则':x}
        cases={str(i):person(k,k,sector='rental' if i>=2 else 'train')
               for i,k in enumerate(('A','B','A','B'))}
        desc={k:pb.describe(v,vectors) for k,v in cases.items()}
        test=pc.reshuffle(desc,cases)
        self.assertEqual(test['blocks'],2)
        self.assertEqual(test['combined_minus_tags_pp']['pairing_percentile_range'],[50,50])
        self.assertEqual(test['metrics']['combined']['mean'],100)

    def test_first_future_and_no_cross_sector_or_backwards_leak(self):
        data=[{'date':d,'text':s,'industry':code} for d,s,code in
              [('2025-12-25','历史','train'),('2026-02-15','后续','train'),
               ('2026-01-02','其他行业','rental'),('2026-09-30','后续二','train')]]
        rows=pb.au.records_from({'synthetic': True, 'L2_attitude':{'verbatims':data}})
        self.assertEqual(pb.history(rows)['quotes'],['历史'])
        self.assertEqual(pb.future(rows,'train'),{'quarter':1,'target':['后续']})
        self.assertIsNone(pb.history(rows[1:]))
        self.assertIsNone(pb.future(rows,'airplane'))

    def test_pairing_does_not_depend_on_outcome_text(self):
        cases={str(i):person('a',str(i),pool='extended' if i>=5 else 'core',
                             quarter=1 if i<3 else 3,sector='rental' if i>=8 else 'train') for i in range(11)}
        pairs=pb.assignments(cases)
        self.assertEqual(len(pairs),4)
        self.assertEqual(len(set(i for p in pairs for i in p)),8)
        for a,b in pairs:
            for key in ('pool',):
                self.assertEqual(cases[a][key],cases[b][key])
            self.assertEqual(cases[a]['history']['industry'],cases[b]['history']['industry'])
            self.assertEqual(cases[a]['outcome']['quarter'],cases[b]['outcome']['quarter'])
        for case in cases.values():
            case['outcome']['target']=['changed']
        self.assertEqual(pairs,pb.assignments(cases))

    @unittest.skipUnless(importlib.util.find_spec('numpy'),'optional vector comparison')
    def test_pair_scoring_ties_swaps_and_no_history_leak(self):
        import numpy as np
        x,y=np.eye(2,768)
        vectors={'早和晚':x,'价格高':y,'不准时':x,'很贵的':y,'规则':x}
        a=pb.describe(person('早和晚','不准时'),vectors)
        b=pb.describe(person('价格高','很贵的'),vectors)
        row=pb.match(a,b)
        self.assertEqual(row['combined'],1)
        self.assertEqual(row['tags'],.5)
        self.assertEqual(row['length'],.5)
        self.assertTrue(row['novel'])
        self.assertEqual(pb.match(a,a)['quotes'],.5)
        self.assertEqual(pb.match(a,b),pb.match(b,a))
        a['vec']['target'],b['vec']['target']=b['vec']['target'],a['vec']['target']
        swapped=pb.match(a,b)
        self.assertEqual(swapped['combined'],0)
        report=pb.panel([row,swapped])
        self.assertEqual(report['methods']['combined']['rate_pct'],50)
        self.assertEqual(report['combined_minus']['tags']['pp'],0)
        self.assertEqual(report['methods']['tags']['ci95_pct'],[50,50])

    @unittest.skipUnless(importlib.util.find_spec('numpy'),'optional vector comparison')
    def test_empty_and_duplicate_controls(self):
        import numpy as np
        vectors={'真实反馈':np.ones(768),'另一反馈':-np.ones(768)}
        a=pb.describe(person('真实反馈','真实反馈',tag=None),vectors)
        b=pb.describe(person('另一反馈','',tag=None),vectors)
        result=pb.match(a,b)
        self.assertFalse(result['novel'])
        self.assertFalse(result['text_present'])
        self.assertFalse(result['tags_present'])
        self.assertEqual(result['tags'],.5)


if __name__=='__main__':
    unittest.main()
