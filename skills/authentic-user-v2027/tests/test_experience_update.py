"""Only synthetic records. No connection, credential, profile default or human judgement."""
from contextlib import redirect_stdout
import copy
import io
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import authentic_user as au
import experience_update as u
import focus_prompt as fp
import interview as it
import validation_workflow as vw


HOTEL="domestic_hotel"
DATES=["2025-01-01","2025-02-01","2025-03-01","2025-04-01"]
DEMO=(ROOT/"examples/profiles","demo-rich",HOTEL,"2025-09-25 10:00:00","2026-01-01")
ERR=au.InputError


def profile(scores=(6,7),quotes=()):
    def base(i):
        return dict(date=DATES[i],industry=HOTEL)
    return {"synthetic":True,"L2_attitude":{
        "nps_history":[dict(base(i),score=x,tags=["费用展示"]) for i,x in enumerate(scores)],
        "verbatims":[dict(base(i),text=x,score=10) for i,x in enumerate(quotes)]}}


def compare(a):
    return u.compare(a,HOTEL,DATES[1],DATES[3])


class VisibleWindows(unittest.TestCase):
    def test_cutoff_inclusive_split_local_time_and_industry(self):
        source=profile((0,9,8,6),("之前要确认押金","现在更关心改期","新反馈需核对","保密内容"))
        d=compare(source)
        self.assertEqual([r["period"] for r in d["quotes"]],["earlier","added","added"])
        self.assertEqual(d["survey_update"]["base"]["scores"],[0])
        self.assertEqual(d["survey_update"]["category_crossings"],2)
        self.assertEqual(d["survey_update"]["net_change"],"up")
        self.assertNotIn("保密内容",au.canonical(d))
        history=source["L2_attitude"]
        history["verbatims"][-1].update(text="changed later")
        history["nps_history"][-1].update(score=2)
        history["verbatims"].append(dict(date=DATES[1],industry="train",text="跨行业"))
        history["nps_history"].reverse()
        self.assertEqual(d,u.compare(source,HOTEL,"2025-01-31T16:00:00Z",DATES[3]))

    def test_conflicts_and_missing_are_not_replaced_by_feedback_or_an_older_score(self):
        for scores in ((8,None,10),(None,8),(None,None),(),(9,)):
            d=compare(profile(scores,("有反馈附分","也有附分")))
            self.assertEqual(d["survey_update"]["net_change"],"unresolved")
        a=profile()
        rows=a["L2_attitude"]["nps_history"]
        rows.append(dict(rows[1],score=3))
        result=compare(a)["survey_update"]
        self.assertEqual(result["added"][0]["state"],"conflict")
        self.assertEqual(result["net_change"],"unresolved")
        rows[-1]["score"]=None
        self.assertEqual(compare(a)["survey_update"]["added"][0]["state"],"missing")

    def test_return_to_same_grade_does_not_hide_in_between_crossings(self):
        for scores,change,n in [((9,6,9),"same_score",2),((10,9),"within_category",0),
                                 ((10,6),"down",1),((6,0),"within_category",0)]:
            a=profile(scores)
            surveys=a["L2_attitude"]["nps_history"]
            surveys.append(dict(surveys[-1],tags=["变动了一个标签"]))
            result=compare(a)["survey_update"]
            self.assertEqual((result["net_change"],result["category_crossings"]),(change,n))
            self.assertEqual(len(result["added"]),len(scores)-1)

    def test_anchor_choice_and_duplicate_words(self):
        a=profile((),("能否改签Ａ","能否改签A","补充说明："))
        d=compare(a)
        self.assertEqual([v["repeat"] for v in d["quotes"]],[False,True])
        self.assertIn("相同措辞",u.markdown(d))
        self.assertFalse(d["explicit_opinion_change_verified"])
        self.assertEqual(d["model_calls"],0)
        self.assertIn("未找到可用原话",u.markdown(compare(profile())))
        for industry,split,end in [(None,DATES[1],DATES[2]),("unknown",DATES[1],DATES[2]),
                                    (HOTEL,DATES[1],DATES[1]),(HOTEL,DATES[2],DATES[1])]:
            with self.assertRaises(ERR):
                u.compare(a,industry,split,end)

    def test_html_and_markup_never_become_new_instructions(self):
        body=u.markdown(compare(profile(quotes=("<img>\n# [click](example)\u202e","现在只考虑可提前取消"))))
        self.assertNotIn("<img>",body)
        self.assertNotIn("\n# [click]",body)
        self.assertNotIn("\u202e",body)
        self.assertIn("↵",body)

    def test_speaker_change_conditions_and_resolution_are_only_prompts(self):
        candidate="我以前更看重价格，现在更看重能否退订。"
        self.assertIn("before_after_wording",u.signals(candidate))
        for text,cue in [("朋友说"+candidate,"speaker"),("我以前关注价格，现在更关心同伴的感受。","speaker"),
                         ("如果"+candidate,"conditional_or_reported"),("“"+candidate+"”","conditional_or_reported"),
                         ("退款已经到账，但过程很麻烦","resolution"),("问题解决了，没改主意","resolution"),
                         ("我以前关心价格，现在更关心孩子的早餐。","speaker")]:
            self.assertIn(cue,u.signals(text))
            self.assertNotIn("before_after_wording",u.signals(text))
        self.assertFalse(compare(profile(quotes=("以前想换日期",candidate)))["explicit_opinion_change_verified"])

    def test_progress_is_a_question_even_for_negation_hearsay_and_mixed_objects(self):
        for text in ("退款到账了","退款已到帐","改期已经办妥","问题还未解决","没有处理好了",
                     "还在处理中","如果补发了","客服说退款已到账","押金到账了，赔付未到账","是否已经受理？"):
            with self.subTest(text=text):
                result=compare(profile(quotes=(text,)))
                cues=result["quotes"][0]["cues"]
                self.assertIn("progress_check",cues)
                self.assertFalse(set(cues) & {"resolution","unfinished","comparison_check"})
                self.assertIn("核实办理对象和进度",u.markdown(result))
                self.assertFalse(result["explicit_opinion_change_verified"])

    def test_denial_report_and_hypothesis_cannot_ask_why_the_person_switched(self):
        direct="我以前更看重价格，现在更看重能否退订。"
        for text in ("我没改主意","我没有改变主意","我没改口","我并非改口","我不打算改变想法",
                     "我还是更在意隔音","我的立场没变","退款到账了，我没改主意"):
            self.assertIn("continuity_check",u.neutral_signals(text))
            self.assertNotIn("comparison_check",u.neutral_signals(text))
        for text in ("朋友说"+direct,"如果"+direct,"“"+direct+"”","他说我改了主意",
                     "航班改为明天出发","我没改期","我没有改日期","她说我没改口","我改口了吗？"):
            self.assertFalse(set(u.neutral_signals(text)) & {"comparison_check","continuity_check"})
        self.assertEqual(u.neutral_signals(direct),["comparison_check"])
        self.assertEqual(u.neutral_signals("我改变了想法"),["comparison_check"])

    def test_interview_notes_and_history_route_to_the_same_open_checks(self):
        for text in ("我改了主意","我没改主意","退款到账了","朋友说我改了主意"):
            d=compare(profile(quotes=(text,)))
            v=dict(d["quotes"][0],latest_visible_quote=True,literal_overlap=True)
            entry=dict(kind="topic_hypothesis",path=["hypotheses",0],clauses=[dict(clause=0,quotes=[v])])
            notes="".join(u.interview_notes(dict(reviewed=[entry])))
            self.assertTrue(notes)
            self.assertNotIn("改变发生的情境",notes)
            self.assertNotIn("会让你改变主意",u.markdown(d))
            for key in set(v["cues"]) & u.PROBES.keys():
                self.assertIn(u.PROBES[key][1],notes)
        self.assertFalse(u.signals_for("退款到账了","2027.0.0-alpha.26"))
        self.assertIn("possible_revision",u.signals_for("朋友说我改了主意","2027.0.0-alpha.25"))

    def test_literal_fragments_never_bridge_fields(self):
        self.assertEqual(u.fragments("性价比：非常好，服务态度满意。"),{"非常好"})
        self.assertEqual(u.fragments("退改。日期？"),set())
        self.assertIn("发车前",u.fragments("发车前不能改签"))
        self.assertNotIn("退改期",u.fragments("退改，期限"))
        self.assertNotIn("123",u.fragments("订单123"))
        for n in (True,1,9):
            with self.assertRaises(ERR):
                u.fragments("测试测试",n)

    def test_demo_and_private_binding_and_tamper(self):
        with tempfile.TemporaryDirectory() as t:
            out=Path(t)/"report"
            with redirect_stdout(io.StringIO()):
                self.assertEqual(u.main(["demo","--dir",str(out)]),0)
            self.assertFalse(out.stat().st_mode & 0o077)
            self.assertTrue(u.run("verify",out,*DEMO)["verified"])
            md=out/"update.md"
            self.assertEqual(md.read_bytes(),(ROOT/"examples/update-demo.md").read_bytes())
            with self.assertRaises(ERR):
                u.run("verify",out,*DEMO[:-1],"2025-12-31")
            md.write_text(md.read_text()+"tamper")
            with self.assertRaises(ERR):
                u.run("verify",out,*DEMO)
            with self.assertRaises((ERR,FileExistsError)):
                u.run("build",out,*DEMO)
            alt=Path(t)/"second"
            u.run("build",alt,*DEMO)
            (alt/"subject-check.json").write_text("{}")
            with self.assertRaises((ERR,TypeError)):
                u.run("verify",alt,*DEMO)


class ReviewedOnly(unittest.TestCase):
    def setUp(self):
        root=ROOT/"examples"
        self.bundle=au.prepare(root/"profiles","demo-rich","酒店退改和价格透明，你更在意什么？",
                               cutoff=DEMO[-1],industry=HOTEL)
        self.original=au.read_object(root/"answer-decision-demo.json")
        self.review=au.read_object(root/"review-decision-demo.txt")

    def deliver(self):
        candidate=it.candidate(self.bundle,"priority",self.original)
        self.assertIn(u.REVIEW,candidate["review-prompt.txt"])
        checked=candidate["answer.checked.json"]
        self.review["wire_sha256"]=vw.digest(checked["wire_answer"])
        return it.delivered(self.bundle,"priority",self.original,checked,self.review)

    def test_notes_use_only_exact_reviewed_sources(self):
        self.review["items"][0]["clauses"][0]["source_refs"]=["F004"]
        self.review["items"][0]["detail_check"]["links"][0].update(ref="F004",source_span="没有看清退改规则")
        delivered=self.deliver()
        audit=delivered["review-audit.json"]
        data=audit["experience_update"]
        first=data["reviewed"][0]["clauses"][0]["quotes"]
        self.assertEqual([(r["ref"],r["latest_visible_quote"]) for r in first],[("F004",False)])
        self.assertFalse(data["semantic_change_verified"])
        self.assertIn("仍适用",delivered["interview.md"])
        self.assertNotIn("F016",au.canonical(first))
        altered=copy.deepcopy(audit["reviewed_sources"])
        altered[0]["clauses"][0]["source_refs"]=["F010"]
        with self.assertRaises(ERR):
            u.reviewed_details(self.bundle,delivered["answer.final.json"]["wire_answer"],altered)

    def test_current_only_and_scope(self):
        for name,text in [("priority",u.DETAIL),("attitude",u.UPDATE)]:
            current=fp.guided(self.bundle,name)
            self.assertIn(text,current)
            bundle=dict(self.bundle,skill_version="2027.0.0-alpha.23")
            bundle["bundle_sha256"]=au.bundle_digest(bundle)
            old=fp.guided(bundle,name)
            self.assertNotIn(text,old)
        self.assertNotIn(u.DETAIL,fp.guided(self.bundle,"complaint"))


if __name__=="__main__":
    unittest.main()
