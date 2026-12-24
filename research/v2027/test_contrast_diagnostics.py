"""All tests use synthetic fixtures. No remote service or local production model."""
from argparse import Namespace
from copy import deepcopy
from itertools import product
import json
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest

import contrast_diagnostics as cd
import transition_metrics as tm
import evidence_trial as et
from evidence_trial import au,digest,vw


D, N, P = tm.CLASSES
PROFILES = et.ROOT/'skills/authentic-user-v2027/examples/profiles'


def toy(texts):
    return {t: (1,0) if "甲" in t else (0,1) for t in texts}


class Transitions(unittest.TestCase):
    def test_paired_exhaustive(self):
        pool=tm.CLASSES+(None,)
        for last,target,p1,p2 in product(pool,tm.CLASSES,pool,pool):
            r=tm.paired([(last,target,[p1,p2])])
            self.assertEqual(r['correct'],(p1==target)+(p2==target))
            self.assertEqual(r['unanimous_wrong'],int(p1 is not None and p1==p2!=target))
            self.assertEqual(r['changed_people'],int(last is not None and last!=target))
            self.assertEqual(r['no_last'],2 if last is None else 0)
            self.assertIsNone(r['macro_recall'])
            self.assertEqual(sum(sum(line.values()) for line in r['confusion'].values()),2)
            self.assertEqual(r['from_promoter_changed'],2 if last==P and target!=P else 0)

    def test_different_misses_and_false_alarms(self):
        rows=[(P,D,[N,D,P]),(N,N,[P,N,None]),(D,P,[None,N,P]),(None,D,[D,D,D])]
        r=tm.paired(rows)
        self.assertEqual((r['people'],r['planned'],r['changed_people']),(4,12,2))
        self.assertEqual((r['reported_change'],r['wrong_new_class'],r['correct_change']),(5,2,2))
        self.assertEqual((r['false_change'],r['absent_stable'],r['absent_changed'],r['missed_change']),(1,1,1,1))
        self.assertEqual((r['detected_up'],r['exact_up'],r['detected_down'],r['exact_down']),(2,1,2,1))
        self.assertEqual(r['alert_precision'],4/5)
        self.assertEqual(r['alert_recall'],4/6)
        self.assertEqual(r['from_promoter_detected'],2)
        self.assertEqual(r['exact_new_class_recall'],2/6)
        self.assertAlmostEqual(r['macro_recall'],mean([4/6,1/3,1/3]))

    def test_conflicted_baseline_never_counted_as_change(self):
        r=tm.paired([('unknown',P,[N,None])])
        for k in ('alert_precision','alert_recall','false_alarm_rate','exact_new_class_recall'):
            self.assertIsNone(r[k])
        self.assertEqual(tm.triage([('unknown',D,P,True,D)]),{'eligible':0,'excluded':1})

    def test_change_direction_is_distinct_from_correct_grade(self):
        r=tm.paired([(N,P,[D]),(D,P,[N])])
        self.assertEqual(r['wrong_new_class'],2)
        self.assertEqual(r['detected_up'],1)
        self.assertEqual(r['detected_down'],0)
        self.assertEqual(r['exact_up'],0)

    def test_fixed_workload_equal_ties_no_future_ranking(self):
        rows=[(P,P,P,False,P)]*4+[(P,P,P,False,D)]
        a=tm.triage(rows)
        b=tm.triage(list(reversed(rows)))
        self.assertEqual(a,b)
        self.assertEqual(a['all_flagged']['watch']['reviewed'],0)
        for x in a['at_budget'].values():
            self.assertEqual(x['reviewed'],1)
            self.assertAlmostEqual(x['found'],.2)
        choice=tm.triage([(D,P,P,True,D)]+rows)
        self.assertEqual(choice['budget'],2)
        self.assertAlmostEqual(choice['at_budget']['combination']['found'],.2)
        self.assertEqual(choice['all_flagged']['non_promoter']['from_promoter_found'],0)

    def test_bad_transition_inputs(self):
        for bad in ([],[(P,N,[])],[(D,D,[D]),(N,P,[N,D])],[(P,'unknown',[P])],[(D,N,[0])]):
            with self.assertRaises(ValueError):
                tm.paired(bad)
        with self.assertRaises(ValueError):
            tm.flags(P,D,P,1)


class Diagnostics(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.study=self.root/'trial'
        self.spec=et.sample_spec()
        self.key,self.prompts=et.build(self.spec,PROFILES,'1'*64,True)
        self.raw=et.demo_responses(self.key)
        self.saved=et.seal(self.key,self.raw)
        self.t=et.outcomes(self.key,self.spec,PROFILES,self.raw,self.saved)
        self.args=(self.key,self.raw,self.saved,self.t,self.prompts,self.spec['seed'])

    def test_synthetic_example_with_incomplete_blocks(self):
        with patch('socket.socket',side_effect=AssertionError('offline')):
            r=cd.diagnostics(*self.args,encode=toy)
        self.assertFalse(r['human_ratings'])
        self.assertTrue(r['synthetic'])
        self.assertEqual(r['blocks']['Q2']['all_three_returned'],2)
        self.assertEqual(r['blocks']['Q2']['all_three_answered'],1)
        self.assertEqual(r['blocks']['Q3']['all_three_answered'],0)
        self.assertEqual(r['topic_overlap']['topic_count'],13)
        self.assertEqual(r['Q3_similarity']['same_industry']['pairs'],0)
        self.assertIsNone(r['Q3_similarity']['same_industry_class']['paired'])
        self.assertEqual(r['Q2']['watch']['people']+r['Q2']['ordinary']['people'],1)
        self.assertIsNone(r['Q2']['all']['methods']['latest']['unanimous'])
        summary=et.summarize(self.key,self.raw,self.saved,self.t,None)
        for arm in et.ARMS:
            a=summary['Q2']['arms'][arm]
            b=r['Q2']['all']['methods'][arm]
            self.assertEqual((a['correct'],a['same_all_repeats'],a['same_but_wrong']),
                             (b['correct'],b['unanimous'],b['unanimous_wrong']))
        self.assertNotIn('Q3_similarity',cd.diagnostics(*self.args))

    def test_scope_freeze_tamper(self):
        for index in (0,1,2,3,4):
            args=deepcopy(self.args)
            tab=args[index]
            if index==0:tab['model']='bad'
            if index==1:tab['responses'].pop()
            if index==2:tab['states'].clear()
            if index==3:tab.clear()
            if index==4:tab[next(iter(tab))]+=' '
            with self.assertRaises(au.InputError):
                cd.diagnostics(*args,encode=toy)

    def test_complete_grid_is_mandatory(self):
        key=deepcopy(self.key)
        key['rows'][0].update({k:key['rows'][1][k] for k in ('person','arm','question','repeat')})
        raw=dict(self.raw,manifest_sha256=digest(key))
        with self.assertRaises(au.InputError):
            cd.dataset(key,raw,et.seal(key,raw),self.t,self.prompts)

    def test_personal_signal_and_pooled_stylistic_match_are_different(self):
        def entry(text,a,b):
            return {'target':text,'streams':{m:([[a],[b],['']] if m=='time' else [[a]]*3) for m in cd.METHODS}}
        streams={'X':entry('甲','甲','乙'),'Y':entry('乙','甲','乙')}
        vectors=cd.vectorize(streams,toy)
        peers={'X':['Y'],'Y':['X']}
        res=cd.match(vectors,[('X','Y')],peers)
        same=res['methods']['text']
        self.assertEqual((same['score'],same['swap_score'],same['both_strict_wins']),(.5,.5,0))
        self.assertIsNone(same['descriptive_ci95_pct'])
        missing=res['methods']['time']
        self.assertEqual((missing['missing_comparisons'],missing['both_observed'],missing['swap_missing']),(2,2,1))
        self.assertEqual(missing['ties_including_missing'],2)
        streams['Y']=entry('乙','乙','甲')
        res=cd.match(cd.vectorize(streams,toy),[('X','Y')],peers)
        same=res['methods']['text']
        self.assertEqual((same['score'],same['swap_score'],same['both_strict_wins']),(1,1,3))
        self.assertEqual(res['paired']['text-minus-time']['difference_pp'],50)

    def test_assignment_win_can_hide_a_tie_or_two_misses(self):
        def vector(target,attempts):
            return dict(target=target,streams={m:attempts for m in cd.METHODS})
        x,y=(1,0),(0,1)
        v={'a':vector(x,[x,y,x]),'b':vector(y,[(.5,.5),x,None])}
        peers={'a':['b'],'b':['a']}
        r=cd.match(v,[('a','b')],peers)
        t=r['methods']['text']
        self.assertEqual((t['swap_wins_without_two_winners'],t['swap_strict_wins'],t['both_strict_wins']),(1,1,0))
        self.assertEqual((t['both_strict_losses'],t['swap_missing'],t['swap_observed_ties']),(1,1,0))
        self.assertEqual(t['both_win_planned_rate'],0)
        self.assertEqual(r['both_win_paired']['text-minus-time']['tied'],1)
        for bad in ([('a','a')],[('a','b'),('b','a')],[('a','c')]):
            with self.assertRaises(au.InputError):
                cd.match(v,bad,peers)
        with self.assertRaises(au.InputError):
            cd.match(v,[],dict(a=['b'],b=[]))

    def test_seeded_pairs_exclude_odd_people_only_for_disjoint_comparison(self):
        def row(industry,y):
            return {'industry':industry,'truth':y}
        rows={'a':row('x',P),'b':row('x',P),'c':row('x',P),'d':row('x',N),'e':row('y',N)}
        pairs,peers=cd.pairing(rows,'fixed')
        self.assertEqual(len(pairs),1)
        self.assertEqual(len(peers['a']),2)
        self.assertEqual(peers['d'],[])
        self.assertEqual(cd.pairing(dict(reversed(list(rows.items()))),'fixed'),(pairs,peers))
        pairs,peers=cd.pairing(rows,'fixed',False)
        self.assertEqual(len(pairs),2)
        self.assertEqual(len({k for a,b in pairs for k in (a,b)}),4)
        self.assertEqual(len(peers['d']),3)

    def test_no_target_opened_until_separate_source_packet_verified(self):
        et.publish_inputs(self.study,(self.key,self.prompts))
        path=self.root/'spec.json'
        raw=self.root/'responses.json'
        vw.save(path,self.spec)
        vw.save(raw,self.raw)
        vw.save(self.study/'answers-seal.private.json',self.saved)
        opts=Namespace(dir=self.study,spec=path,responses=raw,profiles_dir=PROFILES,model_phases_ended=True,
                       manifest_sha256=digest(self.key),seal_sha256=digest(self.saved),encoder=None,encoder_sha256=None)
        with patch.object(et,'verify',return_value=self.key),patch.object(et,'outcomes',side_effect=AssertionError):
            with self.assertRaises(au.InputError):
                cd.run(opts)
            et.make_deck(self.study,self.key,self.raw,self.saved,None,prompts=self.prompts)
            page=et.packet_paths(self.study,True)[1]
            orig=page.read_bytes()
            page.write_bytes(orig+b'\n')
            with self.assertRaises(au.InputError):
                cd.run(opts)
            page.write_bytes(orig)
            opts.model_phases_ended=False
            with self.assertRaises(au.InputError):
                cd.run(opts)
            opts.model_phases_ended=True
        with patch.object(et,'verify',return_value=self.key):
            self.assertTrue(cd.run(opts)['synthetic'])
            self.assertTrue((self.study/'diagnostics.private.json').is_file())
            with self.assertRaises((au.InputError,FileExistsError)):
                cd.run(opts)

    def test_unusable_encoder_output_is_not_a_match(self):
        streams=cd.source_texts(cd.dataset(*self.args[:5]))
        for encode in (lambda xs:{},lambda xs:{x:[float('nan')] for x in xs},
                       lambda xs:{x:[1]*(i+1) for i,x in enumerate(xs)}):
            with self.assertRaises(au.InputError):
                cd.vectorize(streams,encode)
        with patch.object(cd.pb,'model_digest',return_value={'fake':'abc'}), \
             patch.object(cd.pb,'encoder',side_effect=AssertionError):
            with self.assertRaises(au.InputError):
                cd.offline_encoder(self.root,'0'*64)

    def test_24_person_design_and_no_raw_fields_in_aggregate(self):
        profile=self.root/'archives_v2027'
        profile.mkdir()
        people=[]
        for i in range(24):
            archive=au.load_archive(PROFILES,'demo-rich')[0]
            uid='demo-copy-'+str(i)
            archive['buyer_id']=uid
            v=archive['L2_attitude']['verbatims']
            v[0]['text']='甲' if i%2 else '乙'
            v[2]['text']='NEVER_EMIT_REAL_TEXT'+str(i)+v[0]['text']
            v[2]['score']=i%11
            vw.save(profile/(uid+'.json'),archive)
            people.append(dict(self.spec['people'][0],buyer_id=uid))
        spec=dict(self.spec,people=people)
        k,ps=et.build(spec,self.root,'a'*64,True)
        rr=et.demo_responses(k)
        seal=et.seal(k,rr)
        targets=et.outcomes(k,spec,self.root,rr,seal)
        out=cd.diagnostics(k,rr,seal,targets,ps,spec['seed'],toy)
        self.assertEqual(out['people'],24)
        self.assertEqual(out['blocks']['Q2']['blocks'],72)
        self.assertEqual(out['Q2']['all']['methods']['text']['planned'],72)
        self.assertEqual(out['Q3_similarity']['same_industry']['pairs'],12)
        self.assertEqual(len(seal['states']),432)
        self.assertNotIn('NEVER_EMIT_REAL_TEXT',json.dumps(out))
        self.assertNotIn('demo-copy-',json.dumps(out))
        self.assertNotIn('P001',json.dumps(out))


if __name__ == '__main__':
    unittest.main()
