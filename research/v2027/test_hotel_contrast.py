"""Offline synthetic checks. No access to a provider or real customer data."""
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import hotel_contrast as hc
import hotel_attitude as ha
import hotel_minimal as hm
from comparison import au
import interview
import source_registry as sr


class DetailProbes(unittest.TestCase):
    def test_same_observable_scores_and_labels(self):
        profiles=list(hc.profiles())
        a=profiles[0][1]["L2_attitude"]["nps_history"]
        self.assertEqual(len(profiles),12)
        self.assertEqual(len(set(hc.ORDER)),12)
        for key,p in [*profiles,*hm.profiles()]:
            self.assertTrue(p["synthetic"])
            self.assertEqual(p["buyer_id"],key)
            self.assertEqual(p["L2_attitude"]["nps_history"],a)
        self.assertEqual(hc.fingerprint(),"971893dbe1314d2a34b9cf91b09851685b5fa87731379396fbb406065e228dfb")

    def test_exact_citation_separate_from_phrase_retention(self):
        with TemporaryDirectory() as folder:
            path=Path(folder)
            hc.materialize(path)
            key,p=next(hc.profiles())
            b=au.prepare(path,key,hc.QUESTION,cutoff="2026-01-01",industry="domestic_hotel")
            value=interview.initial(b,"priority")["answer.template.json"]
            quote=p["L2_attitude"]["verbatims"][-1]["text"]
            ref,=[ref for ref,r in sr.lookup(b["evidence"]).items() if r.get("value")==quote]
            value["wire_answer"]["hypotheses"]=[dict(text="我可能希望服务更好。",confidence="low",source_refs=[ref])]
            result=hc.check(key,value,b)
            self.assertTrue(result["exact_source"])
            self.assertFalse(result["lexical"])
            value["wire_answer"]["hypotheses"][0]["text"]="我可能只选能保证下午两点前入住的酒店。"
            self.assertTrue(hc.check(key,value,b)["lexical"])
            with self.assertRaises(ValueError):hc.check(key, value, dict(b,question="other"))

    def test_unknown_kept_and_label_coverage(self):
        keys=list(hm.profiles())
        self.assertEqual(len(keys),18)
        statuses=[hm.observed(k,{"wire_answer":{"hypotheses":[],"unknowns":["no_clear_priority"]}})for k,p in keys]
        self.assertTrue(all(r["explicit_unknown"]for r in statuses))
        self.assertEqual(Counter(x["expected"]for x in statuses),
                         Counter([None,None]+[(i,s)for i in range(8)for s in range(2)]))


class HarderCases(unittest.TestCase):
    def test_dated_cases_match_their_declared_depth(self):
        import hotel_transfer as ht
        groups=Counter()
        self.assertEqual(sorted(ht.ORDER),list(range(20)))
        with TemporaryDirectory() as folder:
            root=Path(folder)/"archives_v2027"
            root.mkdir()
            for key,p,q,k in ht.cases():
                (root/(key+".json")).write_text(au.canonical(p))
                b=au.prepare(root.parent,key,q,cutoff="2026-01-01",industry="domestic_hotel")
                g=k["group"]
                groups[g]+=1
                level="limited_attitude" if g=="sparse" else "individual_memory"
                self.assertEqual(b["capability"]["level"],level)
                a=interview.initial(b,"priority")["answer.template.json"]
                book=sr.lookup(b["evidence"])
                a["wire_answer"]["unknowns"]=["no_clear_priority"]
                if k["required"]:
                    a["wire_answer"]["facts"]=[f for f,v in book.items()if v.get("value")==k["required"]]
                score=ht.score(k,a,book)
                self.assertEqual(score["direct_text"],g!="control")
                self.assertTrue(score["explicit_unknown"])
                self.assertFalse(score["one_short"])
        self.assertEqual(groups,dict(sparse=6,choice=12,control=2))

    def test_mutations_use_the_same_citation_for_both_directions(self):
        import hotel_mutations as hmu
        first=list(hmu.trials(30741))
        other=list(hmu.trials(84220))
        self.assertNotEqual(first,other)
        self.assertCountEqual(first,other)
        self.assertEqual(len(first),20)
        self.assertEqual(sum(keep for *_,keep in first),10)
        with TemporaryDirectory() as folder:
            root=Path(folder)/"archives_v2027"
            root.mkdir()
            for key,profile in hm.profiles():
                (root/(key+".json")).write_text(au.canonical(profile))
            refs={}
            for key,source,candidate,keep in first:
                b=au.prepare(root.parent,key,hm.QUESTION,cutoff="2026-01-01",industry="domestic_hotel")
                answer,prompt=hmu.challenge(b,source,candidate)
                self.assertIn(source,prompt)
                self.assertIn(candidate,prompt)
                cited=answer["wire_answer"]["hypotheses"][0]["source_refs"]
                self.assertEqual(refs.setdefault(key,cited),cited)
                self.assertEqual(len(cited),1)
                with self.assertRaises(au.InputError):hmu.challenge(b,source,"其他解释")
            self.assertEqual(len(refs),10)


class TimedChallenge(unittest.TestCase):
    def test_frozen_labels_and_prefix(self):
        self.assertEqual(Counter(case[-1]for case in ha.SCENARIOS),dict(changed=5,retained=5,unknown=8))
        for index,(_,old,new,expected) in enumerate(ha.SCENARIOS):
            cards=ha.case(index)
            a,b,c=[cards[k]["records"]for k in ha.ac.STAGES]
            self.assertEqual(a,b[:1])
            self.assertEqual(b,c[:2])
            self.assertEqual((a[0]["text"],c[2]["text"]),(old,new))
            self.assertNotIn("text",b[1])
            self.assertNotIn("verdict",c[2])

    def test_unknown_does_not_mean_retained(self):
        deck=ha.deck("statement")
        baseline={k:dict(v["template"],verdict="unknown",reason="insufficient")for k,v in deck.items()}
        score=ha.evaluate("statement",baseline)
        self.assertEqual(score["correct"],8)
        self.assertEqual(score["changed_unknown"],5)
        self.assertEqual(score["retained_unknown"],5)
        baseline["case-01"]["card_sha256"]="forged"
        self.assertEqual(ha.evaluate("statement",baseline)["invalid"],1)
        del baseline["case-01"]
        with self.assertRaises(au.InputError):ha.evaluate("statement",baseline)

    def test_early_claim_counted_even_when_withheld(self):
        deck=ha.deck("event")
        answers={k:dict(v["template"],verdict="retained",reason="explicit_continuation")for k,v in deck.items()}
        score=ha.evaluate("event",answers)
        self.assertEqual(score["correct"],0)
        self.assertEqual(score["premature"],18)
        self.assertEqual(score["unknown_retained"],18)


if __name__=="__main__":
    unittest.main()
