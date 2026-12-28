import copy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import authentic_user as au
import decision_protocol as dp
import interview as it
import interview_sources as sources
import source_registry as sr
import validation_workflow as vw


class InterviewSources(unittest.TestCase):
    def setUp(self):
        examples = ROOT/'examples'
        self.bundle = au.prepare(examples/'profiles','demo-rich','酒店退改和价格透明，你更在意什么？',
                                 cutoff='2026-01-01',industry='domestic_hotel')
        self.answer = au.read_object(examples/'answer-decision-demo.json')
        self.wire = self.answer['wire_answer']
        self.review = au.read_object(examples/'review-decision-demo.txt')
        self.items = self.review['items']

    def deliver(self,scope='priority'):
        checked = it.candidate(self.bundle,scope,self.answer)['answer.checked.json']
        self.review['wire_sha256'] = vw.digest(checked['wire_answer'])
        before = copy.deepcopy((self.answer,checked,self.review))
        result = it.delivered(self.bundle,scope,self.answer,checked,self.review)
        self.assertEqual(before,(self.answer,checked,self.review))
        return result['interview.md'],result['review-audit.json'],result['answer.final.json']['wire_answer']

    def test_unused_text_absent_from_report_and_probe_but_in_audit(self):
        self.items[0]['clauses'][0]['source_refs'] = ['F016']
        body,audit,final = self.deliver()
        first = audit['reviewed_sources'][0]
        self.assertEqual(first['candidate_only_refs'],['F004'])
        self.assertEqual(first['reviewed_refs'],['F016'])
        self.assertEqual(final,self.wire)
        self.assertNotIn('F004',body)
        self.assertNotIn('想改日期',body)
        self.assertNotIn('2025-01-10',body)
        self.assertIn('第1条推断可回看 2025-09-25〔F016〕',body)
        self.assertIn('1 处候选引用',body)

    def test_unneeded_ref_can_still_be_an_independent_fact(self):
        self.wire['facts'] = ['F004']
        self.items[0]['clauses'][0]['source_refs'] = ['F016']
        body,audit,final = self.deliver()
        top,evidence = body.split('## 历史证据')
        self.assertNotIn('F004',top)
        self.assertIn('〔F004〕',evidence)
        self.assertIn('**F004**',evidence)
        self.assertEqual(final['facts'],['F004'])

    def test_removal_is_local_to_one_hypothesis(self):
        self.items[0]['clauses'][0]['source_refs'] = ['F004']
        self.items[0]["detail_check"]["links"][0].update(ref="F004",source_span="没有看清退改规则")
        body,audit,final = self.deliver()
        first,other = body.split('## 条件反应')
        self.assertNotIn('F016',first)
        self.assertIn('〔F016〕',other.split('## 仍无法确定')[0])
        self.assertIn('第1条推断可回看 2025-01-10〔F004〕。',body)
        self.assertEqual(body.count('这次退改条件提前写明白'),1)

    def test_reordered_clauses_split_references_and_never_copy_free_review_notes(self):
        self.wire['reactions'][0]['source_refs'] = ['F004','F016']
        clauses = self.items[2]['clauses']
        clauses[0].update(source_refs=['F004'],reason='DO_NOT_COPY_PRIVATE_REVIEW_REASON')
        self.items[2]["detail_check"]["links"][0].update(ref="F004",source_span="没有看清退改规则")
        clauses.reverse()
        self.items.reverse()
        body,audit,_ = self.deliver()
        link = audit['reviewed_sources'][2]
        self.assertEqual([c['role'] for c in link['clauses']],['future_condition','future_consequence'])
        self.assertIn('如果事先写清退改条件〔F004〕，我可能更放心〔F016〕。',body)
        self.assertNotIn('DO_NOT_COPY',body+json.dumps(audit))

    def test_pending_first_hypothesis_cannot_shift_citations_to_second(self):
        self.items[0]['clauses'][0]['source_refs'] = []
        self.items.reverse()
        body,audit,final = self.deliver()
        self.assertFalse(audit['all_reviews_valid'])
        first = audit['reviewed_sources'][0]
        self.assertEqual(first['atom_index'],1)
        self.assertEqual(first['checked_path'],['hypotheses',1])
        self.assertEqual(first['delivered_path'],['hypotheses',0])
        self.assertEqual(first['reviewed_refs'],['F010'])
        self.assertNotIn('F004',body)
        self.assertIn('第1条推断可回看 2025-05-20〔F010〕',body)
        self.assertNotIn('第2条推断',body)
        self.assertEqual(len(final['hypotheses']),1)

    def test_precheck_removed_first_hypothesis_does_not_break_binding(self):
        self.wire['hypotheses'][0]['source_refs'] = ['F999']
        self.items.pop(0)
        for i,item in enumerate(self.items):
            item['atom_index'] = i
        body,audit,final = self.deliver()
        self.assertEqual(audit['reviewed_sources'][0]['checked_path'],['hypotheses',0])
        self.assertEqual(audit['reviewed_sources'][0]['reviewed_refs'],['F010'])
        self.assertIn('预检隔离 1 条',body)
        self.assertNotIn('F004',body)

    def test_no_quoted_prompt_when_only_tags_are_cited_for_this_judgment(self):
        self.wire['hypotheses'][0]['source_refs'].append('F001')
        self.items[0]['clauses'][0]['source_refs'] = ['F001']
        body,_,_ = self.deliver()
        hint = next(t for t in body.splitlines() if '第1条推断' in t)
        self.assertIn('审核未引用原话',hint)
        self.assertNotIn('F016',hint)
        self.assertNotIn('第1条推断可回看',body)

    def test_pure_metadata_does_not_inherit_support_from_unused_quote(self):
        self.wire['hypotheses'][0]['source_refs'].append('F003')
        self.items[0]['clauses'][0]['source_refs'] = ['F003']
        body,audit,final = self.deliver()
        self.assertEqual(audit['review_contract_errors'][0]['stage'],'reviewed_refs')
        self.assertEqual(audit['review_decision_counts']['review_pending'],1)
        self.assertNotIn('F003',body)
        self.assertEqual(final['hypotheses'],self.wire['hypotheses'][1:])
        self.assertIn('实际引用未满足字段要求',body)

    def test_matching_category_in_another_clause_cannot_rescue_consequence(self):
        self.wire['reactions'][0].update(text='如果条件提前写清，我可能仍会推荐。',
                                        source_refs=['F016','F014','F008'])
        clauses = self.items[2]['clauses']
        clauses[0]['source_refs'] = ['F016','F014']
        self.items[2]['detail_check']['links'][0]['answer_span']='条件提前写清'
        for refs in (['F016'],['F008'],['F014']):
            with self.subTest(refs=refs):
                clauses[1]['source_refs'] = refs
                body,audit,final = self.deliver('attitude')
                self.assertEqual(bool(final['reactions']),refs==['F014'])
                self.assertEqual('仍会推荐' in body,refs==['F014'])
                self.assertIn('脚本对照',body)
                self.assertNotIn('给访谈员的核实提示',body)
                self.assertEqual(audit['review_decision_counts']['kept'],3 if refs==['F014'] else 2)

    def test_different_continuation_phrases_and_an_unrelated_persistent_condition(self):
        for phrase in ('可能继续推荐','可能仍然会推荐','仍可能会推荐','也许仍愿意推荐'):
            with self.subTest(phrase=phrase):
                self.wire['reactions'][0].update(text='如果条件提前写清，我'+phrase+'。',
                                                source_refs=['F016','F014'])
                _,audit,final = self.deliver('attitude')
                self.assertEqual(final['reactions'],[])
                self.assertEqual(audit['review_decision_counts']['review_pending'],1)
        self.wire['reactions'][0].update(text='如果仍未退款，我可能不推荐。',source_refs=['F016'])
        _,audit,final = self.deliver('attitude')
        self.assertEqual(len(final['reactions']),1)
        self.assertEqual(audit['review_decision_counts']['review_pending'],0)

    def test_estimate_cannot_use_labels_only_or_borrow_a_baseline(self):
        self.wire['prediction'] = dict(direction='promoter',reason='条件清楚时可能更满意。',
                                       source_refs=['F013','F014'],confidence='low')
        c = dict(self.items[2]['clauses'][1],source_refs=['F013'])
        self.items.append({'atom_index':3,'detail_check':dict(state='not_applicable',links=[]),'personal_check':dict.fromkeys(('speaker','specificity','relation'),'not_applicable'),
                           'clauses':[dict(c,clause_index=i) for i in range(2)]})
        body,audit,final = self.deliver('attitude')
        self.assertIsNone(final['prediction'])
        self.assertEqual(audit['review_contract_errors'][0].get('stage'),'reviewed_refs')
        self.assertIn('未给出可交付的类别',body)
        self.assertIn('F014',body)
        self.assertIn('脚本对照',body)

    def test_unusable_summary_only_stays_pending_without_losing_unknown(self):
        self.answer['wire_answer'] = dict(dp.empty(),summaries=[
            dict(text='之前反馈过退改。',source_refs=['F001','F004'],confidence='low')])
        c = dict(self.items[0]['clauses'][0],source_refs=['F001'],role='historical_claim',
                 inference='faithful_summary')
        self.items[:] = [{'atom_index':0,'clauses':[c]}]
        body,audit,final = self.deliver('experience')
        self.assertEqual(audit['reviewed_sources'],[])
        self.assertEqual(final['unknowns'],['no_supported_estimate'])
        self.assertNotIn('F004',body)
        self.assertNotIn('之前反馈过退改',body)
        self.assertIn('审核尚未完成',body)

    def test_same_day_records_do_not_imply_independent_events(self):
        book = sr.lookup(self.bundle['evidence'])
        rows = {row['id']:copy.deepcopy(row) for row in self.bundle['evidence']}
        rows[book['F004']['evidence_id']]['date']='2025-09-24T16:01:00Z'
        _,audit,_ = self.deliver()
        hints=sources.probes(audit['reviewed_sources'],book,rows)
        self.assertIn('2025-09-25〔F004、F016〕',hints[0])
        self.assertNotIn('分别',hints[0])
        self.assertNotIn('两次',hints[0])

    def test_current_review_brief_mentions_only_clause_level_anchors(self):
        files=it.candidate(self.bundle,'priority',self.answer)
        self.assertIn('只列该分句实际用到的字段',files['review-prompt.txt'])
        self.assertIn('分句本身引用匹配的同业评分',files['review-prompt.txt'])

    def test_alpha17_compatibility_preserves_original_report_and_audit(self):
        for item in self.items:
            del item['personal_check']
            del item['detail_check']
        self.bundle['skill_version']='2027.0.0-alpha.17'
        self.bundle['bundle_sha256']=au.bundle_digest(self.bundle)
        self.answer['bundle_sha256']=self.bundle['bundle_sha256']
        self.items[0]['clauses'][0]['source_refs']=['F016']
        body,audit,_ = self.deliver()
        self.assertNotIn('reviewed_sources',audit)
        self.assertIn('〔F004、F016〕',body)
        self.assertNotIn('给访谈员的核实提示',body)

    def test_tamper_with_clause_audit_fails_verify(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'demo'
            it.start(path,self.bundle,'priority')
            vw.save(path/'answer.json',self.answer)
            it.step(path,'review')
            vw.save(path/'review.json',self.review)
            it.step(path,'finish')
            self.assertEqual(it.step(path,'verify')['status'],'verified')
            file = path/'review-audit.json'
            audit = au.read_object(file)
            audit['reviewed_sources'][0]['clauses'][0]['source_refs'] = ['F014']
            file.write_text(json.dumps(audit))
            with self.assertRaises(au.InputError):
                it.step(path,'verify')


if __name__=='__main__':
    unittest.main()
