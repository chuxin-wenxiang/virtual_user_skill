"""Time contrasts use the public synthetic archive. No model or credential required."""
from collections import Counter
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import evidence_trial as et
import history_update as h
import question_formats as qf
import paired_coverage as pc
from evidence_trial import au, digest, vw

DEMO = et.ROOT/"skills/authentic-user-v2027/examples/profiles"
NONCE = "b"*64
ERR = au.InputError


class TimeContrast(unittest.TestCase):
    def setUp(self):
        self.spec = dict(et.sample_spec(), design=h.DESIGN)
        self.case = self.spec["people"][0]
        self.data = au.load_archive(DEMO, "demo-rich")[0]
        self.surveys = self.data["L2_attitude"]["nps_history"]
        self.quotes = self.data["L2_attitude"]["verbatims"]

    def project(self):
        return h.project(self.data, self.case["industry"], self.case["cutoff"])[0]

    def build(self):
        return et.build(self.spec, DEMO, NONCE, True)

    def test_time_arms_show_only_the_two_increments(self):
        a,b,c = self.project().values()
        self.assertEqual([v["scores"] for v in a["surveys"]], [[6]])
        self.assertEqual([v["scores"] for v in b["surveys"]], [[6],[8]])
        self.assertEqual(b["feedback"], a["feedback"])
        self.assertEqual([len(x["feedback"]) for x in (a,b,c)], [1,1,2])
        self.assertEqual(c, dict(b, feedback=c["feedback"]))
        k, prompts = self.build()
        self.assertEqual(k["controls"]["P001"],dict(previous="detractor",latest="passive",mode="passive"))
        for row in k["rows"]:
            t=prompts[row["slot"]]
            self.assertEqual(t,et.request(self.project()[row["arm"]],row["question"],h.DESIGN))
            for token in ("2025-09-25","2026-02-01","buyer_id","demo-rich","nickname","demographics",
                          "cutoff", "HIDDEN_DEMO", NONCE, "L2_attitude", "previous"):
                self.assertNotIn(token,t)
            self.assertEqual("2025-05-20" in t,row["arm"]!="earlier")

    def test_future_unchanged_new_survey_never_changes_old_vocabulary(self):
        original=self.project()
        self.surveys[2].update(score=0,tags=["AAA"])
        self.quotes[2]["text"]="这条内容在留出时点，不进入研究"
        self.assertEqual(original,self.project())
        self.surveys[1].update(score=0,tags=["AAA","AAA"])
        changed=self.project()
        self.assertEqual(original["earlier"],changed["earlier"])
        self.assertEqual(changed["survey"]["surveys"][-1]["scores"],[0])
        self.assertEqual(changed["survey"]["tag_times"][-1]["timestamps"],1)
        self.assertEqual(changed["survey"]["tag_times"][-1]["tag"],"AAA")
        self.quotes[1]["text"]="刚增加的个人经历"
        amended=self.project()
        self.assertEqual(changed["survey"],amended["survey"])
        self.assertNotEqual(changed["full"],amended["full"])

    def test_conflicts_missing_scores_later_text_and_missing_either_quote_rejected(self):
        for edit in (lambda:self.surveys.append(dict(self.surveys[1],score=2)),
                     lambda:self.surveys[1].update(score=None),
                     lambda:self.quotes.append(dict(self.quotes[1],date="2025-05-21")),
                     lambda:self.quotes.pop(0),lambda:self.quotes.pop(1),
                     lambda:self.surveys[0].update(tags=[])):
            with self.subTest(edit=edit):
                self.setUp()
                edit()
                with self.assertRaises(ERR):
                    self.project()

    def test_duplicates_are_counted_once_and_order_is_stable(self):
        original=self.project()
        self.surveys.append(dict(self.surveys[1]))
        self.quotes.append(dict(self.quotes[1],score=0))
        self.surveys.reverse()
        self.quotes.reverse()
        self.assertEqual(self.project(),original)

    def test_structural_leaks_and_corruption_rejected(self):
        for edit in (lambda a,b,c:a["surveys"][0].update(scores=[8]),
                     lambda a,b,c:a["feedback"][0].update(date=b["surveys"][-1]["date"]),
                     lambda a,b,c:b["tag_times"][0].update(timestamps=3),
                     lambda a,b,c:c["surveys"][0].update(scores=[0]),
                     lambda a,b,c:c["feedback"][-1].update(date=c["feedback"][0]["date"]),
                     lambda a,b,c:c["feedback"][0].update(text="改变旧文字"),
                     lambda a,b,c:c["feedback"][1].update(score=8),
                     lambda a,b,c:b.update(age=22),
                     lambda a,b,c:a["tag_times"][0].update(ref="S001"),
                     lambda a,b,c:c.update(feedback=b["feedback"])):
            panels=self.project()
            edit(*panels.values())
            with self.assertRaises(ERR):
                h.check(panels)

    def test_arm_membership_and_quote_references(self):
        k,_=self.build()
        item={"direction":None,"reason":"可能看重订票前有无提示。","refs":["V001"]}
        for row in k["rows"]:
            if row["question"]!="Q3":
                continue
            self.assertEqual(et.valid_answer(row,item),"answered")
            if row["arm"]!="full":
                with self.assertRaises(ERR):
                    et.valid_answer(row,dict(item,refs=["V002"]))
        raw=et.demo_responses(k)
        k["rows"][0]["arm"]="time"
        with self.assertRaisesRegex(ERR,"Arms"):
            et.seal(k,dict(raw,manifest_sha256=digest(k)))

    def test_reject_missing_instruction_even_with_changed_digest(self):
        k,prompts=self.build()
        row=k["rows"][0]
        view=json.loads(prompts[row["slot"]].splitlines()[-1])
        prompts[row["slot"]]=text=et.request(view,row["question"])
        row["prompt_sha256"]=vw.text_digest(text)
        with self.assertRaisesRegex(ERR,"time-comparison"):
            qf.freeze(k,prompts)
        with self.assertRaises(ERR):
            et.arms_for(dict(k,design="invalid"))

    def test_twenty_four_synthetic_people_432_planned_distinct_slots(self):
        base=au.load_archive
        def synthetic(root,name):
            a,tier=base(DEMO,"demo-rich")
            return dict(a,buyer_id=name),tier
        self.spec["people"]=[dict(self.case,buyer_id=f"demo-person-{i:02d}") for i in range(24)]
        with patch.object(au,"load_archive",synthetic),tempfile.TemporaryDirectory() as tmp:
            key,prompts=self.build()
            directory=Path(tmp)/"synthetic"
            et.publish_inputs(directory,(key,prompts))
            self.assertEqual(key,et.verify(directory,self.spec,DEMO,True))
            self.assertEqual((len(prompts),len(key["rows"])),(432,432))
            counts=Counter((r["arm"],r["question"],r["position"]) for r in key["rows"])
            self.assertEqual((len(counts),set(counts.values())),(18,{24}))
            cfg,lock=qf.freeze(key,prompts)
            binding=digest(key)
            for r in key["rows"][:30]:
                schema=qf.for_slot(cfg,lock,binding,r["slot"],prompts[r["slot"]])
                self.assertEqual(r["schema_sha256"],digest(schema))
            raw=et.demo_responses(key)
            saved=et.seal(key,raw)
            self.assertEqual(len(saved["states"]),432)
            report=au.canonical(pc.describe(key,raw,saved))
            for arm in h.ARMS:
                self.assertIn(arm,report)
            self.assertNotIn("tags",report)


if __name__=="__main__":
    unittest.main()
