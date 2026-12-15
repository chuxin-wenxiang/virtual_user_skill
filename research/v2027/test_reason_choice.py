"""Run from research/v2027. All data are synthetic."""
import copy
import io
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
import random
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import blind_choice as bc
import comparison as data
import distinctness as dis
from comparison import au, digest, vw


def examples():
    rows, _ = bc.sample()
    other = copy.deepcopy(rows)
    for i,row in enumerate(other):
        row.update(token=digest(["example",i]),category="promoter",
                   target=f"合成反馈{i}</script><b>不执行</b>")
        row["arms"][data.ARMS[0]][0]["strict"] = False
    return rows + other


def ratings(packets, alias="r1", choice="a"):
    return [{"deck_sha256":digest(p),"origin":"synthetic_test","reviewer_alias":alias,
             "ratings":[{"id":item["id"],"rating":choice,"reason":"synthetic case"} for item in p["tasks"]]}
            for p in packets]


class Materials(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.dir = self.root/"private"
        self.rows = examples()
        self.link = digest(self.rows)
        self.info = bc.export(self.dir,self.rows,self.link,True)
        self.key, self.packs = bc.verify(self.dir,self.rows,self.link,True)

    def test_extract_first_keeps_original_order_and_ignores_forecasts(self):
        for v in [2,3]:
            self.assertEqual(data.reasons({"protocol_version":v,"inferences":[{"text":"one"},{"text":"two"}]},v),
                             ["one","two"])
        w = {"protocol_version":4,"atoms":[{"text":"x","kind":"conditional_forecast"},
              {"text":"y","kind":"topic_hypothesis"}]}
        self.assertEqual(data.reasons(w,4),["y"])
        self.assertEqual(data.reasons({"protocol_version":5,"hypotheses":[]},5),[])
        with self.assertRaises(au.InputError):
            data.reasons(w,2)

    def test_only_matching_questions_tags_and_pre_cutoff_sources(self):
        row=dict(industry="train",date="2026-05-28",kind="survey",tags=["排队"])
        tag=dict(id="E001",industry="train",kind="historical_tag_summary",tag="排队",count=1)
        message=lambda item:dict(question="what?",user_context={"evidence":[item]})
        target={"industry":"train"}
        def check(observed,labels):
            return data.check_conditions(observed,labels,target,au.date_value("2026-06-01"))
        self.assertEqual(check(message(row),message(tag)),[row])
        for change in (dict(count=2),dict(tag="wrong"),dict(count=True),dict(text="hidden")):
            with self.assertRaises(au.InputError):
                check(message(row),message(tag|change))
        for change in (dict(industry="rental"),dict(date="2026-06-01")):
            with self.assertRaises(au.InputError):
                check(message(row|change),message(tag))
        with self.assertRaises(au.InputError):
            check(message(row),message(tag)|{"question":"different"})

    def test_duplicate_rejected_odd_and_empty_counted(self):
        with self.assertRaises(au.InputError):
            data.pair(self.rows+[self.rows[0]])
        self.rows[0]["usable"] = False
        groups, n = data.pair(self.rows)
        self.assertEqual(n,dict(people=4,no_target_text=1,unpaired=1,pairs=1))
        self.assertEqual(groups,data.pair(list(reversed(self.rows)))[0])

    def test_across_industry_and_class_not_paired(self):
        self.rows[0]["industry"]="airplane"
        self.rows[2]["category"]="detractor"
        self.assertFalse(data.pair(self.rows)[0])
        with self.assertRaises(au.InputError):
            bc.build(self.rows,self.link,"1"*64,True)

    def test_eight_packets_balance_and_blinding(self):
        self.assertEqual(self.info["to_review"],16)
        self.assertEqual(self.info["packets"],8)
        self.assertEqual({p.name for p in (self.dir/"reviewer").iterdir()},{bc.filename(k) for k in self.packs})
        ids=set()
        for pack in self.packs:
            self.assertEqual({self.key["links"][r["id"]]["pair"] for r in pack["tasks"]},{0,1})
            for r in pack["tasks"]:
                self.assertEqual(set(r),{"id","reason","a","b"})
                self.assertNotIn(r["id"],ids)
                ids.add(r["id"])
                l=self.key["links"][r["id"]]
                row=data.pair(self.rows)[0][l["pair"]][l["side"]]
                self.assertEqual(r[l["correct"]],row["target"])
                self.assertEqual(r["reason"],row["arms"][l["arm"]][l["repeat"]]["reasons"][0])
            page=bc.render(pack)
            self.assertIn(r"\u003c/script>",page)
            self.assertIn("connect-src 'none'",page)
            for absent in ("</script><b>不执行",self.key["salt"],self.link,"historical_tag_baseline",
                           "individual_memory","innerHTML","fetch(","buyer_id","provider_response_id"):
                self.assertNotIn(absent,page)
        self.assertEqual(set(self.key["links"]),ids)

    def test_packet_sizes_sides_and_groups_balanced_with_irregular_omissions(self):
        rng=random.Random(42)
        for n in [1,2,3,11,17,57]:
            links={str(i):dict(pair=i//8,arm=data.ARMS[(i//2)%2],skip=rng.random()<.19)
                   for i in range(n*8)}
            bc.layout(links,"9"*64)
            active=[x for x in links.values() if not x["skip"]]
            groups=[[x for x in active if x["packet"]==i] for i in range(8)]
            arms=[[x for x in active if x["arm"]==name] for name in data.ARMS]
            for subset in [active,*arms]:
                lengths=[sum(v["packet"]==i for v in subset) for i in range(8)]
                self.assertLessEqual(max(lengths)-min(lengths),1)
            for subset in [active,*arms,*groups]:
                self.assertLessEqual(abs(sum(1 if x["correct"]=="a" else -1 for x in subset)),1)
            for group in groups:
                self.assertEqual(len(group),len(set(v["pair"] for v in group)))
            self.assertTrue(all("correct" not in v for v in links.values() if v["skip"]))

    def test_changed_salt_source_and_page_rejected(self):
        other,_=bc.build(self.rows,self.link,"9"*64,True)
        self.assertFalse(set(self.key["links"]) & set(other["links"]))
        with self.assertRaises(au.InputError):
            bc.verify(self.dir,self.rows,"different",True)
        with self.assertRaises(au.InputError):
            bc.verify(self.dir,self.rows,self.link,False)
        with self.assertRaises(au.InputError):
            bc.export(self.dir,self.rows,self.link,True)
        page=next((self.dir/"reviewer").glob("*.html"))
        page.write_text("modified")
        with self.assertRaises(au.InputError):
            bc.verify(self.dir,self.rows,self.link,True)

    def test_missing_and_unusable_positions_cannot_improve_coverage(self):
        self.rows[0]["arms"][data.ARMS[0]][0]["reasons"]=[]
        self.rows[2]["target"]=self.rows[3]["target"]
        key,packs=bc.build(self.rows,self.link,"5"*64,True)
        self.assertEqual(bc.status(key)["to_review"],7)
        choices,_=bc.validate(packs,ratings(packs,choice="unclear"))
        a=bc.evaluate(key,choices)
        self.assertEqual(a[data.ARMS[0]]["positions"],8)
        self.assertEqual(a[data.ARMS[0]]["counts"],{"same_target":4,"absent":1,"unclear":3})
        self.assertEqual(a["difference"],0)
        self.assertLess(a["difference_zero_if_missing"],0)

    def test_strict_uses_real_attempt_status_without_changing_original(self):
        mine={i:item["correct"] for i,item in self.key["links"].items()}
        result=bc.evaluate(self.key,mine,True)[data.ARMS[0]]
        self.assertEqual(result["score"],.875)
        self.assertEqual(result["zero_if_missing"],.75)
        self.assertEqual(bc.evaluate(self.key,mine)[data.ARMS[0]]["score"],1)
        wrong={i:"b" if x=="a" else "a" for i,x in mine.items()}
        self.assertEqual(bc.evaluate(self.key,wrong)[data.ARMS[0]]["counts"]["other"],8)

    def test_missing_duplicate_or_malformed_comments_and_ratings(self):
        for edit in (lambda s:s.pop(), lambda s:s.__setitem__(0,s[1]),
                     lambda s:s[0].update(origin="human_self_report"),
                     lambda s:s[0].update(reviewer_alias="."),
                     lambda s:s[0]["ratings"].pop(), lambda s:s[0]["ratings"].reverse(),
                     lambda s:s[0]["ratings"][0].update(reason=" "),
                     lambda s:s[0]["ratings"][0].update(reason="X"*601),
                     lambda s:s[0]["ratings"][0].update(rating=["a"]),
                     lambda s:s[0]["ratings"][0].update(rating="maybe")):
            s=ratings(self.packs)
            edit(s)
            with self.assertRaises(au.InputError):
                bc.validate(self.packs,s)

    def test_rater_agreement_and_single_category(self):
        a=bc.validate(self.packs,ratings(self.packs))
        b=bc.validate(self.packs,ratings(self.packs,alias="second"))
        with self.assertRaises(au.InputError):
            bc.compare(a,a)
        self.assertIsNone(bc.compare(a,b)["cohen_kappa"])
        self.assertEqual(bc.compare(a,b)["agreement"],1)
        b[0][next(iter(b[0]))]="neither"
        result=bc.compare(a,b)
        self.assertEqual(result["agreement"],15/16)
        self.assertEqual(result["cohen_kappa"],0)
        self.assertEqual(len(result["disagreement_ids"]),1)

    def test_cli_seal_and_replay_without_network(self):
        def run(*args):
            argv=["blind_choice.py",args[0],"--deck",str(self.dir),"--synthetic",*map(str,args[1:])]
            with patch.object(sys,"argv",argv), patch("socket.socket",side_effect=AssertionError("network")), \
                    patch.object(bc,"sample",return_value=(self.rows,self.link)),redirect_stdout(io.StringIO()):
                bc.main()
        for alias in ["one","two"]:
            folder=vw.new_dir(self.root/alias)
            for i,s in enumerate(ratings(self.packs,alias)):
                vw.save(folder/f"{i}.json",s)
            run("seal","--scores",folder,"--output",self.root/(alias+".json"))
        one,two=self.root/"one.json",self.root/"two.json"
        run("report","--sealed",one,"--output",self.root/"scores.json")
        run("compare","--sealed",one,"--second",two,"--output",self.root/"compare.json")
        self.assertEqual(au.read_object(self.root/"compare.json")["comparison"]["agreement"],1)
        self.assertFalse(au.read_object(self.root/"scores.json")["independent_human_verified"])
        record=au.read_object(one)
        record["sheets"][0]["ratings"][0]["rating"]="both"
        with self.assertRaises(au.InputError):
            bc.load_seal(self.key,self.packs,record)
        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
            run("report","--sealed",one,"--output",self.dir/"reviewer/public.json")

    def test_tie_handling_and_unscorable_text(self):
        self.assertEqual(dis.similarity(set(),set()),0)
        self.assertEqual(dis.preference(.5,.5000001),.5)
        self.assertEqual(dis.preference(.6,.4),1)
        self.assertEqual(dis.preference(.3,.4),0)
        self.assertTrue(data.same_target({"target":"x y"},{"target":"x\ny"}))

    def test_two_repeats_need_an_explicit_choice_and_both_can_point_elsewhere(self):
        groups = [[["own","own"],["other","other"]],
                  [["other","own"],["own","unresolved"]]]
        stats, values = data.repeated_choices(groups)
        self.assertEqual(stats["counts"],dict(both_own=1,both_other=1,changed=1,unresolved=1))
        self.assertEqual(stats["both_own_fraction"],.25)
        self.assertEqual(stats["same_explicit_choice_fraction"],.5)
        self.assertEqual(stats["pairs_all_four_same_target"],1)
        self.assertEqual(stats["pairs_all_four_own"],0)
        self.assertEqual(values,[.5,0])
        other = [[["own","own"],["own","own"]],[["unresolved"]*2,["other"]*2]]
        summary,deltas = data.paired_repeats(groups,other)
        self.assertEqual(summary["labels"]["pairs_all_four_own"],1)
        self.assertEqual(summary["pair_wins_ties_losses"],[0,1,1])
        self.assertEqual(deltas,[-.5,0])
        self.assertEqual(summary["both_own_difference"],-.25)

    def test_swapping_targets_accounts_for_a_shared_favorite(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("optional offline NumPy analysis")
        rows,_ = bc.sample()
        vec = {"same":np.array([1.,0.]), "partial":np.array([.8,.6])}
        for i,r in enumerate(rows):
            vec[r["target"]] = np.eye(2)[i]
            r["tags"],r["quotes"] = ["same"],[r["target"]]
            for arm in data.ARMS:
                for answer in r["arms"][arm]:
                    answer["reasons"] = ["partial" if i and arm==data.ARMS[0] else "same"]
        # Every explanation is closer to target 0. Only one condition distinguishes the two.
        blocks = [tuple(rows)]
        actual = dis.swap_score(blocks,vec)
        self.assertEqual(actual["memory"]["both_own"],1)
        self.assertEqual(actual["labels"]["unresolved"],1)
        history = dis.swap_score(blocks,vec,"history")
        self.assertEqual(history["average"]["difference"],.5)
        self.assertNotIn("both_own",history)
        with self.assertRaises(au.InputError):
            dis.swap_score(blocks,vec,"history",True)
        rows[1]["arms"][data.ARMS[0]][1]["strict"] = False
        strict = dis.swap_score(blocks,vec,"strict")
        self.assertEqual(strict["memory"]["unresolved"],1)
        self.assertEqual(strict["memory"]["mean_score"],.75)
        rows[0]["arms"][data.ARMS[0]][0]["reasons"] = []
        self.assertEqual(dis.swap_score(blocks,vec,"strict")["memory"]["tied_or_missing"],2)
        self.assertEqual(dis.swap_score(blocks,vec,"strict",True)["memory"]["tied_or_missing"],1)
        rows[1]["target"]=rows[0]["target"]
        self.assertEqual(dis.swap_score(blocks,vec)["memory"]["mean_score"],.5)

    def test_repeat_grid_rejects_missing_and_unknown_outcomes(self):
        for blocks in ([],[[["own"]*2]],[[["own"],["other"]*2]],
                       [[["own","a"],["other"]*2]],[[["other"]*2,["own",None]]]):
            with self.assertRaises(au.InputError):
                data.repeated_choices(blocks)
        with self.assertRaises(au.InputError):
            data.paired_repeats([],[[["own"]*2,["other"]*2]])

    def test_rating_repeats_use_own_side_not_displayed_letter(self):
        mine = {k:x["correct"] for k,x in self.key["links"].items()}
        full = bc.evaluate(self.key,mine)["repeated_choices"]
        self.assertEqual(full["memory"]["pairs_all_four_own"],2)
        self.assertEqual(full["labels"]["pairs_all_four_own"],2)
        strict = bc.evaluate(self.key,mine,True)["repeated_choices"]
        self.assertEqual(strict["memory"]["counts"]["unresolved"],2)
        self.assertEqual(strict["both_own_difference"],-.5)
        for k,x in self.key["links"].items():
            if x["arm"]==data.ARMS[1]:
                mine[k] = "both" if x["repeat"] else x["correct"]
        label = bc.evaluate(self.key,mine)["repeated_choices"]["labels"]
        self.assertEqual(label["counts"]["unresolved"],4)
        self.assertEqual(label["same_explicit_choice_fraction"],0)

    def test_repeat_scoring_detects_duplicate_slots(self):
        key = copy.deepcopy(self.key)
        identity = next(iter(key["links"].values()))
        identity["repeat"] = 1-identity["repeat"]
        with self.assertRaises(au.InputError):
            bc.evaluate(key,{k:x["correct"] for k,x in key["links"].items()})

    def test_local_vector_and_bootstrap_invariants(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("optional offline NumPy analysis")
        rows,_=bc.sample()
        vec={}
        for i,row in enumerate(rows):
            row["quotes"]=[row["target"]]
            row["tags"]=["same"]
            vec["same"]=np.array([1.,1.])
            vec[row["target"]]=vec[row["arms"][data.ARMS[0]][0]["reasons"][0]]=np.eye(2)[i]
        out=dis.score(rows,vec)
        self.assertEqual(out["panels"]["first"]["difference"],1)
        self.assertEqual(out["panels"]["history_only"]["difference"],.5)
        self.assertIsNone(out["panels"]["no_repeated_target"])
        self.assertEqual(out["rematched_range"],[1,1])
        repeat=out["repeated_choices"]
        self.assertEqual(repeat["first"]["memory"]["pairs_all_four_own"],1)
        self.assertEqual(repeat["first"]["labels"]["counts"]["both_other"],2)
        self.assertEqual(repeat["first"]["ci95"],[1,1])
        self.assertEqual(repeat["rematched_range"],[1,1])
        self.assertIsNone(repeat["no_repeated_target"])

    def test_vector_outcomes_include_ties_abstentions_and_strict_failures(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("optional offline NumPy analysis")
        rows,_=bc.sample()
        vec={}
        for i,row in enumerate(rows):
            row["quotes"]=[row["target"]]
            row["tags"]=["same"]
            vec["same"]=np.array([1.,1.])
            vec[row["target"]]=vec[row["arms"][data.ARMS[0]][0]["reasons"][0]]=np.eye(2)[i]
        rows[0]["arms"][data.ARMS[0]][1]["strict"]=False
        rows[1]["arms"][data.ARMS[0]][0]["reasons"]=["same"]
        rows[1]["arms"][data.ARMS[1]][0]["reasons"]=[]
        out=dis.score(rows,vec)["repeated_choices"]
        self.assertEqual(out["first"]["memory"]["counts"]["both_own"],1)
        self.assertEqual(out["first"]["labels"]["counts"]["unresolved"],1)
        self.assertEqual(out["strict"]["memory"]["counts"]["unresolved"],2)
        self.assertEqual(out["strict"]["memory"]["same_explicit_choice_fraction"],0)
        self.assertEqual(dis.intervals([1.,1.,1.])["sign_flip_two_sided"],.25)


if __name__=="__main__":
    unittest.main()
