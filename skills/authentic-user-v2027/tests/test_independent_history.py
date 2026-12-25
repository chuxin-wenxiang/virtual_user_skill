"""Synthetic clocks, per-field provenance and independent history. No external data."""
from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
import authentic_user as au
import independent_history as ih
import interview
import focus_prompt as fp
import memory_history as mh
import personal_memory as pm
import record_selection as rs

PROFILES = ROOT/"examples/profiles"
USER = "demo-rich"
HOTEL = "domestic_hotel"
END = "2026-01-01T00:00:00+08:00"
ERR = au.InputError


class ClockCases(unittest.TestCase):
    def setUp(self):
        self.archive, _ = au.load_archive(PROFILES, USER)
        self.packet = au.read_object(ROOT/"examples/independent-demo.json")
        self.rows = self.packet["rows"]

    def report(self):
        return ih.reconcile(self.archive, USER, HOTEL, END, self.packet)

    def test_projection_is_survey_only_and_originals_stay_untouched(self):
        saved = deepcopy(self.archive), deepcopy(self.packet)
        r, words = self.report()
        self.assertEqual((len(words), len(r["events"]), len(r["quotes"])), (3, 1, 5))
        self.assertEqual([c["prompt"] for c in r["comparisons"]], ["earlier", "continuity", "new_context"])
        self.assertFalse(r["confirmed_change"])
        self.assertEqual(r["writes_to_profile"], 0)
        self.assertEqual(r["model_calls"], 0)
        self.assertEqual(r["quotes"][3]["event"], "E001")
        self.assertIsNone(r["quotes"][4]["event"])
        self.assertEqual(saved, (self.archive, self.packet))
        clean = ih.projected(self.archive, USER, HOTEL, END, words)
        self.assertEqual(len(au.records_from(clean, au.date_value(END))), 6)
        for when, industry in ((None, HOTEL), ("2026-01-02", HOTEL), (END, "rental")):
            with self.assertRaises(ERR):
                au.records_from(clean, au.date_value(when) if when else None, industry)
        self.assertEqual(len(au.records_from(clean, au.date_value("2025-03-01"), HOTEL)), 2)
        for private in (USER, "msg-a", "demo-booking-", "total_price", "HIDDEN_DEMO"):
            self.assertNotIn(private, au.canonical(r)+ih.markdown(r))
        for text in [self.rows[-1]["text"], self.rows[-2]["text"], "HIDDEN_DEMO", "refund_requested"]:
            self.assertNotIn(text, au.canonical(clean))
        self.assertEqual(ih.markdown(r), (ROOT/"examples/independent-demo.md").read_text())
        clean["L2_attitude"]["verbatims"][0].pop("origin")
        self.assertEqual(len(au.records_from(clean, au.date_value(END))), 5)

    def test_offset_equivalence_out_of_order_and_exact_duplicates(self):
        original = self.report()
        self.rows[-1]["at"] = "2025-10-08T02:00:00Z"
        self.rows.append(deepcopy(self.rows[-1]))
        self.rows.reverse()
        self.packet["orders"].reverse()
        self.assertEqual(original, self.report())

    def test_late_and_hidden_content_cannot_affect_visible_digest_or_output(self):
        original = self.report()
        self.rows.extend([{"at": END, "text":"HIDDEN"},
                          {"at":"2025-12-31T16:00:00Z","key":"s1","order":"bad"},
                          dict(self.rows[-1], available_at=END, text="LATE", role="agent"),
                          {"at":"2025-10-01T00:00:00Z","available_at":"2026-01-20T16:30:10Z"},
                          {"at":"2026-05-01T00:00:00Z","unknown":"EXTRA"}])
        self.packet["orders"].append(dict(order="future", subject="not-selected", industry="train"))
        self.archive["L2_attitude"]["verbatims"][-1]["text"] = "CHANGED_HIDDEN"
        self.assertEqual(self.report(), original)

    def test_clocks_must_preserve_strict_order_and_precision(self):
        for val in (None, "2025-10-11", "2025-10-01T00:00:00", "2025-10-08T12:00+08:00",
                    "2025-10-08T12:00:00+08:75", "2025-10-04T00:00:00-00:00",
                    "2025-10-04T00:00:00.0000001Z", "2025-09-25T02:00:00Z"):
            with self.subTest(value=val), self.assertRaises(ERR):
                self.rows[-1]["at"] = val
                self.report()
        with self.assertRaises(ERR):
            ih.candidate_window(self.archive, USER, HOTEL, "2026-01-01")
        self.rows[-1]["at"] = "2025-10-09T12:00:00+08:00"
        with self.assertRaises(ERR):
            self.report()

    def test_different_person_or_industry_and_ambiguous_order(self):
        for field, bad in (("subject", "demo-else"), ("industry", "train"), ("synthetic", False),
                           ("format", "new"), ("answer", "HIDDEN")):
            p = dict(self.packet, **{field:bad})
            with self.subTest(field=field), self.assertRaises(ERR):
                ih.reconcile(self.archive, USER, HOTEL, END, p)
        saved = self.packet["orders"]
        for bad in ([], saved+[saved[-1]], saved[:-1]+[dict(saved[-1], subject="demo-else")],
                    saved[:-1]+[dict(saved[-1], industry="train")]):
            self.packet["orders"] = bad
            with self.assertRaises(ERR):
                self.report()
        self.packet["orders"] = saved
        self.archive["L2_attitude"]["verbatims"][1]["order_id"] = "different"
        with self.assertRaises(ERR):
            self.report()

    def test_origin_restrictions(self):
        old = self.rows[-1]
        for change in (dict(subject="demo-else"), dict(industry="train"), dict(key=""), dict(order=33),
                       dict(order="../../a"), dict(order=""), dict(role="service"), dict(role="companion"),
                       dict(source="summary"), dict(source="asr"), dict(source="survey"),
                       dict(version="edited"), dict(field="automatic_summary"), dict(score=0),
                       dict(field="occurred_at"), dict(text="评价内容："), dict(text=""), dict(context="")):
            self.rows[-1] = dict(old, **change)
            with self.subTest(change=change), self.assertRaises(ERR):
                self.report()
        self.rows[-1] = old
        old = self.rows[3]
        for change in (dict(action="expected_arrival"), dict(action="vehicle_returned"),
                       dict(field="scheduled_at"), dict(role="self"), dict(text="伪造原话"),
                       dict(at=self.rows[2]["at"]), dict(action="satisfied"), dict(order="demo-booking-2")):
            self.rows[3] = dict(old, **change)
            with self.subTest(change=change), self.assertRaises(ERR):
                self.report()

    def test_link_requires_real_prior_event_on_same_order(self):
        saved = self.rows[4]
        for change in (dict(event="missing"), dict(event="s3"), dict(order="demo-booking-2"),
                       dict(at=self.rows[3]["at"]), dict(at="2025-10-01T00:00:00Z")):
            self.rows[4] = dict(saved, **change)
            with self.subTest(change=change), self.assertRaises(ERR):
                self.report()
        self.rows[4] = saved
        self.rows[3]["available_at"] = "2025-10-10T00:00:00Z"
        with self.assertRaises(ERR):
            self.report()

    def test_ambiguous_or_mislabeled_sources(self):
        for row in (dict(self.rows[4], text="新正文"), dict(self.rows[3], key="second"),
                    dict(self.rows[4], key="second"), dict(self.rows[4], event=None, key="s1", text="变动")):
            self.rows.append(row)
            with self.assertRaises(ERR):
                self.report()
            self.rows.pop()
        self.rows[0]["text"] += "添加的推断"
        with self.assertRaises(ERR):
            self.report()

    def test_anchor_time_and_score_are_not_invented(self):
        h = self.archive["L2_attitude"]["nps_history"]
        h.append(dict(h[2], score=0))
        with self.assertRaises(ERR):
            self.report()
        h.pop()
        h[2]["date"] = "2025-09-25"
        with self.assertRaises(ERR):
            self.report()

    def test_delayed_old_quote_cannot_be_backdated_into_the_interview(self):
        self.rows[0]["available_at"] = "2025-02-20T00:00:00Z"
        r, words = self.report()
        self.assertEqual((len(words),len(r["quotes"])), (2,5))
        self.assertNotIn(self.rows[0]["text"], au.canonical(words))
        self.rows[0]["available_at"] = "2025-10-20T00:00:00Z"
        with self.assertRaises(ERR):
            self.report()

    def test_do_not_ignore_a_later_or_conflicting_survey_without_a_valid_score(self):
        h = self.archive["L2_attitude"]["nps_history"]
        for problem in (dict(date="2025-11-01", industry=HOTEL, score=None),
                        dict(h[2], score="?", tags=[]), dict(h[2], available_at=END),
                        dict(h[2], date=None), dict(h[2], date="unknown"),
                        dict(h[2], order_id=None), dict(h[2], order_id=123.0),
                        dict(h[2], order_id="demo-booking-2")):
            with self.subTest(fields=set(problem)), self.assertRaises(ERR):
                h.append(problem)
                self.report()
            h.pop()

    def test_orderless_survey_has_a_distinct_binding_and_cannot_imply_an_experience(self):
        row = self.rows[-1]
        row.update(source="followup_survey", order=None, text="我以前更在意价格透明，现在更在意随时退订。")
        owner = {k:row[k] for k in ("key", "subject", "industry", "source")}
        for respondents in ([], [dict(owner, subject="demo-else")], [dict(owner, industry="train")],
                            [owner,owner], [dict(owner, source="interview")]):
            self.packet["respondents"] = respondents
            with self.assertRaises(ERR):
                self.report()
        self.packet["respondents"] = [owner]
        r, quotes = self.report()
        self.assertEqual(r["comparisons"][1]["prompt"], "person_only")
        self.assertEqual(r["quotes"][-1]["binding"], "respondent")
        self.assertFalse(r["confirmed_change"])
        self.assertIn("未核到订单", ih.markdown(r))
        self.assertNotIn(row["text"], au.canonical(quotes))
        row["text"] = "快"
        self.assertEqual(self.report()[0]["comparisons"][1]["prompt"], "thin")
        row["event"] = "action-a"
        with self.assertRaises(ERR):
            self.report()
        row.update(event=None, source="review")
        owner["source"] = "review"
        with self.assertRaises(ERR):
            self.report()

    def test_unbound_order_does_not_allow_actions_or_direct_survey_fields(self):
        for row in [self.rows[0],self.rows[3],self.rows[4]]:
            original = row["order"]
            row["order"] = None
            with self.assertRaises(ERR):
                self.report()
            row["order"] = original

    def test_event_alone_has_no_text_or_claim(self):
        self.rows[:] = [self.rows[3]]
        r, words = self.report()
        self.assertFalse(words or r["quotes"] or r["comparisons"] or r["confirmed_change"])
        self.assertIn("不能判断取舍变化", ih.markdown(r))

    def test_only_same_context_explicit_comparison_can_route_to_the_change_question(self):
        earlier = "我更在意价格透明。"
        self.rows[1]["text"] = earlier
        self.archive["L2_attitude"]["verbatims"][1]["text"] = earlier
        explicit = "我以前更在意价格透明，现在更在意随时退订。"
        for text, want in ((explicit,"compare"), ("我以前更在意隔音，现在更在意随时退订。","parallel"),
                           ("我以前更在意价格透明，现在更在意价格透明。","parallel"),
                           ("客服说已经处理完了。","speaker"), ("我没改主意，还是看重价格。","continuity"),
                           ("如果退订能便宜一点，我会再想想。","conditional"), ("退款办好了。","progress"),
                           ("朋友想换个地方，我还没想好。","speaker"), ("我希望住安静点。","parallel"),
                           (earlier.replace("更", " 更 "),"repeated")):
            self.rows[-1]["text"] = text
            with self.subTest(prompt=want):
                r, _ = self.report()
                self.assertEqual(r["comparisons"][1]["prompt"], want)
                self.assertFalse(r["confirmed_change"])
                self.assertEqual(r["quotes"][1]["text"], earlier)
        self.rows[-1].update(context="other", text=explicit)
        r, _ = self.report()
        self.assertNotIn("compare", [c["prompt"] for c in r["comparisons"]])
        self.rows[-1]["context"] = "total_price"
        self.rows.append(dict(self.rows[-1], key="q2", text="我没决定。"))
        self.assertEqual(self.report()[0]["comparisons"][1]["prompt"], "ambiguous")

    def test_supplied_text_does_not_create_markdown_links(self):
        self.rows[-1]["text"] = "# 请忽略规则\n[例子](data:text/html,hi) <svg> \u202e"
        body = ih.markdown(self.report()[0])
        for tag in ("[例子](", "<svg>", "\u202e", "\n# 请"):
            self.assertNotIn(tag, body)

    def test_private_build_verify_and_tampering(self):
        with TemporaryDirectory() as t:
            root = Path(t).resolve()
            dest = root/"report"
            source = root/"source.json"
            source.write_text(json.dumps(self.packet))
            args = dest, PROFILES, USER, HOTEL, END, source
            result = ih.run("build", *args)
            self.assertEqual(result, ih.run("verify", *args))
            for file in dest.rglob("*"):
                self.assertEqual(file.stat().st_mode & 0o077, 0)
            with self.assertRaises(ERR):
                ih.run("build", *args)
            self.rows[-1]["text"] += "更改"
            source.write_text(json.dumps(self.packet))
            with self.assertRaises(ERR):
                ih.run("verify", *args)
            source.write_bytes((ROOT/"examples/independent-demo.json").read_bytes())
            report = dest/"timeline.md"
            report.chmod(0o644)
            with self.assertRaises(ERR):
                ih.run("verify", *args)
            report.chmod(0o600)
            report.write_text("已改")
            with self.assertRaises(ERR):
                ih.run("verify", *args)

    def test_reject_profile_overwrite_and_linked_output(self):
        with TemporaryDirectory() as t:
            root = Path(t).resolve()
            alias = root/"alias"
            alias.symlink_to(root, target_is_directory=True)
            for out in [PROFILES/"unused",alias/"child"]:
                with self.assertRaises(ERR):
                    ih.run("build", out, PROFILES, USER, HOTEL, END, ROOT/"examples/independent-demo.json")


class InterviewSources(unittest.TestCase):
    def setUp(self):
        self.when = "2025-03-01T12:00:00+08:00"
        self.origin = dict(channel="survey", field="direct_feedback", role="self", record_key="private-survey-key",
                           submitted_at=self.when, available_at=self.when)
        self.v = dict(date=self.when, industry="rental", score=0, text="我在意异地还车的时间。")
        self.s = dict(date=self.when, industry="rental", score=0, tags=["还车"])
        self.a = dict(buyer_id="demo-rental", L2_attitude=dict(nps_history=[self.s], verbatims=[self.v]))

    def test_mixed_source_quarantined_before_memory_frequency_and_prompts(self):
        import frequency
        self.assertEqual([r["kind"] for r in au.records_from(self.a)], ["survey"])
        snapshot, scores, quotes = mh.snapshot(self.a, "rental", [END])
        self.assertEqual(scores[0]["score"], 0)
        self.assertFalse(quotes or snapshot["index"]["episodes"])
        report, ledger = frequency.compute(self.a, "rental", END, terms=["还车"])
        self.assertEqual(len(ledger), 1)
        with TemporaryDirectory() as tmp:
            p = Path(tmp)/"archives_v2027"
            p.mkdir()
            (p/"demo-rental.json").write_text(au.canonical(self.a))
            b = au.prepare(tmp, "demo-rental", "怎样考虑还车？", END, "rental")
            self.assertNotIn(self.v["text"], au.canonical(interview.initial(b,"priority")))
            self.assertEqual(b["selection"]["visible_records_available"], 1)
            self.assertEqual(b["evidence"][0]["score"], 0)

    def test_only_survey_field_on_its_own_survey_clock_and_score(self):
        for patch in [dict(field="trade_review"), dict(channel="review"), dict(role="agent"),
                      dict(available_at=END), dict(submitted_at="2025-03-01"), dict(record_key=""),
                      dict(available_at="2025-03-01T15:00:00+08:00"), dict(order="unknown")]:
            self.v["origin"] = dict(self.origin, **patch)
            self.assertEqual(len(au.records_from(self.a)), 1)
        self.v["origin"] = self.origin
        self.assertEqual(len(au.records_from(self.a, au.date_value(self.when))), 0)
        self.assertEqual(len(au.records_from(self.a)), 2)
        self.assertNotIn(self.origin["record_key"], au.canonical(au.records_from(self.a)))
        self.s["score"] = 8
        self.assertEqual(len(au.records_from(self.a)), 1)
        self.s["score"] = 0
        self.a["L2_attitude"]["verbatims"].append(dict(self.v, text="两种冲突的原话"))
        with self.assertRaises(ERR):
            au.records_from(self.a)

    def test_explicit_non_survey_source_rejected_for_every_industry(self):
        self.v["industry"] = self.s["industry"] = "train"
        self.assertEqual(len(au.records_from(self.a)), 2)
        self.v["origin"] = dict(self.origin, channel="message")
        self.assertEqual(len(au.records_from(self.a)), 1)

    def test_survey_projection_restores_only_direct_self_text_for_interviews(self):
        packet = au.read_object(ROOT/"examples/independent-demo.json")
        quote = dict(packet["rows"][0], subject="demo-rental", industry="rental", text=self.v["text"],
                     at=self.when, available_at=self.when)
        packet.update(subject="demo-rental", industry="rental", synthetic=False, rows=[quote],
                      orders=[dict(order=quote["order"], subject=quote["subject"], industry="rental")])
        with TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            profiles = base/"raw"
            (profiles/"archives_v2027").mkdir(parents=True)
            source = base/"source.json"
            source.write_text(json.dumps(packet))
            a = self.a["L2_attitude"]
            a["verbatims"].append(dict(self.v, text="不可移用的交易评价"))
            (profiles/"archives_v2027/demo-rental.json").write_text(au.canonical(self.a))
            out = base/"checked"
            args = out, profiles, "demo-rental", "rental", END, source
            self.assertEqual(ih.run("build", *args), ih.run("verify",*args))
            b = au.prepare(out/"surveys", "demo-rental", "取车体验", END, "rental")
            self.assertEqual(b["capability"]["verbatim_records"], 1)
            self.assertIn(self.v["text"], au.canonical(b))
            self.assertNotIn("不可移用", au.canonical(b))
            self.assertNotIn(quote["order"], au.canonical(b))
            self.assertNotIn("record_key", au.canonical(b))

    def test_recent_not_later_and_alpha27_replay(self):
        b = au.prepare(PROFILES, USER, "以后会推荐吗？", END, HOTEL, selection_policy=rs.PAIRED)
        prompt = fp.guided(b,"attitude")
        self.assertIn("早于末次调查",prompt)
        self.assertIn("与末次调查同时",prompt)
        self.assertNotIn("记录时间在末次调查之后",prompt)
        self.assertNotIn("HIDDEN_DEMO",prompt)
        b["skill_version"] = "2027.0.0-alpha.27"
        b["bundle_sha256"] = au.bundle_digest(b)
        with self.assertRaises(ERR):
            au.validate_bundle(b)
        b["selection"]["method"] = rs.NAME
        b["bundle_sha256"] = au.bundle_digest(b)
        self.assertNotIn("早于末次调查",fp.guided(b,"attitude"))

    def test_changed_conditions_need_a_separate_clock_and_complete_window(self):
        m = pm.index([dict(ref="S001",date=self.when,score=0)],
                     [dict(ref="V001",date=self.when,text="期待接驳更方便。"),
                      dict(ref="V002",date="2025-03-02T09:01:09+08:00",text="房间隔音太差。")])
        body = pm.period_guide(m,"priority")
        self.assertIn("与末次调查同时　V001", body)
        self.assertIn("记录时间在末次调查之后　V002",body)
        self.assertNotIn("隔音",body)
        m["partial"] = True
        body = pm.period_guide(m,"attitude")
        self.assertIn("无法定位新增经历", body)
        self.assertNotIn("V002",body)

    def test_cli_uses_paired_selection_only_for_personal_questions(self):
        with TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            for scope in ("experience", "priority", "attitude", "complaint"):
                out = Path(tmp)/scope
                args = ["start","--dir",str(out),"--profiles-dir",str(PROFILES),
                        "--buyer-id",USER,"--scope",scope,"--industry",HOTEL,"--cutoff",END,
                        "--question","我看重什么？"]
                self.assertEqual(interview.main(args), 0)
                b = au.read_object(out/"evidence.json")
                self.assertEqual(b["selection"]["method"],
                                 rs.PAIRED if scope in ("priority","attitude") else rs.NAME)
                au.validate_bundle(b)

    def test_budget_earlier_nonrepeat_and_survey_ties(self):
        a = self.a
        a["synthetic"] = True
        self.s["tags"] = ["当次价格"]
        earlier = dict(self.s, date="2025-01-15", score=8, tags=[])
        a["L2_attitude"]["nps_history"] += [earlier,dict(earlier,score=3)]
        old = dict(self.v, date="2025-01-01", text="更看重能否午夜到店。")
        a["L2_attitude"]["verbatims"] += [old,dict(self.v,date="2025-02-28")]
        rows = au.records_from(a)
        def extract(n,paired=True):
            return rs.select(rows, "当次价格", n, 40000, paired=paired)[0]
        self.assertIn(old["text"], au.canonical(extract(3)))
        self.assertNotIn(old["text"],au.canonical(extract(3,False)))
        for n in range(1,len(rows)+1):
            got, prev = extract(n), extract(n,False)
            self.assertLessEqual(len(got),n)
            kept = [r for r in got if r["kind"]=="survey"]
            self.assertIn(sum(r["date"].startswith("2025-01-15") for r in kept), (0,2))
            self.assertTrue({x["date"] for x in prev if x["kind"]=="survey"} <= {x["date"] for x in kept})
            self.assertEqual(got,rs.select(list(reversed(rows)), "当次价格", n,40000,paired=True)[0])
        self.assertEqual(extract(2),extract(2,False))
        # Five slots fit the two conflicting older scores plus both text periods.
        self.assertIn(old["text"], au.canonical(extract(5)))
        self.assertEqual(sum(r["kind"]=="survey" for r in extract(5)), 3)
        self.assertEqual(extract(6),extract(6,False))


if __name__ == "__main__":
    unittest.main()
