"""Strict personal readings, with fully synthetic fixtures and no model calls."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import authentic_user as au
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


class Personal(unittest.TestCase):
    def setUp(self):
        self.b=au.prepare(ROOT/'examples/profiles','demo-rich','酒店退改和价格透明，你更在意什么？',
                          cutoff='2026-01-01',industry='domestic_hotel')
        self.a=au.read_object(ROOT/'examples/answer-decision-demo.json')
        self.w=self.a['wire_answer']
        self.r=au.read_object(ROOT/'examples/review-decision-demo.txt')
        self.items=self.r['items']
        self.e=self.b['evidence']

    def deliver(self,scope='priority'):
        f=it.candidate(self.b,scope,self.a)
        checked=f['answer.checked.json']
        self.r['wire_sha256']=vw.digest(checked['wire_answer'])
        before=deepcopy((self.a,self.b,self.r,checked))
        out=it.delivered(self.b,scope,self.a,checked,self.r)
        self.assertEqual(before,(self.a,self.b,self.r,checked))
        return out['review-audit.json'],out['interview.md']

    def test_version_bound_directions(self):
        self.assertEqual(dp.version_policy(au.VERSION),dp.POLICY)
        for version,name in [('2027.0.0-alpha.20',dp.FIRST_POLICY),('2027.0.0-alpha.21',dp.PAYOUT_POLICY),
                             (au.VERSION,dp.POLICY)]:
            config=freeze_plan.preset('test','judge')
            config['transport']['generation_policy']=name
            batch=pr.review_instructions(dict(model_config=config))
            self.assertEqual(batch,dr.instructions(name,batch=True))
            self.assertEqual(dp.version_policy(version),name)
            b=dict(self.b,skill_version=version)
            b['bundle_sha256']=au.bundle_digest(b)
            f=it.candidate(b,'priority',dict(self.a,bundle_sha256=b['bundle_sha256']))
            prompt=f['review-prompt.txt']
            self.assertEqual('personal_check_for' in prompt,version==au.VERSION)
            self.assertEqual('中性标签可支持可能关注' in prompt,version!=au.VERSION)
            self.assertEqual('反推' in batch,version==au.VERSION)
            self.assertEqual('抱怨问题不能推出' in fp.guided(b,'priority'),version==au.VERSION)
            self.assertNotIn('latest_score',fp.guided(b,'attitude'))
            if version!=au.VERSION:
                self.assertEqual(batch,dr.BATCH_INSTRUCTIONS)

    def test_old_and_current_payout_contract_unchanged(self):
        for depth in dp.LEVELS:
            for scope in ('complaint','frequency'):
                for f in (dp.generation_schema,dp.generation_policy):
                    self.assertEqual(f(scope,depth),f(scope,depth,policy=dp.PAYOUT_POLICY))
        b=dict(self.b,skill_version='2027.0.0-alpha.21')
        b['bundle_sha256']=au.bundle_digest(b)
        self.assertIn('投诉',fp.guided(b,'complaint'))

    def test_interview_and_batch_have_identical_required_fields_and_verdicts(self):
        f=it.candidate(self.b,'priority',self.a)
        s,t=f['review-prompt.txt'].split('\n审核结构\n')[1].split('\n审核任务\n')
        target=json.loads(t)
        self.assertNotIn('evidence',target)
        self.assertEqual(target['personal_check_for'],[0,1,2])
        self.assertEqual(dr.bound_schema(target),json.loads(s))
        spec=json.loads(s)['properties']['items']['items']
        self.assertIn('personal_check',spec['required'])
        self.assertEqual(set(spec['properties']['personal_check']['required']),set(dr.PERSONAL_FIELDS))
        config=freeze_plan.preset('test','judge')
        run=dict(model_config=config,skill_version=au.VERSION)
        batch=pr.request_schema(run,[dict(target,review_id='demo')])
        block=batch['properties']['reviews']['properties']['demo']
        self.assertEqual(block['properties']['items']['items'],spec)
        self.items[2]['personal_check']['relation']='reverse_only'
        b=pr.derive(self.e,self.w,self.r,run,'individual_memory','domestic_hotel',scope='priority')
        a,body=self.deliver()
        for k in ('reviewed_sources','component_decisions','lead_only_by_kind','forecast_basis'):
            self.assertEqual(a[k],b[k])
        self.assertNotIn('我可能更放心',body)
        self.assertIn('没有相反条件下',body)
        task=dict(target,precheck=f['precheck.json']['precheck'])
        paths=list(td.support_links(task,self.r,b,sr.lookup(self.e)))
        self.assertEqual(paths[2][1]['support'],'lead_only')
        with self.assertRaises(au.InputError):
            list(td.support_links(task,self.r,dict(b,reviewed_sources=[]),sr.lookup(self.e)))

    def test_tag_only_reaction_cannot_borrow_another_components_quote(self):
        self.w['reactions'][0]['source_refs']=['F016','F013']
        for c in self.items[2]['clauses']:
            c['source_refs']=['F013']
        audit,body=self.deliver()
        last=audit['reviewed_sources'][2]
        self.assertEqual(last['personal_gaps'],{'quote':[0,1]})
        self.assertEqual(last['candidate_only_refs'],['F016'])
        self.assertEqual(audit['lead_only_by_kind'],dict(topic_hypothesis=0,conditional_forecast=1))
        self.assertIn('条件反应 1 暂不作为个人判断',body)
        self.assertNotIn('我可能更放心',body)
        self.assertIn('我可能会留意',body)
        self.assertEqual(audit['review_decision_counts']['semantic_withdrawal'],0)
        self.assertTrue(audit['all_reviews_valid'])

    def test_speaker_intensity_reverse_and_no_evidence_are_different(self):
        for key,value,reason in [('speaker','other','speaker'),('speaker','unclear','speaker'),
                                 ('specificity','expanded','scope'),('specificity','unclear','scope'),
                                 ('relation','mention_only','mention_only'),('relation','unclear','unclear'),
                                 ('relation','reverse_only','reverse_only')]:
            with self.subTest(key=key,value=value):
                orig=self.items[0]['personal_check'].copy()
                self.items[0]['personal_check'][key]=value
                audit,body=self.deliver()
                self.assertEqual(audit['reviewed_sources'][0]['personal_gaps'],{reason:[]})
                self.assertIn('关注点 1 暂不作为个人判断',body)
                self.assertNotIn('我可能会留意',body)
                self.assertIn('付款前能不能',body)
                self.items[0]['personal_check']=orig

    def test_bad_check_is_local_pending_not_semantic_withdrawal(self):
        for broken in (None,{},True,dict(speaker='self',specificity='same_scope',relation='not_applicable'),
                       dict(speaker='self',specificity='same_scope',relation='high'),dict.fromkeys(dr.PERSONAL_FIELDS,[])):
            with self.subTest(broken=broken):
                if broken is None:self.items[1].pop('personal_check')
                else:self.items[1]['personal_check']=broken
                a,body=self.deliver()
                self.assertEqual(a['review_decision_counts']['review_pending'],1)
                self.assertEqual([v['atom_index'] for v in a['reviewed_sources']],[0,2])
                self.assertIn('审核尚未完成',body)
                self.assertNotIn('付款前能不能',body)
                self.assertEqual(a['review_decision_counts']['semantic_withdrawal'],0)
                self.assertFalse(a['all_reviews_valid'])

    def test_actual_rejection_remains_a_rejection(self):
        self.items[0]['personal_check']['speaker']='other'
        self.items[0]['clauses'][0].update(premise='unsupported',issue='unsupported_detail',problem_span='我可能')
        self.items.reverse()
        a,body=self.deliver()
        self.assertEqual(a['review_decision_counts']['semantic_withdrawal'],1)
        self.assertEqual(a['lead_only_count'],0)
        self.assertNotIn('我可能会留意',body)
        self.assertNotIn('F004',body)
        self.assertIn('第1条推断可回看 2025-05-20',body)

    def test_cancellation_is_not_refund_even_in_a_historical_premise(self):
        self.w['hypotheses'][0]['text']='退款受限，我可能会在意办理方式。'
        c=self.items[0]['clauses'][0]
        self.items[0]['clauses']=[dict(c,role='historical_claim',inference='faithful_summary'),
                                  dict(c,clause_index=1)]
        a,body=self.deliver()
        self.assertEqual(a['reviewed_sources'][0]['personal_gaps'],{'refund':[0]})
        self.assertNotIn('退款受限',body)
        self.assertIn('分清退订与实际退款',body)

    def test_no_substitution_of_score_from_a_different_clause_or_category(self):
        self.w['reactions'][0].update(text='如果退改条件写清，我可能推荐。',source_refs=['F016','F014','F008'])
        c=self.items[2]['clauses']
        c[0]['source_refs']=['F016','F014']
        self.items[2]['detail_check']['links'][0]['answer_span']='退改条件写清'
        for ref in (None,'F008','F014'):
            c[1]['source_refs']=['F016']+([ref] if ref else [])
            a,body=self.deliver('attitude')
            self.assertEqual('我可能推荐' in body,ref=='F014')
            self.assertEqual(a['lead_only_count'],int(ref!='F014'))
        self.w['reactions'][0]['text']='如果退改受阻，我可能降低评分。'
        c[1]['source_refs']=['F016']
        a,body=self.deliver('attitude')
        self.assertIn('grade_origin',a['reviewed_sources'][2]['personal_gaps'])
        self.assertNotIn('我可能降低评分',body)

    def test_unseparated_condition_has_no_automatic_exemption(self):
        self.w['reactions'][0]['text']='如果退改规则写清我可能更放心。'
        c=self.items[2]['clauses'][1]
        self.items[2]['clauses']=[dict(c,clause_index=0)]
        a,body=self.deliver()
        self.assertIn('roles',a['reviewed_sources'][2]['personal_gaps'])
        self.assertNotIn('规则写清我可能更放心',body)
        self.assertIn('条件或推断',body)

    def test_priority_intensity_and_repetition_need_their_own_basis(self):
        for phrase,code in [('最在意','priority'),('特别看重','intensity'),('反复提及','repetition')]:
            with self.subTest(phrase=phrase):
                self.w['hypotheses'][1]['text']='我可能'+phrase+'付款前的总价。'
                a,body=self.deliver()
                self.assertIn(code,a['reviewed_sources'][1]['personal_gaps'])
                self.assertNotIn('我可能'+phrase,body)
                self.assertIn('我可能会留意',body)
        self.assertEqual(set(dr.strength_checks('我最在意时间',['我最关心准点。'],[1])),set())
        self.assertEqual(set(dr.strength_checks('我反复提及速度',['我多次说过快一些。'],[1])),set())
        for quotes,dates in [(['慢','慢'],[1,2]),(['慢','太慢了'],[1,1])]:
            self.assertEqual(set(dr.strength_checks('反复提到',['慢',quotes[1]],dates)),{'repetition'})
        self.assertFalse(list(dr.strength_checks('反复提到',['慢','太慢了'],[1,2])))
        self.assertIn('priority',dr.strength_checks('我最在意',['慢','太慢了'],[1,2]))

    def test_reviewed_quote_cannot_come_from_an_unrelated_industry(self):
        book=sr.lookup(self.e)
        rows={v['id']:deepcopy(v) for v in self.e}
        rows[book['F016']['evidence_id']]['industry']='rental'
        a,body=self.deliver()
        link=a['reviewed_sources'][2]
        self.assertFalse(link['personal_gaps'])
        self.assertIn('我可能更放心',body)
        dr.personal_sources(dict(kind='conditional_forecast',text=self.w['reactions'][0]['text']),
                            link,book,rows,'domestic_hotel')
        self.assertEqual(link['personal_gaps'],{'industry':[0,1]})

    def test_mixed_candidates_only_check_applicable_atoms(self):
        self.w['prediction']=dict(direction='passive',source_refs=['F008'],confidence='low',
                                  reason='本次估计未校准。')
        clauses=[dict(self.items[2]['clauses'][1],clause_index=i,source_refs=['F008']) for i in range(2)]
        self.items.append(dict(atom_index=3,clauses=clauses,detail_check=dict(state='not_applicable',links=[]),personal_check=dict.fromkeys(dr.PERSONAL_FIELDS,'not_applicable')))
        a,body=self.deliver('attitude')
        self.assertEqual(a['attitude_sources']['comparison'],'missing_origin')
        self.assertIn('个人依据不足，仅供核对',body)
        self.assertIn('最近两次经历',body)
        self.assertTrue(a['all_reviews_valid'])
        self.items[-1]['personal_check']['speaker']='self'
        a,body=self.deliver('attitude')
        self.assertFalse(a['all_reviews_valid'])
        self.assertEqual(a['attitude_sources']['comparison'],'abstained')
        self.assertNotIn('个人依据不足，仅供核对',body)
        self.assertIn('我可能更放心',body)

    def test_nonleading_probes_separate_reversals_missing_and_same_category(self):
        def prompt(state,latest='promoter',mode='promoter',returned=None):
            v=dict(state=state,returned_to_prior_category=returned)
            return ib.attitude_prompts(dict(visible_change=v),dict(latest=latest,mode=mode))[0]
        self.assertIn('符合你的预期',prompt('same_score'))
        self.assertIn('最近两次',prompt('within_category',mode='detractor'))
        self.assertIn('三次',prompt('category_change',returned=True))
        self.assertIn('分开',prompt('missing'))
        self.assertNotIn('推荐',prompt('category_change'))

    def test_history_keeps_record_not_a_personal_priority(self):
        self.w['hypotheses'][0]['text']='过去曾经提过退改。'
        self.items[0]['clauses'][0].update(role='historical_claim',inference='faithful_summary')
        a,body=self.deliver()
        self.assertIn('history_only',a['reviewed_sources'][0]['personal_gaps'])
        self.assertIn('只复述历史',body)
        self.assertNotIn('过去曾经提过退改',body)
        self.assertIn('这次退改条件',body)

    def test_no_personal_slot_for_just_a_prediction(self):
        wire=dict(dp.empty(),prediction=dict(direction='promoter',reason=dp.PERSISTENCE,
                                               confidence='low',source_refs=['F014']))
        target=dr.outbound_task(self.e,wire,'individual_memory','domestic_hotel',personal=True)
        self.assertNotIn('personal_check_for',target)
        self.assertNotIn('personal_check',dr.bound_schema(target)['properties']['items']['items']['required'])

    def test_forecast_first_clause_is_checked_separately_from_reason(self):
        e=fixture.history()
        score=fixture.ref(e,'E003','score')
        early=fixture.ref(e,'E002','text')
        late=fixture.ref(e,'E004','text')
        wire=dict(dp.empty(),prediction=dict(direction='promoter',reason='估计未经校准。',
                                               source_refs=[score,early,late],confidence='low'))
        rev=fixture.assessment(e,wire)
        for selected,expected in (([score,early],'no_recent_quote'),([late],'missing_origin'),
                                  ([score,late],'different_with_refs')):
            rev['items'][0]['clauses'][0].update(source_refs=selected)
            final,log=dr.assess(e,wire,rev,'individual_memory','rental',personal=True)
            self.assertEqual(final,wire)
            a=log['attitude_sources']
            self.assertEqual(a['comparison'],expected)
            self.assertEqual(a['estimate_clause_refs'],selected)
            self.assertFalse(a['semantic_change_verified'])
            self.assertEqual(a['visible_change']['score_delta'],-10)
            self.assertIn('首句',ib.change_notes(a,lambda refs:'')[-1])

    def test_selected_history_is_never_silently_claimed_complete(self):
        b=au.prepare(ROOT/'examples/profiles','demo-rich','退改规则',cutoff='2026-01-01',
                     industry='domestic_hotel',max_records=1)
        a=dict(self.a,bundle_sha256=b['bundle_sha256'],answer_mode='facts_summary' if
               b['capability']['level']=='facts_only' else 'simulation',
               wire_answer=dict(dp.empty(),unknowns=['limited_history']))
        checked=it.candidate(b,'attitude',a)['answer.checked.json']
        review=dict(review_version=4,evidence_sha256=vw.digest(b['evidence']),
                    wire_sha256=vw.digest(checked['wire_answer']),items=[])
        body=it.delivered(b,'attitude',a,checked,review)['interview.md']
        self.assertIn('相邻只指选中时点',body)
        if b['selection']['context_audit']['latest_survey_context']['status']=='budget_excluded':
            self.assertIn('最新调查超出',body)


if __name__=='__main__':
    unittest.main()
