import importlib.util
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import topic_backtest as tb
import authentic_user as au


def quote(text, when='2024-01-01', industry='rental'):
    return {'text':text, 'date':when, 'industry':industry}


def records(quotes, surveys=()):
    return au.records_from({'synthetic': True, 'L2_attitude':{'verbatims':quotes,'nps_history':list(surveys)}})


class TopicTests(unittest.TestCase):
    def test_future_unrecognized_does_not_change_choice_or_skip_forward(self):
        first=quote('服务很快')
        history=records([first])
        all_rows=records([first,quote('普通', '2025-01-01'),quote('网络','2025-01-03')])
        plan=tb.forecast(history)
        self.assertEqual(plan,tb.forecast(all_rows))
        self.assertEqual(plan['quotes'],'service')
        self.assertIsNone(plan['tags'])
        self.assertEqual(tb.outcome(all_rows,'rental')['topics'],[])

    def test_different_industry_excluded_and_same_time_merged(self):
        rows=records([quote('收费'),quote('卫生','2024-01-01','train'),quote('价格','2024-02-01'),
                      quote('信号','2025-07-01','train')])
        self.assertEqual(tb.forecast(rows)['sector'],'rental')
        self.assertIsNone(tb.outcome(rows,'rental'))
        q=[quote('押金'),quote('押金押金'),quote('退票','2025-04-01'),quote('客服','2025-04-01')]
        self.assertEqual(tb.forecast(records(q))['quote_signal']['count'],{'deposit':1})
        self.assertEqual(tb.outcome(records(q),'rental')['topics'],['refund','service'])

    def test_timing_template_and_ties(self):
        self.assertIsNone(tb.forecast(records([quote('价格','2024-12-26')])))
        self.assertEqual(tb.forecast(records([quote('价格','2024-12-25')]))['combined'],'price')
        self.assertTrue(tb.duplicate('这是重复的反馈内容','这是，重复的反馈内容。'))
        self.assertFalse(tb.duplicate('车','票'))
        headings = ['评价内容', '取还便捷性', '商家服务', '性价比']
        template = ' '.join(label + '：' for label in headings)
        self.assertIsNone(tb.forecast(records([quote(template)]))['combined'])
        self.assertEqual(tb.forecast(records([quote(template+'押金')]))['combined'],'deposit')
        row=tb.forecast(records([quote('押金')],[dict(quote('unused','2024-03-01'),tags=['退款'])]))
        self.assertEqual((row['tags'],row['quotes'],row['combined']),('refund','deposit','refund'))

    def test_permutations_never_cross_sectors_or_use_self(self):
        entries={str(i):{'sector':s} for i,s in enumerate('aabbbbc')}
        other=tb.permute(entries)
        self.assertIsNone(other['6'])
        self.assertEqual(other,tb.permute(dict(reversed(list(entries.items())))))
        self.assertEqual(set(other.values())-{None},set(entries)-{'6'})
        for a,b in other.items():
            if b is not None:
                self.assertNotEqual(a,b)
                self.assertEqual(entries[a],entries[b])

    @unittest.skipUnless(importlib.util.find_spec('numpy'),'optional bootstrap')
    def test_denominator_includes_unknown_and_unrecognized(self):
        v={k:tb.forecast(records([quote(q)])) for k,q in [('a','价格'),('b','客服'),('c','押金')]}
        results=tb.summarize(v,{'a':{'topics':['price'],'repeat':False},'b':{'topics':[],'repeat':True}})
        self.assertEqual(results['no_followup'],1)
        panel=results['panels']['all']
        self.assertEqual(panel['methods']['combined']['full'],.5)
        self.assertIsNone(panel['methods']['tags']['given_choice'])
        self.assertEqual(panel['methods']['permuted']['hits'],0)
        self.assertEqual(panel['combined_minus']['tags']['delta_pp'],50)
        self.assertEqual(results['panels']['common']['n'],0)


if __name__=='__main__':
    unittest.main()
