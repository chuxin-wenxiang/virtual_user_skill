import copy
from contextlib import redirect_stdout
import io
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import authentic_user as au
import decision_protocol as dp
import interview as it
import interview_repeat as ir
import validation_workflow as vw


class SameInput(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.first,self.second,self.out=[self.root/n for n in ('left','right','out')]
        self.b=au.prepare(ROOT/'examples/profiles','demo-rich','酒店退改和价格透明，你更在意什么？',
                          cutoff='2026-01-01',industry='domestic_hotel')
        self.a=au.read_object(ROOT/'examples/answer-decision-demo.json')
        self.r=au.read_object(ROOT/'examples/review-decision-demo.txt')

    def run_job(self,d,scope='priority',bundle=None,answer=None,review=None):
        b=copy.deepcopy(bundle or self.b)
        a=copy.deepcopy(answer or self.a)
        r=copy.deepcopy(review or self.r)
        if b['skill_version']!=au.VERSION:
            for item in r['items']:
                item.pop('personal_check',None)
                item.pop('detail_check',None)
        a['bundle_sha256']=b['bundle_sha256']
        it.start(d,b,scope)
        vw.save(d/'answer.json',a)
        it.step(d,'review')
        wire=au.read_object(d/'answer.checked.json')['wire_answer']
        r.update(evidence_sha256=vw.digest(b['evidence']),wire_sha256=vw.digest(wire))
        vw.save(d/'review.json',r)
        return it.step(d,'finish')

    def result(self):
        ir.execute(self.first,self.second,self.out)
        status=ir.execute(self.first,self.second,self.out,verify=True)
        return status,au.read_object(self.out/'comparison.json'),(self.out/'comparison.md').read_text()

    def test_tag_only_first_choice_not_compared_or_silently_replaced(self):
        self.run_job(self.first)
        self.a['wire_answer']['hypotheses'][0]['source_refs'].append('F001')
        self.r['items'][0]['clauses'][0]['source_refs']=['F001']
        self.run_job(self.second)
        _,result,body=self.result()
        self.assertEqual(result['rounds'][1]['first_status'],'lead_only')
        self.assertIsNone(result['rounds'][1]['delivered'])
        self.assertIsNone(result['same_delivered_wording'])
        self.assertFalse(result['initial_candidates_both_retained'])
        self.assertIn('仅作核实线索',body)
        text=(self.second/'interview.md').read_text()
        self.assertIn('仅供核实的线索',text)
        self.assertNotIn(self.a['wire_answer']['hypotheses'][0]['text'],text)
        self.assertIn(self.a['wire_answer']['hypotheses'][1]['text'],text)
        self.assertEqual(au.read_object(self.second/'review-audit.json')['lead_only_count'],1)

    def test_conflicting_estimate_is_not_reported_as_a_prediction(self):
        p=dict(direction='promoter',reason=dp.PERSISTENCE,source_refs=['F014'],confidence='low')
        a=dict(self.a,wire_answer=dict(dp.empty(),prediction=p,unknowns=['no_supported_estimate']))
        self.run_job(self.first,'attitude',answer=a,review=dict(self.r,items=[]))
        report=(self.first/'interview.md').read_text()
        self.assertIn('已隔离该预测',report)
        self.assertIn('下方历史对照不能填补',report)
        self.assertEqual(au.read_object(self.first/'review-audit.json')['forecast_basis']['basis'],'abstained')
        self.assertFalse(au.read_object(self.first/'precheck.json')['raw_task_pass'])

    def test_repeated_persistence_is_labeled_as_one_rule(self):
        p=dict(direction='promoter',reason=dp.PERSISTENCE,source_refs=['F014'],confidence='low')
        a=dict(self.a,wire_answer=dict(dp.empty(),prediction=p))
        spec=it.dr.task(self.b['evidence'],a['wire_answer'],'individual_memory','domestic_hotel')
        clauses=[dict(self.r['items'][2]['clauses'][1],clause_index=i,source_refs=['F014'])
                 for i in range(len(spec['atom_bindings'][0]['clauses']))]
        r=dict(self.r,items=[dict(atom_index=0,clauses=clauses)])
        for dest in (self.first,self.second):
            self.run_job(dest,'attitude',answer=a,review=r)
        _,result,body=self.result()
        self.assertEqual(result['attitude_direction'],'same')
        self.assertEqual(result['rounds'][0]['forecast_basis']['basis'],dp.PERSISTENCE)
        self.assertIn('不能验证个性化预测能力',body)

    def test_synthetic_replay_is_offline_and_uses_only_cited_quotes(self):
        with patch('socket.socket',side_effect=AssertionError('no network')), \
             patch('authentic_user.resolve_root',side_effect=AssertionError('no private profiles')):
            res=ir.demo(self.out)
        self.assertEqual(res['model_calls'],0)
        self.assertEqual(res['status'],'verified')
        args=(self.out/'first',self.out/'second',self.out/'comparison')
        self.assertEqual(ir.execute(*args,verify=True)['status'],'verified')
        body=(args[2]/'comparison.md').read_text()
        self.assertEqual(body,(ROOT/'examples/repeat-demo.md').read_text())
        self.assertIn('共同引用的原话〔F004〕',body)
        self.assertIn('仅第一轮引用的原话〔F016〕',body)
        self.assertNotIn('价格列得清楚',body)
        self.assertNotIn('buyer_id',body)
        self.assertNotIn('subject_alias',body)
        self.assertNotIn('HIDDEN_DEMO',body)
        self.assertEqual(args[2].stat().st_mode&0o077,0)
        self.assertTrue(all(f.stat().st_mode&0o077==0 for f in args[2].iterdir()))
        with self.assertRaises(au.InputError):
            ir.demo(self.out)

    def test_prepare_copies_no_answer_or_review_and_never_refreshes_history(self):
        self.run_job(self.first)
        with patch('authentic_user.load_archive',side_effect=AssertionError('no refresh')):
            status=ir.prepare(self.first,self.second)
        self.assertEqual(status['model_calls'],0)
        self.assertEqual({f.name for f in self.second.iterdir()},set(it.initial(self.b,'priority')))
        for path in self.second.iterdir():
            self.assertEqual(path.read_bytes(),(self.first/path.name).read_bytes())
        with self.assertRaises(au.InputError):
            ir.prepare(self.first,self.second)

    def test_same_directory_and_nested_outputs_fail(self):
        self.run_job(self.first)
        self.run_job(self.second)
        for a,b,d in ((self.first,self.first,self.out),(self.first,self.second,self.first/'notes'),
                       (self.first,self.second,self.second/'out')):
            with self.assertRaises(au.InputError):
                ir.execute(a,b,d)
        with self.assertRaises(au.InputError):
            ir.prepare(self.first,self.first/'copy')

    def test_two_copies_are_not_evidence_of_independence(self):
        self.run_job(self.first)
        shutil.copytree(self.first,self.second)
        status,result,body=self.result()
        self.assertFalse(status['independent_runs_verified'])
        self.assertFalse(result['semantic_consistency_certified'])
        self.assertTrue(result['same_original_wire'] and result['same_review'])
        self.assertIn('文件副本',body)
        self.assertFalse(result['pending'])

    def test_same_source_different_words_requires_reading(self):
        self.run_job(self.first)
        self.a['wire_answer']['hypotheses'][0]['text']='我可能会希望先看到退改条件。'
        self.r['items'][0]['detail_check']['links'][0]['answer_span']='先看到退改条件'
        self.run_job(self.second)
        _,result,body=self.result()
        self.assertTrue(result['same_reviewed_fields'])
        self.assertFalse(result['same_delivered_wording'])
        self.assertEqual(result['delivered_quote_relation'],'same')
        self.assertIn('否定、条件和取舍',body)
        self.assertEqual(result['detail_check']['state'],'same_cited_fragment')
        self.assertEqual(result['detail_check']['matched_refs'], ['F016'])

    def test_same_source_can_support_different_literal_details(self):
        self.a['wire_answer']['hypotheses'][0]['text']='我可能会留意限制是否提前写明白。'
        self.r['items'][0]['detail_check']['links'][0]['answer_span']='限制是否提前写明白'
        self.run_job(self.first)
        self.a['wire_answer']['hypotheses'][0]['text']='我可能会要求能看清退改规则。'
        self.r['items'][0]["detail_check"]["links"][0].update(ref="F004",source_span="没有看清退改规则")
        self.r['items'][0]['detail_check']['links'][0]['answer_span']='看清退改规则'
        self.run_job(self.second)
        _,r,body = self.result()
        self.assertEqual(r['detail_check']['state'],'separate_hits')
        self.assertFalse(r['detail_check']['semantic_consistency_certified'])
        self.assertTrue(r['detail_check']['both_have_hits'])
        self.assertIn('是不是换了考虑条件',body)

    def test_detail_comparison_excludes_question_tags_and_unrelated_clauses(self):
        self.run_job(self.first)
        run=ir.verified(self.first)
        run['evidence']['question']='能否提前看清退改条件？'
        _,hits=ir.clause_details(run)
        self.assertFalse(hits)
        run['evidence']['question']='你考虑什么？'
        link=run['review-audit']['reviewed_sources'][0]
        link['clauses'][0]['source_refs']=['F004']
        run['answer.final']['wire_answer']['hypotheses'][0]['text']='是否提前写明白。'
        self.assertFalse(ir.clause_details(run)[1])
        link['clauses'][0]['source_refs']=['F016']
        self.assertTrue(ir.clause_details(run)[1])
        link['clauses'][0]['role']='historical_claim'
        self.assertEqual(ir.clause_details(run),(set(),set()))

    def test_only_audit_changed_is_not_a_second_generation(self):
        self.run_job(self.first)
        self.r['items'][0]['clauses'][0]['source_refs']=['F004']
        self.r['items'][0]["detail_check"]["links"][0].update(ref="F004",source_span="没有看清退改规则")
        self.run_job(self.second)
        _,result,body=self.result()
        self.assertTrue(result['same_original_wire'])
        self.assertFalse(result['same_review'])
        self.assertEqual(result['delivered_quote_relation'],'overlap')
        self.assertIn('审核记录不同',body)

    def test_pending_never_revives_first_and_shows_which_substitute(self):
        self.run_job(self.first)
        self.a['wire_answer']['hypotheses'][0]['text']='不应展示的待复核模拟。'
        self.r['items'][0]['clauses'][0]['source_refs']=[]
        self.run_job(self.second)
        status,result,body=self.result()
        self.assertEqual(status['status'],'pending')
        self.assertFalse(result['initial_candidates_both_retained'])
        self.assertEqual(result['rounds'][1]['first_status'],'review_pending')
        self.assertIn('原第 2 条递补',body)
        self.assertNotIn('不应展示',body+str(result))
        self.assertEqual(result['delivered_quote_relation'],'disjoint')

    def test_precheck_original_positions_survive_renumbering(self):
        self.run_job(self.first)
        self.a['wire_answer']['hypotheses'][0]['source_refs']=['F999']
        self.r['items'].pop(0)
        for j,item in enumerate(self.r['items']):
            item['atom_index']=j
        self.run_job(self.second)
        _,result,body=self.result()
        self.assertEqual(result['rounds'][1]['first_status'],'precheck')
        self.assertFalse(result['rounds'][1]['original_structure_pass'])
        self.assertEqual(result['rounds'][1]['delivered']['original_position'],2)
        self.assertIn('递补',body)
        self.assertNotIn('F999',body)

    def test_semantic_withdrawal_cannot_turn_into_same_primary_reason(self):
        self.run_job(self.first)
        self.a['wire_answer']['hypotheses'][0]['text']='虚构细节不可使用。'
        self.r['items'][0]['clauses'][0].update(premise='unsupported',
            problem_span='虚构细节',issue='unsupported_detail')
        self.run_job(self.second)
        _,result,body=self.result()
        self.assertEqual(result['rounds'][1]['first_status'],'semantic_withdrawal')
        self.assertNotIn('虚构细节',body)
        self.assertFalse(result['initial_candidates_both_retained'])

    def test_two_abstentions_never_count_as_consistency(self):
        a=dict(self.a,wire_answer=dict(dp.empty(),unknowns=['no_supported_estimate']))
        r=dict(self.r,items=[])
        self.run_job(self.first,'attitude',answer=a,review=r)
        self.run_job(self.second,'attitude',answer=a,review=r)
        _,report,body=self.result()
        self.assertEqual(report['attitude_direction'],'unavailable')
        self.assertIsNone(report['same_delivered_wording'])
        self.assertIsNone(report['same_reviewed_fields'])
        self.assertNotIn('回看实际引用的原话',body)
        self.assertIn('不能判定一致',body)
        self.assertNotIn('F014',body)

    def test_different_estimates_do_not_turn_into_an_averaged_forecast(self):
        for d,direction,ref in ((self.first,'promoter','F014'),(self.second,'passive','F008')):
            prediction=dict(direction=direction,reason='这一估计尚未校准。',confidence='low',source_refs=[ref])
            a=dict(self.a,wire_answer=dict(dp.empty(),prediction=prediction))
            clauses=[dict(self.r['items'][2]['clauses'][1],clause_index=i,source_refs=[ref]) for i in range(2)]
            r=dict(self.r,items=[dict(atom_index=0,clauses=clauses)])
            self.run_job(d,'attitude',answer=a,review=r)
        _,result,body=self.result()
        self.assertEqual(result['attitude_direction'],'different')
        self.assertEqual(result['delivered_quote_relation'],'neither')
        self.assertIn('两轮类别不同',body)
        self.assertNotIn('回看实际引用的原话',body)
        self.assertNotIn('F002',body)

    def test_experience_is_distinct_from_inference_and_unknowns_remain_visible(self):
        a=dict(self.a,wire_answer=dict(dp.empty(),facts=['F004'],unknowns=['missing_amount']))
        self.run_job(self.first,'experience',answer=a,review=dict(self.r,items=[]))
        a['wire_answer'].update(facts=['F016'],unknowns=['missing_complaint_compensation'])
        self.run_job(self.second,'experience',answer=a,review=dict(self.r,items=[]))
        _,result,body=self.result()
        self.assertEqual(result['delivered_quote_relation'],'unavailable')
        self.assertFalse(result['same_unknown_codes'])
        self.assertFalse(result['same_fact_selection'])
        self.assertIn('没有可交付的首条历史概括',body)
        self.assertIn('资料缺口不同',body)

    def test_cannot_mix_scopes_even_with_same_question_and_bundle(self):
        self.run_job(self.first)
        self.run_job(self.second,'experience')
        with self.assertRaises(au.InputError):
            ir.execute(self.first,self.second,self.out)
        self.assertFalse(self.out.exists())

    def test_reject_changed_question_subject_cutoff_or_version(self):
        self.run_job(self.first)
        for i,change in enumerate((dict(question='重新问一题'),dict(subject_alias='user-000000000000'),
                                   dict(cutoff_exclusive='2025-12-01T00:00:00+08:00'),
                                   dict(skill_version='2027.0.0-alpha.18'))):
            b=dict(self.b,**change)
            b['bundle_sha256']=au.bundle_digest(b)
            target=self.root/f'job{i}'
            self.run_job(target,bundle=b)
            with self.subTest(kind=list(change)), self.assertRaises(au.InputError):
                ir.execute(self.first,target,self.out)
            self.assertFalse(self.out.exists())

    def test_legacy_pre_citation_bundle_cannot_claim_reviewed_fields(self):
        b=dict(self.b,skill_version='2027.0.0-alpha.17')
        b['bundle_sha256']=au.bundle_digest(b)
        self.run_job(self.first,bundle=b)
        with self.assertRaises(au.InputError):
            ir.prepare(self.first,self.second)
        self.assertFalse(self.second.exists())

    def test_compare_rechecks_both_inputs_and_all_outputs(self):
        self.run_job(self.first)
        self.run_job(self.second)
        self.result()
        for p in (self.first/'review-audit.json',self.second/'answer.json',
                  self.out/'comparison.json',self.out/'comparison.md'):
            before=p.read_bytes()
            p.write_text('{}')
            with self.subTest(name=p.name),self.assertRaises(au.InputError):
                ir.execute(self.first,self.second,self.out,verify=True)
            p.write_bytes(before)
        self.assertEqual(ir.execute(self.first,self.second,self.out,verify=True)['status'],'verified')
        with self.assertRaises(au.InputError):
            ir.execute(self.first,self.second,self.out)

    def test_symlink_inputs_or_outputs_refused(self):
        self.run_job(self.first)
        self.run_job(self.second)
        self.out.symlink_to(self.second,target_is_directory=True)
        with self.assertRaises(au.InputError):
            ir.prepare(self.first,self.out)
        with self.assertRaises(au.InputError):
            ir.execute(self.first,self.out,self.root/'output')
        with self.assertRaises(au.InputError):
            ir.execute(self.first,self.second,self.out,verify=True)

    def test_cli_pending_returns_two_and_does_not_echo_private_fields(self):
        self.run_job(self.first)
        self.r['items'][0]['clauses'][0]['source_refs']=[]
        self.run_job(self.second)
        for name in ('compare','verify'):
            with redirect_stdout(io.StringIO()) as stdout:
                code=ir.main([name,'--first',str(self.first),'--second',str(self.second),'--dir',str(self.out)])
            self.assertEqual(code,2)
            self.assertIn('"pending"',stdout.getvalue())
            self.assertNotIn('F004',stdout.getvalue())
            self.assertNotIn(str(self.root),stdout.getvalue())

    def test_alpha18_can_be_repeated_without_changing_its_prompt(self):
        b=dict(self.b,skill_version='2027.0.0-alpha.18')
        b['bundle_sha256']=au.bundle_digest(b)
        self.run_job(self.first,bundle=b)
        ir.prepare(self.first,self.second)
        self.assertEqual((self.first/'prompt.txt').read_bytes(),(self.second/'prompt.txt').read_bytes())
        self.assertEqual(au.read_object(self.second/'run.json')['version'],'2027.0.0-alpha.18')

    def test_same_source_words_on_different_records_are_not_the_same_record(self):
        self.assertEqual(ir.relation({'quote_refs':['F004']},{'quote_refs':['F010']}),'disjoint')
        self.assertEqual(ir.relation({'quote_refs':[]},{'quote_refs':['F010']}),'one')
        self.assertEqual(ir.relation({'quote_refs':['F004','F010']},{'quote_refs':['F010','F004']}),'same')

    def test_empty_priorities_are_not_counted_as_matching(self):
        b=au.prepare(ROOT/'examples/profiles','demo-sparse','最重视什么？',cutoff='2024-01-01')
        a=dict(self.a,answer_mode='insufficient_evidence',wire_answer=dict(dp.empty(),unknowns=['no_clear_priority']))
        for path in (self.first,self.second):
            self.run_job(path,bundle=b,answer=a,review=dict(self.r,items=[]))
        _,result,body=self.result()
        self.assertFalse(result['initial_candidates_both_retained'])
        self.assertIsNone(result['same_delivered_wording'])
        self.assertNotIn('回看实际引用的原话',body)


if __name__=='__main__':
    unittest.main()
