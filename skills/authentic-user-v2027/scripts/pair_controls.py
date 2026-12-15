#!/usr/bin/env python3
"""Post hoc matching sensitivity. Reuse frozen pairs without updating their primary analysis."""
import argparse
from collections import Counter, defaultdict
from itertools import combinations
import re
import unicodedata
from pathlib import Path

import authentic_user as au
import pair_backtest as p
import topic_backtest as tb
import history_backtest as ht
import source_registry as sr

require = ht.require


def stripped(text, hard=False):
    value = unicodedata.normalize('NFKC',text).lower()
    value = re.sub(r'非常|特别|超级|十分|真的|感觉|觉得|挺|非常好|很好|还好|比较|真的很|太|蛮|很','',value)
    return re.sub(r'[^\u4e00-\u9fff]' if hard else r'[^\u4e00-\u9fffa-z]','',value)


def streams(record):
    return {'tags':record['history']['tags'], 'quotes':record['history']['quotes'],
            'target':record['outcome']['target']}


def modified(record, limit=False):
    values = streams(record)
    def convert(key):
        return ([''.join(stripped(t,True) for t in values[key])[:10]] if limit else
                [stripped(t) for t in values[key]])
    return {'history':{'tags':values['tags'],'quotes':convert('quotes')},
            'outcome':{'target':convert('target')}}


def style(texts):
    text=''.join(texts)
    return [sum(1 for c in text if c.isdigit())/max(1,len(text)),
            sum(1 for c in text if unicodedata.category(c).startswith('P'))/max(1,len(text))]


def topic_set(texts):
    return set().union(*(sr.topics(s) for s in texts))


def overlap(a,b):
    return len(a&b)/len(a|b) if a or b else 0.0


def alternate(a,b,metric):
    def sim(left,right):
        x,y=left['texts']['quotes'],right['texts']['target']
        if metric=='topic':
            return overlap(topic_set(x),topic_set(y))
        return -sum(abs(l-r) for l,r in zip(style(x),style(y)))
    diff=sim(a,a)+sim(b,b)-sim(a,b)-sim(b,a)
    return 1 if diff>1e-6 else 0 if diff< -1e-6 else .5


def score_categories(case,records):
    sector=case['history']['industry']
    relevant=[r for r in records if r['kind']=='verbatim' and r['industry']==sector]
    all_times=sorted({au.date_value(r['date']) for r in relevant})
    def segment(when):
        vals={r['score'] for r in relevant if au.date_value(r['date'])==when}
        return ht.ab.segment(next(iter(vals))) if len(vals)==1 and None not in vals else None
    return (segment(max(x for x in all_times if x<p.START)),
            segment(min(x for x in all_times if p.START<=x<tb.END)))


def score_index(profiles,cases):
    result={}
    for tier,folder in tb.POOLS.items():
        for path in (profiles/folder).glob('*.json'):
            token=ht.partition(path.stem)[0]
            if token in cases and cases[token]['pool']==tier:
                account,source=au.load_archive(profiles,path.stem)
                require(source==tier, 'Tier differs')
                records=au.records_from(account)
                case=cases[token]
                require(p.history(records)==case['history'] and
                        p.future(records,case['history']['industry'])==case['outcome'],'Profile changed')
                result[token]=score_categories(case,records)
    require(cases.keys()==result.keys(),'Missing paired records')
    return result


def reshuffle(records,cases):
    import numpy as np
    blocks=defaultdict(list)
    for case,item in cases.items():
        blocks[(item['pool'],item['history']['industry'],item['outcome']['quarter'])].append(case)
    codes=sorted(records)
    index={case:i for i,case in enumerate(codes)}
    metrics=('tags','quotes','combined','length','character_overlap')
    matrices=np.zeros((len(codes),len(codes),len(metrics)))
    rng=np.random.default_rng(ht.SEED)
    totals=np.zeros((1000,len(metrics)))
    for key in sorted(blocks):
        members=sorted(blocks[key])
        require(len(members)%2==0,'All retained strata must be paired')
        for a,b in combinations(members,2):
            row=p.match(records[a],records[b])
            matrices[index[a],index[b]]=matrices[index[b],index[a]]=[row[k] for k in metrics]
        order=np.array([rng.permutation([index[t] for t in members]) for _ in range(len(totals))])
        totals+=matrices[order[:,::2],order[:,1::2]].sum(axis=1)
    scores=totals*200/len(codes)
    def describe(col):
        return {'mean':float(col.mean()),'pairing_percentile_range':np.percentile(col,[2.5,97.5]).tolist()}
    return {'draws':len(totals), 'blocks':len(blocks), 'metrics':{k:describe(scores[:,i]) for i,k in enumerate(metrics)},
            'combined_minus_tags_pp':describe(scores[:,2]-scores[:,0])}


def check(directory,model,profiles,output):
    data=au.read_object(directory/'pairs.private.json')
    seal=au.read_object(directory/'seal.json')
    report=au.read_object(directory/'report.json')
    require(tb.vw_hash(data)==seal['plan_sha256'] and p.version()==seal['source'] and
            p.model_digest(model)==seal['model'] and tb.vw_hash(seal)==report['seal_sha256'],
            'Wrong primary data, scores or encoder')
    cases,pairs=data['cases'],data['pairs']
    require(pairs==p.assignments(cases),'Unexpected match allocation')
    categories=score_index(profiles,cases)
    encode,meta=p.encoder(model)
    def vectors(items):
        vocab=sorted({s for r in items.values() for values in streams(r).values() for s in values if s})
        values=encode(vocab)
        return {case:p.describe(record,values) for case,record in items.items()}
    records=vectors(cases)
    rows=[p.match(records[a],records[b]) for a,b in pairs]
    require(p.panel(rows)==report['panels']['all'],'First result not reproduced')
    controls={}
    for name,limit in [('stripped',False),('equal_ten',True)]:
        test={k:modified(r,limit) for k,r in cases.items()}
        subset=vectors(test)
        valid=[p.match(subset[a],subset[b]) for a,b in pairs
               if not limit or all(len(streams(test[k])[s][0])==10 for k in (a,b) for s in ('quotes','target'))]
        controls[name]=p.panel(valid)
    sets=defaultdict(list)
    for (a,b),row in zip(pairs,rows,strict=True):
        left,right=records[a],records[b]
        if categories[a]==categories[b] and None not in categories[a]:
            sets['matched_prior_and_later_categories'].append(row)
        if all(topic_set(r['texts'][k]) for r in (left,right) for k in ('quotes','target')):
            sets['all_topics_recognized'].append(row)
        if not any(r['lex']['quotes'][0]&s['lex']['target'][0] for r in (left,right) for s in (left,right)):
            sets['no_shared_trigrams'].append(row)
            if row['long']:
                sets['long_no_shared_trigrams'].append(row)
        if row['length']<=.5:
            sets['length_not_helpful'].append(row)
    controls.update({k:p.panel(v) for k,v in sets.items()})
    result={'posthoc':True,'original_reproduced':True,'primary_sha256':tb.vw_hash(report),
            'alt':{k:sum(alternate(records[a],records[b],k) for a,b in pairs)/len(pairs)
                   for k in ('topic','style')},'resampling':reshuffle(records,cases),
            'panels':controls,'versions':meta,'scope':'diagnostics, not new people or additional outcomes'}
    ht.save(output,result)
    return {'pairs':len(rows),'primary_reproduced':True,'controls':len(controls)}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for field in ('trial','model-dir','profiles-dir','output'):
        parser.add_argument('--'+field,type=Path,required=True)
    args=parser.parse_args()
    try:
        print(au.canonical(check(args.trial,args.model_dir.expanduser().resolve(),
                                 au.resolve_root(args.profiles_dir),args.output)))
    except (ImportError, OSError, ValueError, KeyError, TypeError) as exc:
        parser.error('Check local libraries, private data and matching code ('+type(exc).__name__+')')
