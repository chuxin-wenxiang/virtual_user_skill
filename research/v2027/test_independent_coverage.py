"""Local synthetic checks for aggregate timing coverage. No generation or survey lookups."""
from contextlib import redirect_stdout, redirect_stderr
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import independent_coverage as ic
from comparison import au


def example():
    p = au.read_object(ic.DEMO / "independent-demo.json")
    subj = p["subject"]
    arc = au.load_archive(ic.DEMO / "profiles", subj)[0]
    baseline, action, update = p["rows"][2:5]
    p["rows"] = [baseline, action, update]
    update.update(context=baseline["context"], text="退款申请提交后才知道要等三个工作日。")
    quote = dict(author=True, original=True, first_seen=True, context_checked=True)
    checks = {baseline["key"]: quote, action["key"]: dict(occurred=True, original=True, first_seen=True),
              update["key"]: dict(quote, event_match=True)}
    return dict(archive=arc, industry=p["industry"], subject=subj, packet=p, checks=checks,
                before="2026-01-01T00:00:00+08:00")


def transcript():
    c = example()
    r = c["packet"]["rows"][-1]
    r.update(source="interview", available_at="2025-10-04T10:02:00+08:00")
    t = dict(start="2025-10-04T09:59:00+08:00", end="2025-10-04T10:01:00+08:00",
             question="退款时有哪些条件？", verified=True)
    t["turns"] = [dict(at="2025-10-04T09:59:30+08:00", speaker="interviewer", text=t["question"]),
                  dict(at=r["at"], speaker="respondent", text=r["text"])]
    c["checks"][r["key"]]["transcript"] = t
    return c, t


def survey():
    c = example()
    r = c["packet"]["rows"][-1]
    r.update(source="followup_survey")
    check = c["checks"][r["key"]]
    check.update(invitation="inv-test", answer_id="form-test", open_text=True)
    return c, r, check


class Coverage(unittest.TestCase):
    def test_unchanged_inputs_and_aggregate_only(self):
        c = example()
        original = deepcopy(c)
        out = ic.summarize([c])
        self.assertEqual(c, original)
        self.assertEqual(out["criteria"]["reviewable"], {"windows": 1, "people": 1})
        self.assertEqual(out["criteria"]["same_baseline_order"]["windows"], 1)
        self.assertFalse(out["classifies_change"])
        self.assertEqual(out["model_calls"], 0)
        for private in ("demo-rich", "action-a", "demo-booking", "HIDDEN_DEMO", "三个工作日",
                        "2025-10", "domestic_hotel", "change_notice"):
            self.assertNotIn(private, au.canonical(out))

    def test_same_baseline_and_event_order_is_optional(self):
        c = example()
        _, ev, r = c["packet"]["rows"]
        ev["order"] = r["order"] = c["packet"]["orders"][3]["order"]
        flags = ic.inspect(**c)
        self.assertTrue({"reviewable", "other_order"} <= flags)
        self.assertNotIn("same_baseline_order", flags)
        r["order"] = c["packet"]["orders"][0]["order"]
        with self.assertRaises(au.InputError):
            ic.inspect(**c)

    def test_different_context_cannot_be_joined_by_another_quote(self):
        out = ic.demo()
        self.assertEqual(out["criteria"]["linked"]["windows"], 1)
        self.assertEqual(out["criteria"]["baseline_and_link"]["windows"], 1)
        self.assertEqual(out["criteria"]["same_context"]["windows"], 0)
        self.assertEqual(out["criteria"]["reviewable"]["people"], 0)
        c = example()
        c["packet"]["rows"][-1]["context"] = "different"
        self.assertNotIn("reviewable", ic.inspect(**c))

    def test_earlier_phrase_without_baseline_and_duplicate_phrase_do_not_pass(self):
        c = example()
        base = c["packet"]["rows"][0]
        newer = c["packet"]["rows"][-1]
        newer["text"] = " " + base["text"] + " "
        self.assertNotIn("new_wording", ic.inspect(**c))
        initial = au.read_object(ic.DEMO / "independent-demo.json")["rows"][0]
        c["packet"]["rows"][0] = initial
        c["checks"][initial["key"]] = c["checks"].pop(base["key"])
        self.assertNotIn("baseline_text", ic.inspect(**c))
        self.assertNotIn("reviewable", ic.inspect(**c))

    def test_old_unlinked_copy_cannot_become_a_new_experience(self):
        c = example()
        r = c["packet"]["rows"][-1]
        unlinked = dict(r, key="unlinked", order="demo-booking-1", event=None, context="another",
                        text="  " + r["text"], at="2025-10-04T09:00:00+08:00",
                        available_at="2025-10-04T09:00:00+08:00")
        c["checks"]["unlinked"] = dict(c["checks"][r["key"]])
        del c["checks"]["unlinked"]["event_match"]
        c["packet"]["rows"].append(unlinked)
        for _ in range(2):
            flags = ic.inspect(**c)
            self.assertIn("linked", flags)
            self.assertFalse({"new_wording", "reviewable"} & flags)
            c["packet"]["rows"].reverse()
        unlinked.update(at="2025-10-05T09:00:00+08:00", available_at="2025-10-05T09:00:00+08:00")
        self.assertIn("reviewable", ic.inspect(**c))

    def test_empty_supplement_keeps_the_denominator(self):
        c = example()
        c["packet"].update(orders=[], rows=[])
        c["checks"] = {}
        out = ic.summarize([c])
        self.assertEqual((out["windows"], out["people"]), (1, 1))
        for value in out["criteria"].values():
            self.assertEqual(value, dict(windows=0, people=0))
        with self.assertRaises(au.InputError):
            ic.summarize([])

    def test_controls_cannot_inflate_real_counts(self):
        c = example()
        other = deepcopy(c)
        other["before"] = "2025-12-31T09:00:00+08:00"
        other["packet"]["synthetic"] = False
        with self.assertRaises(au.InputError):
            ic.summarize([other])
        other["archive"]["synthetic"] = False
        self.assertIs(ic.summarize([other])["synthetic"], False)
        with self.assertRaises(au.InputError):
            ic.summarize([c, other])

    def test_review_key_and_event_provenance_must_actually_be_verified(self):
        c = example()
        row = c["packet"]["rows"][-1]
        row["source"] = "review"
        evidence = c["checks"][row["key"]]
        evidence["review_match"] = True
        self.assertIn("reviewable", ic.inspect(**c))
        for k in list(evidence):
            for value in (False, 1, "true", None):
                evidence[k] = value
                self.assertNotIn("reviewable", ic.inspect(**c))
            evidence[k] = True
        del c["checks"]["action-a"]
        self.assertNotIn("reviewable", ic.inspect(**c))
        self.assertIn("needs_source_check", ic.inspect(**c))

    def test_link_required_even_with_same_order_and_a_matching_topic(self):
        c = example()
        row = c["packet"]["rows"][-1]
        row["event"] = None
        del c["checks"][row["key"]]["event_match"]
        flags = ic.inspect(**c)
        self.assertTrue({"event", "later_quote", "baseline_text"} <= flags)
        self.assertFalse({"reviewable", "linked"} & flags)
        c["packet"]["rows"] = c["packet"]["rows"][:1]
        self.assertEqual(ic.inspect(**c), {"baseline_text"})

    def test_without_order_keep_statement_separate(self):
        c, r, check = survey()
        r.update(order=None, event=None)
        check.pop("event_match")
        c["packet"]["respondents"] = [{k:r[k] for k in ("key", "subject", "industry", "source")}]
        flags = ic.inspect(**c)
        self.assertIn("response_only", flags)
        self.assertFalse({"reviewable", "linked"} & flags)

    def test_survey_cannot_turn_repeat_submission_into_more_evidence(self):
        for same_field in ("invitation", "answer_id"):
            c, r, check = survey()
            self.assertIn("reviewable", ic.inspect(**c))
            other = dict(r, key="extra", at="2025-10-04T10:04:40+08:00",
                         available_at="2025-10-04T10:05:00+08:00", text="另一次提交的内容")
            c["packet"]["rows"].append(other)
            extra = dict(check, invitation="inv-two", answer_id="form-two")
            extra[same_field] = check[same_field]
            c["checks"]["extra"] = extra
            flags = ic.inspect(**c)
            self.assertIn("multiple_submissions", flags)
            self.assertNotIn("reviewable", flags)
            del c["checks"]["extra"]
            self.assertNotIn("reviewable", ic.inspect(**c))

    def test_nontext_and_lost_precision_are_never_accepted(self):
        for k, v in (("open_text", False), ("answer_id", 12), ("invitation", "7E-17"),
                     ("answer_id", "1.1E+17"), ("invitation", "")):
            c, r, check = survey()
            check[k] = v
            self.assertNotIn("reviewable", ic.inspect(**c))
        c = example()
        c["packet"]["rows"][-1]["at"] = "2025-10-04T10:00+08:00"
        with self.assertRaises(au.InputError):
            ic.inspect(**c)

    def test_hidden_or_not_available_material_does_not_touch_the_count(self):
        c = example()
        out = ic.summarize([c])
        c["packet"]["rows"].extend([{"at":c["before"], "key":"x", "text":"hidden"},
                                    dict(c["packet"]["rows"][-1], key="y", text="迟到的记录",
                                         available_at=c["before"])])
        c["checks"].update(x={"bogus":True}, y={"bad":True})
        self.assertEqual(out, ic.summarize([c]))

    def test_conflicting_time_and_same_person_windows(self):
        c = example()
        other = deepcopy(c)
        other["before"] = "2026-01-05T18:00:00+08:00"
        r = other["packet"]["rows"][-1]
        other["packet"]["rows"].append(dict(r, key="other", text="同一时间的另一条不同说法"))
        other["checks"]["other"] = other["checks"][r["key"]]
        signals = ic.inspect(**other)
        self.assertIn("ambiguous_time", signals)
        self.assertNotIn("reviewable", signals)
        res = ic.summarize([c, other])
        self.assertEqual(res["criteria"]["new_wording"], {"windows":2, "people":1})
        self.assertEqual(res["criteria"]["reviewable"], {"windows":1, "people":1})
        other["before"] = "2025-12-31T16:00:00Z"
        with self.assertRaises(au.InputError):
            ic.summarize([c, other])

    def test_refuses_conflicting_owner_across_visible_windows(self):
        c = example()
        other = deepcopy(c)
        other["subject"] = other["archive"]["buyer_id"] = other["packet"]["subject"] = "another"
        for row in other["packet"]["orders"] + other["packet"]["rows"]:
            row["subject"] = "another"
        self.assertIn("reviewable", ic.inspect(**other))
        with self.assertRaises(au.InputError):
            ic.summarize([c, other])

    def test_transcript_needs_original_verified_utterance_time_and_user(self):
        c, t = transcript()
        self.assertIn("reviewable", ic.inspect(**c))
        for field, value in (("verified", False), ("question", "不同的问题"),
                             ("end", c["before"]), ("end", "2025-10-04T10:00:30+08:00")):
            saved = t[field]
            t[field] = value
            if field == "end" and value != c["before"]:
                self.assertIn("reviewable", ic.inspect(**c))
            else:
                self.assertNotIn("reviewable", ic.inspect(**c))
            t[field] = saved
        t["turns"][1]["at"] = "2025-10-04T10:00:01+08:00"
        self.assertIn("ambiguous_turn", ic.inspect(**c))

    def test_short_answer_cannot_float_between_turns(self):
        for mode in ("duplicate", "late", "intervening", "tied", "reordered", "wrong_role"):
            c, t = transcript()
            v = t["turns"]
            if mode == "duplicate":
                v.append(dict(v[1], at="2025-10-04T10:00:15+08:00"))
            elif mode == "late":
                v.append(dict(v[1], at="2025-10-04T10:01:01+08:00", text="再见"))
            elif mode == "intervening":
                v.insert(1, dict(v[0], at="2025-10-04T09:59:50+08:00", text="另一件事呢？"))
            elif mode == "tied":
                v[0]["at"] = v[1]["at"]
            elif mode == "reordered":
                v.reverse()
            else:
                v[1]["speaker"] = "interviewer"
            self.assertNotIn("reviewable", ic.inspect(**c))
            self.assertIn("ambiguous_turn", ic.inspect(**c))

    def test_manifest_and_cli_expose_only_aggregate_counts(self):
        c = example()
        c.pop("archive")
        with TemporaryDirectory() as folder:
            f = Path(folder) / "batch.json"
            f.write_text(json.dumps(dict(format=ic.FORMAT, cases=[c])))
            args = ["--manifest", str(f), "--profiles-dir", str(ic.DEMO/"profiles")]
            buf = StringIO()
            with redirect_stdout(buf):
                ic.main(args)
            self.assertEqual(json.loads(buf.getvalue())["criteria"]["reviewable"]["people"], 1)
            c["holdout"] = "silent-bogus-input"
            f.write_text(json.dumps(dict(format=ic.FORMAT, cases=[c])))
            err = StringIO()
            with redirect_stderr(err), self.assertRaises(SystemExit):
                ic.main(args)
            self.assertNotIn("silent-bogus-input", err.getvalue())
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                ic.main(["--manifest", str(f)])
