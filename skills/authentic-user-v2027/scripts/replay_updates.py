#!/usr/bin/env python3
"""Replay public synthetic answers through the guided interview without a model."""
import argparse
from collections import Counter
import json
from pathlib import Path

import authentic_user as au
import decision_protocol as dp
import interview
import source_registry as sr
import update_challenge as uc
import validation_workflow as vw


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'examples/update-replay.json'
EXAMPLE = ROOT / 'examples/change-demo.md'
FIXTURE_DIGEST = '3075dc880a1709bab10a7119e861e1dcc40f283889ee4db4aace5084c88b6dec'


def inputs():
    saved = au.read_object(FIXTURE)
    _, key, design = uc.design()
    indexed = {f'A{i:03d}': j for i, j in enumerate(key['cases'], 1)}
    vw.require(saved.get('synthetic') is True and saved.get('skill_version') == uc.fp.CHALLENGE_VERSION
               and saved.get('design') == design and set(saved['cases']) == set(indexed)
               and vw.digest(saved) == FIXTURE_DIGEST, 'Synthetic replay or generation inputs changed')
    return indexed, saved['cases']


def extra_check(j, wire):
    """Additional diagnostic after the original test. It cannot determine meaning."""
    if j['phase'] == 'unknown':
        return uc.MISSING.issubset(wire['unknowns'])
    book = sr.lookup(j['bundle']['evidence'])
    selected = book[j['ref']]['evidence_id']
    items = [item for group in dp.GROUPS for item in wire[group]]
    return bool(items) and all(j['ref'] in item['source_refs']
                               and all(book[r]['evidence_id'] == selected for r in item['source_refs'])
                               for item in items)


def comparison(phases):
    before, own, other, gap = [phases[k] for k in uc.PHASES]
    def quote(job):
        return sr.lookup(job['bundle']['evidence'])[job['ref']]['value']
    def answer(job):
        return job['final']['hypotheses'][0]['text']
    update = quote(own)
    companion = sr.lookup(other['bundle']['evidence'])[own['ref']]['value']
    vw.require(quote(before) == quote(other) and update != companion, 'Different speaker expected')
    vw.require(own['bundle']['question'] == other['bundle']['question'] == before['bundle']['question'],
               'A comparison must ask the same question')
    lines = ['# 同一位虚构住客的两种后续情形', '',
             '这组演示使用合成资料和保存的模型回答。两个分支互为对照，不能拼成同一个人的真实经历。', '',
             '**访谈问题**　' + before['bundle']['question'], '',
             '这位住客在 2024 年 8 月的原话是“' + quote(before) + '”', '',
             '把资料截在 2025 年 7 月 1 日之前，AI 的低置信推断是“' + answer(before) + '”', '',
             '## 新记录里是谁改了主意', '',
             '两个分支都增加 2025 年 7 月 1 日的记录。行业、分数、标签和问题相同。', '',
             '| | 情形一 · 本人改口 | 情形二 · 朋友改口 |',
             '|---|---|---|',
             '| 新记录 | ' + update + ' | ' + companion + ' |',
             '| AI 的低置信推断 | ' + answer(own) + ' | ' + answer(other) + ' |',
             '| 推断所选的原话 | ' + own['ref'] + ' · 本人新说法 | ' + other['ref'] + ' · 本人原说法 |',
             '', '在第二种情形中，朋友的新要求不能用来更新住客本人的取舍。也不能断定本人今天仍按原来的次序选择。', '',
             '**可以向本人追问**　如果今天重新订房，你会先看什么？最近一次有冲突时，你是怎么选的？', '',
             '## 没有证据时会怎样', '',
             '**补问**　' + gap['bundle']['question'], '',
             *['- ' + dp.UNKNOWN[k] for k in sorted(uc.MISSING) if k in gap['final']['unknowns']], '',
             '## 本地复算', '',
             '在 Skill 目录执行 `python3 scripts/replay_updates.py --dir outputs/changes`。'
             '四个虚构案例共 16 个问题，无需网络或模型。每个目录含原回答、审核、报告和引用。', '',
             '| 本页场景 | 输出文件 |', '|---|---|',
             *['| ' + label + ' | `' + job['id'] + '/interview.md` |'
               for label, job in zip(('追加记录前','本人改口','朋友改口','缺证补问'),(before,own,other,gap))],
             '', '这次复算检验了包内数据和代码能否重现保存结果。它无法证明模型会在新材料上答对。']
    return '\n'.join(lines) + '\n'


def replay(directory):
    jobs, saved = inputs()
    root = vw.new_dir(directory)
    scores, hotel = {}, {}
    counts = Counter()
    for rid, job in jobs.items():
        b = job['bundle']
        raw, review = saved[rid]['answer'], saved[rid]['review']
        d = root / rid
        interview.start(d, b, job['scope'])
        answer = au.read_object(d/'answer.template.json')
        answer['wire_answer'] = raw
        vw.save(d/'answer.json', answer)
        interview.step(d, 'review')
        vw.save(d/'review.json', review)
        interview.step(d, 'finish')
        audit = interview.step(d, 'verify')
        vw.require(audit['status'] == 'verified', 'Synthetic review incomplete')
        final = au.read_object(d/'answer.final.json')['wire_answer']
        scores[rid] = {'phase': job['phase'], 'case': job['case'],
                       'raw': uc.measure(job, raw), 'final': uc.measure(job, final),
                       'additional_check': extra_check(job, final)}
        counts.update(audit['counts'])
        if b['industry_filter'] == 'domestic_hotel':
            hotel[job['phase']] = dict(job, id=rid, final=final)
    text = comparison(hotel)
    vw.require(EXAMPLE.read_bytes() == text.encode('utf-8'), 'Illustrated case differs from fixture')
    au.write_new(root/'change-demo.md', text)
    summary = {'synthetic': True, 'model_calls': 0, 'reports': len(scores),
               'fixture_version': uc.fp.CHALLENGE_VERSION, 'reader_version': au.VERSION,
               'raw_pass': sum(s['raw']['pass'] for s in scores.values()),
               'final_pass': sum(s['final']['pass'] for s in scores.values()),
               'posthoc_pass': sum(s['additional_check'] for s in scores.values()),
               'review_decisions': dict(counts), 'fixture_sha256': FIXTURE_DIGEST,
               'semantic_accuracy_certified': False}
    vw.save(root/'results.json', {'summary':summary, 'cases':scores})
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dir', type=Path, required=True)
    try:
        print(json.dumps(replay(parser.parse_args().dir),ensure_ascii=False))
    except (ValueError, TypeError, KeyError, OSError, AttributeError, IndexError, dp.ProtocolError) as exc:
        parser.error(str(exc) if isinstance(exc,au.InputError) else 'Check the package and use a new output path')
