"""Synthetic controls for the three independent readings. No API or historical data."""
import io
import json
import os
from contextlib import redirect_stdout
from copy import deepcopy
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
import authentic_user as au
import attitude_check as ac
import independent_history as ih


def sign(args):
    arch,sub,domain,before,packet,proof = args
    proof["visible_sha256"] = ac.fingerprint(ih.visible(packet,arch,sub,domain,au.precise_stamp(before)),before)


def unknown(card):
    return dict(card["template"], verdict="unknown",
                reason="missing_statement" if len(card["records"])<3 else "progress_only")


class Screen(unittest.TestCase):
    def setUp(self):
        self.args = list(ac.demo())
        self.archive,_,_,self.end,self.p,self.proof=self.args
        self.old,self.event,self.statement=self.p["rows"]

    def reason(self):
        return ac.evidence(*self.args)[1]

    def test_conflicting_duplicates_generic_spans_and_ticket_in_hotel(self):
        for change in (dict(order_id="other-booking"), dict(score=1)):
            case = deepcopy(self.args)
            rows = case[0]["L2_attitude"]["verbatims"]
            rows.append(dict(rows[2], **change))
            self.assertEqual(ac.evidence(*case)[1],"unverified_baseline")
        card = ac.cards(ac.evidence(*self.args)[0], self.args[2], True)["statement"]
        response = dict(card["template"], verdict="retained", reason="explicit_continuation",
                        old_span="退改", new_span=self.statement["text"])
        with self.assertRaises(au.InputError):
            ac.adjudicate(card, response)
        self.event["action"]="ticket_issued"
        self.assertEqual(self.reason(),"other_industry")

    def test_file_workflow_uses_separate_checks_and_excludes_unverified_sources(self):
        # Exercise the private file interface with a temporary, wholly synthetic fixture.
        self.archive["synthetic"]=self.p["synthetic"]=False
        with TemporaryDirectory() as temp:
            base=Path(temp)
            profiles=base/"profiles"
            archive=profiles/"archives_v2027"/"demo-rich.json"
            archive.parent.mkdir(parents=True)
            source,proof,study=base/"fixture.json",base/"checks.json",base/"out"
            au.write_new(archive,au.canonical(self.archive))
            au.write_new(source,au.canonical(self.p))
            opts=["--profiles-dir",str(profiles),"--source",str(source),"--before",self.end]
            def invoke(*args):
                stream=io.StringIO()
                with redirect_stdout(stream):
                    ac.main([*args,*opts])
                return json.loads(stream.getvalue())
            blank=invoke("fingerprint")
            self.assertEqual(blank["visible_sha256"],self.proof["visible_sha256"])
            self.assertEqual(blank["checks"],dict.fromkeys(ac.CHECKS,None))
            au.write_new(proof,au.canonical(blank))
            opts.extend(["--proof",str(proof),"--dir",str(study)])
            with self.assertRaises(SystemExit) as exit_code:
                invoke("build")
            self.assertEqual(exit_code.exception.code,2)
            self.assertFalse(study.exists())
            proof.write_text(au.canonical(self.proof))
            self.assertTrue(invoke("build")["eligible"])
            for key in ac.STAGES:
                card=au.read_object(study/key/"card.json")
                au.write_new(study/key/"reading.json",au.canonical(unknown(card)))
            result=invoke("verify")
            self.assertFalse(result["upstream_verified_by_script"])
            self.assertFalse(result["confirmed_change"])
            self.assertEqual(result["model_calls"],0)
            self.assertEqual(set(result["readings"]),set(ac.STAGES))
            (study/"event"/"reading.json").chmod(0o644)
            with self.assertRaises(au.InputError):
                ac.run("verify",study,self.args)

    def test_no_reading_without_eligible_chain(self):
        for i,state in enumerate(["missing_baseline","missing_event","missing_statement"]):
            case = deepcopy(self.args)
            case[4]["rows"].pop(i)
            self.assertEqual(ac.evidence(*case),(None,state))

    def test_independent_proofs_are_mandatory(self):
        self.assertEqual(set(self.proof["checks"]),ac.CHECKS)
        for key in ac.CHECKS:
            for missing in (0,1,None,False,"true"):
                self.proof["checks"][key]=missing
                self.assertEqual(self.reason(),"missing_checks")
            self.proof["checks"][key]=True
        self.proof["checks"]["another_flag"]=True
        self.assertEqual(self.reason(),"missing_checks")

    def test_changed_source_or_cutoff_needs_new_attestation(self):
        self.args[3]="2025-11-08T08:00:00+08:00"
        self.assertEqual(self.reason(),"source_mismatch")
        sign(self.args)
        self.assertEqual(self.reason(),"eligible")
        self.statement["text"]="我改了主意。"
        self.assertEqual(self.reason(),"source_mismatch")

    def test_no_same_second_leak_or_late_arrival(self):
        for i,key,at in ((0,"available_at",self.event["at"]), (1,"at",self.old["at"]),
                         (1,"available_at","2025-10-04T11:00:00+08:00"),
                         (2,"at",self.event["at"])):
            c=deepcopy(self.args)
            c[4]["rows"][i][key]=at
            self.assertEqual(ac.evidence(*c)[1],"clock_order")
        self.statement["available_at"]=self.end
        self.assertEqual(self.reason(),"missing_statement")

    def test_future_and_delayed_content_do_not_affect_eligibility_or_proofs(self):
        original=ac.evidence(*self.args)
        self.p["rows"].extend([dict(at=self.end,text="future"),dict(at=self.old["at"],
                                 available_at=self.end, role="operator", text="late")])
        self.p["rows"].reverse()
        self.assertEqual(ac.evidence(*self.args),original)

    def test_day_only_or_unknown_user_or_rounded_order_blocked(self):
        for key,value in (("at","2025-10-04"),("at","2025-10-04 12:13"),
                          ("subject","not-this-user"),("version","modified"),
                          ("order",2.5),("role","agent"),("source","service_agent")):
            c=deepcopy(self.args)
            c[4]["rows"][2][key]=value
            with self.assertRaises(au.InputError):ac.evidence(*c)
        self.old["key"]="12e12"
        with self.assertRaises(au.InputError):self.reason()

    def test_matching_person_and_day_alone_do_not_link_an_event(self):
        self.assertNotEqual(self.old["key"],self.event["key"])
        for change in (dict(event=None),dict(event="absent"),dict(order="demo-booking-1")):
            c=deepcopy(self.args)
            c[4]["rows"][2].update(change)
            self.assertEqual(ac.evidence(*c)[1],"unlinked_event")
        self.statement["context"]="different"
        self.assertEqual(self.reason(),"other_context")

    def test_only_recorded_actions_and_supported_quotes(self):
        self.event["action"]="vehicle_returned"
        self.assertEqual(self.reason(),"other_industry")
        self.event["action"]="check_in"
        self.statement["source"]="interview"
        self.assertEqual(self.reason(),"unsupported_source")

    def test_baseline_must_match_and_repeat_is_not_independent(self):
        self.statement["text"]=self.old["text"].replace("。"," ！")
        self.assertEqual(self.reason(),"repeated")
        self.statement["text"]="现在订房得有自助洗衣房。"
        self.old["text"]="同一天的另一条话。"
        self.assertEqual(self.reason(),"unverified_baseline")

    def test_duplicate_or_conflicting_chain_is_not_cherry_picked(self):
        self.p["rows"].append(dict(self.statement,key="other",text="这里有不同的表述。"))
        self.assertEqual(self.reason(),"ambiguous_sequence")
        self.p["rows"][-1].update(key=self.statement["key"])
        with self.assertRaises(au.InputError):self.reason()

    def test_earlier_copy_or_newer_unscreened_statement_blocks_automatic_use(self):
        earlier=self.archive["L2_attitude"]["verbatims"][0]
        self.statement["text"]=earlier["text"]
        self.assertEqual(self.reason(),"repeated")
        later=dict(earlier,date="2025-10-01T10:00:00+08:00",text="另一条话")
        earlier["text"]="较早的不同内容。"
        self.archive["L2_attitude"]["verbatims"].append(later)
        self.assertEqual(self.reason(),"ambiguous_sequence")

    def test_delayed_baseline_never_rewritten_to_survey_time(self):
        with self.assertRaises(au.InputError):ih.reconcile(*self.args[:5])
        view,state=ac.evidence(*self.args)
        self.assertEqual(state,"eligible")
        self.assertGreater(view[0]["available_at"],view[0]["at"])
        self.assertEqual(view[0]["available_at"],self.old["available_at"])
        self.archive["L2_attitude"]["verbatims"][2]["available_at"]=self.old["at"]
        self.assertEqual(self.reason(),"unverified_baseline")

    def test_separate_clocks_are_kept_out_of_the_single_clock_interview(self):
        a=self.archive["L2_attitude"]
        rec=a["verbatims"][2]
        rec["date"]=self.old["at"]
        origin=rec["origin"]=dict(channel="survey",field="direct_feedback",record_key=self.old["key"],
                                  role="self",submitted_at=self.old["at"],available_at=self.old["available_at"])
        score=a["nps_history"][2]
        score["available_at"]=self.old["available_at"]
        original=deepcopy(self.args)
        self.assertEqual(self.reason(),"eligible")
        self.assertEqual(self.args,original)
        self.assertFalse(au.survey_origin(rec,None))
        self.assertFalse(any(r.get("text")==rec["text"] for r in au.records_from(self.archive)))
        with self.assertRaises(au.InputError):ih.candidate_window(*self.args[:4])
        origin["available_at"]=self.old["at"]
        self.assertEqual(self.reason(),"unverified_baseline")
        origin["available_at"]=self.old["available_at"]
        origin["role"]="operator"
        self.assertEqual(self.reason(),"unverified_baseline")
        origin["role"]="self"
        origin["record_key"]="different"
        self.assertEqual(self.reason(),"unverified_baseline")

    def test_explicit_arrival_on_legacy_rows_never_leaks_to_earlier_interviews(self):
        a=self.archive["L2_attitude"]
        t=au.precise_stamp(self.old["at"])
        visible=lambda end: [x for x in au.records_from(self.archive,au.precise_stamp(end))
                            if au.date_value(x["date"])==t]
        for r in (a["verbatims"][2],a["nps_history"][2]):
            r["available_at"]=self.old["available_at"]
        for cutoff in ("2025-09-25T11:00:00+08:00",self.old["available_at"],self.end):
            self.assertEqual(visible(cutoff),[])
        self.assertEqual(self.reason(),"eligible")
        for r in (a["verbatims"][2],a["nps_history"][2]):
            r["available_at"]=self.old["at"]
        self.assertEqual(len(visible(self.end)),2)
        a["verbatims"][2]["available_at"]="2025-09-25"
        self.assertEqual([r["kind"]for r in visible(self.end)],["survey"])
        with self.assertRaises(au.InputError):self.reason()

    def test_declared_score_clock_after_baseline_or_out_of_range_blocks_review(self):
        score=self.archive["L2_attitude"]["nps_history"][2]
        for invalid in (self.end,"2025-09-24T10:00:00+08:00","2025-09-25"):
            score["available_at"]=invalid
            with self.assertRaises(au.InputError):self.reason()
        score["available_at"]="2025-09-26T06:00:01+08:00"
        self.assertEqual(self.reason(),"unverified_baseline")
        score["available_at"]="2025-09-26T05:59:59+08:00"
        self.assertEqual(self.reason(),"eligible")

    def test_no_aliases_or_future_content_or_digest_in_earlier_cards(self):
        data,state=ac.evidence(*self.args)
        self.assertEqual(state,"eligible")
        cards=ac.cards(data,self.args[2],True)
        self.assertEqual([len(c["records"])for c in cards.values()],[1,2,3])
        for card in cards.values():
            payload=json.dumps(card,ensure_ascii=False)
            for forbidden in ("demo-rich","demo-booking","change_notice","msg-a",self.end,self.proof["visible_sha256"]):
                self.assertNotIn(forbidden,payload)
        self.statement["text"]="我这次需要十二点后能办理。"
        sign(self.args)
        changed=ac.cards(ac.evidence(*self.args)[0],self.args[2],True)
        self.assertEqual(cards["event"],changed["event"])
        self.assertEqual(cards["history"],changed["history"])
        self.assertNotEqual(cards["statement"],changed["statement"])

    def test_attempted_early_judgment_recorded_not_discarded(self):
        c=ac.cards(ac.evidence(*self.args)[0],self.args[2],True)["event"]
        bad=dict(c["template"],verdict="changed",reason="explicit_revision")
        result=ac.adjudicate(c,bad)
        self.assertEqual(result["proposed"],"changed")
        self.assertEqual(result["state"],"premature")
        self.assertEqual(result["verdict"],"unknown")
        self.assertFalse(result["confirmed_change"])

    def test_unbound_quotes_and_inconsistent_unknown_are_not_counted(self):
        cards=ac.cards(ac.evidence(*self.args)[0],self.args[2],True)
        c=cards["statement"]
        self.assertEqual(ac.adjudicate(c,unknown(c))["verdict"],"unknown")
        for response in [dict(unknown(c),new_span="进度"),dict(unknown(c),reason="missing_statement"),
                         dict(unknown(c),verdict="retained"),unknown(cards["event"]),
                         dict(c["template"],verdict="changed",reason="explicit_revision",
                              old_span="改口",new_span=self.statement["text"])]:
            with self.assertRaises(au.InputError):ac.adjudicate(c,response)
        # An exact excerpt alone does not turn a host's view into a confirmed change.
        matched=dict(c["template"],verdict="retained",reason="explicit_continuation",
                     old_span=self.old["text"],new_span=self.statement["text"])
        output=ac.adjudicate(c,matched)
        self.assertFalse(output["confirmed_change"])
        self.assertEqual(output["state"],"candidate")
        self.assertNotIn(self.statement["text"],str(output))

    def test_demo_and_verification_are_bound_to_subject_source_and_files(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)/"study"
            with redirect_stdout(io.StringIO()):
                ac.main(["build","--demo","--dir",str(root)])
            self.assertEqual(os.stat(root).st_mode & 0o077,0)
            with self.assertRaises(au.InputError):ac.run("build",root,self.args)
            with self.assertRaises(au.InputError):ac.run("verify",root,self.args)
            for key in ac.STAGES:
                card=au.read_object(root/key/"card.json")
                au.write_new(root/key/"reading.json",au.canonical(unknown(card)))
            result=ac.run("verify",root,self.args)
            self.assertFalse(result["confirmed_change"])
            self.assertTrue(all(r["verdict"]=="unknown"for r in result["readings"].values()))
            other=deepcopy(self.args)
            other[0]["buyer_id"]=other[1]=other[4]["subject"]="other"
            for row in other[4]["orders"]+other[4]["rows"]:row["subject"]="other"
            sign(other)
            with self.assertRaises(au.InputError):ac.run("verify",root,other)
            (root/"history/card.json").write_text("{}")
            with self.assertRaises(au.InputError):ac.run("verify",root,self.args)


if __name__=="__main__":
    unittest.main()
