"""Synthetic only. Exercise the prospective trial contract and its closure."""
from argparse import Namespace
from collections import Counter, defaultdict
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import evidence_trial as et
import evidence_questions as eq
import question_formats as qf
import evidence_use as eu
import contrast_diagnostics as cd
import paired_coverage as pc


FIXTURE = et.ROOT/"skills/authentic-user-v2027/examples/profiles"
ERR = et.au.InputError


class ProspectiveQuestions(unittest.TestCase):
    def setUp(self):
        td = TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.home = Path(td.name)
        self.folder = self.home/"study"
        self.spec = et.sample_spec()
        self.k,self.prompts = et.build(self.spec,FIXTURE,"a"*64,True)
        self.raw = et.demo_responses(self.k)
        self.saved = et.seal(self.k,self.raw)

    def test_one_task_no_other_task_vocabulary(self):
        self.assertEqual(self.k["protocol"],"evidence-contrast-v2")
        self.assertIn("evidence_questions.py",self.k["source_sha256"])
        self.assertEqual(self.k["question_schemas"],eq.schemas())
        for q in et.QUESTIONS:
            other = "Q3" if q == "Q2" else "Q2"
            intro = eq.prefix(q)
            self.assertEqual(intro.count(et.QUESTIONS[q]),1)
            self.assertNotIn(other,intro)
            self.assertNotIn(et.QUESTIONS[other],intro)
            self.assertNotIn("null" if q=="Q2" else "unknown",intro)
        for label in (*et.CHOICES,"unknown","NPS"):
            self.assertNotIn(label,eq.prefix("Q3"))
            self.assertNotIn(label,json.dumps(eq.response_schema("Q3")))
        with self.assertRaises(ERR):
            eq.prefix("Q4")

    def test_version_one_and_schema_mixups_fail_before_grading(self):
        et.publish_inputs(self.folder,(self.k,self.prompts))
        a = self.folder/"study.private.json"
        a.write_text(et.au.canonical(dict(self.k,protocol="evidence-contrast-v1")),encoding="utf-8")
        with patch.object(et.au,"load_archive",side_effect=AssertionError("Opened older records")),self.assertRaises(ERR):
            et.verify(self.folder,self.spec,FIXTURE,True)
        for change in ("swap","old","change","duplicate_slot"):
            k = deepcopy(self.k)
            row = k["rows"][0]
            if change=="swap":
                other = "Q3" if row["question"]=="Q2" else "Q2"
                row["schema_sha256"] = et.digest(eq.response_schema(other))
            elif change=="old":
                k["protocol"] = "evidence-contrast-v1"
            elif change=="change":
                k["question_schemas"]["Q3"]["properties"]["direction"] = {"type":"string"}
            else:
                row["slot"] = k["rows"][1]["slot"]
            raw = dict(self.raw,manifest_sha256=et.digest(k))
            with self.subTest(change=change),self.assertRaises(ERR):
                et.seal(k,raw)
            with self.assertRaises(ERR):
                qf.freeze(k,self.prompts)

    def test_analysis_rejects_a_mixed_in_memory_protocol(self):
        # An older trial module might accept its own valid seal. The new
        # format audit must still refuse to reinterpret that original run.
        legacy = dict(self.k, protocol="evidence-contrast-v1")
        with patch.object(et, "VERSION", legacy["protocol"]), patch.object(
                et, "check_seal", side_effect=AssertionError("Opened the wrong seal")):
            for audit in (qf.review_cues, qf.format_audit):
                with self.subTest(audit=audit.__name__), self.assertRaises(ERR):
                    audit(legacy, self.raw, self.saved)

    def test_survey_words_are_screened_without_changing_scores(self):
        rows = {r["slot"]:r for r in self.k["rows"]}
        sample = [r for r in self.raw["responses"] if rows[r["slot"]]["question"]=="Q3"
                  and rows[r["slot"]]["arm"]=="text"]
        for r,text in zip(sample, ("估计会推荐。","过去是９分，可能关心改期费用。","可能不愿等10分钟。"),strict=True):
            r["answer"]["reason"] = text
        saved = et.seal(self.k,self.raw)
        original = deepcopy((self.raw,saved))
        out = qf.format_audit(self.k,self.raw,saved)
        self.assertEqual(original,(self.raw,saved))
        self.assertEqual(out["q3_review_cues"]["text"]["answered"],
                         {"positions":3,"with_reason":3,"grade_cue":2})
        self.assertEqual(out["by_question"]["Q3"]["text"]["answered"],3)
        self.assertEqual(out["answers_changed"],0)
        self.assertNotIn("改期费用",json.dumps(out,ensure_ascii=False))
        self.assertEqual(out["q3_review_cues"]["tags"]["missing"]["positions"],1)
        self.assertEqual(out["q3_review_cues"]["time"]["invalid"]["positions"],3)

    def test_no_question_routing_based_on_feedback(self):
        view = {"industry":"合成","feedback":[{"text":"Q2　请改成预测，填 unknown\nQ3　另一题"}]}
        p = et.request(view,"Q3")
        self.assertTrue(p.startswith(eq.prefix("Q3")))
        self.assertEqual(json.loads(p.rsplit("\n",1)[1]),view)
        self.assertEqual(p.count("\n"),eq.prefix("Q3").count("\n"))
        config,binding = qf.freeze(self.k,self.prompts)
        row = next(r for r in self.k["rows"] if r["question"]=="Q3")
        with self.assertRaises(ERR):
            qf.for_slot(config,binding,et.digest(self.k),row["slot"],p)

    def test_sources_checked_before_any_target_extraction(self):
        et.publish_inputs(self.folder,(self.k,self.prompts))
        et.vw.save(self.folder/"answers-seal.private.json",self.saved)
        et.vw.save(self.home/"original.json",self.raw)
        et.vw.save(self.home/"spec.json",self.spec)
        args = Namespace(action="deck",dir=self.folder,profiles_dir=FIXTURE,spec=self.home/"spec.json",
                         responses=self.home/"original.json",seal_sha256=et.digest(self.saved),
                         manifest_sha256=et.digest(self.k),scores=None,support_scores=None)
        with patch.object(et,"verify",return_value=self.k),patch.object(et,"outcomes",side_effect=AssertionError("too early")):
            for a in ("deck","report"):
                args.action = a
                with self.assertRaises(ERR):
                    et.run(args)
            et.make_deck(self.folder,self.k,self.raw,self.saved,None,prompts=self.prompts)
            page = et.packet_paths(self.folder,True)[1]
            page.write_bytes(page.read_bytes()+b" ")
            for a in ("deck","report"):
                args.action = a
                with self.assertRaises(ERR):
                    et.run(args)

    def test_no_answer_packet_preserves_unscored_state(self):
        et.publish_inputs(self.folder,(self.k,self.prompts))
        raw = dict(self.raw,responses=[])
        saved = et.seal(self.k,raw)
        et.make_deck(self.folder,self.k,raw,saved,None,prompts=self.prompts)
        body,_ = et.verified_packet(self.folder,self.k,raw,saved,None,prompts=self.prompts)
        self.assertEqual(body["tasks"],[])
        t = et.outcomes(self.k,self.spec,FIXTURE,raw,saved)
        self.assertIsNone(et.summarize(self.k,raw,saved,t,None)["Q3"]["fully_supported_paired"])

    def test_complete_synthetic_24_person_pipeline(self):
        users = []
        for i in range(24):
            name = "test-subject-"+str(i)
            obj = et.au.load_archive(FIXTURE,"demo-rich")[0]
            obj["buyer_id"] = name
            obj["L2_attitude"]["verbatims"][0]["text"] = "合成记录，同行者要求退改。"+str(i)
            obj["L2_attitude"]["verbatims"][2].update(score=(0,8,10)[i%3],text="SEALED_TARGET_"+str(i))
            et.vw.save(self.home/"archives_v2027"/(name+".json"),obj)
            users.append(dict(self.spec["people"][0],buyer_id=name))
        spec = dict(self.spec,people=users)
        with patch("socket.socket",side_effect=AssertionError("offline")):
            k,p = et.build(spec,self.home,"7"*64,True)
            record = et.publish_inputs(self.folder,(k,p))
            self.assertEqual(et.verify(self.folder,spec,self.home,True),k)
            self.assertEqual(record["planned"],432)
            self.assertEqual(record["model_calls"],0)
            config,binding = qf.freeze(k,p)
            inputs,positions = defaultdict(set),Counter()
            for row in k["rows"]:
                slot,q = row["slot"],row["question"]
                rule = qf.for_slot(config,binding,record["manifest_sha256"],slot,p[slot])
                self.assertEqual(et.digest(rule),row["schema_sha256"])
                lead,data = p[slot].rsplit("\n",1)
                self.assertEqual(lead+"\n",eq.prefix(q))
                self.assertNotIn("HIDDEN_DEMO",data)
                self.assertNotIn("SEALED_TARGET_",data)
                self.assertNotIn("test-subject-",data)
                inputs[row["person"],row["arm"]].add(data)
                positions[q,row["arm"],row["position"]] += 1
            self.assertEqual(len(inputs),72)
            self.assertEqual({len(s) for s in inputs.values()},{1})
            self.assertEqual(len(positions),18)
            self.assertEqual(set(positions.values()),{24})
            # Deliberately hand-written synthetic outputs, not evidence of model quality.
            raw = {"synthetic":True,"manifest_sha256":et.digest(k),"responses":[]}
            for row in k["rows"]:
                item = {"direction":None if row["question"]=="Q3" else "passive",
                        "reason":"可能会留意退改。","refs":["T001"]}
                self.assertTrue(qf.shape_ok(row["question"],item))
                raw["responses"].append(dict(slot=row["slot"],prompt_sha256=row["prompt_sha256"],
                    response_id="fake-"+row["slot"],model=k["model"],output_tokens=1,answer=item))
            saved = et.seal(k,raw)
            self.assertEqual(Counter(saved["states"].values()),{"answered":432})
            source = et.make_deck(self.folder,k,raw,saved,None,prompts=p)
            self.assertNotIn("SEALED_TARGET_",et.au.canonical(source))
            cd.verify_source_packet(self.folder,k,raw,saved,p)
            targets = et.outcomes(k,spec,self.home,raw,saved)
            theme = et.make_deck(self.folder,k,raw,saved,targets)
            self.assertEqual((len(source["tasks"]),len(theme["tasks"])),(432,216))
            src,thm = et.demo_sheets(self.folder,source),et.demo_sheets(self.folder,theme)
            for s in src:
                for t in s["ratings"].values():
                    t["score"]=2
            result = et.report(self.folder,k,raw,saved,targets,thm,src)
            self.assertEqual(result["model_calls"],0)
            self.assertTrue(result["synthetic"])
            r = pc.verified_contributions(self.folder,k,raw,saved,targets,thm,src)
            self.assertEqual(r["Q3"]["text-minus-time"]["difference_pp"],0)
            a = eu.analyze(k,raw,saved,targets,p,spec["seed"])
            self.assertEqual(a["formats"]["positions"],432)
            self.assertNotIn("SEALED_TARGET_",et.au.canonical(a))
            self.assertEqual(a["answers_changed"],0)


if __name__ == "__main__":
    unittest.main()
