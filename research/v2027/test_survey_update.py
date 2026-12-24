"""Hand-written single-industry histories. No training or real records."""
from copy import deepcopy
from itertools import product
import json
from unittest.mock import patch
import unittest

import survey_update as su

P, M, D = "promoter", "passive", "detractor"
DAY = "2025-03-05T00:00:00+08:00"
SAME = "2025-03-04T16:00:00Z"
LATER = "2025-03-05T00:00:01+08:00"


def data():
    return [
        dict(id="E001", industry="train", date="2024-12-30", kind="survey", score=0, tags=["earlier_tag"]),
        dict(id="E002", industry="train", date="2025-01-01", kind="verbatim", score=None, text="earlier quote"),
        dict(id="E003", industry="train", date=DAY, kind="survey", score=9, tags=["latest_tag"]),
        dict(id="E004", industry="train", date=SAME, kind="verbatim", score=6, text="first new quote"),
    ]


def views(rows):
    return su.views(rows,"train","2025-04-01")


def predictions(a=P,b=P,c=P):
    return dict(earlier=a,survey=b,wording=c)


class Updates(unittest.TestCase):
    def test_restore_separate_sources_and_keep_zero(self):
        rows=data()
        original=deepcopy(rows)
        v=views(rows)
        self.assertEqual(rows,original)
        self.assertEqual(v["status"],"eligible")
        self.assertEqual((v["previous"],v["latest"],v["same_time_texts"]),(D,P,1))
        a,b,c=[v['features'][m] for m in su.METHODS]
        self.assertEqual(a["trajectory"]["latest"],0)
        self.assertNotIn("latest_tag",json.dumps(a))
        self.assertNotIn("new quote",json.dumps([a,b]))
        self.assertEqual(a['text'],b['text'])
        self.assertEqual(c['text'],"earlier quote\nfirst new quote")
        self.assertEqual(b["trajectory"]["n"],2)
        self.assertEqual(b["trajectory"]["latest"],9)
        self.assertEqual(b,dict(c,text=a['text']))

    def test_all_rows_at_same_instant_move_together(self):
        rows=data()
        rows.extend([dict(rows[2],id="E005",tags=["extra_tag"]),
                     dict(rows[-1],id="E006",text="second new quote")])
        v=views(rows)
        self.assertEqual(v["same_time_texts"],2)
        a,b,c=[v["features"][k] for k in su.METHODS]
        self.assertEqual(a['trajectory']['n'],1)
        self.assertNotIn("extra_tag",json.dumps(a))
        self.assertEqual(b['tags']['tag=extra_tag'],1)
        self.assertEqual(c['trajectory']['n'],2)
        self.assertNotIn('new quote',b['text'])
        self.assertIn('second new quote',c['text'])

    def test_reject_bad_or_future_rows_even_when_not_scored(self):
        for delta in (dict(id="E003"), dict(date="2025-04-01"), dict(date="2025-04-02"),
                      dict(date=None),dict(date="2023-04-01"),dict(industry="rental"),dict(kind="other"),
                      dict(score=True),dict(score=-1),dict(score=11),dict(text=""),dict(tags=["from feedback"])):
            rows=data()
            rows[-1].update(delta)
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                views(rows)
        rows=data()
        rows[0]['text']="feedback"
        with self.assertRaises(ValueError):
            views(rows)

    def test_unknown_without_reanchoring(self):
        self.assertEqual(views([]),{"status":"insufficient_history"})
        rows=data()
        self.assertEqual(views(rows[:2]),{"status":"insufficient_history"})
        self.assertEqual(views(rows+[dict(rows[-1],id="E005",date=LATER)]),
                         {"status":"feedback_after_last_survey"})
        self.assertEqual(views(rows+[dict(rows[2],id="E005",score=10)]),{"status":"ambiguous_score"})
        rows.insert(2,dict(rows[0],id="E006",date="2025-02-05",score=None))
        self.assertEqual(views(rows),{"status":"ambiguous_score"})

    def test_no_extra_text_preserves_the_full_vector(self):
        v=views(data()[:-1])
        self.assertEqual(v["same_time_texts"],0)
        self.assertEqual(v["features"]["survey"],v["features"]["wording"])
        with self.assertRaises(ValueError):
            su.summarize({"p":v},{"p":predictions(c=M)},{"p":D})

    def test_aggregate_does_not_publish_rows_or_drop_gaps(self):
        original={"private-name":views(data()), "other":views(data()[:1])}
        outcome={"private-name":M, "other":D}
        out=su.summarize(original,{"private-name":predictions(P,M,D)},outcome)
        self.assertNotIn("private-name",json.dumps(out))
        self.assertNotIn("new quote",json.dumps(out))
        self.assertEqual(out["planned"],2)
        self.assertEqual(out["eligibility"],dict(eligible=1,insufficient_history=1))
        self.assertEqual(out["with_text_and_recent_switch"]["people"],1)
        panel=out["all"]
        self.assertEqual(panel["methods"]["survey"]["correct_change"],1)
        self.assertEqual(panel["methods"]["earlier"]["missed_change"],1)
        self.assertEqual(panel["comparisons"]["survey_minus_earlier"]["corrected"],1)
        self.assertEqual(panel["comparisons"]["wording_minus_survey"]["lost"],1)
        self.assertEqual(panel["comparisons"]["wording_minus_earlier"]["changed_but_both_wrong"],1)
        self.assertIsNone(panel["comparisons"]["survey_minus_earlier"]["descriptive_ci95_pp"])

    def test_incomplete_or_unrecognized_comparison_is_rejected(self):
        x=views(data())
        for st,p,t in (({"a":x},{},dict(a=P)),({"a":x},{"a":predictions()},dict(b=D)),
                       (dict(a=x),dict(a=predictions(c=None)),dict(a=D)),
                       (dict(a=x),dict(a=predictions()),dict(a="unknown")),
                       (dict(a=x),dict(a=predictions(),b=predictions()),dict(a=P)),
                       (dict(a=dict(x,status="ignored")),{},dict(a=D))):
            with self.assertRaises(ValueError):
                su.summarize(st,p,t)

    def test_all_possible_class_pairs(self):
        with patch.object(su,"interval",return_value=None):
            for old,new,y in product((D,M,P),repeat=3):
                a=su.difference({"p":dict(survey=new,earlier=old,truth=y)},"survey","earlier")
                self.assertEqual(a["corrected"],old!=y and new==y)
                self.assertEqual(a["lost"],old==y and new!=y)
                self.assertEqual(a["changed_but_both_wrong"],len({new,old,y})==3)
                self.assertEqual(a["changed"]+a["both_right"]+a["same_wrong"],1)
        self.assertEqual(su.interval([0,0]),[0,0])
        self.assertEqual(su.interval([-1,-1]),[-100,-100])


if __name__=="__main__":
    unittest.main()
