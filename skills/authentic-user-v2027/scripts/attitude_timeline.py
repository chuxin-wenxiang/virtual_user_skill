#!/usr/bin/env python3
"""Verify full-window, same-industry survey changes locally. No generation or forecasting."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import secrets

import attitude_baseline as ab
import authentic_user as au
import interview_context as ic
from decision_protocol import DIRECTIONS
from frequency import subject_check
from validation_workflow import new_dir, require


ROOT = Path(__file__).resolve().parents[1]
LEGACY = 'survey-timeline-v1'
METHOD = 'survey-timeline-v2'
SHIFTS = ('up', 'down', 'within_category', 'same_score', 'unresolved')
BREAKS = ('conflict', 'missing')
PROMPTS = {
    'conflict': '请回想当时分别评价了什么。不同分数各对应怎样的情况？',
    'missing': '那一次你会怎样描述自己的感受？如果没有打分，也可以只讲经历。',
    'first': '那次你主要根据什么作出评价？当时有没有其他考量？',
    'up': '请分别回忆这两次经历。哪些细节或评价标准发生了变化，哪些没有？',
    'down': '两次评价时，你各自最在意的是什么？哪些地方符合预期，哪些没有？',
    'within_category': '两次评分时用的标准有什么相同或不同？能各举一个例子吗？',
    'same_score': '这两次给出相同分数时，考虑的事情也相同吗？',
    'return': '请分别讲讲这三个时间点。最近一次和前两次相比，哪些想法相同，哪些不同？',
    'unresolved': '请按时间分别回忆当时的经历和看法，哪些事情你还记得？',
    'empty': '先请本人自由回忆最近一次相关经历和评价。'
}


def transition(a, b):
    """Adjacent survey timestamps only. Never bridge an unknown timestamp."""
    if a['state'] in BREAKS or b['state'] in BREAKS:
        return 'unresolved'
    if a['direction'] == b['direction']:
        return 'within_category' if a['scores'] != b['scores'] else 'same_score'
    return 'up' if a['scores'][0] < b['scores'][0] else 'down'


def timeline(archive, industry, cutoff, since=None, *, legacy=False):
    require(isinstance(industry, str) and industry in au.INDUSTRIES, 'Choose one supported industry')
    end = au.date_value(cutoff)
    start = au.date_value(since) if since is not None else None
    require(start is None or start < end, 'Start must precede exclusive cutoff')
    grouped = defaultdict(list)
    feedback = Counter()
    feedback_dates = []
    for row in au.records_from(archive, cutoff=end, industry=industry):
        when = au.date_value(row['date'])
        if start and when < start:
            continue
        if row['kind'] == 'survey':
            grouped[when].append(row)
        elif row['kind'] == 'verbatim':
            feedback_dates.append(when)
            feedback['records'] += 1
            feedback['with_attached_score'] += row['score'] is not None

    trail = []
    moves = Counter(dict.fromkeys(SHIFTS, 0))
    for i, (when, batch) in enumerate(sorted(grouped.items()), 1):
        scores = sorted({r['score'] for r in batch if r['score'] is not None})
        state = 'known' if len(scores) == 1 else 'conflict' if scores else 'missing'
        direction = ab.segment(scores[0]) if state == 'known' else 'unknown'
        point = {'ref': f'S{i:04d}', 'date': when.isoformat(), 'scores': scores, 'direction': direction,
                 'state': state, 'survey_rows': len(batch), 'unscored_rows': sum(r['score'] is None for r in batch),
                 'change': None, 'return': None, 'interval_seconds': None,
                 'records': [r['source_record_sha256'] for r in batch]}
        if trail:
            change = transition(trail[-1], point)
            point['change'] = change
            moves[change] += 1
            point['interval_seconds'] = (when - au.date_value(trail[-1]['date'])).total_seconds()
            if change in ('up', 'down') and len(trail) >= 2 and trail[-2]['state'] == 'known':
                point['return'] = direction == trail[-2]['direction']
        trail.append(point)
    last = trail[-1] if trail else None
    probe = ('empty' if not last else last['state'] if last['state'] in BREAKS else
             'return' if last['return'] else last['change'] or 'first')
    require(sum(moves.values()) == max(len(trail)-1, 0), 'Bad transition totals')
    counts = {s: sum(v['state'] == s for v in trail) for s in ('known', *BREAKS)}
    latest = next((p for p in reversed(trail) if p['scores']), None)
    ref = au.date_value(latest['date']) if latest and latest['state']=='known' else None
    context = {} if legacy else {
        'feedback_relative_to_last_scored': ic.time_counts(ref, feedback_dates),
        'last_scored_ref': latest['ref'] if ref else None}
    return {**context, 'method': LEGACY if legacy else METHOD,
            'skill_version': '2027.0.0-alpha.22' if legacy else au.VERSION, 'synthetic': archive.get('synthetic') is True,
            'scope': {'industry': industry, 'since_inclusive': start.isoformat() if start else None,
                      'cutoff_exclusive': end.isoformat(), 'source': 'all_normalized_surveys_in_window'},
            'timestamps': len(trail), 'survey_rows': sum(v['survey_rows'] for v in trail),
            'states': counts, 'adjoining': dict(moves), 'returns': sum(v['return'] is True for v in trail),
            'feedback_excluded': {k: feedback[k] for k in ('records', 'with_attached_score')},
            'survey_times': trail, 'probe': probe, 'change_in_personal_opinion_verified': False,
            'automatic_model_calls': 0}


def markdown(data):
    scope = data['scope']
    def stamp(raw):
        return au.date_value(raw).isoformat(sep=' ').removesuffix('+08:00')
    def interval(seconds):
        if seconds is None:
            return '—'
        if seconds < 60:
            return '不足 1 分钟'
        if seconds < 3600:
            return str(int(seconds // 60))+' 分钟'
        if seconds < 86400:
            return str(int(seconds // 3600))+' 小时'
        return str(int(seconds // 86400))+' 天'
    a = data['adjoining']
    counts = data['states']
    f = data['feedback_excluded']
    names = {'up': '升档', 'down': '降档', 'within_category': '同档变分',
             'same_score': '同分', 'unresolved': '无法比较', None: '—'}
    start = '档案起点' if not scope['since_inclusive'] else stamp(scope['since_inclusive'])+' 起'
    lines = ['# '+au.INDUSTRIES[scope['industry']]+' · 历史评分变化', '']
    if data['synthetic']:
        lines.extend(['> 合成演示，不能用于评价真实效果。', ''])
    lines.extend([f"北京时间 {start}，截至 {stamp(scope['cutoff_exclusive'])} 之前。",
            '',f"共 {data['survey_rows']} 条调查，合并为 {data['timestamps']} 个时点。"
            f"有唯一分数 {counts['known']} 个，分数冲突 {counts['conflict']} 个，缺分 {counts['missing']} 个。",
            '',f"相邻时点升档 {a['up']} 次，降档 {a['down']} 次，同档变分 {a['within_category']} 次，"
            f"同分 {a['same_score']} 次，无法比较 {a['unresolved']} 次。"
            f"其中变档后回到前一档 {data['returns']} 次。",
            '',f"另有 {f['records']} 条反馈，其中 {f['with_attached_score']} 条附分，均未计作调查。",
            ''])
    if 'feedback_relative_to_last_scored' in data:
        t = data['feedback_relative_to_last_scored']
        if data['last_scored_ref']:
            lines.extend([f"相对最近有分调查 {data['last_scored_ref']}，反馈原话中有 {t['earlier']} 条较早、"
                          f"{t['same']} 条同一时点、{t['later']} 条严格晚于这个时点。"
                          + ("可再核对后来的表述是否在同一情境下明确改口。" if t['later'] else
                             "没有更晚的原话可核实态度变化。"), ''])
        else:
            lines.extend([f"没有可用的调查评分起点，{t['unresolved']} 条反馈的相对时间无法比较。", ''])
    lines.extend(['## 时间线',''])
    if data['survey_times']:
        lines.extend(['| 时点 | 调查时间 | 调查条数 | 其中缺分 | 分数 | 类别 | 与上次间隔约 | 与上次比较 |',
                      '|---|---|---:|---:|---|---|---|---|'])
        for p in data['survey_times']:
            numbers = '、'.join(str(s) for s in p['scores']) or '—'
            name = DIRECTIONS.get(p['direction'], '冲突' if p['scores'] else '未知')
            move = names[p['change']] + ('，回到原档' if p['return'] else '')
            lines.append(f"| {p['ref']} | {stamp(p['date'])} | {p['survey_rows']} | {p['unscored_rows']} | "
                         f"{numbers} | {name} | {interval(p['interval_seconds'])} | {move} |")
    else:
        lines.append('没有可用调查，不能判定变化。')
    lines.extend(['','0–6 分为不推荐，7–8 分为观望，9–10 分为推荐。相同时点只计一次，'
                  '有多个不同分数即记为冲突。缺分或冲突会中断相邻比较。仅在连续三个已知时点之间判断是否回到原档。',
                  '', '## 可向本人核实','',PROMPTS[data['probe']]])
    if data['survey_times'] and data['survey_times'][-1]['direction'] == 'promoter':
        lines.extend(['', '即便给出高分，那次有没有想改进的地方？如果再选择，会怎样权衡？'])
    lines.extend(['','只描述该窗口档案中可用的调查。记录时间相同不代表同一次经历，'
                  '评分变化不能单独证明本人改口或解释原因。这份记录不估计下次得分。'])
    return '\n'.join(lines)+'\n'


def run(action, directory, profiles, buyer_id, industry, cutoff, since=None):
    require(action in ('build', 'verify'), 'Choose build or verify')
    dest = Path(directory).expanduser()
    require(not dest.is_symlink(), 'Linked output directory')
    archive, _ = au.load_archive(profiles, buyer_id)
    legacy = False
    if action == 'verify':
        existing = dest/'timeline.json'
        require(existing.is_file() and not existing.is_symlink(), 'Missing or linked timeline')
        saved = au.read_object(existing)
        legacy = saved.get('skill_version') == '2027.0.0-alpha.22' and saved.get('method') == LEGACY
    data = timeline(archive, industry, cutoff, since, legacy=legacy)
    if action == 'verify' and saved.get('method') == METHOD and saved.get('skill_version') in ('2027.0.0-alpha.23','2027.0.0-alpha.24','2027.0.0-alpha.25','2027.0.0-alpha.26','2027.0.0-alpha.27','2027.0.0-alpha.28'):
        data['skill_version'] = saved['skill_version']
    if action == 'build':
        dest = new_dir(dest)
        au.write_new(dest/'subject-check.json', au.canonical(subject_check(buyer_id, secrets.token_hex(16)))+'\n')
    require(dest.is_dir() and {p.name for p in dest.iterdir()} ==
            ({'subject-check.json'} if action == 'build' else {'subject-check.json','timeline.json','timeline.md'}),
            'Unexpected timeline files')
    binding = dest/'subject-check.json'
    require(binding.is_file() and not binding.is_symlink(), 'Missing or linked subject binding')
    saved = au.read_object(binding)
    require(saved == subject_check(buyer_id,saved.get('salt')), 'Different local subject')
    for file, text in (('timeline.json', au.canonical(data)+'\n'), ('timeline.md', markdown(data))):
        path = dest/file
        if action == 'build':
            au.write_new(path, text)
        require(path.is_file() and not path.is_symlink() and path.read_bytes() == text.encode(),
                'Timeline or source window changed')
    return {'status':'verified', 'read':'timeline.md', 'model_calls':0, 'synthetic':data['synthetic']}


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest='action', required=True)
    for name in ('build', 'verify', 'demo'):
        cmd = sub.add_parser(name)
        cmd.add_argument('--dir', type=Path, required=True)
        if name != 'demo':
            cmd.add_argument('--profiles-dir')
            cmd.add_argument('--buyer-id', required=True)
            cmd.add_argument('--industry', required=True, choices=sorted(au.INDUSTRIES))
            cmd.add_argument('--cutoff', required=True)
            cmd.add_argument('--since')
    args = cli.parse_args(argv)
    try:
        if args.action == 'demo':
            result = run('build', args.dir, ROOT/'examples/profiles', 'demo-rich', 'domestic_hotel', '2026-01-01')
            require((args.dir.expanduser()/'timeline.md').read_bytes() ==
                    (ROOT/'examples/timeline-demo.md').read_bytes(), 'Synthetic example differs')
        else:
            result = run(args.action, args.dir, au.resolve_root(args.profiles_dir), args.buyer_id,
                         args.industry, args.cutoff, args.since)
        print(json.dumps(result,ensure_ascii=False))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
        cli.error(str(exc) if isinstance(exc,au.InputError) else 'Check local inputs and output')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
