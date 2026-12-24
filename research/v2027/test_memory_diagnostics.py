"""Synthetic cases for paired memory scoring, including abstentions, missingness and filtered peers."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory

import evidence_trial as et
import memory_diagnostics as md
from test_memory_trial import ERR, DEMO
import test_memory_trial as fixture


def answer(reason, *refs):
    return dict(reason=reason,refs=refs,direction=None,state="answered" if reason else "abstained")


def row(old="先问凌晨取车是否加价",new="我更关心异地还车窗口",later="异地还车窗口关门很早"):
    return dict(history={"feedback":[{"text":old,"ref":"V001"},{"text":new,"ref":"V002"}],
                         "tag_times":[{"tag":"价格"}]},older_refs={"V001"},later=later,
                answers={("Q3",arm,i):answer("异地还车窗口","V002")
                         for arm in md.ARMS for i in md.REPEATS})


class Diagnostics(unittest.TestCase):
    def setUp(self):
        case=fixture.MemoryTrial()
        case.setUp()
        self.k,self.p,self.spec=case.k,case.prompts,case.spec
        self.raw=et.demo_responses(self.k)
        self.seal=et.seal(self.k,self.raw)
        self.targets=et.outcomes(self.k,self.spec,DEMO,self.raw,self.seal)

    def data(self):
        return md.dataset(self.k,self.raw,self.seal,self.targets,self.p)

    def test_position_counts_and_opaque_result(self):
        body=md.analyze(self.k,self.raw,self.seal,self.targets,self.p,"trial",
                        lambda texts:{t:[1,0] for t in texts})
        self.assertEqual(body["planned"],18)
        self.assertEqual(body["missing"],2)
        self.assertEqual(body["Q2"]["all"]["arms"]["reference"]["states"]["missing"],1)
        self.assertEqual(body["Q2"]["all"]["arms"]["memory"]["states"]["abstained"],1)
        self.assertEqual(body["detail"]["arms"]["reference"]["missing"],1)
        self.assertEqual(body["matching"]["same_grade"]["pairs"],0)
        self.assertIsNone(body["matching"]["same_grade"]["methods"]["behavior"]["score"])
        self.assertNotIn(self.targets["P001"]["text"],json.dumps(body,ensure_ascii=False))
        self.assertFalse(body["independent_semantic_review"])

    def test_no_credit_for_wrong_quote_or_template(self):
        d=row()
        words=md.vocabulary({"x":d},3)["x"]
        def flags(item):
            return md.detail_flags(d,words,item,3)
        missing=flags(answer("异地还车窗口","V001"))
        self.assertTrue(missing["uncited_only"])
        self.assertFalse(missing["any_cited"])
        both=flags(answer("凌晨取车和异地还车窗口","V001","V002"))
        self.assertTrue(both["both_cited"])
        self.assertTrue(both["recent_in_later"])
        self.assertFalse(flags(answer(""))["any_cited"])
        template=row("评价内容：蓝羊","商家服务：紫鹭")
        self.assertEqual(md.vocabulary({"t":template},3)["t"],{"V001":set(),"V002":set()})

    def test_common_across_industries_or_tag_is_excluded_even_if_peer_removed(self):
        d=row()
        d["industry"]="a"
        other=row("异地还车窗口","隔音不错")
        other["industry"]="b"
        full={"x":d,"y":other}
        self.assertEqual(md.details({"x":d},pool=full)["arms"]["memory"]["any_cited"],0)
        self.assertEqual(md.details({"x":d})["arms"]["memory"]["any_cited"],3)
        d["history"]["tag_times"].append({"tag":"异地还车窗口"})
        self.assertEqual(md.details({"x":d})["arms"]["memory"]["any_cited"],0)
        self.assertIsNone(md.details({}))

    def test_repeated_across_windows_not_counted_as_new_detail(self):
        d=row("担心异地还车窗口","异地还车窗口")
        item=md.details({"x":d})["arms"]["memory"]
        self.assertEqual(item["any_cited"],3)
        self.assertEqual(item["shared_cited"],3)
        self.assertEqual(item["new_only_cited"],0)
        self.assertEqual(item["both_cited"],0)

    def test_change_abstention_and_wrong_direction_are_different(self):
        data=self.data()
        d=data["P001"]
        d["truth"]="promoter"
        d["latest"]="passive"
        for i,v in enumerate(("passive","detractor",None),1):
            d["answers"]["Q2","reference",i].update(direction=v,state="answered" if v else "abstained")
            d["answers"]["Q2","behavior",i].update(direction="promoter",state="answered")
        q=md.attitude(data)
        a=q["arms"]["reference"]
        self.assertEqual((a["wrong_new_class"],a["missed_change"],a["absent_changed"]),(1,1,1))
        c=q["changes"]["behavior-minus-reference"]
        self.assertEqual((c["gain"],c["switched"],c["both_gain"],c["first_only"]),(3,2,2,1))
        d["truth"]="passive"
        q=md.attitude(data)
        self.assertEqual(q["arms"]["behavior"]["false_change"],3)
        self.assertIsNone(q["arms"]["behavior"]["exact_new_class_recall"])
        self.assertIsNone(md.attitude({}))

    def test_requires_seal_agreement_and_fixed_controls(self):
        for part in ("answer","control","reference"):
            k,raw=deepcopy(self.k),deepcopy(self.raw)
            if part=="answer":
                raw["responses"][0]["answer"]["reason"]="changed"
            elif part=="control":
                k["controls"]["P001"]["latest"]="detractor"
            else:
                k["rows"][0]["refs"].pop()
            with self.assertRaises(ERR):
                md.dataset(k,raw,self.seal,self.targets,self.p)

    def test_source_packet_integrity_before_outcomes(self):
        with TemporaryDirectory() as tmp:
            folder=Path(tmp)/"trial"
            et.publish_inputs(folder,(self.k,self.p))
            spec,resp=Path(tmp)/"spec.json",Path(tmp)/"responses.json"
            for path,body in ((spec,self.spec),(resp,self.raw),(folder/"answers-seal.private.json",self.seal)):
                et.vw.save(path,body)
            args=SimpleNamespace(model_phases_ended=True,dir=folder,spec=spec,responses=resp,
                profiles_dir=DEMO,manifest_sha256=et.digest(self.k),seal_sha256=et.digest(self.seal),
                encoder=None,encoder_sha256=None)
            with patch.object(et,"verify",return_value=self.k):
                with patch.object(et,"outcomes") as opened:
                    with self.assertRaises((ERR,OSError)):
                        md.run(args)
                    opened.assert_not_called()
                et.make_deck(folder,self.k,self.raw,self.seal,None,prompts=self.p)
                self.assertEqual(md.run(args),dict(people=1,missing=2,service_calls=0))
                _,page=et.packet_paths(folder,True)
                page.write_bytes(page.read_bytes()+b" ")
                with patch.object(et,"outcomes") as opened:
                    with self.assertRaises(ERR):
                        md.run(args)
                    opened.assert_not_called()

    def test_hold_pairs_fixed_when_excluding_repeats(self):
        d=self.data()["P001"]
        data={str(i):deepcopy(d) for i in range(4)}
        data["0"]["repeated"]=True
        result=md.matching(data,"example",lambda texts:{t:(1,1) for t in texts})
        self.assertEqual(result["same_grade"]["pairs"],2)
        self.assertEqual(result["same_grade_without_repeats"]["pairs"],1)
        self.assertEqual(result["same_visible_grade"]["pairs"],2)
        self.assertEqual(result["same_grade"]["methods"]["behavior"]["score"],0.5)
        self.assertEqual(result["same_industry_without_repeats"]["removed_pairs"],1)



class MemoryFollowup(unittest.TestCase):
    def setUp(self):
        import memory_followup
        self.f=memory_followup

    def test_switches_require_two_answered_inputs(self):
        d=row()
        records=d["answers"]
        records["Q3","reference",1]=answer("凌晨取车","V001")
        records["Q3","reference",2]=dict(answer(""),state="missing")
        result=self.f.turnover({"x":d})
        inside=result["within"]["reference"]
        change=result["paired"]["behavior-minus-reference"]
        self.assertEqual((inside["answered"],inside["switches"],inside["unpaired"]),(1,1,2))
        self.assertEqual(change["unpaired"],1)
        self.assertEqual(change["transitions"],{"early_to_recent":1,"recent_to_recent":1})
        self.assertEqual(change["change_counts"]["old_only_cited"],{"gain":0,"loss":1})
        self.assertEqual(change["change_counts"]["new_only_cited"],{"gain":1,"loss":0})
        self.assertEqual(change["any_change"],0)
        self.assertNotIn("凌晨取车",json.dumps(result,ensure_ascii=False))

    def test_repetition_and_both_are_distinct_from_replacement(self):
        d=row("先问凌晨取车和车辆里程","车辆里程和异地还车")
        for i in md.REPEATS:
            d["answers"]["Q3","memory",i]=answer("车辆里程","V001")
            d["answers"]["Q3","behavior",i]=answer("凌晨取车和异地还车","V001","V002")
        result=self.f.turnover({"p":d})["paired"]["behavior-minus-memory"]
        self.assertEqual(result["transitions"],{"shared_to_both":3})
        self.assertEqual(result["switches"],0)
        self.assertEqual(result["change_counts"]["new_only_cited"]["gain"],3)
        self.assertEqual(result["change_counts"]["both_cited"]["gain"],3)

    def test_missing_or_malformed_never_becomes_an_explanation(self):
        d=row()
        for i in md.REPEATS:
            d["answers"]["Q3","memory",i]=dict(answer("凌晨取车","V001"),state="invalid")
        r=self.f.analyze({"x":d})
        for item in r["turnover"].values():
            compared=item["paired"]["behavior-minus-memory"]
            self.assertIsNone(compared["switch_rate"])
            self.assertIsNone(compared["any_change"])
            self.assertEqual(compared["unpaired"],3)
        self.assertIsNone(r["peers"])
        d["answers"]["Q3","memory",1]["state"]="wrong"
        with self.assertRaises(ERR):
            self.f.turnover({"x":d})

    @staticmethod
    def peer(score,labels,sector="rental",repeated=False):
        d=row()
        d["history"].update(industry=sector,surveys=[dict(scores=[score])],
                            tag_times=[dict(tag=v) for v in labels])
        d["repeated"]=repeated
        return d

    def test_exact_peer_group_respects_all_three_conditions(self):
        people={"a":self.peer(9,["等待","座椅"]),"b":self.peer(9,["等待"],repeated=True),
                "c":self.peer(10,["等待"]),"d":self.peer(9,["座椅"],"hotel"),
                "e":self.peer(9,["押金"])}
        self.assertEqual(self.f._neighbors(people),{"a":["b"],"b":["a"]})
        scores=self.f.retrieval(people,lambda texts:{s:[1,0] for s in texts})
        self.assertEqual(scores["all_later"]["behavior"],dict(people=2,pairs=1,missing=0,score=.5))
        self.assertIsNone(scores["without_repeats_later"]["memory"]["score"])
        self.assertEqual(scores["without_repeats_new_quotes"]["reference"]["people"],0)

    def test_peer_results_weight_people_before_comparisons(self):
        a=self.peer(7,["甲","乙"])
        b=self.peer(7,["甲"])
        c=self.peer(7,["乙"])
        a["later"]="凌晨取车"
        b["later"]=c["later"]="异地还车窗口"
        for d in (a,b,c):
            for i in md.REPEATS:
                d["answers"]["Q3","behavior",i]=answer("凌晨取车","V001")
        a["answers"]["Q3","memory",1]=dict(answer(""),state="missing")
        table=self.f.retrieval({"a":a,"b":b,"c":c},
            lambda texts:{s:([1,0] if "凌晨" in s else [0,1]) for s in texts})
        self.assertEqual(table["all_later"]["behavior"],dict(people=3,pairs=2,missing=0,score=1/3))
        self.assertEqual(table["all_later"]["memory"]["missing"],2)
        self.assertNotIn("凌晨",json.dumps(table,ensure_ascii=False))


if __name__=="__main__":
    unittest.main()
