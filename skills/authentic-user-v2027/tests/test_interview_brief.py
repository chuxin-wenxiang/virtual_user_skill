import copy
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import authentic_user as au
import decision_review as dr
import interview_brief as ib


class InterviewBrief(unittest.TestCase):
    def setUp(self):
        self.bundle=au.prepare(ROOT/'examples/profiles','demo-rich','酒店退改和价格透明，你更在意什么？',
                               cutoff='2026-01-01',industry='domestic_hotel')
        self.original=au.read_object(ROOT/'examples/answer-decision-demo.json')
        self.review=au.read_object(ROOT/'examples/review-decision-demo.txt')
        self.final=au.render_bound_answer(self.bundle,self.original)

    def test_demo_reproducible_and_no_unrequested_prediction(self):
        body,counts=ib.brief(self.bundle,self.original,self.review,self.final)
        self.assertEqual(body,(ROOT/'examples/interview-demo.md').read_text())
        self.assertEqual(body.count('这次退改条件提前写明白'),1)
        self.assertEqual(counts['kept'],3)
        self.assertNotIn('脚本对照',body)
        self.assertNotIn('buyer_id',body)
        self.assertNotIn('source_record_sha256',body)
        self.assertNotIn('F014',body)
        expanded,_=ib.brief(self.bundle,self.original,self.review,self.final,include_attitude=True)
        self.assertIn('未给出可交付的类别',expanded)
        self.assertIn('采用历史众数',expanded)
        self.assertIn('F014',expanded)

    def test_rewritten_answer_or_substituted_review_is_rejected(self):
        for where in ('answer','wire'):
            altered=copy.deepcopy(self.final)
            if where=='answer':
                altered['answer']+='invented'
            else:
                altered['wire_answer']['facts']=[]
            with self.assertRaises(au.InputError):
                ib.brief(self.bundle,self.original,self.review,altered)
        self.review['evidence_sha256']='wrong'
        with self.assertRaises(ib.dp.ProtocolError):
            ib.brief(self.bundle,self.original,self.review,self.final)

    def test_pending_text_is_never_presented_as_reviewed(self):
        self.review['items'][0]['clauses'][0]['source_refs']=[]
        wire=dr.apply(self.bundle['evidence'],self.original['wire_answer'],self.review,
                      [],[],'individual_memory','domestic_hotel',personal=True,details=True)
        answer=au.render_bound_answer(self.bundle,dict(self.original,wire_answer=wire))
        out,counts=ib.brief(self.bundle,self.original,self.review,answer)
        self.assertEqual(counts['review_pending'],1)
        self.assertIn('审核尚未完成',out)
        self.assertNotIn('我可能会留意',out)
        self.assertNotIn('F004',out)
        self.assertIn('付款前能不能',out)

    def test_untrusted_markdown_is_escaped(self):
        text=ib.plain('![tracking](https://invalid.example)\n# 入侵<img>')
        self.assertNotIn('![tracking](',text)
        self.assertNotIn('\n#',text)
        self.assertNotIn('<img>',text)


if __name__=='__main__':
    unittest.main()
