import copy
from pathlib import Path
import sys
import unittest
from tempfile import TemporaryDirectory

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import authentic_user as au
import focus_challenge as fc
import focus_prompt as fp
import decision_protocol as dp
import validation_workflow as vw


class Focus(unittest.TestCase):
    def test_same_records_except_private_quote_and_no_other_case_visible(self):
        tasks=fc.build()
        self.assertEqual(len(tasks),16)
        for j in tasks:
            others=[q for q in tasks if q['case']==j['case'] and q['arm']!=j['arm']]
            self.assertEqual(len(others),1)
            self.assertEqual(others[0]['bundle'],j['bundle'])
            self.assertNotEqual(others[0]['prompt'],j['prompt'])
            self.assertEqual(j['arm']=='focus',j['prompt'].startswith(fp.INSTRUCTIONS))
            other=next(t for t in tasks if t['pair']==j['pair'] and t['case']!=j['case'])
            survey=lambda a:[r for r in a['bundle']['evidence'] if r['kind']=='survey']
            self.assertEqual(survey(other),survey(j))
            quote=fc.sr.lookup(other['bundle']['evidence'])[other['ref']]['value']
            self.assertNotIn(quote,j['prompt'])
            self.assertNotIn(j['required'][0],j['prompt'])

    def test_nonspecific_answer_missing_source_and_swapped_person_fail(self):
        tasks=fc.build()
        for entry in tasks:
            book=fc.sr.lookup(entry['bundle']['evidence'])
            fact=book[entry['ref']]['value']
            wire=dp.empty()
            wire['hypotheses']=[{'text':fact,'confidence':'low','source_refs':[entry['ref']]}]
            result=fc.checks(entry,wire)
            self.assertTrue(result['both_concepts'])
            self.assertTrue(result['pass'])
            item=wire['hypotheses'][0]
            item['text']='我可能在意服务。'
            self.assertFalse(fc.checks(entry,wire)['pass'])
            item['text']=fact
            item['source_refs']=['F001']
            self.assertFalse(fc.checks(entry,wire)['pass'])
            twin=next(t for t in tasks if t['pair']==entry['pair'] and t['case']!=entry['case'])
            item['source_refs']=[entry['ref']]
            item['text']=fact+fc.sr.lookup(twin['bundle']['evidence'])[twin['ref']]['value']
            self.assertTrue(fc.checks(entry,wire)['partner_intrusion'])
            self.assertFalse(fc.checks(entry,wire)['pass'])

    def test_complete_grid_is_required_for_scoring(self):
        with TemporaryDirectory() as tmp:
            d=Path(tmp)/'contrast'
            fc.prepare(d)
            with self.assertRaises(au.InputError):
                fc.score(d)
            for i,task in enumerate(fc.build(),1):
                wire=dp.empty()
                wire['unknowns']=['no_clear_priority']
                vw.save(d/f'A{i:03d}.json',wire)
            result=fc.score(d)
            self.assertEqual(result['base']['pass'],0)
            self.assertEqual(result['paired'],{'tie':8})

    def test_focus_never_uses_holdout_or_accepts_modified_bundle(self):
        b=fc.build()[0]['bundle']
        fake=copy.deepcopy(b)
        fake['evidence'][0]['score']=10
        with self.assertRaises(au.InputError):
            fp.render(fake)
        fake['bundle_sha256']=au.bundle_digest(fake)
        with self.assertRaises(au.InputError):
            fp.render(fake)


if __name__=='__main__':
    unittest.main()
