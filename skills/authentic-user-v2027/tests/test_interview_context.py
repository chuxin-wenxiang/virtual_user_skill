"""Synthetic offline checks. No live archives, model client or evaluator."""
from copy import deepcopy
from itertools import product
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
import attitude_timeline as tl
import authentic_user as au
import decision_protocol as dp
import decision_review as dr
import focus_prompt as fp
import interview as it
import interview_context as ic
import interview_repeat as ir
import test_decision_protocol as fixture
import validation_workflow as vw

EXAMPLES = ROOT/"examples"
PROFILES = EXAMPLES/"profiles"


def demo():
    return au.prepare(PROFILES, "demo-rich", "下一次酒店评价可能落在哪一档？",
                      cutoff="2026-01-01", industry="domestic_hotel")


def materials(bundle, reason=dp.PERSISTENCE, refs=None, direction="promoter"):
    refs = refs or ["F014"]
    wire = dict(dp.empty(), prediction=dict(direction=direction, reason=reason, confidence="low", source_refs=refs))
    original = dict(bundle_sha256=bundle["bundle_sha256"], answer_mode="simulation", wire_answer=wire)
    checked = it.candidate(bundle, "attitude", original)["answer.checked.json"]
    task = dr.task(bundle["evidence"], wire, "individual_memory", "domestic_hotel", personal=True)
    parts = []
    for clause in task["atom_bindings"][0]["clauses"]:
        i = clause["clause_index"]
        fact = i == 1
        parts.append(dict(clause_index=i, role="historical_claim" if fact else "future_consequence",
                          premise="grounded", scope="within_source",
                          inference="faithful_summary" if fact else "bounded_hypothesis", source_refs=refs,
                          issue="none", problem_span="", reason="仅用于合成流程检查。"))
    review = dict(review_version=4, evidence_sha256=vw.digest(bundle["evidence"]),
                  wire_sha256=vw.digest(wire), items=[dict(atom_index=0, clauses=parts)])
    return original, checked, review


def rendered(bundle, *args, **kw):
    source = materials(bundle, *args, **kw)
    return it.delivered(bundle, "attitude", *source)


class CitationWarnings(unittest.TestCase):
    def test_counts_are_unique_timestamps(self):
        stamps = {0: {9}, 1: {9}, 2: {9}, 3: {10}}
        for token in ["六个不同的调查时点", "八次调查", "８ 个独立调查时点", "十五次同业问卷",
                      "二十一个调查时点", "31个调查时点"]:
            with self.subTest(token=token):
                self.assertIn("insufficient_timestamps", ic.scope_flags(token, stamps, 8))
        for token in ["四个调查时点均为高分", "两次调查", "有8分", "六条原话", "评分为10分"]:
            self.assertNotIn("insufficient_timestamps", ic.scope_flags(token, stamps, 8))
        for word, n in (("两", 2), ("十", 10), ("十二", 12), ("二十", 20), ("九十九", 99)):
            self.assertEqual(ic.number(word), n)

    def test_even_split_does_not_mean_a_majority(self):
        grades = [{9}, {10}, {7}, {0}]
        for size in range(1, 5):
            for turn in product(grades, repeat=size):
                expected = sum(next(iter(t)) >= 9 for t in turn) * 2 <= size
                for name in ("9–10 分占多数", "推荐过半", "promoter 类占多数"):
                    flags = ic.scope_flags(name, dict(enumerate(turn)), 7)
                    self.assertEqual("no_majority_in_citations" in flags, expected)
        self.assertIn("unknown_majority", ic.scope_flags("不推荐占多数", {}))
        self.assertIn("unknown_majority", ic.scope_flags("7–8 分过半", {1:{7,8}}))
        self.assertEqual(ic.scope_flags("0–6 分过半", {1:{0}, 2:{6}, 3:{9}}), [])

    def test_range_checks_do_not_promote_selected_records_to_all_records(self):
        for n, cut in ((2,True), (3,False), (None,False)):
            self.assertIn("incomplete_range", ic.scope_flags("调查评分均为高分", {1:{9}, 2:{9}}, n, truncated=cut))
        self.assertFalse(ic.scope_flags("调查评分均为高分", {1:{9},2:{9}}, 2))
        self.assertFalse(ic.scope_flags("所列调查评分均为高分", {1:{9}}, 2))

    def test_no_target_assertions(self):
        for phrase in ("留出的同业反馈给出十分", "留出调查评分均为零", "待预测反馈对应的调查",
                       "留出反馈时点附近的分数", "隐藏反馈已经表达不满"):
            self.assertIn("unknown_target", ic.scope_flags(phrase, {}))
        for phrase in ("仅估计留出的同业评价", "留出反馈的内容未知", "无法确认留出调查是否对应",
                       "后续态度不明", "留出反馈可能会给出十分", "为下一次体验留出更多时间"):
            self.assertNotIn("unknown_target", ic.scope_flags(phrase, {}))

    def test_mixed_and_qualified_claims(self):
        stamps = {1:{10}, 2:{9}, 3:{7}}
        self.assertIn("insufficient_timestamps", ic.scope_flags("六次评分均为高分",stamps,6))
        for text in ["第六次调查", "六条反馈的评分", "六个评分标准", "反馈所附的六次评分",
                     "多次同业调查均为高分", "部分问卷都是9分", "无法确认不推荐过半",
                     "留出反馈和调查的对应关系未能确认", "留出调查未给出评分", "19–10 分过半"]:
            with self.subTest(text=text):
                self.assertFalse(ic.scope_flags(text,stamps,6))
        self.assertEqual(ic.scope_flags("推荐占多数且观望过半",stamps,3), ["no_majority_in_citations"])

    def test_alpha27_per_clause_no_borrowing_or_regrading(self):
        b = demo()
        b["skill_version"] = "2027.0.0-alpha.27"
        b["bundle_sha256"] = au.bundle_digest(b)
        a, c, r = materials(b, "三次调查均为高分。另有记录。", ["F002", "F008", "F014"])
        r["items"][0]["clauses"][1]["source_refs"] = ["F014"]
        original = deepcopy((a,c,r))
        out = it.delivered(b, "attitude", a, c, r)
        audit = out["review-audit.json"]
        self.assertEqual(audit["review_decision_counts"]["kept"], 1)
        self.assertEqual(audit["interview_context"]["components"][0]["warnings"],
                         [{"clause":1, "cited_survey_times":1, "checks":["insufficient_timestamps"]}])
        self.assertIn("先核对引用范围", out["interview.md"])
        self.assertEqual(out["answer.final.json"]["wire_answer"], a["wire_answer"])
        self.assertEqual(original, (a,c,r))

    def test_new_review_returns_only_the_incomplete_claim_and_retains_the_audit(self):
        b = demo()
        a, c, r = materials(b, "三次调查均为高分。另有记录。", ["F002", "F008", "F014"])
        r["items"][0]["clauses"][1]["source_refs"] = ["F014"]
        original = deepcopy((a,c,r))
        out = it.delivered(b, "attitude", a, c, r)
        self.assertEqual(original, (a,c,r))
        audit = out["review-audit.json"]
        self.assertEqual(audit["review_decision_counts"]["review_pending"], 1)
        self.assertEqual(audit["review_decision_counts"]["semantic_withdrawal"], 0)
        self.assertTrue(audit["component_decisions"][0]["semantic_supported"])
        self.assertNotIn("三次调查均为高分",out["interview.md"])
        self.assertIn("核对概括次数和独立评分时点数",out["interview.md"])
        self.assertIsNone(out["answer.final.json"]["wire_answer"]["prediction"])
        self.assertFalse(audit["reviewed_sources"])

    def test_verbatim_score_is_not_a_survey_score(self):
        out = rendered(demo(), "两次调查为9分。", ["F014","F017"])
        self.assertEqual(out["review-audit.json"]["review_decision_counts"]["review_pending"],1)
        b = demo()
        b["skill_version"] = "2027.0.0-alpha.27"
        b["bundle_sha256"] = au.bundle_digest(b)
        out = rendered(b, "两次调查为9分。", ["F014","F017"])
        notes = out["review-audit.json"]["interview_context"]["components"][0]["warnings"]
        self.assertEqual(notes[0]["cited_survey_times"], 1)

    def test_duplicate_time_does_not_inflate_count(self):
        e = fixture.history()
        e.append(dict(e[2], id="E005"))
        refs = [fixture.ref(e,key,"score") for key in ("E003","E005")]
        wire = dict(dp.empty(), prediction=dict(direction="promoter", confidence="low", reason="两次调查。", source_refs=refs))
        _, audit = dr.assess(e,wire,fixture.assessment(e,wire),"individual_memory","rental",personal=True)
        b = dict(evidence=e, capability={"level":"individual_memory"}, industry_filter="rental",
                 selection={"visible_records_available":len(e)})
        context = ic.context(b, wire, audit["reviewed_sources"])
        self.assertEqual(context["components"][0]["warnings"][0]["cited_survey_times"], 1)

    def test_unchosen_fields_cannot_bypass_review(self):
        b = demo()
        a, c, r = materials(b)
        delivered = it.delivered(b, "attitude", a, c, r)
        links = delivered["review-audit.json"]["reviewed_sources"]
        links[0]["clauses"][0]["source_refs"] = ["F016"]
        links[0]["reviewed_refs"].append("F016")
        with self.assertRaises(dp.ProtocolError):
            ic.context(b, a["wire_answer"], links)


class InterviewTests(unittest.TestCase):
    def test_earlier_same_later_and_ambiguous_origins(self):
        reference = au.date_value("2025-03-03T10:00:00+08:00")
        times = [au.date_value(s) for s in ("2025-03-03T01:59:59Z", "2025-03-03T02:00:00Z",
                                            "2025-03-03T10:00:01+08:00")]
        self.assertEqual(ic.time_counts(reference, times+[None]), dict(earlier=1,same=1,later=1,unresolved=1))
        self.assertEqual(ic.time_counts(None, times)["unresolved"], 3)

    def test_same_moment_is_not_a_later_statement(self):
        out = rendered(demo(), "估计仍需确认。", ["F014", "F016"], "passive")
        data = out["review-audit.json"]["interview_context"]
        self.assertEqual(data["estimate"]["cited_by_estimate"], dict(earlier=0,same=1,later=0,unresolved=0))
        self.assertTrue(data["estimate"]["includes_origin"])
        self.assertEqual(data["estimate"]["cited_text_timing"], {"F016":"same"})
        self.assertIn("同一时点的原话见〔F016〕",out["interview.md"])
        self.assertFalse(data["explicit_opinion_change_verified"])
        self.assertIn("缺少起点或更晚的引用", out["interview.md"])
        self.assertIn("同时点记录不能说明后来改口", out["interview.md"])

    def test_visible_later_is_not_always_a_citation(self):
        e = fixture.history()
        early = fixture.ref(e, "E002", "text")
        last = fixture.ref(e, "E003", "score")
        later = fixture.ref(e, "E004", "text")
        wire = dict(dp.empty(), prediction=dict(direction="promoter", reason="仅估计。", source_refs=[early,last,later],
                                                confidence="low"))
        b = dict(evidence=e, selection=dict(visible_records_available=len(e)), industry_filter="rental",
                 capability={"level":"individual_memory"})
        for included in (False, True):
            r = fixture.assessment(e,wire)
            r["items"][0]["clauses"][0]["source_refs"] = [last,later if included else early]
            _, info = dr.assess(e,wire,r,"individual_memory","rental",personal=True)
            ctx = ic.context(b,wire,info["reviewed_sources"])
            self.assertEqual(ctx["visible_feedback"]["later"], 1)
            self.assertEqual(ctx["estimate"]["cited_by_estimate"]["later"], int(included))
            self.assertFalse(ctx["explicit_opinion_change_verified"])
            self.assertIn("核对说话人" if included else "不能自动补作", "".join(ic.time_notes(ctx)))
            keys = ctx["estimate"]["cited_text_timing"]
            self.assertEqual(keys, {later:"later"} if included else {early:"earlier"})
            self.assertEqual("不能用分数代填" in "".join(ic.time_notes(ctx)), included)
            b2 = deepcopy(b)
            b2["selection"].update(context_audit={"latest_survey_context":{"status":"budget_excluded"}})
            ctx = ic.context(b2,wire,info["reviewed_sources"])
            self.assertEqual(ctx["reference_status"], "latest_excluded")
            self.assertEqual(ctx["visible_feedback"]["unresolved"], 2)

    def test_time_notes_only_point_to_first_clause_citations(self):
        b = demo()
        a,c,r = materials(b, "个人想法可能不同。",["F014", "F016", "F004"])
        r["items"][0]["clauses"][0]["source_refs"] = ["F014", "F004"]
        r["items"][0]["clauses"][1]["source_refs"] = ["F016"]
        out = it.delivered(b,"attitude",a,c,r)
        data = out["review-audit.json"]["interview_context"]["estimate"]
        self.assertEqual(data["cited_text_timing"], {"F004":"earlier"})
        detail = out["interview.md"].split("## 有没有更晚的本人表态")[1].split("##")[0]
        self.assertNotIn("F016",detail)
        self.assertIn("F004",detail)

    def test_no_self_claim_without_checked_text(self):
        b = demo()
        out = rendered(b)
        context = out["review-audit.json"]["interview_context"]
        self.assertEqual(context["visible_feedback"], dict(earlier=2,same=1,later=0,unresolved=0))
        self.assertFalse(sum(context["estimate"]["cited_by_estimate"].values()))
        self.assertIn("沿用最近", out["interview.md"])
        self.assertNotIn("F016", out["interview.md"])
        self.assertEqual(out["interview.md"], (EXAMPLES/"attitude-demo.md").read_text())

    def test_priority_quotes_move_together_and_render_once(self):
        b = au.prepare(PROFILES, "demo-rich", "酒店退改和价格透明，你更在意什么？",
                       cutoff="2026-01-01", industry="domestic_hotel")
        a = au.read_object(EXAMPLES/"answer-decision-demo.json")
        r = au.read_object(EXAMPLES/"review-decision-demo.txt")
        c = it.candidate(b,"priority",a)["answer.checked.json"]
        out = it.delivered(b, "priority", a, c, r)
        body = out["interview.md"]
        self.assertIn("历史原话 〔F004〕", body.split("## 条件反应")[0])
        self.assertEqual(body.count("付款时才冒出来的费用"),1)
        self.assertIn("所引原话见上文 〔F016〕", body)
        self.assertNotIn("有没有更晚的本人表态",body)
        r["items"][0]["clauses"][0]["source_refs"] = ["F016"]
        body = it.delivered(b, "priority", a, c, r)["interview.md"]
        self.assertNotIn("F004", body)
        self.assertNotIn("才发现有限制", body)

    def test_same_score_tag_different_constraints_and_speaker(self):
        """Hand-authored answers and speaker checks exercise binding, not model quality."""
        cases = (("能否当天改日期","当天能否改期"),("改日期会收多少手续费","改期手续费多少"))
        results = {}
        with TemporaryDirectory() as tmp:
            for n, (detail, focus) in enumerate(cases):
                for speaker in ("self","other","unclear"):
                    who = {"self":"我本人","other":"同行的朋友","unclear":"有人"}[speaker]
                    profile = au.read_object(PROFILES/"archives_v2027/demo-rich.json")
                    person = profile["buyer_id"] = "demo-case-"+str(n)+"-"+speaker
                    quote = "合成情况，"+who+"订房前想知道"+detail+"。"
                    profile["L2_attitude"]["verbatims"][2]["text"] = quote
                    vw.save(Path(tmp)/"archives_v2027"/(person+".json"),profile)
                    b = au.prepare(Path(tmp),person,"下一次订房时会关注什么？",
                                   industry="domestic_hotel",cutoff="2026-01-01")
                    item = dict(text="我可能会先了解"+focus+"。",source_refs=["F016"],confidence="low")
                    w = dict(dp.empty(),hypotheses=[item])
                    a = dict(bundle_sha256=b["bundle_sha256"],answer_mode="simulation",wire_answer=w)
                    c = it.candidate(b,"priority",a)["answer.checked.json"]
                    check = au.read_object(EXAMPLES/"review-decision-demo.txt")["items"][0]
                    check["clauses"][0].update(source_refs=["F016"],reason="合成的对象分支测试。")
                    check["personal_check"]["speaker"] = speaker
                    check["detail_check"]["links"][0].update(source_span=detail,answer_span=focus)
                    r = dict(review_version=4,evidence_sha256=vw.digest(b["evidence"]),
                             wire_sha256=vw.digest(w),items=[check])
                    result = it.delivered(b,"priority",a,c,r)
                    body = result["interview.md"]
                    self.assertNotIn(cases[1-n][0],body)
                    self.assertNotIn("HIDDEN_DEMO",body)
                    self.assertEqual(item["text"] in body,speaker=="self")
                    self.assertEqual("相似的经历" in body,speaker=="self")
                    self.assertEqual("仅供核实的线索" in body,speaker!="self")
                    self.assertEqual(body.count(quote),1)
                    if speaker=="self":
                        results[n]=(b,a,c,r)
            one,other = results.values()
            self.assertNotEqual(one[0]["bundle_sha256"],other[0]["bundle_sha256"])
            with self.assertRaises((dp.ProtocolError,au.InputError)):
                it.candidate(other[0],"priority",one[1])
            with self.assertRaises((dp.ProtocolError,au.InputError)):
                it.delivered(other[0],"priority",other[1],other[2],one[3])

    def test_shared_source_probe_rejects_double_counting(self):
        p = dict(kind="topic_hypothesis",support="quote_linked",reviewed_text_refs=["F004","F016"])
        q = dict(p,reviewed_text_refs=["F016"])
        self.assertIn("共用原话",ic.priority_probe([p,q]))
        self.assertIn("实际比较",ic.priority_probe([p,dict(q,reviewed_text_refs=["F010"])]))
        self.assertIn("相似的经历",ic.priority_probe([p,dict(q,support="lead_only")]))
        self.assertIsNone(ic.priority_probe([dict(q,support="lead_only")]))

    def test_report_v23_only_and_no_forecast_on_other_tasks(self):
        b = demo()
        old = dict(b,skill_version="2027.0.0-alpha.22")
        old["bundle_sha256"] = au.bundle_digest(old)
        for kind in ("experience", "priority", "attitude", "complaint"):
            p = fp.guided(b, kind)
            self.assertEqual(ic.FORECAST in p, kind == "attitude")
            self.assertEqual(ic.PRIORITY in p, kind == "priority")
            self.assertNotIn(ic.FORECAST, fp.guided(old, kind))
            self.assertNotIn(ic.PRIORITY, fp.guided(old, kind))
        self.assertEqual(dp.version_policy(old["skill_version"]), dp.POLICY)
        before = rendered(old)
        self.assertNotIn("interview_context", before["review-audit.json"])
        self.assertNotIn("有没有更晚的本人表态", before["interview.md"])

    def test_local_end_to_end_and_tamper(self):
        with TemporaryDirectory() as directory, patch("socket.socket",side_effect=AssertionError("offline")):
            b = demo()
            a, c, r = materials(b)
            first, second, merged = [Path(directory)/name for name in ("one","two","merge")]
            for path in (first, second):
                it.start(path, b, "attitude")
                vw.save(path/"answer.json", a)
                it.step(path,"review")
                vw.save(path/"review.json", r)
                it.step(path,"finish")
                self.assertEqual(it.step(path, "verify")["status"], "verified")
            ir.execute(first, second, merged)
            ir.execute(first, second, merged, verify=True)
            self.assertIn("没有更晚的原话", (merged/"comparison.md").read_text())
            file = first/"review-audit.json"
            changed = au.read_object(file)
            changed["interview_context"]["visible_feedback"]["later"] = 1
            file.write_text(json.dumps(changed))
            with self.assertRaises(au.InputError):
                it.step(first,"verify")


class FullWindow(unittest.TestCase):
    def test_no_usable_reference_or_conflicting_origin(self):
        for values in ([], [1,9], [None]):
            rows = [dict(industry="rental", date="2025-02-01", score=n, tags=["演示"]) for n in values]
            quote = dict(industry="rental", date="2025-02-02", text="合成原话不能复制到统计里")
            a = {"synthetic":True,"L2_attitude":{"nps_history":rows,"verbatims":[quote]}}
            result = tl.timeline(a, "rental", "2025-03-01")
            self.assertIsNone(result["last_scored_ref"])
            self.assertEqual(result["feedback_relative_to_last_scored"]["unresolved"],1)
            self.assertNotIn(quote["text"], tl.markdown(result)+json.dumps(result,ensure_ascii=False))

    def test_exact_dates_industry_filter_and_exclusive_cut(self):
        row = dict(industry="rental", date="2025-02-01", score=0, tags=["合成"])
        quotes = [dict(row,date="2025-02-0"+str(k),text="合成例子"+str(k)) for k in (1,2,3)]
        quotes += [quotes[1], dict(quotes[1],industry="airplane")]
        a = {"synthetic":True,"L2_attitude":{"nps_history":[row],"verbatims":quotes}}
        r = tl.timeline(a, "rental", "2025-02-03")
        self.assertEqual(r["feedback_relative_to_last_scored"], dict(earlier=0, same=1, later=1, unresolved=0))
        self.assertIn("严格晚于",tl.markdown(r))

    def test_legacy_bytes_and_scope_binding(self):
        args = PROFILES, "demo-rich", "domestic_hotel", "2026-01-01"
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"timeline"
            tl.run("build",path,*args)
            old = tl.timeline(au.load_archive(*args[:2])[0], *args[2:], legacy=True)
            self.assertNotIn("feedback_relative_to_last_scored",old)
            (path/"timeline.json").write_text(au.canonical(old)+"\n")
            (path/"timeline.md").write_text(tl.markdown(old))
            self.assertEqual(tl.run("verify",path,*args)["status"], "verified")
            (path/"timeline.md").write_text("not the old report")
            with self.assertRaises(au.InputError):
                tl.run("verify",path,*args)


if __name__ == "__main__":
    unittest.main()
