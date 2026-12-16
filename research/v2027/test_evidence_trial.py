"""Synthetic tests. Never inspect the local archive default or contact a model."""
from collections import defaultdict
from contextlib import redirect_stdout, redirect_stderr
import copy
import io
import json
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import evidence_trial as t
from evidence_trial import au, vw, digest


SALT = "a"*64
NONCE = "b"*64
DEMO = t.ROOT/"skills/authentic-user-v2027/examples/profiles"
ERR = au.InputError


def scores(body, score=1):
    return [dict(deck_sha256=digest(body), synthetic=True, origin="synthetic-test", reviewer=actor,
                 ratings={r["item"]: {"score": score, "note": "synthetic check"} for r in body["tasks"]})
            for actor in ("TEST1", "TEST2")]


class Fixtures(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.dir = self.tmp/"study"
        self.spec = t.sample_spec()
        self.archive = au.load_archive(DEMO, "demo-rich")[0]
        self.key, self.prompts = t.build(self.spec, DEMO, NONCE, True)
        self.raw = t.demo_responses(self.key)
        self.saved = t.seal(self.key, self.raw)
        self.targets = t.outcomes(self.key, self.spec, DEMO, self.raw, self.saved)
        self.body, self.map = t.deck(self.key, self.raw, self.saved, self.targets, SALT)

    def projection(self):
        c = self.spec["people"][0]
        return t.project(self.archive, c["industry"], c["cutoff"])

    def store(self, uid, archive):
        p = self.tmp/"archives_v2027"/(uid+".json")
        p.parent.mkdir(exist_ok=True)
        p.write_text(au.canonical(dict(archive, buyer_id=uid)), encoding="utf-8")

    def stage(self):
        return t.publish_inputs(self.dir, (self.key, self.prompts))

    def verify(self):
        return t.verify(self.dir, self.spec, DEMO, True)


class InputTests(Fixtures):
    def test_free_text_with_known_identifier_fails_as_a_whole(self):
        for marker in ("DEMO-RICH","Sample-Alias"):
            archive = copy.deepcopy(self.archive)
            archive["L1_facts"]["demographics"]["buyer_nick"] = "Sample-Alias"
            archive["L2_attitude"]["verbatims"][0]["text"] += marker
            self.store("demo-rich",archive)
            with self.assertRaisesRegex(ERR,"known identifier"):
                t.build(self.spec,self.tmp,NONCE,True)

    def test_only_history_before_cutoff_same_sector_and_no_answers(self):
        self.assertEqual(len(self.prompts), 18)
        for prompt in self.prompts.values():
            for token in ("buyer_id", "demo-rich", "L2_attitude", "HIDDEN_DEMO", "DO_NOT_USE", "2025-09-25", "2026-02-01",
                          "model", "latest", "baseline", "synthetic-test", "cutoff", "stamp_sha256", NONCE):
                self.assertNotIn(token, prompt)
        self.assertEqual(self.targets["P001"]["direction"], "promoter")
        self.assertEqual(self.key["controls"]["P001"], {"latest": "passive", "mode": "passive"})

    def test_nested_views_differ_only_as_designed(self):
        a, b, c = self.projection()[0].values()
        self.assertEqual(set(a), {"tag_times", "industry"})
        self.assertEqual({k:b[k] for k in a}, a)
        self.assertEqual(set(b), {"tag_times", "industry", "surveys", "feedback"})
        self.assertEqual(dict(c, feedback=[{k:v for k,v in row.items() if k!="text"} for row in c["feedback"]]), b)
        self.assertEqual(len(c["feedback"]), 2)
        self.assertEqual([s["scores"] for s in b["surveys"]], [[6], [8]])
        self.assertTrue(all(set(v) == {"ref","date"} for v in b["feedback"]))

    def test_editing_future_changes_only_private_commitment(self):
        self.archive["L2_attitude"]["verbatims"][2]["text"] = "不同的隐藏内容"
        self.store("demo-rich", self.archive)
        altered, prompts = t.build(self.spec, self.tmp, NONCE, True)
        self.assertEqual(prompts, self.prompts)
        self.assertEqual(altered["rows"], self.key["rows"])
        self.assertNotEqual(digest(altered), digest(self.key))
        self.stage()
        with self.assertRaises(ERR):
            t.verify(self.dir, self.spec, self.tmp, True)
        with self.assertRaises(ERR):
            t.outcomes(self.key, self.spec, self.tmp, self.raw, self.saved)

    def test_sector_boundary_timezones_reorder_and_content_ablation(self):
        before = self.projection()
        data = self.archive["L2_attitude"]
        data["verbatims"].append(dict(data["verbatims"][0], date="2025-09-25T02:00:00Z", text="future"))
        data["nps_history"].append(dict(data["nps_history"][0], industry="rental", tags=["foreign"]))
        data["verbatims"].reverse()
        data["nps_history"].reverse()
        self.assertEqual(before, self.projection())
        data["verbatims"][-1].update(text="更换文字内容", score=3)
        after = self.projection()
        self.assertEqual(before[1], after[1])
        for arm in ("tags","time"):
            self.assertEqual(before[0][arm], after[0][arm])
        self.assertNotEqual(before[0]["text"], after[0]["text"])

    def test_same_timestamp_dedup_conflict_preserves_zero_and_two_quotes(self):
        data = self.archive["L2_attitude"]
        data["nps_history"].extend([dict(data["nps_history"][1], score=0, tags=["价格透明"]*2)]*2)
        data["verbatims"].append(dict(data["verbatims"][0], text="另一段同日原话"))
        panels, controls = self.projection()
        self.assertEqual(controls, {"latest":"unknown", "mode":"detractor"})
        self.assertEqual(panels["time"]["surveys"][-1]["scores"], [0,8])
        self.assertEqual({t["timestamps"] for t in panels["tags"]["tag_times"]}, {1})
        self.assertEqual(len({v["ref"] for v in panels["text"]["feedback"]}), 3)

    def test_all_or_none_for_budget_or_empty_layer(self):
        self.spec["max_prompt_chars"] = max(map(len, self.prompts.values()))-1
        with self.assertRaises(ERR):
            t.build(self.spec, DEMO, NONCE, True)
        self.archive["L2_attitude"]["verbatims"] = []
        with self.assertRaises(ERR):
            self.projection()

    def test_complete_rotation_and_exact_repeats(self):
        positions, prompts = defaultdict(list), defaultdict(set)
        for row in self.key["rows"]:
            group = (row["question"], row["arm"])
            positions[group].append(row["position"])
            prompts[group].add(self.prompts[row["slot"]])
        self.assertEqual(len(prompts), 6)
        for pair in prompts:
            self.assertEqual(len(prompts[pair]), 1)
            self.assertEqual(sorted(positions[pair]), [1,2,3])
        self.assertEqual((self.key,self.prompts), t.build(self.spec, DEMO, NONCE, True))

    def test_roster_rejected_on_overlap_missing_exclusion_and_mixed_mode(self):
        for bad in (dict(self.spec, exclude=["demo-rich"]), dict(self.spec, people=self.spec["people"]*2),
                    dict(self.spec, target=10), dict(self.spec, max_prompt_chars=True),
                    dict(self.spec, model="auto"),dict(self.spec,seed=" ")):
            with self.assertRaises(ERR):
                t.build(bad, DEMO, NONCE, True)
        for excluded in ([],["old"]):
            with self.assertRaises(ERR):
                t.build(dict(self.spec, model="fixed", exclude=excluded), DEMO, NONCE)

    def test_output_is_private_readonly_and_not_in_source(self):
        with self.assertRaises(ERR):
            t.publish_inputs(t.ROOT/"outputs"/"blocked", (self.key, self.prompts))
        info = self.stage()
        self.assertEqual(info["planned"], 18)
        self.assertEqual(self.key, self.verify())
        self.assertFalse(self.dir.stat().st_mode & 0o077)
        for path in self.dir.rglob("*"):
            self.assertFalse(path.stat().st_mode & 0o077)
        with self.assertRaises(ERR):
            self.stage()

    def test_file_set_text_and_symlink_tamper(self):
        self.stage()
        extra = self.dir/"requests"/"extra.txt"
        extra.write_text("extra")
        with self.assertRaises(ERR):
            self.verify()
        extra.unlink()
        path = next((self.dir/"requests").glob("*.txt"))
        orig = path.read_bytes()
        path.write_bytes(orig+b"\n")
        with self.assertRaises(ERR):
            self.verify()
        target = self.tmp/"other"
        target.write_bytes(orig)
        path.unlink()
        path.symlink_to(target)
        with self.assertRaises(ERR):
            self.verify()

    def test_record_reordering_cannot_silently_change_target_or_replace_user(self):
        self.store("demo-rich", self.archive)
        for mutate in ("delete","ambiguous"):
            original = copy.deepcopy(self.archive)
            item = original["L2_attitude"]["verbatims"]
            if mutate == "delete":
                item.pop(2)
            else:
                item.append(dict(item[2], score=0))
            self.store("demo-rich", original)
            key,_ = t.build(self.spec, self.tmp, NONCE, True)
            raw = t.demo_responses(key)
            with self.assertRaises(ERR):
                t.outcomes(key, self.spec, self.tmp, raw, t.seal(key,raw))


class OutcomeTests(Fixtures):
    def test_zero_token_answer_is_invalid(self):
        raw = copy.deepcopy(self.raw)
        for resp in raw["responses"]:
            resp["output_tokens"] = 0
        self.assertEqual(set(t.seal(self.key,raw)["states"].values()),{"invalid","missing"})

    def test_24_person_full_plan_tracks_known_effects_and_missing_slots(self):
        # Fixed outputs and synthetic ratings. Values deliberately differ by condition.
        people = []
        for i in range(24):
            uid = f"fixture-{i}"
            data = copy.deepcopy(self.archive)
            data["L2_attitude"]["verbatims"][2].update(score=(0,8,10)[i%3], text=f"隐藏合成例子{i}")
            self.store(uid,data)
            people.append(dict(self.spec["people"][0],buyer_id=uid))
        spec = dict(self.spec, people=people)
        key, prompts = t.build(spec,self.tmp,NONCE,True)
        self.assertEqual(t.publish_inputs(self.dir,(key,prompts))["planned"],432)
        self.assertEqual(key,t.verify(self.dir,spec,self.tmp,True))
        self.assertNotIn("隐藏合成例子",au.canonical(prompts))
        pos = defaultdict(int)
        for row in key["rows"]:
            pos[row["question"],row["arm"],row["position"]] += 1
        self.assertEqual(len(pos),18)
        self.assertEqual(set(pos.values()),{24})
        raw = t.demo_responses(key)
        sealed = t.seal(key,raw)
        self.assertEqual(len(sealed["states"]),432)
        self.assertEqual(list(sealed["states"].values()).count("missing"),48)
        source = t.make_deck(self.dir,key,raw,sealed,None,prompts=prompts)
        self.assertEqual(len(source["tasks"]),288)
        self.assertNotIn("隐藏合成例子",au.canonical(source))
        targets = t.outcomes(key,spec,self.tmp,raw,sealed)
        themes = t.make_deck(self.dir,key,raw,sealed,targets)
        self.assertEqual(len(themes["tasks"]),120)
        theme_sheets,source_sheets = scores(themes,score=2),scores(source,score=2)
        for x in source_sheets:
            x["reviewer"] = "S"+x["reviewer"]
        result = t.report(self.dir,key,raw,sealed,targets,theme_sheets,source_sheets)
        summary = au.read_object(self.dir/result["local_report"])
        self.assertEqual(summary["planned_per_arm_question"],72)
        self.assertEqual(summary["Q3"]["fully_supported_paired"],summary["Q3"]["paired"])
        self.assertEqual(summary["Q3"]["paired"]["text-minus-tags"]["difference_pp"],33.3333)
        self.assertEqual(summary["Q2"]["paired"]["text-minus-tags"]["difference_pp"],11.1111)
        self.assertEqual(summary["Q2"]["arms"]["tags"]["correct"],16)
        self.assertEqual(summary["Q2"]["arms"]["text"]["correct"],24)
        self.assertEqual(summary["Q2"]["arms"]["text"]["same_but_wrong"],16)
        self.assertNotIn("隐藏合成例子",au.canonical(summary))
        self.assertTrue(summary["synthetic"])

    def test_sources_deck_only_shows_selected_past_fields(self):
        body, mapping = t.source_deck(self.key,self.raw,self.saved,self.prompts,SALT)
        self.assertEqual(body["kind"],"support")
        self.assertEqual(len(body["tasks"]),12)
        self.assertFalse(self.map["links"].keys() & mapping["links"].keys())
        for task in body["tasks"]:
            self.assertEqual(set(task),{"sources","item","hypothesis"})
            self.assertEqual(len(task["sources"]),1)
        for name in (self.targets["P001"]["text"], "P001","T001","V001","synthetic-test","demo-rich"):
            self.assertNotIn(name,au.canonical(body))
        with self.assertRaises(ERR):
            t.marks(body,mapping,scores(self.body))
        with self.assertRaises(ERR):
            t.source_deck(self.key,self.raw,self.saved,dict.fromkeys(self.prompts,"spoof"),SALT)

    def test_hit_on_the_topic_without_source_support_does_not_get_credit(self):
        body, mapping = t.source_deck(self.key,self.raw,self.saved,self.prompts,SALT)
        theme = t.marks(self.body,self.map,scores(self.body,score=2))
        support = t.marks(body,mapping,scores(body,score=1))
        result = t.summarize(self.key,self.raw,self.saved,self.targets,theme,support)
        arm = result["Q3"]["arms"]["text"]
        self.assertEqual(arm["theme_points"],1)
        self.assertEqual(arm["fully_supported_score"],0)
        self.assertEqual(arm["support"]["any_partial"],3)
        self.assertEqual(result["Q3"]["fully_supported_paired"]["text-minus-time"]["difference_pp"],0)
        for r in self.key["rows"]:
            if r["arm"] == "text" and r["question"] == "Q3":
                support[r["slot"]] = [2,2] if r["repeat"] != 1 else [2,None]
        result = t.summarize(self.key,self.raw,self.saved,self.targets,theme,support)
        arm = result["Q3"]["arms"]["text"]
        self.assertEqual(arm["fully_supported_score"],2/3)
        self.assertEqual(arm["support"]["any_uncertain"],1)
        self.assertEqual(arm["support"]["disagree"],1)
        self.assertFalse(result["all_positions_returned"])
        with self.assertRaises(ERR):
            t.summarize(self.key,self.raw,self.saved,self.targets,theme,{})

    def test_reviewers_must_be_separate_and_pages_verified(self):
        self.stage()
        original = t.make_deck(self.dir,self.key,self.raw,self.saved,None,prompts=self.prompts)
        theme = t.make_deck(self.dir,self.key,self.raw,self.saved,self.targets)
        left,right = scores(original), scores(theme)
        with self.assertRaises(ERR):
            t.report(self.dir,self.key,self.raw,self.saved,self.targets,right,left)
        for r in left:
            r["reviewer"] = "S"+r["reviewer"]
        info = t.report(self.dir,self.key,self.raw,self.saved,self.targets,right,left)
        self.assertTrue(info["support_received"])
        self.assertTrue(au.read_object(self.dir/info["local_report"])["source_support_assessed"])
        page = self.dir/"source-reviewer"/"sources.html"
        page.write_bytes(page.read_bytes()+b" ")
        with self.assertRaises(ERR):
            t.report(self.dir,self.key,self.raw,self.saved,self.targets,[],left)

    def test_no_future_score_credit_without_evidence(self):
        revised = copy.deepcopy(self.raw)
        for r in revised["responses"]:
            if r["answer"]["direction"] == "detractor":
                r["answer"]["direction"] = "promoter"
        saved = t.seal(self.key,revised)
        body, meta = t.source_deck(self.key,revised,saved,self.prompts,SALT)
        support = t.marks(body,meta,scores(body,score=0))
        result = t.summarize(self.key,revised,saved,self.targets,None,support)
        self.assertEqual(result["Q2"]["arms"]["text"]["correct"],3)
        self.assertEqual(result["Q2"]["arms"]["text"]["fully_supported_score"],0)
        self.assertIsNone(result["Q3"]["fully_supported_paired"])
        self.assertEqual(result["Q3"]["arms"]["text"]["support"]["any_unsupported"],3)

    def test_all_three_classes_required_for_macro_recall(self):
        example = t.category_rates(["promoter","promoter","passive","detractor"],
                                   ["promoter",None,"passive","promoter"])
        self.assertEqual(example["macro_recall"],0.5)
        self.assertEqual(example["by_class"]["detractor"]["correct"],0)
        missing = t.category_rates(["passive","detractor"],["detractor","detractor"])
        self.assertIsNone(missing["macro_recall"])
        self.assertIsNone(missing["by_class"]["promoter"]["recall"])

    def test_unsafe_display_text_cannot_enlarge_the_review_page(self):
        body = copy.deepcopy(self.body)
        attack = '</script><img src="external"><script>'
        body["tasks"][0]["hypothesis"] = attack
        html = t.render(body)
        self.assertNotIn(attack,html)
        self.assertIn(r'\u003c/script>',html)
        self.assertIn("connect-src 'none'",html)
        self.assertNotIn('innerHTML',html)
        self.assertNotIn('localStorage',html)

    def test_multiple_synthetic_people_and_no_information_transfer(self):
        people = []
        for index in range(6):
            uid = f"example{index}"
            copy1 = copy.deepcopy(self.archive)
            copy1["L2_attitude"]["verbatims"][0]["text"] = f"例子单独标记{index}"
            copy1["L2_attitude"]["verbatims"][2]["score"] = [2,8,9][index%3]
            self.store(uid,copy1)
            people.append(dict(self.spec["people"][0],buyer_id=uid))
        spec = dict(self.spec,people=people)
        key,prompts = t.build(spec,self.tmp,NONCE,True)
        self.assertEqual(len(key["rows"]),108)
        seen = defaultdict(set)
        for row in key["rows"]:
            prompt = prompts[row["slot"]]
            if row["arm"] == "text":
                seen[row["person"]].update(i for i in range(6) if f"例子单独标记{i}" in prompt)
            else:
                self.assertNotIn("例子单独标记",prompt)
        self.assertTrue(all(len(s)==1 for s in seen.values()))
        self.assertEqual(len(set.union(*seen.values())),6)
        raw = t.demo_responses(key)
        saved = t.seal(key,raw)
        targets = t.outcomes(key,spec,self.tmp,raw,saved)
        result = t.summarize(key,raw,saved,targets,None)
        self.assertEqual(result["Q2"]["arms"]["text"]["macro_recall"],1/3)
        self.assertEqual(result["Q2"]["paired"]["text-minus-tags"]["people"],6)
        self.assertEqual(result["Q2"]["arms"]["text"]["same_but_wrong"],4)
        self.assertNotIn("例子单独标记",au.canonical(result))
        self.assertNotIn("P001",au.canonical(result))

    def test_cli_prospective_sequence_with_mock_archives_and_imported_sheet(self):
        # Fixtures only. Exercise the non-demo interface, including manual file bindings.
        self.archive.pop("synthetic")
        self.store("fixture",self.archive)
        p = self.tmp/"roster.json"
        spec = dict(self.spec, model="fixture-only", exclude=["old-synthetic"],
                    people=[dict(self.spec["people"][0],buyer_id="fixture")])
        vw.save(p,spec)
        common = ["--dir",str(self.dir),"--profiles-dir",str(self.tmp),"--spec",str(p)]
        def cli(action,extra=None):
            output = io.StringIO()
            with redirect_stdout(output),patch.object(socket,"socket",side_effect=AssertionError("network")):
                self.assertEqual(t.main([action]+common+(extra or [])),0)
            return json.loads(output.getvalue())
        status = cli("stage")
        self.assertEqual(status["manifest_sha256"],cli("verify")["manifest_sha256"])
        key = au.read_object(self.dir/"study.private.json")
        with self.assertRaises(ERR):
            t.demo_responses(key)
        raw = {"manifest_sha256":digest(key),"synthetic":False,"responses":[]}
        for row in key["rows"]:
            extra = dict(model=key["model"],output_tokens=19,response_id="test"+row["slot"])
            answer = dict(direction="promoter" if row["question"]=="Q2" else None,
                          reason="假设",refs=["T001"])
            raw["responses"].append(dict(extra,slot=row["slot"],prompt_sha256=row["prompt_sha256"],answer=answer))
        p = self.tmp/"mocked.json"
        vw.save(p,raw)
        extra = ["--responses",str(p),"--manifest-sha256",digest(key)]
        with redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):
            cli("seal",extra[:-1]+["0"*64])
        with redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):
            cli("seal",extra)
        receipt = cli("seal",extra+["--model-phases-ended"])
        self.assertFalse(receipt["target_scoring_performed"])
        with redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):
            cli("deck",extra+["--seal-sha256","0"*64])
        extra += ["--seal-sha256",receipt["answer_seal_sha256"]]
        with patch.object(t,"outcomes",side_effect=AssertionError("No target in source review")):
            sources = cli("sources",extra)
            self.assertEqual(sources["items"],18)
            self.assertFalse(sources["target_scoring_performed"])
        response = cli("deck",extra)
        self.assertEqual(response["items"],9)
        self.assertFalse(cli("report",extra)["ratings_received"])
        meta = au.read_object(self.dir/"rating-key.private.json")
        self.assertEqual(meta["deck_sha256"],response["deck_sha256"])
        files = []
        for code in ("TEST1","TEST2"):
            data = dict(deck_sha256=meta["deck_sha256"],synthetic=False,origin="human-self-report",reviewer=code,
                        ratings={i:dict(score=2,note="test") for i in meta["links"]})
            target = self.tmp/(code+".json")
            vw.save(target,data)
            files.append(str(target))
        rated = cli("report",extra+["--scores"]+files)
        self.assertTrue(rated["ratings_received"])
        r = au.read_object(self.dir/rated["local_report"])
        self.assertFalse(r["independence_verified"])
        self.assertEqual(r["Q2"]["arms"]["text"]["correct"],3)
        self.assertEqual(r["Q3"]["arms"]["tags"]["theme_points"],1.0)
        self.assertEqual(r["Q3"]["paired"]["text-minus-tags"]["difference_pp"],0.0)

    def test_seal_requires_correct_response_model_and_grid(self):
        for field,value in (("model","other"),("output_tokens",False),("output_tokens",401),
                            ("slot","foreign"),("prompt_sha256","0"*64),("response_id","")):
            bad = copy.deepcopy(self.raw)
            bad["responses"][0][field] = value
            with self.assertRaises(ERR):
                t.seal(self.key, bad)
        for field in ("slot","response_id"):
            bad = copy.deepcopy(self.raw)
            bad["responses"][0][field] = bad["responses"][1][field]
            with self.assertRaises(ERR):
                t.seal(self.key, bad)
        for changes in (dict(manifest_sha256="a"*64),dict(synthetic=1)):
            with self.assertRaises(ERR):
                t.seal(self.key, dict(self.raw,**changes))

    def test_missing_grid_and_invalid_answer_are_preserved(self):
        bad = dict(self.raw, responses=[])
        saved = t.seal(self.key,bad)
        result = t.summarize(self.key,bad,saved,self.targets,None)
        for q in t.QUESTIONS:
            for a in t.ARMS:
                self.assertEqual(result[q]["arms"][a]["states"]["missing"],3)
        self.assertEqual(result["Q2"]["arms"]["text"]["hit"],0)
        self.assertIsNone(result["Q3"]["paired"])
        self.assertEqual(result["planned"],18)

    def test_refs_are_real_and_answers_cannot_contradict_abstention(self):
        row = next(r for r in self.key["rows"] if r["arm"] == "time" and r["question"] == "Q2")
        valid = dict(direction="passive", reason="possible", refs=["T001"])
        self.assertEqual(t.valid_answer(row,valid),"answered")
        for change in (dict(refs=["V001"]), dict(refs=["T001","T001"]), dict(reason=" "),
                       dict(direction="unknown"), dict(refs=["S999"]), dict(extra="x"), dict(direction=None)):
            with self.assertRaises(ERR):
                t.valid_answer(row, dict(valid,**change))
        with self.assertRaises(ERR):
            t.valid_answer(dict(row, question="Q3"), valid)

    def test_answer_change_blocks_access_before_target_lookup(self):
        self.raw["responses"][0]["answer"]["reason"] = "changed"
        with patch.object(au,"load_archive",side_effect=AssertionError("too early")):
            with self.assertRaises(ERR):
                t.outcomes(self.key,self.spec,DEMO,self.raw,self.saved)
        with self.assertRaises(ERR):
            t.deck(self.key,self.raw,self.saved,self.targets,SALT)

    def test_deck_has_no_keys_or_outcome_scores(self):
        self.assertEqual(len(self.body["tasks"]),5)
        for item in self.body["tasks"]:
            self.assertEqual(set(item), {"item", "hypothesis", "later_text"})
        text = au.canonical(self.body)
        for val in ("P001", "T001", "promoter", "detractor", SALT, "synthetic-test", "demo-rich", NONCE):
            self.assertNotIn(val, text)
        self.assertFalse(self.map["links"].keys() & self.saved["states"].keys())

    def test_rater_independence_coverage_notes_and_synthetic_separation(self):
        pair = scores(self.body)
        self.assertEqual(len(t.marks(self.body,self.map,pair)),5)
        for bad in (pair[:1], [pair[0]]*2, [pair[0],dict(pair[1],synthetic=False)],
                    [pair[0],dict(pair[1],ratings={})], [pair[0],dict(pair[1],origin="human-self-report")]):
            with self.assertRaises(ERR):
                t.marks(self.body,self.map,bad)
        for change in (dict(score=True),dict(score=3),dict(note="   "),dict(score=1.0)):
            bad = copy.deepcopy(pair)
            next(iter(bad[0]["ratings"].values())).update(change)
            with self.assertRaises(ERR):
                t.marks(self.body,self.map,bad)

    def test_nondelivery_unknown_and_unresolved_are_in_denominator(self):
        pair = scores(self.body,score=2)
        for slot in pair[1]["ratings"]:
            pair[1]["ratings"][slot]["score"] = None
        rated = t.marks(self.body,self.map,pair)
        report = t.summarize(self.key,self.raw,self.saved,self.targets,rated)
        q2, q3 = report["Q2"]["arms"], report["Q3"]["arms"]
        self.assertEqual(q2["text"]["same_but_wrong"],1)
        self.assertEqual(q2["tags"]["states"]["missing"],1)
        self.assertEqual(q2["time"]["states"]["abstained"],1)
        self.assertEqual(q2["text"]["vs_latest"]["changed_planned"],3)
        self.assertEqual(q3["text"]["at_least_one_undecided"],3)
        self.assertEqual(q3["text"]["theme_points"],0.5)
        self.assertAlmostEqual(q3["tags"]["theme_points"],1/3)
        self.assertEqual(q3["time"]["states"]["invalid"],3)
        self.assertFalse(report["source_support_assessed"])
        self.assertFalse(report["independence_verified"])
        self.assertIsNone(report["Q3"]["paired"]["text-minus-time"]["descriptive_ci95_pp"])

    def test_report_rejects_changed_task_text_and_new_files(self):
        self.stage()
        body = t.make_deck(self.dir,self.key,self.raw,self.saved,self.targets)
        pair = scores(body)
        folder = self.dir/"reviewer"
        (folder/"other.json").write_text("{}")
        with self.assertRaises(ERR):
            t.report(self.dir,self.key,self.raw,self.saved,self.targets,pair)
        (folder/"other.json").unlink()
        (folder/"themes.html").write_text("{}")
        with self.assertRaises(ERR):
            t.report(self.dir,self.key,self.raw,self.saved,self.targets,pair)

    def test_paired_people_with_uninformative_repeats(self):
        vectors = dict(time={"u1":0.0,"u2":1.0},text={"u1":1.0,"u2":1/3})
        first = t.contrast(vectors, [("text","time")])["text-minus-time"]
        self.assertEqual(first["people"],2)
        self.assertAlmostEqual(first["difference_pp"],16.6667)
        self.assertEqual(first["descriptive_ci95_pp"],[-66.6667,100.0])
        self.assertEqual((first["higher"],first["lower"]), (1,1))
        with self.assertRaises(ERR):
            t.contrast(dict(vectors,time={"u1":0.0}),[("text","time")])

    def test_cli_is_offline_and_cannot_replace_existing_study(self):
        out = io.StringIO()
        argv = ["demo","--dir",str(self.dir)]
        with patch.object(socket,"socket",side_effect=AssertionError("network")),redirect_stdout(out):
            self.assertEqual(t.main(argv),0)
        result = json.loads(out.getvalue())
        self.assertTrue(result["synthetic"])
        self.assertEqual(result["model_calls"],0)
        self.assertTrue(au.read_object(self.dir/result["local_report"])["ratings_received"])
        with self.assertRaises(SystemExit),redirect_stderr(io.StringIO()):
            t.main(argv)
