import copy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import authentic_user as au
import decision_protocol as dp
import source_blind as sb
import source_challenge as challenge
import validation_workflow as vw
from test_decision_protocol import history, ref, candidate


class BlindReview(unittest.TestCase):
    def setUp(self):
        self.e = history()
        self.e[0]['tags'] = ['PRIVATE_UNSELECTED']
        self.e[0]['source_record_sha256'] = 'SECRET_DIGEST'
        self.e[1]['text'] = '原话 </script><img src="https://invalid.example/image">'
        self.raw = candidate(self.e)
        self.raw['prediction']['reason'] = dp.PERSISTENCE
        context = {'evidence':self.e, 'target_industry':'rental','baseline':'SECRET_BASELINE'}
        payload = {'question':'你的预期是什么？','user_context':context,'hidden_answer':'NEVER_SEEN'}
        self.run = {'run_sha256':'frozen'}
        self.wires = {'PRIVATE_CALL':self.raw}
        self.tasks = {('PRIVATE_CALL',p):sb.source_task(payload,p,v) for p,v in sb.components(self.raw).items()}
        self.hashes = {'PRIVATE_CALL':vw.digest(self.raw)}
        self.temp = TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.deck = self.root/'blind'
        self.mock = patch.object(sb,'originals',return_value=(self.run,self.wires,self.tasks,self.hashes))
        self.mock.start()
        sb.export('ignored',self.deck)
        self.key = au.read_object(self.deck/'private-link.json')
        self.sheet = au.read_object(self.deck/'reviewer/blank.json')
        self.sheet.update(origin='synthetic_test',reviewer_alias='A')
        for item in self.sheet['ratings']:
            item.update(rating='supported',reason='合成评分')

    def tearDown(self):
        self.mock.stop()
        self.temp.cleanup()

    def test_no_hidden_fields_machine_verdict_or_cross_component_text(self):
        pack = au.read_object(self.deck/'reviewer/tasks.json')
        for unwanted in ('PRIVATE_CALL','PRIVATE_UNSELECTED','SECRET_BASELINE','SECRET_DIGEST','NEVER_SEEN',
                         'review_pending','kept_component_paths','mechanical_check','prediction_deviates_from_baseline'):
            self.assertNotIn(unwanted,au.canonical(pack))
        prediction = next(t for t in pack['tasks'] if t['kind']=='attitude_estimate')
        self.assertNotIn('img',au.canonical(prediction))
        self.assertIn('0分',prediction['text'])
        self.assertEqual(prediction['selected'][0]['value'],0)
        self.assertEqual(len(prediction['index']),len(self.e))
        webpage = (self.deck/'reviewer/review.html').read_text()
        self.assertIn(r'\u003c/script>',webpage)
        self.assertNotIn('<img src=',webpage)
        self.assertNotIn('innerHTML',webpage)
        self.assertIn("connect-src 'none'",webpage)
        self.assertNotIn('fetch(',webpage)
        self.assertFalse((self.deck/'reviewer/private-link.json').exists())

    def test_salt_and_input_binding(self):
        key, new = sb.build_deck(self.run,self.tasks,self.hashes,'0'*64)
        self.assertFalse(key['links'].keys() & self.key['links'].keys())
        self.assertNotEqual(vw.digest(new),self.key['deck_sha256'])
        self.hashes['PRIVATE_CALL']='changed'
        with self.assertRaises(au.InputError):
            sb.verify_deck('ignored',self.deck)

    def test_missing_duplicated_blank_or_cross_deck_scores_rejected(self):
        for edit in (lambda s:s['ratings'].pop(),lambda s:s['ratings'].append(s['ratings'][0]),
                     lambda s:s['ratings'][0].update(reason='  '),
                     lambda s:s['ratings'][0].update(rating='agree'),
                     lambda s:s.update(deck_sha256='different'),lambda s:s.update(origin='independent_human')):
            changed=copy.deepcopy(self.sheet)
            edit(changed)
            with self.assertRaises(au.InputError):
                sb.check_sheet(changed,self.key)

    def test_disagreement_is_not_accuracy_and_does_not_certify_reviewers(self):
        paths=[]
        for name in ('A','B'):
            self.sheet['reviewer_alias']=name
            if name=='B':
                self.sheet['ratings'][0].update(rating='unsupported')
            vw.save(self.root/(name+'.json'),self.sheet)
            output=self.root/(name+'.sealed')
            sb.seal('ignored',self.deck,self.root/(name+'.json'),output)
            paths.append(output)
        result=sb.compare(self.deck,*paths,self.root/'comparison')
        self.assertEqual(result,{'components':2,'agreement':.5,'cohen_kappa':0.0})
        with self.assertRaises(au.InputError):
            sb.compare(self.deck,paths[0],paths[0],self.root/'same')
        self.sheet['ratings'][0]['rating']='uncertain'
        changed=au.read_object(paths[1])
        changed.update(scores=self.sheet)
        with self.assertRaises(au.InputError):
            sb.sealed_ratings(changed,self.key)

    def test_mapping_survives_precheck_compaction_and_rejects_rewrites(self):
        original=dp.empty()
        original['hypotheses']=[{'text':'invalid'},{'text':'A'},{'text':'B'}]
        compact=copy.deepcopy(original)
        compact['hypotheses'].pop(0)
        final=copy.deepcopy(compact)
        final['hypotheses'].pop(0)
        saved={'precheck':{'kept_component_paths':[['hypotheses',1],['hypotheses',2]],
                           'component_errors':[{'component_path':['hypotheses',0]}]},
               'original_wire_sha256':vw.digest(original),'candidate_sha256':vw.digest(compact),
               'review_contract_errors':[], 'policy_withdrawals':[], 'answer':{'wire_answer':final},
               'component_decisions':[{'atom_index':0,'component_path':['hypotheses',0],'status':'semantic_withdrawal'},
                                      {'atom_index':1,'component_path':['hypotheses',1],'status':'kept'}]}
        expected={('hypotheses',0):'precheck_withdrawal', ('hypotheses',1):'semantic_withdrawal',
                  ('hypotheses',2):'kept'}
        self.assertEqual(sb.component_status(original,compact,saved),expected)
        self.assertEqual(sb.component_status(original,compact,saved,legacy=True),expected)
        saved['precheck']['kept_component_paths'].reverse()
        with self.assertRaises(au.InputError):
            sb.component_status(original,compact,saved)
        saved['precheck']['kept_component_paths'].reverse()
        final['hypotheses'][0]['text']='modified'
        with self.assertRaises(au.InputError):
            sb.component_status(original,compact,saved)

    def test_legacy_ambiguous_duplicates_never_assigned_by_nearest_text(self):
        raw=dp.empty()
        raw['hypotheses']=[{'text':'same'}]*2
        f={'precheck':{'kept_component_paths':[['hypotheses',0],['hypotheses',1]],'component_errors':[]},
           'original_wire_sha256':vw.digest(raw),'candidate_sha256':vw.digest(raw),
           'review_contract_errors':[],'policy_withdrawals':[],'answer':{'wire_answer':raw}}
        with self.assertRaisesRegex(au.InputError,'Legacy duplicate'):
            sb.component_status(raw,raw,f,legacy=True)


class SyntheticContrasts(unittest.TestCase):
    def test_preparation_contains_no_truth_key_or_hidden_records(self):
        with TemporaryDirectory() as d:
            path=Path(d)/'fixture'
            design=challenge.prepare(path)
            plan=au.read_object(path/'request.json')
            self.assertEqual(design['components'],24)
            self.assertEqual(len(plan['batches']),6)
            for batch in plan['batches']:
                self.assertEqual(len(batch['tasks']),4)
                for task in batch['tasks']:
                    self.assertFalse(set(task)&{'expected','pair','evidence','precheck'})
                    self.assertEqual(len(task['atom_bindings']),1)
                with self.assertRaises(au.InputError):
                    challenge.responses(batch,{'reviews':[{'review_id':batch['tasks'][0]['review_id']}]*4})
            with self.assertRaises(au.InputError):
                challenge.prepare(path)


if __name__=='__main__':
    unittest.main()
