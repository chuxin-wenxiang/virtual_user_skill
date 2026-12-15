#!/usr/bin/env python3
"""Frozen single-topic lexical recurrence test with a same-sector permutation control."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re

import authentic_user as au
import history_backtest as ht
import source_registry as sr

START = au.date_value('2025-01-01')
END = au.date_value('2026-10-01')
POOLS = {'core':'archives_v2027', 'extended':'archives_extended'}
METHODS = ('tags','quotes','combined','permuted')
require = ht.require


def programs():
    return {**ht.programs(), 'topic_backtest.py':ht.digest(Path(__file__).read_bytes())}


def clean(text):
    return re.sub(r'(性价比|商家服务|车辆状况|取还便捷性|补充说明|评价内容)\s*[:：]', '', text)


def raw_topics(row):
    if row['kind']=='verbatim':
        return sr.topics(clean(row['text']))
    return set().union(*(sr.topics(tag) for tag in row['tags']))


def frequency(rows):
    per_date = defaultdict(set)
    for row in rows:
        per_date[row['date']].update(raw_topics(row))
    count, last = Counter(), {}
    for date, topics in sorted(per_date.items()):
        for topic in topics:
            count[topic] += 1
            last[topic] = date
    return {'times':len(per_date), 'count':dict(count), 'latest':last}


def first_choice(*signals):
    # Compare fractions exactly. Missing streams contribute zero.
    choices = set().union(*(s['count'] for s in signals))
    if not choices:
        return None
    from fractions import Fraction
    def rank(topic):
        score = sum(Fraction(s['count'].get(topic,0), max(s['times'],1)) for s in signals)
        when = max(s['latest'].get(topic,'') for s in signals)
        return (-score, -au.date_value(when).timestamp(), topic)
    return min(choices,key=rank)


def forecast(records):
    before = [r for r in records if au.date_value(r['date']) < START]
    quotes = defaultdict(set)
    for row in before:
        if row['kind']=='verbatim':
            quotes[row['industry']].add(au.date_value(row['date']))
    eligible = [k for k,v in quotes.items() if (START-max(v)).days >= 7]
    if not eligible:
        return None
    sector = min(eligible,key=lambda k:(-len(quotes[k]),-max(quotes[k]).timestamp(),k))
    q, t = (frequency(r for r in before if r['industry']==sector and r['kind']==kind)
            for kind in ('verbatim','survey'))
    return {'sector':sector,'tag_signal':t,'quote_signal':q,'tags':first_choice(t),
            'quotes':first_choice(q),'combined':first_choice(t,q)}


def normalized(text):
    return re.sub(r'[^\w\u4e00-\u9fff]','',clean(text).lower())


def duplicate(a,b):
    a,b = normalized(a),normalized(b)
    if a==b:
        return True
    left, right = ({t[i:i+3] for i in range(len(t)-2)} for t in (a,b))
    return bool(left and right and len(left&right)/len(left|right)>=.5)


def outcome(records,sector):
    rows = [r for r in records if r['kind']=='verbatim' and r['industry']==sector]
    future = [r for r in rows if START<=au.date_value(r['date'])<END]
    if not future:
        return None
    first = min(r['date'] for r in future)
    target = [r for r in future if r['date']==first]
    history = [r for r in rows if au.date_value(r['date'])<START]
    return {'topics':sorted(set().union(*(raw_topics(r) for r in target))),
            'repeat':any(duplicate(r['text'],p['text']) for r in target for p in history)}


def permute(visible):
    sectors = defaultdict(list)
    for case, item in visible.items():
        sectors[item['sector']].append(case)
    result = {}
    for members in sectors.values():
        order = sorted(members,key=lambda k:vw_hash(['same-sector-v1',k]))
        for person, other in zip(order,order[1:]+order[:1]):
            result[person] = None if person==other else other
    return result


def vw_hash(value):
    return ht.digest(au.canonical(value).encode())


def exclusions(history, files):
    manifest = au.read_object(history/'manifest.json')
    history_cases = set()
    for phase in ht.PHASES:
        entries = ht.read_rows(history,'visible',phase,manifest['visible'][phase])
        require(history_cases.isdisjoint(entries), 'Previous cohorts overlap')
        history_cases.update(entries)
    blocked = set()
    for path in files:
        values = au.read_object(path)['ids']
        require(isinstance(values,list) and all(isinstance(k,str) and k.strip() for k in values),
                'Expected prior string ids')
        blocked.update(values)
    require(vw_hash(sorted(blocked))==manifest['excluded_sha256'], 'Prior exclusions differ')
    return history_cases | {ht.partition(k)[0] for k in blocked}


def candidates(root,pool,blocked,stats):
    folder = root/POOLS[pool]
    require(folder.is_dir(), 'Missing profile directory')
    for path in sorted(folder.glob('*.json')):
        stats['files'] += 1
        if pool=='extended' and (root/POOLS['core']/path.name).exists():
            stats['other_tier'] += 1
            continue
        case = ht.partition(path.stem)[0]
        if case in blocked:
            stats['excluded'] += 1
            continue
        yield case,path.stem


def prepare(root,directory,history,exclusion_files):
    directory.mkdir(mode=0o700,parents=True,exist_ok=False)
    (directory/'forecasts').mkdir(mode=0o700)
    blocked = exclusions(history,exclusion_files)
    manifest = {'schema':'lexical-topic-v1','programs':programs(),'first_experiment':vw_hash(au.read_object(history/'manifest.json')),
                'blocked':len(blocked),'blocked_sha256':vw_hash(sorted(blocked)), 'pools':{}}
    for pool in POOLS:
        stats = Counter()
        predictions = []
        for case, person in candidates(root,pool,blocked,stats):
            data, tier = au.load_archive(root,person)
            require(tier==pool, 'Unexpected tier')
            before = au.records_from(data,cutoff=START)
            prediction = forecast(before)
            if prediction:
                predictions.append({'case':case,'input_sha256':vw_hash(before),**prediction})
        stats['forecast_pool'] = len(predictions)
        require(len(predictions)==len({r['case'] for r in predictions}), 'Duplicate user in forecast pool')
        digest = ht.store_rows(directory,'forecasts',pool,predictions)
        manifest['pools'][pool] = {'stats':stats,'sha256':digest}
    manifest['sealed_at'] = ht.now()
    ht.save(directory/'forecast-seal.json',manifest)
    return manifest['pools']


def load_forecasts(directory,manifest):
    all_rows, seen = {}, set()
    for pool in POOLS:
        data=(directory/'forecasts'/(pool+'.jsonl')).read_bytes()
        require(ht.digest(data)==manifest['pools'][pool]['sha256'], 'Forecast file changed')
        entries = [json.loads(line) for line in data.splitlines()]
        items = {row['case']:{k:v for k,v in row.items() if k!='case'} for row in entries}
        require(len(items)==len(entries)==manifest['pools'][pool]['stats']['forecast_pool']
                and seen.isdisjoint(items), 'Duplicate, overlapping or missing forecasts')
        all_rows[pool]=items
        seen.update(items)
    return all_rows


def panel(rows):
    import numpy as np
    if not rows:
        return {'n':0}
    n=len(rows)
    hits = np.array([[r[k] in r['topics'] for k in METHODS] for r in rows],dtype=int)
    diff = hits[:,2:3]-hits[:,[0,1,3]]
    rng = np.random.default_rng(ht.SEED)
    samples = np.concatenate([diff[rng.integers(0,n,size=(100,n))].mean(axis=1) for _ in range(50)])
    ci = np.percentile(samples,[2.5,97.5],axis=0)*100
    comparisons = {}
    for i,k in enumerate(('tags','quotes','permuted')):
        col = diff[:,i]
        comparisons[k] = {'win':int((col>0).sum()), 'loss':int((col<0).sum()), 'tie':int((col==0).sum()),
                          'delta_pp':float(col.mean()*100), 'ci95_pp':ci[:,i].tolist()}
    methods = {}
    for i,k in enumerate(METHODS):
        picked = sum(r[k] is not None for r in rows)
        success = int(hits[:,i].sum())
        methods[k] = {'chosen':picked, 'hits':success,'coverage':picked/n,'full':success/n,
                      'given_choice':success/picked if picked else None}
    return {'n':n,'with_topic':sum(bool(r['topics']) for r in rows),'methods':methods,'combined_minus':comparisons}


def summarize(visible,answers):
    require(answers.keys() <= visible.keys(),'Missing visible prediction')
    other=permute({k:visible[k] for k in answers})
    rows=[]
    for key,answer in sorted(answers.items()):
        item=visible[key]
        donor=other[key]
        alternative=first_choice(item['tag_signal'],visible[donor]['quote_signal']) if donor else None
        rows.append({**item,**answer,'permuted':alternative,'swappable':donor is not None})
    filters={'all':lambda r:True,'common':lambda r:r['tags'] is not None and r['combined'] is not None,
             'recognized':lambda r:bool(r['topics']), 'novel':lambda r:not r['repeat'],
             'multiple':lambda r:r['quote_signal']['times']>=2,
             'disagree':lambda r:r['tags']!=r['combined'], 'swappable':lambda r:r['swappable']}
    results={k:panel([r for r in rows if pred(r)]) for k,pred in filters.items()}
    return {'eligible':len(visible),'no_followup':len(visible)-len(rows),
            'panels':results,'scope':'lexical recurrence only, no causal or human inference'}


def signal(report):
    for pool in POOLS:
        panels = report[pool]['panels']
        if not panels['all']['n'] or not panels['novel']['n']:
            return False
        main=panels['all']['combined_minus']
        novel=panels['novel']['combined_minus']
        if main['tags']['delta_pp'] < 10 or any(main[k]['ci95_pp'][0]<=0 or novel[k]['delta_pp']<=0
                                                 for k in ('tags','permuted')):
            return False
    return True


def score(root,directory,history,exclusion_files):
    manifest = au.read_object(directory/'forecast-seal.json')
    require(manifest['programs']==programs() and manifest['schema']=='lexical-topic-v1'
            and manifest['first_experiment']==vw_hash(au.read_object(history/'manifest.json')),
            'Source code or first experiment changed')
    blocked=exclusions(history,exclusion_files)
    require(manifest['blocked_sha256']==vw_hash(sorted(blocked)),'Exclusion list changed')
    plans=load_forecasts(directory,manifest)
    report={'forecast_sha256':vw_hash(manifest),'scoring_started':ht.now(),'bootstrap':5000}
    (directory/'outcomes').mkdir(mode=0o700)
    for pool,forecasts in plans.items():
        answers, seen = {}, set()
        for case, person in candidates(root,pool,blocked,Counter()):
            if case not in forecasts:
                continue
            data,tier=au.load_archive(root,person)
            before=au.records_from(data,cutoff=START)
            require(tier==pool and vw_hash(before)==forecasts[case]['input_sha256'] and
                    forecast(before)=={k:v for k,v in forecasts[case].items() if k!='input_sha256'},
                    'Forecast evidence changed')
            seen.add(case)
            result=outcome(au.records_from(data),forecasts[case]['sector'])
            if result is not None:
                answers[case]=result
        require(seen==forecasts.keys(),'Missing profile in scoring')
        report[pool]=summarize(forecasts,answers)
        report[pool]['outcomes_sha256']=ht.store_rows(directory,'outcomes',pool,
            ({'case':case,**item} for case,item in sorted(answers.items())))
    report['meets_lexical_threshold']=signal(report)
    ht.save(directory/'report.json',report)
    return {'meets_lexical_threshold':report['meets_lexical_threshold'],
            'paired':{p:report[p]['panels']['all']['n'] for p in POOLS}}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('prepare','score'))
    parser.add_argument('--profiles-dir',required=True)
    parser.add_argument('--history-trial',required=True,type=Path)
    parser.add_argument('--exclude-file',required=True,type=Path,action='append')
    parser.add_argument('--trial',required=True,type=Path)
    args=parser.parse_args()
    try:
        print(au.canonical((prepare if args.action=='prepare' else score)(
            au.resolve_root(args.profiles_dir),args.trial,args.history_trial,args.exclude_file)))
    except ImportError:
        parser.error('Install numpy separately for the optional bootstrap')
    except (ValueError, OSError, KeyError, TypeError) as exc:
        parser.error('Stopped. Check private input, code, seal and destination ('+type(exc).__name__+')')
