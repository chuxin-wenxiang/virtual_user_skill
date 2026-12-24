"""Same data, distinct interventions. Synthetic fixtures only."""
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import evidence_trial as et
import history_update as h
import memory_trial as m
import question_formats as qf
from evidence_trial import au, digest, vw


DEMO = et.ROOT/"skills/authentic-user-v2027/examples/profiles"
NONCE = "b"*64
ERR = au.InputError


class MemoryTrial(unittest.TestCase):
    def setUp(self):
        self.spec = dict(et.sample_spec(), design=m.DESIGN)
        self.data = au.load_archive(DEMO,"demo-rich")[0]
        self.p = self.spec["people"][0]
        self.k, self.prompts = et.build(self.spec,DEMO,NONCE,True)
        self.v = m.project(self.data,self.p["industry"],self.p["cutoff"])[0]

    def test_identical_evidence_old_prompt_rotated_order(self):
        key = self.k
        panels,ctrl = h.project(self.data,self.p["industry"],self.p["cutoff"])
        self.assertEqual(key["controls"]["P001"],ctrl)
        self.assertEqual(m.check(self.v),panels["full"])
        by_q = {}
        for row in key["rows"]:
            q,arm = row["question"],row["arm"]
            text = self.prompts[row["slot"]]
            self.assertEqual(json.loads(text.rsplit("\n",1)[1]),panels["full"])
            self.assertEqual(text,et.request(self.v[arm],q,m.DESIGN,arm))
            self.assertEqual(text,by_q.setdefault((q,arm),text))
            self.assertEqual(text==et.request(panels["full"],q,h.DESIGN),arm=="reference")
            self.assertEqual("个人记忆索引" in text,arm!="reference")
            self.assertEqual("反证检查" in text,arm=="behavior")
            for marker in ("2025-09-25","HIDDEN_DEMO","demo-rich","buyer_id","nickname","demographics",
                           "previous","latest","2026-02-01",NONCE):
                self.assertNotIn(marker,text)
        self.assertEqual(len(by_q),6)
        self.assertEqual(len(set(by_q.values())),6)
        self.assertEqual(set(Counter((r["question"],r["arm"],r["position"]) for r in key["rows"]).values()),{1})
        self.assertIn("personal_memory.py",key["source_sha256"])
        self.assertIn("source_registry.py",key["source_sha256"])
        qf.freeze(key,self.prompts)

    def test_strict_history(self):
        for change in ("extra","score","name","repeat","tag"):
            v = deepcopy(self.v["memory"])
            if change=="extra":
                v["buyer_id"]="secret"
            elif change=="score":
                v["surveys"][1]["scores"]=[False]
            elif change=="name":
                v["feedback"][0]["nickname"]="x"
            elif change=="repeat":
                v["surveys"][0]["date"]=v["surveys"][1]["date"]
            else:
                v["tag_times"][0]["timestamps"]=99
            with self.assertRaises(ERR):
                et.request(v,"Q2",m.DESIGN,"memory")
        with self.assertRaises(ERR):
            et.request(self.v["memory"],"Q2",m.DESIGN)
        self.v["reference"]["feedback"][0]["text"]="同一个人换了一条原话"
        with self.assertRaises(ERR):
            m.check(self.v)

    def test_arms_are_grounded_and_cannot_be_swapped(self):
        for swap in (False,True):
            key=deepcopy(self.k)
            prompts=deepcopy(self.prompts)
            row=next(r for r in key["rows"] if r["arm"]=="memory")
            view=deepcopy(self.v["memory"])
            if not swap:
                view["feedback"][0]["text"]="额外加入的一条具体资料"
            text=et.request(view,row["question"],m.DESIGN,"reference" if swap else "memory")
            row["prompt_sha256"]=vw.text_digest(text)
            prompts[row["slot"]]=text
            with self.assertRaises(ERR):
                qf.freeze(key,prompts)

    def test_holdout_and_feedback_subscores_are_absent(self):
        x=deepcopy(self.data)
        for r in x["L2_attitude"]["verbatims"]:
            r["score"]=0
        x["L2_attitude"]["verbatims"][2]["text"]="新内容在边界，不应进入"
        with patch.object(au,"load_archive",return_value=(x,"synthetic")):
            k,t=et.build(self.spec,DEMO,NONCE,True)
        self.assertEqual(t,self.prompts)
        self.assertNotEqual(k["private_archive_commitments"],self.k["private_archive_commitments"])

    def test_source_deck_and_sealing(self):
        k=self.k
        raw=et.demo_responses(k)
        saved=et.seal(k,raw)
        source,_=et.source_deck(k,raw,saved,self.prompts,"c"*64)
        self.assertEqual(len(source["tasks"]),list(saved["states"].values()).count("answered"))
        self.assertNotIn("反证检查",au.canonical(source))
        targets=et.outcomes(k,self.spec,DEMO,raw,saved)
        report=et.summarize(k,raw,saved,targets,None)
        self.assertEqual(set(report["Q3"]["arms"]),set(m.ARMS))
        self.assertTrue(all(x in report["Q2"]["arms"] for x in (*m.ARMS,"mode","latest","previous")))
        for arm in m.ARMS:
            row=next(r for r in k["rows"] if r["arm"]==arm and r["question"]=="Q3")
            answer=dict(direction=None,reason="核对原话",refs=["V001"])
            self.assertEqual(et.valid_answer(row,answer),"answered")
            with self.assertRaises(ERR):
                et.valid_answer(row,dict(answer,refs=["V099"]))

    def test_synthetic_cli(self):
        from contextlib import redirect_stdout
        import io
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            self.assertEqual(et.main(["demo","--memory","--dir",str(Path(tmp)/"demo")]),0)


if __name__=="__main__":
    unittest.main()
