#!/usr/bin/env python3
"""Local within-sector paired similarity diagnostic. Never resolves identities or trains on outcomes."""
import argparse
from collections import Counter, defaultdict
import math
import os
from pathlib import Path

import authentic_user as au
import history_backtest as ht
import topic_backtest as tb

START = au.date_value('2026-01-01')
METHODS = ('tags', 'quotes', 'combined', 'character_overlap', 'length')
WEIGHTS = ('model.safetensors', 'config.json', 'vocab.txt', 'tokenizer_config.json',
           'special_tokens_map.json', '1_Pooling/config.json', 'sentence_bert_config.json')
require = ht.require


def version():
    return {**tb.programs(),'pair_backtest.py':ht.digest(Path(__file__).read_bytes())}


def model_digest(model):
    return {name:ht.digest((model/name).read_bytes()) for name in WEIGHTS}


def history(records):
    before = [r for r in records if au.date_value(r['date']) < START]
    times = defaultdict(set)
    for r in before:
        if r['kind']=='verbatim':
            times[r['industry']].add(au.date_value(r['date']))
    eligible = [k for k,v in times.items() if (START-max(v)).days>=7]
    if not eligible:
        return None
    industry = min(eligible,key=lambda k:(-len(times[k]),-max(times[k]).timestamp(),k))
    same = [r for r in before if r['industry']==industry]
    return {'industry':industry,
            'quotes':[tb.clean(r['text']).strip() for r in same if r['kind']=='verbatim'],
            'tags':[t for r in same for t in r.get('tags',[])]}


def future(records,industry):
    rows = [r for r in records if r['kind']=='verbatim' and r['industry']==industry
            and START<=au.date_value(r['date'])<tb.END]
    if not rows:
        return None
    first = min(au.date_value(r['date']) for r in rows)
    return {'quarter':(first.month-1)//3+1,'target':[tb.clean(r['text']).strip() for r in rows
                                                    if au.date_value(r['date'])==first]}


def assignments(cases):
    strata = defaultdict(list)
    for case,record in cases.items():
        x=record['history']
        strata[(record['pool'],x['industry'],record['outcome']['quarter'])].append(case)
    pairs=[]
    for key,members in sorted(strata.items()):
        ordered=sorted(members,key=lambda k:tb.vw_hash(['topic-pair-v1',k]))
        pairs.extend([[a,b] for a,b in zip(ordered[::2],ordered[1::2])])
    require(len(set(x for pair in pairs for x in pair))==2*len(pairs),'Duplicate assignment')
    return pairs


def sample(root,history_trial,theme_trial,files,model,directory):
    prior = au.read_object(theme_trial/'forecast-seal.json')
    excluded = tb.exclusions(history_trial,files)
    require(prior['blocked_sha256']==tb.vw_hash(sorted(excluded)) and
            prior['first_experiment']==tb.vw_hash(au.read_object(history_trial/'manifest.json')),
            'Unexpected first or second experiment')
    for items in tb.load_forecasts(theme_trial,prior).values():
        excluded.update(items)
    directory.mkdir(mode=0o700,parents=True,exist_ok=False)
    stats={pool:Counter() for pool in tb.POOLS}
    cases={}
    for pool in tb.POOLS:
        for case,person in tb.candidates(root,pool,excluded,stats[pool]):
            data,tier=au.load_archive(root,person)
            require(tier==pool,'Wrong pool')
            visible=history(au.records_from(data,cutoff=START))
            if visible is None:
                continue
            stats[pool]['eligible']+=1
            target=future(au.records_from(data),visible['industry'])
            if not target:
                continue
            require(case not in cases,'Duplicate case')
            stats[pool]['has_future']+=1
            cases[case]={'pool':pool,'history':visible,'outcome':target}
    pairs=assignments(cases)
    for a,b in pairs:
        stats[cases[a]['pool']]['paired_people']+=2
    data={key:cases[key] for a,b in pairs for key in (a,b)}
    plan={'cases':data,'pairs':pairs}
    ht.save(directory/'pairs.private.json',plan)
    seal={'plan_sha256':tb.vw_hash(plan),'source':version(),'model':model_digest(model),
          'prepared':ht.now(),'excluded':len(excluded),'excluded_sha256':tb.vw_hash(sorted(excluded)),
          'counts':stats, 'n_pairs':len(pairs)}
    ht.save(directory/'seal.json',seal)
    return {'counts':stats,'n_pairs':len(pairs)}


def encoder(model):
    """Use only an already installed local safetensors snapshot with a standard BERT architecture."""
    os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_HUB_DISABLE_TELEMETRY='1',
                      TOKENIZERS_PARALLELISM='false',HF_HUB_DISABLE_PROGRESS_BARS='1')
    import numpy as np
    import torch
    import transformers
    from transformers import BertTokenizer, BertModel
    require(model.is_dir() and (model/'model.safetensors').is_file(),'Local model directory required')
    torch.set_num_threads(2)
    tokenizer=BertTokenizer.from_pretrained(model,local_files_only=True)
    bert, info=BertModel.from_pretrained(model,local_files_only=True,use_safetensors=True,
                                          output_loading_info=True)
    require(not info['missing_keys'] and not info['mismatched_keys'] and
            all(k.endswith('embeddings.position_ids') for k in info['unexpected_keys']),
            'Unsupported encoder checkpoint')
    bert.eval()
    def encode(texts):
        result={}
        with torch.inference_mode():
            for i in range(0,len(texts),32):
                group=texts[i:i+32]
                batch=tokenizer(group,return_tensors='pt',padding=True,truncation=True,max_length=128)
                values=bert(**batch).last_hidden_state
                pooled=(values*batch['attention_mask'].unsqueeze(-1)).sum(axis=1)
                vectors=torch.nn.functional.normalize(pooled,dim=-1).double().numpy()
                require(np.isfinite(vectors).all() and vectors.shape==(len(group),768),
                        'Unexpected or nonfinite encoder output')
                result.update(zip(group,vectors,strict=True))
        return result
    return encode,{'torch':str(torch.__version__),'transformers':transformers.__version__,
                   'numpy':np.__version__,'ignored_static_keys':sorted(info['unexpected_keys'])}


def normalize(vector):
    import numpy as np
    size=np.linalg.norm(vector)
    return vector/size if size else vector


def lexical(texts):
    chars=[tb.normalized(t) for t in texts]
    grams=set().union(*({v[i:i+3] for i in range(len(v)-2)} for v in chars))
    return grams,sum(map(len,chars))


def describe(case,vectors):
    import numpy as np
    streams={k:case['history'][k] for k in ('tags','quotes')}
    streams['target']=case['outcome']['target']
    def mean(texts):
        return normalize(sum((vectors[v] for v in texts if v),np.zeros(768)))
    return {'texts':streams, 'vec':{k:mean(v) for k,v in streams.items()},
            'lex':{k:lexical(v) for k,v in streams.items()}}


def similarity(left,right):
    tags,quotes=(float(left['vec'][k]@right['vec']['target']) for k in ('tags','quotes'))
    a,n=left['lex']['quotes']
    b,m=right['lex']['target']
    return {'tags':tags,'quotes':quotes,'combined':(tags+quotes)/2,
            'character_overlap':len(a&b)/len(a|b) if a and b else 0.0,
            'length':-abs(math.log1p(n)-math.log1p(m))}


def match(a,b):
    own1,own2,swap1,swap2=(similarity(x,y) for x,y in [(a,a),(b,b),(a,b),(b,a)])
    def decision(k):
        difference=(own1[k]+own2[k])-(swap1[k]+swap2[k])
        return 1.0 if difference>1e-6 else 0.0 if difference< -1e-6 else .5
    history_texts=a['texts']['quotes']+b['texts']['quotes']
    future_texts=a['texts']['target']+b['texts']['target']
    return {**{name:decision(name) for name in METHODS},
            'novel':not any(tb.duplicate(p,q) for p in history_texts for q in future_texts),
            'long':all(x['lex'][k][1]>=10 for x in (a,b) for k in ('quotes','target')),
            'tags_present':all(x['lex']['tags'][1] for x in (a,b)),
            'text_present':all(x['lex'][k][1] for x in (a,b) for k in ('quotes','target')),
            'different':sorted(map(tb.normalized,a['texts']['target']))!=sorted(map(tb.normalized,b['texts']['target']))}


def panel(rows):
    import numpy as np
    if not rows:
        return {'pairs':0}
    data=np.array([[r[k] for k in METHODS] for r in rows])
    d=data[:,2:3]-data
    both=np.column_stack([data,d])
    seed=np.random.default_rng(ht.SEED)
    samples=np.concatenate([both[seed.integers(0,len(rows),size=(100,len(rows)))].mean(axis=1)
                            for _ in range(50)])
    interval=np.percentile(samples,[2.5,97.5],axis=0)*100
    result={'pairs':len(rows),'methods':{},'combined_minus':{}}
    for i,k in enumerate(METHODS):
        counts=Counter(data[:,i])
        result['methods'][k]={'win':counts[1], 'tie':counts[.5], 'loss':counts[0],
            'rate_pct':float(100*data[:,i].mean()), 'ci95_pct':interval[:,i].tolist()}
        if k!='combined':
            result['combined_minus'][k]={'pp':float(100*d[:,i].mean()),
                                         'ci95_pp':interval[:,i+len(METHODS)].tolist()}
    return result


def meets(panels):
    if not all(panels[p]['pairs'] for p in ('all','core','extended','novel','long')):
        return False
    main=panels['all']
    return (main['combined_minus']['tags']['pp']>=10 and
            main['combined_minus']['tags']['ci95_pp'][0]>0 and
            main['methods']['combined']['ci95_pct'][0]>50 and
            all(panels[k]['combined_minus']['tags']['pp']>0 for k in ('core','extended','novel','long')))


def score(directory,model):
    seal=au.read_object(directory/'seal.json')
    data=au.read_object(directory/'pairs.private.json')
    require(tb.vw_hash(data)==seal['plan_sha256'] and version()==seal['source'] and
            model_digest(model)==seal['model'], 'Frozen code, model, assignments or records changed')
    cases,pairs=data['cases'],data['pairs']
    require(len(pairs)==seal['n_pairs'] and len(cases)==len(pairs)*2 and pairs==assignments(cases),
            'Unexpected pair linkage')
    encode,versions=encoder(model)
    def material(row):
        return row['history']['quotes']+row['history']['tags']+row['outcome']['target']
    texts=sorted({s for row in cases.values() for s in material(row) if s})
    vectors=encode(texts)
    records={case:describe(value,vectors) for case,value in cases.items()}
    rows=[dict(match(records[a],records[b]),pool=cases[a]['pool']) for a,b in pairs]
    filters={'all':lambda r:True, 'core':lambda r:r['pool']=='core', 'extended':lambda r:r['pool']=='extended',
             'novel':lambda r:r['novel'], 'long':lambda r:r['long'],
             'informative':lambda r:r['tags_present'] and r['different'],
             'all_filters':lambda r:r['tags_present'] and r['different'] and r['long'] and r['novel']}
    panels={k:panel([r for r in rows if test(r)]) for k,test in filters.items()}
    report={'panels':panels,'threshold':meets(panels),'versions':versions,'scored':ht.now(),
            'seal_sha256':tb.vw_hash(seal),'empty_text_pairs':sum(not r['text_present'] for r in rows),
            'empty_tag_pairs':sum(not r['tags_present'] for r in rows),
            'scope':'within-sector text similarity only, not a prediction of behavior or an identification tool'}
    ht.save(directory/'report.json',report)
    return {'pairs':len(rows),'meets_similarity_threshold':report['threshold']}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='action',required=True)
    for name in ('sample','score'):
        action=sub.add_parser(name)
        action.add_argument('--model-dir',required=True,type=Path)
        action.add_argument('--trial',required=True,type=Path)
        if name=='sample':
            action.add_argument('--profiles-dir',required=True)
            action.add_argument('--history-trial',required=True,type=Path)
            action.add_argument('--theme-trial',required=True,type=Path)
            action.add_argument('--exclude-file',required=True,action='append',type=Path)
    args=parser.parse_args()
    try:
        model_dir=args.model_dir.expanduser().resolve()
        require(model_dir.is_dir(),'An existing local model directory is required')
        result=(sample(au.resolve_root(args.profiles_dir),args.history_trial,args.theme_trial,args.exclude_file,
                       model_dir,args.trial) if args.action=='sample' else score(args.trial,model_dir))
        print(au.canonical(result))
    except (OSError,ImportError,KeyError,TypeError,ValueError) as exc:
        parser.error('Stopped, check local files, libraries and seal ('+type(exc).__name__+')')
