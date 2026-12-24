"""Compare sealed synthetic interviews from two different evidence windows."""
from contextlib import redirect_stdout
import copy
import io
from pathlib import Path
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import authentic_user as au
import interview as it
import interview_update as up
import replay_updates as ru
import test_interview_context as fixture
import validation_workflow as vw

ERR=au.InputError


class Comparisons(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.tmp=Path(tmp.name)
        cls.root=cls.tmp/"saved"
        ru.replay(cls.root,current_report=True)
        cls.paths={}
        for k,job in ru.inputs()[0].items():
            industry=job["bundle"]["industry_filter"]
            cls.paths[industry,job["phase"]]=cls.root/k
        cls.first=cls.root/"A010"
        cls.second=cls.root/"A005"
        cls.peer=cls.root/"A013"

    def test_only_self_branch_uses_new_words_for_all_four_scenarios(self):
        industries={k[0] for k in self.paths}
        self.assertEqual(len(industries),4)
        for name in industries:
            for phase in ("self","companion"):
                a,b=[up.repeat.verified(self.paths[name,p]) for p in ("before",phase)]
                d=up.compare(a,b)
                self.assertFalse(d["personal_change_verified"])
                self.assertEqual(d["new_quote_records"],1)
                self.assertEqual(d["new_survey_times"],1)
                self.assertEqual(d["newly_observed_fields_cited"],int(phase=="self"))
                self.assertEqual(d["cited_new_quote"],phase=="self")
                self.assertEqual(d["shared_cited_fields"],int(phase=="companion"))
                self.assertNotIn("HIDDEN_FUTURE",au.canonical(d))
                self.assertNotIn("user-",au.canonical(d))
                self.assertNotIn("demo-change",au.canonical(d))
                if phase=="companion":
                    self.assertIn("没有直接引用新增字段",up.markdown(d))
                    self.assertNotIn("同行的朋友最近",up.markdown(d))

    def test_open_questions_come_from_the_cited_field(self):
        first,second=[up.repeat.verified(p) for p in (self.first,self.second)]
        d=up.compare(first,second)
        self.assertEqual(d["protocol"],up.VERSION)
        body=up.markdown(d)
        self.assertIn(up.eu.PROBES["comparison_check"][2],body)
        self.assertNotIn("改变发生的情境",body)
        self.assertNotIn("是谁提出这个要求",body)
        entry=d["rounds"][1]["cited"][0]
        entry.update(value="退款到账了，没改主意",cues=up.eu.neutral_signals("退款到账了，没改主意"))
        for key in ("progress_check","continuity_check"):
            self.assertEqual(up.markdown(d).count(up.eu.PROBES[key][2]),1)
        self.assertNotIn("处理后",up.markdown(d))

    def test_only_reviewed_first_estimate_clause_and_comparable_direction(self):
        paths=[]
        for dt,ref,grade in (("2026-01-01","F014","promoter"),("2026-03-01","F020","detractor")):
            p=self.tmp/dt
            b=au.prepare(fixture.PROFILES,"demo-rich","下一次酒店评价可能落在哪一档？",
                         cutoff=dt,industry="domestic_hotel")
            original,_,review=fixture.materials(b,refs=[ref],direction=grade)
            it.start(p,b,"attitude")
            vw.save(p/"answer.json",original)
            it.step(p,"review")
            vw.save(p/"review.json",review)
            it.step(p,"finish")
            paths.append(up.repeat.verified(p))
        report=up.compare(*paths)
        self.assertFalse(report["same_direction"])
        self.assertEqual(report["attitude"]["alignment"],"latest")
        self.assertEqual(report["attitude"]["history"]["category_crossings"],1)
        self.assertFalse(report["attitude"]["both_scores_cited"])
        self.assertIn("优先核实这次变化",up.markdown(report))
        self.assertTrue(report["cited_new_survey_score"])
        self.assertFalse(report["cited_new_quote"])
        self.assertIn("新调查不能单独证明",up.markdown(report))
        self.assertEqual([x["clause"] for x in report["rounds"][1]["cited"]],[1])
        self.assertEqual(report["rounds"][1]["cited"][0]["value"],2)

    def test_quoted_novel_detail_cannot_jump_to_another_clause(self):
        old=[dict(kind="verbatim",text="原来喜欢临街房间"),dict(kind="survey",tags=["价格展示"])]
        new=[dict(kind="verbatim",text="浴室防滑垫")]
        def result(phrase,refs):
            return up.detail_review(old,new,dict(delivered={"text":phrase},cited=refs))
        ref=dict(ref="F004",new=True,field="text",clause=1,value="浴室防滑垫")
        self.assertEqual(result("临街房间",[])["state"],"not_cited")
        self.assertEqual(result("临街房间",[dict(ref,new=False)])["state"],"not_cited")
        self.assertEqual(result("喜欢临街房间，浴室防滑垫。",[ref])["state"],"check_paraphrase")
        self.assertEqual(result("比较看重洗澡时防止滑倒。",[ref])["state"],"check_paraphrase")
        self.assertEqual(result("浴室防滑垫。",[ref])["matches"],[dict(ref="F004",clause=1)])
        new.append(dict(kind="verbatim",text="临街房间"))
        self.assertEqual(result("临街房间",[dict(ref,value="临街房间")])["state"],"other_new_quote")
        new[:]=[dict(kind="verbatim",text="临街房间，价格展示")]
        self.assertEqual(result("临街房间",[])["state"],"no_new_fragment")
        self.assertEqual(up.detail_review(old,new,dict(delivered=None))["state"],"no_judgment")

    def test_missing_forecast_not_treated_as_stable(self):
        old=[dict(kind="survey",date="2025-01-01",score=9)]
        new=[dict(kind="survey",date="2025-04-01",score=6)]
        d=dict(delivered=None,cited=[])
        self.assertEqual(up.attitude_review(old,new,d)["alignment"],"no_estimate")
        self.assertEqual(up.attitude_review(old,[],d)["alignment"],"unresolved")
        d.update(delivered={"direction":"passive"},cited=[dict(field="score",date=v["date"],value=v["score"])
                                                         for v in old+new])
        self.assertEqual(up.attitude_review(old,new,d)["alignment"],"other")
        self.assertTrue(up.attitude_review(old,new,d)["both_scores_cited"])
        d["delivered"]["direction"]="promoter"
        self.assertEqual(up.attitude_review(old,new,d)["alignment"],"previous")
        new.append(dict(kind="survey",date="2025-05-01",score=10))
        change=up.attitude_review(old,new,d)
        self.assertEqual(change["alignment"],"both")
        self.assertEqual(change["history"]["category_crossings"],2)
        self.assertFalse(change["both_scores_cited"])

    def test_incompatible_or_incomplete_windows_are_never_compared(self):
        a,b=map(up.repeat.verified,(self.first,self.second))
        for new in (a,up.repeat.verified(self.paths["train","self"]),
                    up.repeat.verified(self.paths["domestic_hotel","unknown"]),dict(b,status="pending")):
            with self.assertRaises(ERR):
                up.compare(a,new)
        with self.assertRaises(ERR):
            up.compare(b,a)
        for key,value in (("question","另一个问题"),("subject_alias","user-000000000000")):
            d=copy.deepcopy(b)
            d["evidence"][key]=value
            d["evidence"]["bundle_sha256"]=au.bundle_digest(d["evidence"])
            with self.assertRaises(ERR):
                up.check_inputs(a,d)
        for cutoff,max_rows in (("2025-07-15",1),("2025-02-02",24),("2025-07-02",24)):
            d=copy.deepcopy(b)
            d["evidence"]=au.prepare(fixture.PROFILES,"demo-rich","合成题",cutoff=cutoff,
                                     industry="domestic_hotel",max_records=max_rows)
            with self.assertRaises(ERR):
                up.check_inputs(a,d)

    def test_identical_history_and_changed_older_source_rejected(self):
        with tempfile.TemporaryDirectory() as work:
            root=Path(work)
            p=root/"archives_v2027"
            p.mkdir()
            profile=au.load_archive(fixture.PROFILES,"demo-rich")[0]
            path=p/"demo-rich.json"
            def mock_window(dt):
                path.write_text(au.canonical(profile))
                b=au.prepare(root,"demo-rich","比较两个时间窗",cutoff=dt,industry="domestic_hotel")
                return dict(evidence=b,status="verified",run={"scope":"priority"})
            a=mock_window("2025-06-01")
            with self.assertRaisesRegex(ERR,"No eligible"):
                up.check_inputs(a,mock_window("2025-06-02"))
            profile["L2_attitude"]["verbatims"][0]["text"]="更改旧记录"
            with self.assertRaisesRegex(ERR,"Older evidence"):
                up.check_inputs(a,mock_window("2026-01-01"))

    def test_rebuild_and_reject_output_tampering(self):
        with tempfile.TemporaryDirectory() as work:
            directory=Path(work)/"report"
            args=["--first",str(self.first),"--second",str(self.second),"--dir",str(directory)]
            with redirect_stdout(io.StringIO()):
                up.main(["compare"]+args)
                up.main(["verify"]+args)
            md=directory/"comparison.md"
            self.assertEqual(md.read_bytes(),(ROOT/"examples/updated-interviews-demo.md").read_bytes())
            self.assertEqual(md.read_text().count("我本人最近改了主意"),1)
            with self.assertRaises(ERR):
                up.run(self.first,self.second,directory,verify=False)
            with self.assertRaises(ERR):
                up.run(self.first,self.second,self.first/"sub",verify=False)
            md.write_text("changed")
            with self.assertRaises(ERR):
                up.run(self.first,self.second,directory,verify=True)


if __name__=="__main__":
    unittest.main()
