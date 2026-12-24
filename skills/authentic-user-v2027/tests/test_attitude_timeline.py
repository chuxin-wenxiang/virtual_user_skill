"""Public fixtures. No profile outside the examples directory and no network."""
from contextlib import redirect_stdout
import copy
import io
from itertools import product
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import attitude_baseline as ab
import attitude_timeline as tl
import authentic_user as au
import frequency
import interview_brief as ib


def source(series):
    surveys=[]
    for i,group in enumerate(series,1):
        for k,score in enumerate(group):
            surveys.append(dict(date=f'2025-01-{i:02}',industry='rental',score=score,tags=['NOT_FOR_DISPLAY'+str(k)]))
    return {'synthetic':True, 'L2_attitude':{'nps_history':surveys,'verbatims':[]}}


def summary(archive, since=None):
    return tl.timeline(archive,'rental','2025-01-10',since)


def both(series):
    data=source(series)
    evidence=[dict(r,id=f'E{i:03d}') for i,r in enumerate(au.records_from(data),1)]
    card=ab.card(evidence,'rental')
    original=copy.deepcopy(card)
    recent=ab.recent_change(card,evidence)
    assert card==original
    return summary(data),recent


class Timeline(unittest.TestCase):
    def test_same_category_zero_conflict_in_one_category_missing_and_recovery(self):
        report=summary(source([[0],[6],[7],[8],[8],[9,10],[None],[10],[0]]))
        self.assertEqual(report['states'],dict(known=7, conflict=1, missing=1))
        self.assertEqual(report['adjoining'],dict(up=1,down=1,within_category=2,same_score=1,unresolved=3))
        self.assertEqual(report['returns'],0)
        self.assertEqual(report['survey_times'][0]['scores'],[0])
        self.assertEqual(report['survey_times'][5]['direction'],'unknown')
        self.assertIn('缺分或冲突',tl.markdown(report))

    def test_timezone_dedup_and_no_merge_across_kind_or_day(self):
        a=source([[0,0,None],[9],[1]])
        surveys=a['L2_attitude']['nps_history']
        surveys[1]['date']='2024-12-31T16:00:00Z'
        surveys[3]['date']='2025-01-01T00:00:25+08:00'
        surveys.extend([surveys[0],dict(surveys[0],industry='airplane',score=5),
                        dict(surveys[0],date='2025-01-10',score=7)])
        a['L2_attitude']['verbatims']=[dict(surveys[0],score=8,text='NEVER_ECHO_THIS')]
        before=copy.deepcopy(a)
        v=summary(a,'2024-12-31T16:00:00Z')
        self.assertEqual(a,before)
        self.assertEqual(v['survey_rows'],5)
        self.assertEqual(v['timestamps'],3)
        first=v['survey_times'][0]
        self.assertEqual((first['survey_rows'],first['unscored_rows'],first['scores']),(3,1,[0]))
        self.assertEqual(v['feedback_excluded'],dict(records=1,with_attached_score=1))
        self.assertEqual(v['survey_times'][1]['interval_seconds'],25)
        self.assertEqual(v['returns'],1)
        self.assertEqual(v['probe'],'return')
        self.assertIn('不足 1 分钟',tl.markdown(v))
        for token in ('NEVER_ECHO_THIS','NOT_FOR_DISPLAY','buyer_id','2024-12-31'):
            self.assertNotIn(token,tl.markdown(v)+json.dumps(v))
        self.assertEqual(summary(a,'2025-01-02')['timestamps'],1)

    def test_all_short_sequences_agree_between_interview_and_full_window(self):
        for series in product(([None],[0],[6],[7],[9],[9,10],[1,1],[8,None]),repeat=3):
            full,rec=both(series)
            a=full['adjoining']
            self.assertEqual(rec['comparable_changes'],a['up']+a['down'])
            self.assertEqual(rec['unscored_timestamps'],full['states']['missing'])
            self.assertEqual(rec['returned_to_prior_category'] is True,full['returns']==1)
            self.assertIsNone(rec['observed_attitude_change'])
            latest=full['survey_times'][-1]
            if latest['change']=='unresolved':
                self.assertIn(rec['state'],('missing','conflict'))
                self.assertIsNone(rec['score_delta'])
                self.assertTrue(all(p['source_refs'] for p in rec['points']))
            elif latest['change'] in ('up','down'):
                self.assertEqual(rec['state'],'category_change')
                self.assertEqual(rec['score_delta']>0,latest['change']=='up')
            else:
                self.assertEqual(rec['state'],latest['change'])

    def test_first_and_last_missing_stay_unavailable(self):
        for series in ([],[[None]],[[5],[None]],[[7,8],[10]]):
            full,rec=both(series)
            self.assertFalse(full['returns'])
            self.assertIsNone(rec['returned_to_prior_category'])
            self.assertIsNone(rec['elapsed_seconds'])
            notes=ib.change_notes({'visible_change':rec,'comparison':'abstained'},lambda refs:'')
            self.assertTrue(notes)
            self.assertNotIn('升档',notes[0])
        self.assertEqual(summary(source([]))['probe'],'empty')

    def test_invalid_boundaries_fail(self):
        with self.assertRaises(au.InputError):
            summary(source([[1]]),'2025-01-10')
        with self.assertRaises(au.InputError):
            tl.timeline({},None,'2025-01-01')

    def test_survey_conflict_not_resolved_by_feedback(self):
        a=source([[8],[10,9]])
        a['L2_attitude']['verbatims']=[dict(industry='rental',date='2025-01-02',score=9,text='合成反馈')]
        v=summary(a)
        self.assertEqual(v['probe'],'conflict')
        self.assertEqual(v['adjoining']['unresolved'],1)
        self.assertEqual(v['feedback_excluded']['records'],1)

    def test_full_history_has_no_interview_record_limit(self):
        a=source([])
        a['L2_attitude']['nps_history']=[
            dict(date=f'2025-01-01T00:00:{i:02}',industry='rental',score=0 if i%2 else 10,tags=[])
            for i in range(50)]
        v=summary(a)
        self.assertEqual((v['timestamps'],v['returns']),(50,48))
        self.assertEqual(v['adjoining']['down'],25)

    def test_demo_is_local_and_check_detects_changes(self):
        with TemporaryDirectory() as tmp,patch('socket.socket',side_effect=AssertionError('no network')), \
                patch('authentic_user.resolve_root',side_effect=AssertionError('local example only')):
            dest=Path(tmp)/'report'
            stream=io.StringIO()
            with redirect_stdout(stream):
                self.assertEqual(tl.main(['demo','--dir',str(dest)]),0)
            self.assertEqual(json.loads(stream.getvalue())['model_calls'],0)
            args=(dest,ROOT/'examples/profiles','demo-rich','domestic_hotel','2026-01-01')
            self.assertEqual(tl.run('verify',*args)['read'],'timeline.md')
            with self.assertRaises(au.InputError):
                tl.run('build',*args)
            with self.assertRaises(au.InputError):
                tl.run('verify',*args,since='2025-05-10')
            for f in dest.iterdir():
                data=f.read_bytes()
                f.write_bytes(b'{}')
                with self.assertRaises(au.InputError):
                    tl.run('verify',*args)
                f.write_bytes(data)
            linked=Path(tmp)/'link'
            linked.symlink_to(dest,target_is_directory=True)
            with self.assertRaises(au.InputError):
                tl.run('verify',linked,*args[1:])

    def test_frequency_report_from_21_is_still_verifiable(self):
        with TemporaryDirectory() as tmp:
            args=(Path(tmp)/'count',ROOT/'examples/profiles','demo-rich','domestic_hotel','2026-01-01')
            with patch.object(au,'VERSION','2027.0.0-alpha.21'):
                frequency.run('count',*args)
            self.assertEqual(frequency.run('verify',*args)['status'],'verified')


if __name__=='__main__':
    unittest.main()
