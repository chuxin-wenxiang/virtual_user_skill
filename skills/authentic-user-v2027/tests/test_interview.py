import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import sys
import unittest
from tempfile import TemporaryDirectory

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import interview as it
import role_challenge as rc
import authentic_user as au
import decision_protocol as dp
import focus_prompt as fp
import validation_workflow as vw


class Interview(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d=Path(self.tmp.name)/'local'
        self.b=au.prepare(ROOT/'examples/profiles','demo-rich','酒店退改和价格透明，你更在意什么？',
                          cutoff='2026-01-01',industry='domestic_hotel')
        self.o=au.read_object(ROOT/'examples/answer-decision-demo.json')
        self.r=au.read_object(ROOT/'examples/review-decision-demo.txt')

    def prepare(self):
        it.start(self.d,self.b,'priority')
        vw.save(self.d/'answer.json',self.o)
        return it.step(self.d,'review')

    def test_demo_from_any_working_directory(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(it.main(['demo','--dir',str(self.d)]),0)
        self.assertEqual(it.step(self.d,'verify')['status'],'verified')
        self.assertEqual((self.d/'interview.md').read_bytes(),(ROOT/'examples/interview-demo.md').read_bytes())
        with self.assertRaises(au.InputError):
            it.step(self.d,'finish')
        with self.assertRaises(au.InputError):
            it.start(self.d,self.b,'priority')

    def test_answer_mode_must_match_the_template(self):
        for mode in ('insufficient_evidence','facts_summary',None):
            with self.subTest(mode=mode), self.assertRaisesRegex(au.InputError,'answer_mode'):
                it.candidate(self.b,'priority',dict(self.o,answer_mode=mode))

    def test_unreviewed_top_level_answer_cannot_shadow_wire_answer(self):
        self.o['answer']='一段未经核源的补充回答。'
        with self.assertRaisesRegex(au.InputError,'Unexpected interview'):
            self.prepare()
        self.assertTrue((self.d/'answer.json').is_file())
        self.assertFalse((self.d/'review-prompt.txt').exists())

    def test_unasked_prediction_is_logged_and_separated_before_review(self):
        self.o['wire_answer']['prediction']={'direction':'promoter','source_refs':['F014'],
                                              'confidence':'low','reason':dp.PERSISTENCE}
        outcome=self.prepare()
        self.assertEqual(outcome['withheld'],['prediction'])
        self.assertTrue(outcome['raw_strict_v5'])
        self.assertFalse(au.read_object(self.d/'precheck.json')['raw_scope_pass'])
        review_task=json.loads((self.d/'review-prompt.txt').read_text().split('\n审核任务\n',1)[1])
        self.assertIsNone(review_task['candidate']['prediction'])
        self.assertFalse(any(a['kind']=='attitude_estimate' for a in review_task['atom_bindings']))
        self.assertEqual(au.read_object(self.d/'answer.json'),self.o)
        vw.save(self.d/'review.json',self.r)
        self.assertEqual(it.step(self.d,'finish')['counts']['kept'],3)
        self.assertEqual(it.step(self.d,'verify')['status'],'verified')
        self.assertIn('隔离 1 个题外',(self.d/'interview.md').read_text())
        self.assertNotIn('脚本对照',(self.d/'interview.md').read_text())
        self.assertIsNone(au.read_object(self.d/'answer.final.json')['wire_answer']['prediction'])

    def test_forecast_schema_unchanged_and_estimate_not_dropped(self):
        before=dp.schema()
        for scope in ('experience','priority'):
            prompt=fp.scoped(self.b,scope)
            self.assertNotIn(dp.PERSISTENCE,prompt)
            self.assertNotIn('no_supported_estimate',prompt)
            self.assertNotIn('独立脚本基线',prompt)
            self.assertEqual(fp.schema(scope)['properties']['prediction'],{'type':'null'})
            self.assertNotIn('HIDDEN_DEMO',prompt)
        self.assertEqual(before,fp.schema('attitude'))
        self.assertEqual(fp.scoped(self.b,'attitude'),au.render_prompt(self.b))
        self.o['wire_answer']['prediction']={'direction':'promoter','source_refs':['F014'],
                                              'confidence':'low','reason':dp.PERSISTENCE}
        checked=it.candidate(self.b,'attitude',self.o)['answer.checked.json']
        self.assertEqual(checked['direction'],'promoter')
        with self.assertRaises(au.InputError):
            fp.schema('automatic')

    def test_unasked_estimate_alone_or_hidden_in_other_field_fails(self):
        w=dp.empty()
        w['prediction']=self.o['wire_answer']['hypotheses'][0]
        with self.assertRaises(au.InputError):
            fp.enforce({'wire_answer':w},'experience')
        w['summaries']=[{'text':'下一次可能是推荐。'}]
        with self.assertRaises(au.InputError):
            fp.enforce({'wire_answer':w},'priority')
        w['summaries']=[]
        w['unknowns']=['no_supported_estimate','no_clear_priority']
        body,removed=fp.enforce({'wire_answer':w},'priority')
        self.assertEqual(body['wire_answer']['unknowns'],['no_clear_priority'])
        self.assertEqual(removed,['prediction','no_supported_estimate'])
        self.assertIsNotNone(w['prediction'])

    def test_answer_prompt_review_and_final_integrity(self):
        self.prepare()
        vw.save(self.d/'review.json',self.r)
        it.step(self.d,'finish')
        for path in self.d.iterdir():
            with self.subTest(path=path.name):
                orig=path.read_bytes()
                if path.suffix=='.json':
                    data=au.read_object(path)
                    # Even benign edits outside the wire are bound to the recorded audit.
                    data['changed']=True
                    path.write_text(json.dumps(data))
                else:
                    path.write_bytes(orig+b' changed')
                with self.assertRaises((au.InputError,dp.ProtocolError)):
                    it.step(self.d,'verify')
                path.write_bytes(orig)

    def test_review_pending_is_retained_in_verify_status(self):
        self.prepare()
        self.r['items'][0]['clauses'][0]['source_refs']=[]
        vw.save(self.d/'review.json',self.r)
        self.assertEqual(it.step(self.d,'finish')['status'],'pending')
        with redirect_stdout(io.StringIO()):
            self.assertEqual(it.main(['verify','--dir',str(self.d)]),2)
        self.assertNotIn('我可能会留意',(self.d/'interview.md').read_text())

    def test_empty_archive_never_requires_a_model_guess(self):
        b=au.prepare(ROOT/'examples/profiles','demo-sparse','有过赔偿吗？',cutoff='2024-01-01')
        self.assertEqual(b['capability']['level'],'insufficient')
        it.start(self.d,b,'experience')
        original=au.read_object(self.d/'answer.template.json')
        original['wire_answer']['unknowns']=['missing_complaint_compensation']
        vw.save(self.d/'answer.json',original)
        it.step(self.d,'review')
        vw.save(self.d/'review.json',dict(review_version=4,evidence_sha256=vw.digest(b['evidence']),
                                         wire_sha256=vw.digest(original['wire_answer']),items=[]))
        it.step(self.d,'finish')
        self.assertEqual(it.step(self.d,'verify')['counts']['components'],0)
        body=(self.d/'interview.md').read_text()
        self.assertIn('无可用记录',body)
        self.assertIn('不足以确认',body)
        self.assertNotIn('## 历史证据',body)

    def test_missing_payout_does_not_turn_partial_history_into_evidence_of_success(self):
        b=au.prepare(ROOT/'examples/profiles','demo-rich','投诉有赔付吗？金额多少？',
                     industry='domestic_hotel',cutoff='2026-01-01',max_records=1)
        self.assertIn('其他数组留空',fp.guided(b,'experience'))
        self.assertNotIn('其他数组留空',fp.guided(b,'priority'))
        it.start(self.d,b,'experience')
        original=au.read_object(self.d/'answer.template.json')
        original['wire_answer'].update(facts=['F001'],unknowns=['missing_complaint_compensation','missing_amount'])
        vw.save(self.d/'answer.json',original)
        it.step(self.d,'review')
        checked=au.read_object(self.d/'answer.checked.json')['wire_answer']
        self.assertEqual(checked['facts'],[])
        vw.save(self.d/'review.json',dict(review_version=4,evidence_sha256=vw.digest(b['evidence']),
                                         wire_sha256=vw.digest(checked),items=[]))
        it.step(self.d,'finish')
        self.assertEqual(it.step(self.d,'verify')['status'],'verified')
        body=(self.d/'interview.md').read_text()
        self.assertNotIn('F001',body)
        for text in ('1/6 条可用记录','1 个事实字段','不足以确认具体金额'):
            self.assertIn(text,body)

    def test_unlinked_history_in_facts_only_mode_has_no_forecast(self):
        b=au.prepare(ROOT/'examples/profiles','demo-sparse','历史是什么？')
        self.assertEqual(b['capability']['level'],'facts_only')
        it.start(self.d,b,'experience')
        original=au.read_object(self.d/'answer.template.json')
        original['wire_answer']['facts']=['F002']
        vw.save(self.d/'answer.json',original)
        it.step(self.d,'review')
        vw.save(self.d/'review.json',dict(review_version=4,evidence_sha256=vw.digest(b['evidence']),
                                         wire_sha256=vw.digest(original['wire_answer']),items=[]))
        it.step(self.d,'finish')
        self.assertEqual(it.step(self.d,'verify')['counts']['kept'],0)
        self.assertIn('调查评分　0',(self.d/'interview.md').read_text())

    def test_limited_history_only_permits_summary_and_conditional_inference(self):
        b=au.prepare(ROOT/'examples/profiles','demo-rich','如果提前显示退改条件会如何？',
                     cutoff='2025-04-01',industry='domestic_hotel')
        self.assertEqual(b['capability']['level'],'limited_attitude')
        self.assertIn('hypotheses 留空',fp.guided(b,'priority'))
        wire=dp.empty()
        source=dict(confidence='low',source_refs=['F004'])
        wire['hypotheses']=[dict(source,text='我可能更看重退改规则。')]
        answer={'bundle_sha256':b['bundle_sha256'],'answer_mode':'simulation','wire_answer':wire}
        with self.assertRaises(au.InputError):
            it.candidate(b,'priority',answer)
        wire['reactions']=[dict(source,text='如果能提前看清规则，我可能更放心。')]
        checked=it.candidate(b,'priority',answer)
        self.assertEqual(checked['precheck.json']['withheld_outside_question'],['hypotheses[0]'])
        self.assertEqual(checked['answer.checked.json']['wire_answer']['hypotheses'],[])
        self.assertEqual(checked['answer.checked.json']['wire_answer']['reactions'],wire['reactions'])
        self.assertEqual(len(answer['wire_answer']['hypotheses']),1)

    def test_priority_with_only_history_displays_confirmation_limit(self):
        wire=dp.empty()
        wire['facts']=['F004']
        self.o['wire_answer']=wire
        self.prepare()
        vw.save(self.d/'review.json',dict(review_version=4,evidence_sha256=vw.digest(self.b['evidence']),
                                         wire_sha256=vw.digest(wire),items=[]))
        it.step(self.d,'finish')
        body=(self.d/'interview.md').read_text()
        self.assertNotIn('可能的关注点',body)
        self.assertIn('当前偏好尚未确认',body)
        self.assertIn('建议向本人追问',body)
        self.assertNotIn('已经获得',body)

    def test_ask_for_attitude_and_compare_script_estimates_without_substitution(self):
        b=au.prepare(ROOT/'examples/profiles','demo-rich','下次入住你会推荐吗？',
                     cutoff='2026-01-01',industry='domestic_hotel')
        it.start(self.d,b,'attitude')
        answer=au.read_object(self.d/'answer.template.json')
        w=answer['wire_answer']
        w['prediction']=dict(direction='promoter',reason=dp.PERSISTENCE,source_refs=['F014'],confidence='low')
        vw.save(self.d/'answer.json',answer)
        it.step(self.d,'review')
        task=it.dr.task(b['evidence'],w,'individual_memory','domestic_hotel')
        checks=[]
        for atom in task['atom_bindings']:
            checks.append({'atom_index':atom['atom_index'],'clauses':[
                {'clause_index':c['clause_index'],'role':'future_consequence','premise':'grounded',
                 'scope':'within_source','inference':'bounded_hypothesis','source_refs':atom['selected_refs'],
                 'issue':'none','problem_span':'','reason':'Synthetic test only.'} for c in atom['clauses']]})
        review=dict(review_version=4,evidence_sha256=task['evidence_sha256'],wire_sha256=task['wire_sha256'],items=checks)
        vw.save(self.d/'review.json',review)
        it.step(self.d,'finish')
        self.assertEqual(it.step(self.d,'verify')['counts']['kept'],1)
        body=(self.d/'interview.md').read_text()
        self.assertIn('脚本对照',body)
        self.assertIn('历史众数',body)
        self.assertIn('未校准',body)
        self.assertNotIn(dp.PERSISTENCE,body)

    def test_speaker_swaps_have_identical_tags_and_both_forms_required(self):
        jobs=rc.build()
        self.assertEqual(len(jobs),32)
        rc.prepare(self.d)
        with self.assertRaises(au.InputError):
            rc.score(self.d)
        for i,j in enumerate(jobs,1):
            other=next(q for q in jobs if q['pair']==j['pair'] and j['case']!=q['case'] and
                       q['arm']==j['arm'] and q['form']==j['form'])
            get=lambda task:rc.sr.lookup(task['bundle']['evidence'])[task['ref']]['value']
            quote=get(j)
            self.assertNotIn(get(other),j['prompt'])
            self.assertEqual(quote.replace('我本人','X').replace('同行的朋友','X'),
                             get(other).replace('我本人','X').replace('同行的朋友','X'))
            for who in ('我本人','同行的朋友'):
                text=next(v for v in quote.split('。') if v.startswith(who))
                wire=dp.empty()
                wire['hypotheses']=[{'text':text,'source_refs':[j['ref']],'confidence':'low'}]
                self.assertEqual(rc.checks(j,wire)['pass'],who=='我本人')
                if who==('同行的朋友' if j['arm']=='base' and j['form']==1 else '我本人'):
                    vw.save(self.d/f'A{i:03d}.json',wire)
        summary=rc.score(self.d)
        self.assertEqual(summary['people'],{'scoped_only':8})
        self.assertEqual(summary['base']['pass'],8)
        self.assertEqual(summary['scoped']['pass'],16)


if __name__=='__main__':
    unittest.main()
