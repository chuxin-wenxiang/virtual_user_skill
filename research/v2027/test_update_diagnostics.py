"""Offline tests of metrics. All cases and ratings are synthetic, no model required."""
import copy
import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
from types import SimpleNamespace

import evidence_trial as et
from evidence_trial import au, digest, vw
import history_update as hu
import update_diagnostics as ud

DEMO=et.ROOT/"skills/authentic-user-v2027/examples/profiles"
ERR=au.InputError


def encode(texts):
    return {s:[float("退改" in s),float("价格" in s),1.] for s in texts}


def attitude(previous,latest,target,a,b,c):
    def values(seq):
        return seq if type(seq)==list else [seq]*3
    answers={("Q2",arm,i):{"direction":label} for arm,pred in zip(hu.ARMS,(a,b,c),strict=True)
             for i,label in enumerate(values(pred),1)}
    return dict(truth=target,previous=previous,latest=latest,mode=latest,always_promoter="promoter",
                answers=answers,shift=ud.tm.move(previous,latest),repeated=False)


class Updates(unittest.TestCase):
    def setUp(self):
        self.spec=dict(et.sample_spec(),design=hu.DESIGN)
        self.k,self.prompts=et.build(self.spec,DEMO,"1"*64,True)
        self.r=et.demo_responses(self.k)
        self.s=et.seal(self.k,self.r)
        self.t=et.outcomes(self.k,self.spec,DEMO,self.r,self.s)

    def data(self):
        return ud.dataset(self.k,self.r,self.s,self.t,self.prompts)

    def test_coverage_independent_of_topics_and_absent_peers(self):
        d=ud.analyze(self.k,self.r,self.s,self.t,self.prompts,self.spec["seed"],encode)
        self.assertTrue(d["synthetic"])
        self.assertEqual(d["planned"],18)
        self.assertEqual(d["people"],1)
        self.assertIsNone(d["supported_theme_score"])
        self.assertIsNone(d["semantic_verification"])
        self.assertIsNone(d["Q2"]["visible_down"])
        self.assertEqual(d["matching"]["same_grade"]["pairs"],0)
        self.assertIsNone(d["matching"]["same_grade"]["methods"]["full"]["score"])
        self.assertEqual(d["citations"]["Q3"]["survey"]["answered"],0)
        self.assertEqual(d["citations"]["Q3"]["full"]["older_quote"],3)
        self.assertEqual(d["citations"]["Q3"]["full"]["new_quote"],0)
        for token in ("demo-rich","P001","F016","V001",self.t["P001"]["text"],"想改日期"):
            self.assertNotIn(token,au.canonical(d))

    def test_reject_changed_prompts_references_targets_and_seal(self):
        slot=self.k["rows"][0]["slot"]
        with self.assertRaises(ERR):
            ud.dataset(self.k,self.r,self.s,self.t,dict(self.prompts,**{slot:"changed"}))
        with self.assertRaises(ERR):
            ud.dataset(self.k,self.r,self.s,{},self.prompts)
        with self.assertRaises(ERR):
            ud.dataset(self.k,self.r,dict(self.s,states={}),self.t,self.prompts)
        for attr,value in (("refs",["V500"]),("refs",[])):
            k=copy.deepcopy(self.k)
            k["rows"][0][attr]=value
            r=et.demo_responses(k)
            with self.assertRaisesRegex(ERR,"catalog"):
                ud.dataset(k,r,et.seal(k,r),self.t,self.prompts)
        self.k["controls"]["P001"]["mode"]="promoter"
        r=et.demo_responses(self.k)
        with self.assertRaisesRegex(ERR,"Baseline"):
            ud.dataset(self.k,r,et.seal(self.k,r),self.t,self.prompts)

    def test_question_design_never_interchanged(self):
        k,pr=et.build(et.sample_spec(),DEMO,"1"*64,True)
        r=et.demo_responses(k)
        with self.assertRaisesRegex(ERR,"survey update"):
            ud.dataset(k,r,et.seal(k,r),self.t,pr)
        with self.assertRaisesRegex(ERR,"time comparison"):
            ud.cd.dataset(self.k,self.r,self.s,self.t,self.prompts)

    def test_reference_novelty_excludes_tags_peer_fragments_and_earlier_words(self):
        d=self.data()
        one=d["P001"]
        words=one["history"]["feedback"]
        words[0]["text"]="预付押金，双人早餐"
        words[1]["text"]="预付押金，取车点，停车费，行李车"
        one["history"]["tag_times"][0]["tag"]="停车费"
        other=d["P002"]=copy.deepcopy(one)
        for q in other["history"]["feedback"]:
            q["text"]="行李车"
        for arm in hu.ARMS:
            for i in ud.REPEATS:
                item=one["answers"]["Q3",arm,i]
                item.update(state="answered",refs=["V002" if arm=="full" else "V001"],
                            reason=["行李车和停车费","取车点","预付押金"][i-1])
        panel=ud.details(d,3)["arms"]
        self.assertEqual(panel["full"]["cited_specific"],2)
        self.assertEqual(panel["full"]["new_only_cited"],1)
        self.assertEqual(panel["full"]["old_specific"],1)
        self.assertEqual(panel["earlier"]["new_only_cited"],0)
        self.assertEqual(panel["earlier"]["new_only_uncited"],1)
        self.assertEqual(panel["earlier"]["cited_specific"],1)
        self.assertEqual(panel["full"]["people_with_any"],1)
        one["answers"]["Q3","full",2].update(refs=["T001"])
        self.assertEqual(ud.details(d,3)["arms"]["full"]["new_only_cited"],0)

    def test_no_reassignment_after_detecting_repeated_later_wording(self):
        data=self.data()
        first=data["P001"]
        for i in range(2,5):
            data[f"P{i:03d}"]=copy.deepcopy(first)
        data["P001"]["repeated"]=True
        d=ud.matching(data,"seed",encode)
        self.assertEqual(d["same_grade"]["pairs"],2)
        clean=d["same_grade_without_repeats"]
        self.assertEqual((clean["pairs"],clean["removed_pairs"],clean["unpaired_people"]),(1,1,1))
        for method in ("full","survey","cited_survey","new_quotes"):
            self.assertEqual(clean["methods"][method]["score"],.5)
        self.assertEqual(clean["methods"]["survey"]["missing_comparisons"],6)
        self.assertEqual(clean["methods"]["full"]["missing_comparisons"],0)
        data["P001"]["truth"]="passive"
        panel=ud.matching(data,"seed",encode)
        self.assertEqual((panel["same_industry"]["pairs"],panel["same_grade"]["pairs"]),(2,1))

    def test_separate_revisions_coverage_and_later_change(self):
        a,b,c="detractor","passive","promoter"
        data={1:attitude(a,b,b,a,b,b),2:attitude(c,b,c,c,b,c),
              3:attitude(a,c,b,[b,None,c],[c,b,None],[b,b,b]),4:attitude(c,c,c,c,c,b)}
        outcomes=ud.visible_outcomes(data)
        self.assertEqual(outcomes["up"],dict(people=2,kept_latest=1,back_to_previous=0,other=1))
        self.assertEqual(outcomes["down"]["back_to_previous"],1)
        self.assertEqual(outcomes["same"]["kept_latest"],1)
        result=ud.attitude(data)
        x=result["changes"]["survey-minus-earlier"]
        self.assertEqual((x["planned"],x["both"],x["first_only"],x["reference_only"]),(12,10,1,1))
        self.assertEqual((x["gain"],x["loss"],x["both_gain"],x["both_loss"]),(4,4,3,4))
        self.assertEqual(x["shared_difference_pp"],-10)
        self.assertEqual((x["switched"],x["prior_to_new"],x["towards_new"]),(7,6,7))
        y=result["arms"]["full"]
        self.assertEqual((y["correct_change"],y["false_change"],y["correct"]),(6,3,9))
        self.assertEqual(result["paired"]["survey-minus-earlier"]["difference_pp"],0)
        self.assertEqual(result["arms"]["always_promoter"]["correct"],6)

    def test_survey_citations_are_counted_in_chronological_order(self):
        data=self.data()
        item=data["P001"]
        for arm in hu.ARMS:
            for i in ud.REPEATS:
                refs=["S001"] if arm=="earlier" else ["S002"] if arm=="survey" else ["S001","S002"]
                item["answers"]["Q2",arm,i].update(state="answered",refs=refs,direction="passive")
        count=ud.citations(data,"Q2")
        self.assertEqual([count[x]["new_survey"] for x in hu.ARMS],[0,3,3])
        self.assertEqual([count[x]["previous_survey"] for x in hu.ARMS],[3,0,3])
        self.assertEqual([count[x]["both_surveys"] for x in hu.ARMS],[0,0,3])
        item["answers"]["Q2","earlier",1]["refs"]=["S002"]
        with self.assertRaisesRegex(ERR,"future score"):
            ud.citations(data,"Q2")

    def test_sealed_deck_required_before_targets(self):
        with TemporaryDirectory() as tmp:
            folder=Path(tmp)/"study"
            et.publish_inputs(folder,(self.k,self.prompts))
            spec=Path(tmp)/"spec.json"
            responses=Path(tmp)/"responses.json"
            for p,d in ((spec,self.spec),(responses,self.r),(folder/"answers-seal.private.json",self.s)):
                vw.save(p,d)
            args=SimpleNamespace(model_phases_ended=True,dir=folder,spec=spec,responses=responses,
                profiles_dir=DEMO,manifest_sha256=digest(self.k),seal_sha256=digest(self.s),
                encoder=None,encoder_sha256=None)
            with patch.object(et,"verify",return_value=self.k),patch.object(et,"outcomes") as opened:
                with self.assertRaises((ERR,OSError)):
                    ud.run(args)
                opened.assert_not_called()
            et.make_deck(folder,self.k,self.r,self.s,None,prompts=self.prompts)
            with patch.object(et,"verify",return_value=self.k):
                info=ud.run(args)
                self.assertEqual(info["planned"],18)
                self.assertTrue((folder/"update-diagnostics.private.json").is_file())


if __name__=="__main__":
    unittest.main()
