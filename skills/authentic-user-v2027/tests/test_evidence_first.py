"""Synthetic checks only. No model, credentials or real profiles."""
import copy
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import authentic_user as au
import attitude_baseline as ab
import decision_protocol as dp
import decision_review as dr
import focus_prompt as fp
import freeze_plan
import interview as it
import interview_brief as ib
import plan_review as pr
import source_registry as sr
import trial_diagnostics as td
import validation_workflow as vw
import test_decision_protocol as fixture


class EvidenceFirst(unittest.TestCase):
    def setUp(self):
        self.history=fixture.history()
        self.w=fixture.candidate(self.history)
        self.bundle=au.prepare(ROOT/'examples/profiles','demo-rich','酒店退改和价格透明，你更在意什么？',
                               cutoff='2026-01-01',industry='domestic_hotel')
        self.answer=au.read_object(ROOT/'examples/answer-decision-demo.json')

    def check(self,scope,level='individual_memory',wire=None):
        return dp.precheck(self.history,self.w if wire is None else wire,level,'rental',scope=scope)

    def test_exposure_and_scope(self):
        for scope in fp.SCOPES:
            files=it.initial(self.bundle,scope)
            prompt=files['prompt.txt']
            spec=dp.generation_schema(scope,'individual_memory')
            self.assertEqual(files['run.json']['schema_sha256'],vw.digest(spec))
            self.assertNotIn('独立脚本基线',prompt)
            self.assertNotIn('derived_summary',prompt)
            self.assertNotIn('latest_score',prompt)
            self.assertNotIn('no_supported_estimate',prompt)
            self.assertIn('source_map',prompt)
            self.assertEqual(dp.PERSISTENCE in prompt,scope=='attitude')
        self.assertNotIn('latest_score',au.render_prompt(self.bundle))
        self.assertIn('derived_summary',self.bundle)

    def test_old_interview_is_replayed_without_the_new_contract(self):
        old=copy.deepcopy(self.bundle)
        old['skill_version']='2027.0.0-alpha.19'
        old['bundle_sha256']=au.bundle_digest(old)
        rendered=it.initial(old,'attitude')
        self.assertIn('独立脚本基线',rendered['prompt.txt'])
        self.assertEqual(rendered['run.json']['schema_sha256'],vw.digest(dp.schema()))
        self.assertIn('no_supported_estimate',rendered['prompt.txt'])

    def test_no_forecast_leak_or_injected_fields_in_serialized_request(self):
        for q,scope in dp.TASKS.items():
            for level in dp.LEVELS:
                context={'evidence':self.history,'target_industry':'rental','capability':{'level':level},
                         'source_catalogue':sr.catalogue(self.history),'source_map':sr.record_map(self.history),
                         'baseline':{'direction':'SENSITIVE_TEST'},'holdout':'PRIVATE_TARGET'}
                payload={'user_context':context,'question':'合成题','question_id':q,'subject_alias':'S001'}
                before=copy.deepcopy(payload)
                prompt,spec=dp.request(payload)
                for term in ('SENSITIVE_TEST','PRIVATE_TARGET','subject_alias','S001','baseline'):
                    self.assertNotIn(term,prompt)
                self.assertEqual(payload,before)
                self.assertEqual(spec,dp.generation_schema(scope,level,has_stat=True))
                props=spec['properties']
                self.assertEqual('anyOf' in props['prediction'],q=='Q2' and level=='individual_memory')
                self.assertEqual(props['hypotheses']['maxItems']>0,
                                 level=='individual_memory' and q in ('Q2','Q3'))
                self.assertNotIn('no_supported_estimate',props['unknowns']['items']['enum'])
        self.assertIn('no_supported_estimate',dp.schema()['properties']['unknowns']['items']['enum'])

    def test_one_question_must_not_reuse_another_signature(self):
        run={'model_config':freeze_plan.preset('demo','demo-review')}
        c={'evidence':self.history,'target_industry':'rental','capability':{'level':'individual_memory'},
           'source_catalogue':sr.catalogue(self.history),'source_map':sr.record_map(self.history)}
        prompts={q:{'payload':{'question_id':q,'question':q,'user_context':c}} for q in dp.TASKS}
        run['generation_requests']=vw.request_index(prompts)
        a=vw.request_for(run,{'prompt':'Q1'},prompts,'LOCAL',None)
        self.assertNotIn('LOCAL',a[0])
        run['generation_requests']['Q1']['schema_sha256']=run['generation_requests']['Q2']['schema_sha256']
        with self.assertRaises(au.InputError):
            vw.request_for(run,{'prompt':'Q1'},prompts,'LOCAL',None)

    def test_binding_mode_cannot_be_partially_disabled(self):
        for key in ('generation_policy','review_binding','adapter_instructions','response_protocol'):
            config=freeze_plan.preset('demo','demo-review')
            config['transport'][key]='unexpected'
            with self.assertRaises(au.InputError):
                vw.model_config(config)

    def test_conflict_preserves_abstention_and_independent_reaction(self):
        self.w['unknowns']=['no_supported_estimate','limited_history']
        before=copy.deepcopy(self.w)
        new,audit=self.check('attitude')
        self.assertTrue(audit['estimate_conflict'])
        self.assertFalse(audit['original_task_pass'])
        self.assertIsNone(new['prediction'])
        self.assertEqual(new['unknowns'],self.w['unknowns'])
        self.assertEqual(new['reactions'],self.w['reactions'])
        self.assertEqual(audit['component_errors'][0]['component_path'],['prediction'])
        old,log=dp.precheck(self.history,self.w,'individual_memory','rental')
        self.assertEqual(old['prediction'],self.w['prediction'])
        self.assertNotIn('estimate_conflict',log)
        self.assertEqual(self.w,before)

    def test_conflict_wins_even_if_no_other_content(self):
        new,audit=self.check('attitude',wire=dict(dp.empty(),prediction=self.w['prediction'],
                                                   unknowns=['no_supported_estimate']))
        self.assertEqual(new,dict(dp.empty(),unknowns=['no_supported_estimate']))
        self.assertEqual(audit['kept_component_paths'],[])

    def test_frequency_only_accepts_statistic_and_preserves_ties(self):
        self.w['facts'].append('T001')
        new,audit=self.check('frequency')
        self.assertEqual(new,dict(dp.empty(),facts=['T001']))
        self.assertEqual(len(audit['component_errors']),2)
        self.assertEqual(len(audit['fact_errors']),1)
        values=sr.lookup(self.history)['T001']['values']
        self.assertEqual([v['count'] for v in values],[1,1])
        self.assertNotIn('T001',self.check('frequency',wire=fixture.candidate(self.history))[0]['facts'])

    def test_alpha20_payout_allows_only_fields_and_gaps(self):
        self.w['unknowns']=['missing_amount','missing_complaint_compensation']
        new,audit=dp.precheck(self.history,self.w,'individual_memory','rental',scope='complaint',
                              generation=dp.FIRST_POLICY)
        self.assertEqual(new,dict(dp.empty(),facts=self.w['facts'],unknowns=self.w['unknowns']))
        self.assertFalse(audit['original_task_pass'])
        current,report=self.check('complaint')
        self.assertEqual(current,dict(dp.empty(),unknowns=self.w['unknowns']))
        self.assertFalse(report['original_task_pass'])
        self.assertEqual(len(report['fact_errors']),1)

    def test_missing_stat_is_a_gap_never_a_silent_completion(self):
        spec=dp.generation_schema('frequency','facts_only',has_stat=True)['properties']
        self.assertEqual((spec['facts']['minItems'],spec['facts']['maxItems']),(1,1))
        new,audit=self.check('frequency',wire=dict(dp.empty(),unknowns=['no_clear_priority']))
        self.assertTrue(audit['statistic_required_but_missing'])
        self.assertFalse(audit['original_task_pass'])
        self.assertFalse(new['facts'])
        self.assertEqual(new['unknowns'],['limited_history'])
        spec=dp.generation_schema('frequency','facts_only',has_stat=False)['properties']
        self.assertEqual(spec['facts']['maxItems'],0)
        self.assertEqual(spec['unknowns']['minItems'],1)
        new,audit=dp.precheck([],dict(dp.empty(),unknowns=['limited_history']),'insufficient',scope='frequency')
        self.assertTrue(audit['original_task_pass'])
        self.assertFalse(audit['statistic_required_but_missing'])

    def test_limited_history_never_returns_unconditional_claims(self):
        self.w['hypotheses']=[dict(self.w['reactions'][0],text='我可能更看重办理是否符合约定。')]
        new,audit=self.check('attitude','limited_attitude')
        self.assertEqual(new['reactions'],self.w['reactions'])
        self.assertFalse(new['hypotheses'])
        self.assertIsNone(new['prediction'])
        self.assertEqual([r['component_path'] for r in audit['component_errors']],[['hypotheses',0],['prediction']])
        self.assertFalse(audit['original_task_pass'])

    def test_restrict_unauthorized_prediction_in_free_text(self):
        self.w['reactions'][0]['text']='如果此次条件相同，下次可能为推荐。'
        new,audit=self.check('priority')
        self.assertEqual(new['reactions'],[])
        self.assertEqual(new['facts'],self.w['facts'])
        self.assertIsNone(new['prediction'])

    def test_abstention_industry_and_history_method_are_distinct(self):
        def note():
            return dp.forecast_basis(self.history,self.w,'rental')
        self.assertEqual(note()['basis'],'same_as_latest')
        self.assertEqual(note()['visible_category_changes'],1)
        self.w['prediction']['reason']=dp.PERSISTENCE
        self.assertEqual(note()['basis'],dp.PERSISTENCE)
        self.assertIn('同一条规则',ib.comparison_note(note()))
        self.w['prediction'].update(reason='假设下一次可能不同。',direction='passive')
        self.assertEqual(note()['basis'],'different_from_latest')
        self.history.append(dict(self.history[2],id='E005',score=1))
        self.assertEqual(note()['basis'],'no_comparable_latest')
        self.assertIsNone(note()['matches_latest'])
        self.w['prediction']=None
        self.assertEqual(note()['basis'],'abstained')
        self.assertIsNone(note()['matches_mode'])

    def test_local_review_prompt_is_bound_to_this_candidate(self):
        result=it.candidate(self.bundle,'priority',self.answer)
        spec,task=result['review-prompt.txt'].split('\n审核结构\n',1)[1].split('\n审核任务\n',1)
        spec,task=json.loads(spec),json.loads(task)
        self.assertEqual(spec,dr.bound_schema(task))
        self.assertEqual(spec['properties']['wire_sha256']['enum'],
                         [vw.digest(result['answer.checked.json']['wire_answer'])])
        self.assertEqual(result['precheck.json']['review_binding'],dr.BOUND_SCHEMA)

    def test_batch_schema_never_accepts_arbitrary_combinations(self):
        run={'model_config':freeze_plan.preset('demo','demo-review')}
        batch=[{'review_id':str(i),'wire_sha256':vw.digest(i),'evidence_sha256':vw.digest([i])} for i in range(4)]
        for n in range(1,5):
            props=pr.request_schema(run,batch[:n])['properties']['reviews']
            self.assertEqual(props['type'],'object')
            self.assertEqual(props['required'],[v['review_id'] for v in batch[:n]])
            self.assertFalse(props['additionalProperties'])
            self.assertEqual(len(props['properties']),n)
            for task in batch[:n]:
                row=props['properties'][task['review_id']]
                for key,value in task.items():
                    self.assertEqual(row['properties'][key]['enum'],[value])
                self.assertEqual(set(row['properties']),set(row['required']))
                self.assertFalse(row['additionalProperties'])
        with self.assertRaises(au.InputError):
            pr.request_schema(run,[batch[0],batch[0]])
        self.assertNotIn('enum',dr.schema()['properties']['wire_sha256'])

    def test_missing_misplaced_and_duplicate_review_slots_fail(self):
        run={'model_config':freeze_plan.preset('demo','demo-review')}
        a,b=({'review_id':k} for k in ('A','B'))
        ok={'reviews':{'B':b,'A':a}}
        self.assertEqual(pr.parsed_reviews(json.dumps(ok),run,[a,b]),[b,a])
        for reviews in ({'A':a},{'A':b,'B':a},{'A':a,'B':b,'C':a},[a,b]):
            with self.assertRaises(au.InputError):
                pr.parsed_reviews(json.dumps({'reviews':reviews}),run,[a,b])
        with self.assertRaises(au.InputError):
            pr.parsed_reviews('{"reviews":{"A":{},"A":{"review_id":"A"}}}',run,[a])

    def test_wrong_returned_hash_is_still_rejected_without_repair(self):
        review=fixture.assessment(self.history,self.w)
        review['wire_sha256']=review['wire_sha256'][:-7]
        with self.assertRaises(dp.ProtocolError):
            dr.assess(self.history,self.w,review,'individual_memory','rental')
        self.assertEqual(len(review['wire_sha256']),57)

    def test_quote_in_historical_aside_does_not_support_tag_only_inference(self):
        link={'reviewed_refs':['a','b'],'clauses':[
            {'clause_index':0,'role':'historical_claim','source_refs':['a']},
            {'clause_index':1,'role':'topic_hypothesis','source_refs':['b']}]}
        book={'a':{'field':'text'},'b':{'field':'tags'}}
        dr.classify_support(link,book)
        self.assertEqual(link['support'],'lead_only')
        self.assertEqual(link['inference_clauses_without_text'],[1])
        link['clauses'][1]['source_refs'].append('a')
        dr.classify_support(link,book)
        self.assertEqual(link['support'],'quote_linked')

    def test_no_outcome_access_before_end_acknowledgment(self):
        with patch('validation_workflow.load_run',side_effect=AssertionError('too early')):
            with self.assertRaises(au.InputError):
                td.diagnostic('missing','missing')

    def test_user_level_means_and_changed_subsets_keep_missing_predictions(self):
        c={'baseline':ab.card(self.history,'rental')}
        w=dict(dp.empty(),prediction=dict(self.w['prediction'],reason=dp.PERSISTENCE))
        rows=[td.estimate_row('x',c,'detractor',w,True,w,w),
              td.estimate_row('x',c,'detractor',w,False,w,None),
              td.estimate_row('y',c,'promoter',w,True,w,w)]
        stats=td.forecasts(rows)
        self.assertEqual(stats['raw_persistence_selector'],3)
        final=stats['stages']['final']
        self.assertEqual((final['people'],final['planned'],final['classified'],final['correct']),(2,3,2,1))
        self.assertEqual(final['user_mean_hit'],.25)
        self.assertEqual(final['missing_instead_of_correct_latest'],1)
        self.assertEqual(stats['final_by_transition']['changed']['correct'],0)
        self.assertEqual(stats['final_by_transition']['no_baseline']['user_mean_hit'],None)
        self.assertEqual(final['all_repeats_same_known'],0)


if __name__=='__main__':
    unittest.main()
