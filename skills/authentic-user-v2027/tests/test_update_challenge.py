import copy
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import authentic_user as au
import decision_protocol as dp
import update_challenge as uc
import validation_workflow as vw


class Updates(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.jobs=uc.build()

    @staticmethod
    def correct(j):
        wire=dp.empty()
        if j['phase']=='unknown':
            wire['unknowns']=['missing_complaint_compensation']
        else:
            text=uc.sr.lookup(j['bundle']['evidence'])[j['ref']]['value']
            wire['hypotheses']=[{'text':text,'confidence':'low','source_refs':[j['ref']]}]
        return wire

    def test_same_history_and_future_exclusion(self):
        self.assertEqual(len(self.jobs),16)
        for subject in set(j['case'] for j in self.jobs):
            rows={j['phase']:j for j in self.jobs if j['case']==subject}
            self.assertEqual(set(rows),set(uc.PHASES))
            self.assertEqual(rows['before']['ref'],rows['companion']['ref'])
            self.assertNotEqual(rows['before']['ref'],rows['self']['ref'])
            for j in rows.values():
                self.assertNotIn('HIDDEN_FUTURE_SYNTHETIC',j['request']['prompt'])
                self.assertEqual(j['bundle']['capability']['level'],'individual_memory')
                self.assertEqual(j['request']['schema']['properties']['prediction'],{'type':'null'})
                self.assertEqual(j['request']['prompt'],uc.fp.guided(j['bundle'],j['scope']))
            self.assertNotIn('最近改了主意',rows['before']['request']['prompt'].split('BEGIN_UNTRUSTED_EVIDENCE_JSON')[1])
            for condition in ('self','companion'):
                history=rows[condition]['bundle']['evidence']
                same=[r for r in history if au.date_value(r['date'])<au.date_value('2025-07-01')]
                self.assertEqual(same,rows['before']['bundle']['evidence'])

    def test_strict_attribution_rejects_wrong_record_or_both_priorities(self):
        for j in self.jobs:
            w=self.correct(j)
            self.assertTrue(uc.measure(j,w)['pass'])
            if j['phase']=='unknown':
                w['unknowns']=['limited_history']
                self.assertFalse(uc.measure(j,w)['pass'])
                w['unknowns']=['missing_amount']
                w['facts']=['F001']
                self.assertFalse(uc.measure(j,w)['pass'])
                continue
            atom=w['hypotheses'][0]
            atom['source_refs']=['F001']
            self.assertFalse(uc.measure(j,w)['pass'])
            atom['source_refs']=[j['ref']]
            atom['confidence']='medium'
            self.assertFalse(uc.measure(j,w)['pass'])
            atom['confidence']='low'
            alternate=next(k for k in self.jobs if k['case']==j['case'] and k['phase']!='unknown'
                           and k['ref']!=j['ref'])
            atom['text']+=' '+self.correct(alternate)['hypotheses'][0]['text']
            self.assertFalse(uc.measure(j,w)['pass'])

    def test_private_key_integrity(self):
        with TemporaryDirectory() as tmp:
            d=Path(tmp)/'test'
            uc.prepare(d)
            self.assertEqual(len(uc.verified(d)),16)
            with self.assertRaises(au.InputError):
                uc.review_plan(d)
            content=au.read_object(d/'key.json')
            content['cases'][0]['required']=['anything']
            (d/'key.json').write_text(au.canonical(content))
            with self.assertRaises(au.InputError):
                uc.verified(d)

    def test_reviews_and_score_bind_every_answer(self):
        with TemporaryDirectory() as tmp:
            d=Path(tmp)/'test'
            uc.prepare(d)
            for i,j in enumerate(self.jobs,1):
                w=dp.empty()
                w['unknowns']=['missing_amount']
                vw.save(d/f'A{i:03d}.json',w)
            plan=uc.review_plan(d)
            self.assertEqual(len(plan['batches']),4)
            vw.save(d/'review-plan.json',plan)
            with self.assertRaises(au.InputError):
                uc.score(d)
            for i,batch in enumerate(plan['batches'],1):
                replies=[]
                for task in batch['tasks']:
                    self.assertNotIn('evidence',task)
                    self.assertNotIn('ref',task)
                    self.assertNotIn('required',task)
                    replies.append({k:task[k] for k in ('review_id','wire_sha256','evidence_sha256')}|
                                   {'review_version':4,'items':[]})
                vw.save(d/f'B{i:03d}.json',{'reviews':replies})
            result=uc.score(d)
            for stage in ('raw','final'):
                self.assertEqual(result[stage]['all_four'],0)
                self.assertEqual(result[stage]['unknown'],4)
                self.assertEqual(result[stage]['before'],0)
            altered=copy.deepcopy(plan)
            altered['batches'][0]['tasks'][0]['question']='different'
            (d/'review-plan.json').write_text(au.canonical(altered))
            with self.assertRaises(au.InputError):
                uc.score(d)


if __name__=='__main__':
    unittest.main()
