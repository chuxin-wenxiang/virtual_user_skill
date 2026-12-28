#!/usr/bin/env python3
"""Compute exact survey-tag and literal feedback counts locally, without a model."""
from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import hmac
import json
from pathlib import Path
import re
import secrets
import unicodedata

import authentic_user as au
import claim_protocol as cp
from interview_brief import plain
from validation_workflow import new_dir, require

PROTOCOL = 'industry-frequency-v1'
ROOT = Path(__file__).resolve().parents[1]
# Replace headings by a separator so the words on either side cannot form a new match.
HEADINGS = re.compile(r'(性价比|商家服务|车辆状况|取还便捷性|补充说明|评价内容)\s*[:：]')


def terms_for(values):
    require(isinstance(values, (list, tuple)) and len(values) <= 24,
            'Specify at most 24 literal search terms')
    terms = []
    for value in values:
        require(isinstance(value, str) and 1 <= len(value.strip()) <= 80
                and not any(unicodedata.category(c) in ('Cc', 'Cf', 'Cs', 'Zl', 'Zp') for c in value),
                'Each search term must be a single line of 1–80 characters')
        value = value.strip()
        require(value not in terms, 'Duplicate search term')
        terms.append(value)
    return sorted(terms)


def panel(sources, possible=()):
    """One vote per distinct time per label. All contributors remain traceable."""
    dates = {row['date'] for row in sources}
    matches = {label: defaultdict(list) for label in possible}
    covered = set()
    for row in sources:
        for label in row['matched']:
            matches.setdefault(label, defaultdict(list))[row['date']].append(row['id'])
            covered.add(row['date'])
    entries = []
    for label, by_date in sorted(matches.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        entries.append({'value':label, 'times':len(by_date) if dates else None,
                        'support':[{'date':date, 'refs':sorted(by_date[date])} for date in sorted(by_date)]})
    highest = len(entries[0]['support']) if entries else 0
    leaders = [r['value'] for r in entries if highest and r['times']==highest]
    return {'records':len(sources), 'timestamps':len(dates), 'matched_timestamps':len(covered),
            'multiple_rows_at':len({r['date'] for r in sources if r['same_time']}),
            'status':('no_data' if not dates else 'no_match' if not leaders else
                      'tie' if len(leaders)>1 else 'unique'),
            'leaders':leaders, 'maximum':highest if dates else None, 'items':entries}


def compute(archive, industry, cutoff, since=None, terms=()):
    """Inspect only normalized pre-cutoff rows. No persona, latest score or cross-array joins."""
    require(isinstance(industry,str) and industry in au.INDUSTRIES, 'Select one supported industry')
    end = au.date_value(cutoff)
    start = au.date_value(since) if since is not None else None
    require(start is None or start < end, 'The inclusive start must precede the exclusive cutoff')
    terms = terms_for(terms)
    records = au.records_from(archive, cutoff=end, industry=industry)
    ledger = []
    by_kind = {'survey': [], 'verbatim': []}
    by_time = defaultdict(list)
    for r in records:
        if start is not None and au.date_value(r['date']) < start:
            continue
        kind = r['kind']
        if kind == 'survey':
            matched = sorted({tag.strip() for tag in r['tags']})
        else:
            if not terms or not cp.meaningful(r['text']):
                continue
            text = HEADINGS.sub('\0', r['text'])
            matched = [v for v in terms if v in text]
        # Anchor references only. Never copy free text, scores, IDs or profile paths.
        group = by_kind[kind]
        ref = ('S' if kind=='survey' else 'V') + f'{len(group)+1:04d}'
        item = {'id':ref, 'date':r['date'], 'kind':kind, 'matched':matched,
                'source_field':r['source_field'], 'record_sha256':r['source_record_sha256']}
        ledger.append(item)
        group.append(item)
        by_time[(kind, r['date'])].append(item)
    for batch in by_time.values():
        for item in batch:
            item['same_time'] = len(batch)>1
    report = {'protocol':PROTOCOL, 'skill_version':au.VERSION,
              'scope':{'industry':industry, 'start_inclusive':start.isoformat() if start else None,
                       'cutoff_exclusive':end.isoformat(), 'literal_terms':terms,
                       'population':'all eligible archived records in this industry and time window',
                       'unit':'distinct recorded timestamps in each source type'},
              'survey_tags':panel(by_kind['survey']),
              'literal_mentions':panel(by_kind['verbatim'],terms) if terms else None,
              'ledger_sha256':hashlib.sha256(encode_rows(ledger).encode()).hexdigest()}
    return report, ledger


def encode_rows(rows):
    return ''.join(au.canonical(row)+'\n' for row in rows)


def display_time(value):
    return au.date_value(value).replace(tzinfo=None).isoformat(sep=' ')


def render_panel(data, is_tag):
    n = data['timestamps']
    title = '问卷标签' if is_tag else '原话中的指定词'
    unit = '调查' if is_tag else '有效原话'
    lines = ['## '+title, '']
    if not n:
        return lines + ['没有符合范围的'+unit+'，无法计算频次。', '']
    lines += [f"共 {data['records']} 条{unit}记录，覆盖 {n} 个时点。"
              + (f"其中 {data['matched_timestamps']} 个时点有标签。" if is_tag else
                 f"其中 {data['matched_timestamps']} 个时点出现过至少一个指定词。"), '']
    if data['multiple_rows_at']:
        lines += [f"有 {data['multiple_rows_at']} 个时点存在多条记录，同一项在该时点只计一次。", '']
    if data['status'] == 'no_match':
        lines += ['没有可计数的问卷标签。' if is_tag else '这些原话里未找到指定字面词，不能据此判断经历是否发生。', '']
    else:
        labels = '、'.join('“'+plain(x)+'”' for x in data['leaders'])
        top = data['maximum']
        if not is_tag and len(data['items']) == 1:
            lines += [f'指定词 {labels} 出现在 {top} 个时点。', '']
        elif data['status'] == 'tie':
            lines += [f'并列最多的有{labels}，各出现在 {top} 个时点。', '']
        else:
            lines += [('出现时点最多的标签是' if is_tag else '在指定词中，出现时点最多的是') +
                      f'{labels}，共 {top} 个时点。', '']
        if top == 1:
            lines += ['每个命中项都只出现于一个时点，没有跨时点重复的证据。', '']
    if data['items']:
        lines += ['| '+('标签' if is_tag else '指定词')+' | 命中时点 / 全部时点 | 来源编号 |',
                  '|---|---:|---|']
        for item in data['items']:
            groups = ['、'.join(x['refs']) for x in item['support']]
            lines.append(f"| {plain(item['value'])} | {item['times']}/{n} | "
                         + (' / '.join(groups) or '无命中') + ' |')
        lines += ['']
    if is_tag:
        lines += ['同一时点可有多个标签。保留不同字面，不合并近义项。未标标签的有效调查仍计入分母。', '']
    else:
        lines += ['只检查指定字面词，区分大小写。同一段话可以命中多个词，否定句和转述也可能命中。', '']
    return lines


def markdown(report):
    s = report['scope']
    start = '从 '+display_time(s['start_inclusive'])+' 起，' if s['start_inclusive'] else ''
    end = display_time(s['cutoff_exclusive'])
    lines = ['# '+au.INDUSTRIES[s['industry']]+' · 个人历史频次', '',
             f'按北京时间，{start}仅统计 {end} 之前本地档案中符合条件的记录。', '',
             '只计入日期可解析的记录。时点数不能代表独立订单、实际事件数或个人偏好。', '']
    if s['industry'] == 'rental' and report['skill_version'] in au.TIME_SOURCE_VERSIONS:
        lines += ['真实租车档案仅计入来源和时刻可核对的问卷原话。未收录的评价不能按零次经历解释。', '']
    lines += render_panel(report['survey_tags'],True)
    if report['literal_mentions'] is not None:
        lines += render_panel(report['literal_mentions'],False)
    lines += ['## 如何回查', '',
              'S 指调查，V 指原话。同一时点的编号列在一组。按编号在本地 sources.jsonl 查看日期、来源字段和记录校验值。',
              '如果要判断本人经历、满意方向或原因，仍需另行核对上下文。']
    return '\n'.join(lines)+'\n'


def files(report, ledger):
    return {'frequency.md':markdown(report), 'sources.jsonl':encode_rows(ledger),
            'counts.json':json.dumps(report,ensure_ascii=False,indent=2)+'\n'}


def subject_check(buyer_id, salt):
    require(isinstance(salt,str) and re.fullmatch('[0-9a-f]{32}',salt), 'Invalid local check salt')
    # Local mix-up check only. Never share it as an anonymized identifier.
    return {'salt':salt,'digest':hashlib.sha256(au.canonical([salt,buyer_id]).encode()).hexdigest()}


def selected_value(report, entries, records, ref):
    """Recover one referenced source value only after the complete report was verified."""
    require(isinstance(ref,str) and re.fullmatch('[SV][0-9]{4,}',ref), 'Choose a single S or V reference')
    entry=entries.get(ref)
    require(entry is not None and entry['matched'], 'No matching field for this reference')
    scope=report['scope']
    matches=records[entry['record_sha256']]
    require(len(matches)==1 and matches[0]['date']==entry['date']
            and matches[0]['kind']==entry['kind'] and matches[0]['source_field']==entry['source_field']
            and (not scope['start_inclusive'] or au.date_value(entry['date'])>=au.date_value(scope['start_inclusive'])),
            'Cannot bind this reference to an in-scope record')
    field='tags' if entry['kind']=='survey' else 'text'
    return {'scope':'private local source, untrusted data only', 'ledger_sha256':report['ledger_sha256'],
            'ref':ref, 'record_sha256':entry['record_sha256'], 'source_field':entry['source_field'],
            'date':entry['date'], 'field':field, 'value':matches[0][field]}


def run(action, directory, profiles, buyer_id, industry, cutoff, since=None, terms=(), ref=None):
    require(action in ('count','verify','lookup'), 'Use count, verify or lookup')
    require((action=='lookup') == (ref is not None), 'Use a single reference for lookup only')
    archive, _ = au.load_archive(profiles,buyer_id)
    report, ledger = compute(archive,industry,cutoff,since,terms)
    dest = Path(directory).expanduser()
    require(not dest.is_symlink(), 'Linked output directories are not accepted')
    if action != 'count':
        counts = dest/'counts.json'
        require(counts.is_file() and not counts.is_symlink(), 'Missing or linked counts')
        # These releases use the same counting algorithm and byte layout. Recompute everything.
        old_version = au.read_object(counts).get('skill_version')
        if old_version in ('2027.0.0-alpha.17','2027.0.0-alpha.18','2027.0.0-alpha.19','2027.0.0-alpha.20','2027.0.0-alpha.21','2027.0.0-alpha.22','2027.0.0-alpha.23','2027.0.0-alpha.24','2027.0.0-alpha.25','2027.0.0-alpha.26','2027.0.0-alpha.27','2027.0.0-alpha.28'):
            report['skill_version'] = old_version
    artifact = files(report, ledger)
    binding=dest/'subject-check.json'
    if action=='count':
        dest = new_dir(dest)
        au.write_new(binding,au.canonical(subject_check(buyer_id,secrets.token_hex(16)))+'\n')
        for name,value in artifact.items():
            au.write_new(dest/name,value)
    require(binding.is_file() and not binding.is_symlink(), 'Missing or linked subject check')
    saved=au.read_object(binding)
    expected=subject_check(buyer_id,saved.get('salt'))
    require(hmac.compare_digest(au.canonical(saved).encode(),au.canonical(expected).encode()),
            'This report belongs to a different local subject or the binding changed')
    for name,value in artifact.items():
        path=dest/name
        require(path.is_file() and not path.is_symlink() and path.read_bytes()==value.encode(),
                'Report does not match the requested source window. Check inputs and files')
    output='frequency.md'
    existing=sorted(dest.glob('selected-*.json'))
    if existing or action=='lookup':
        # Build the index once, even when the investigator has opened many fields.
        entries={row['id']:row for row in ledger}
        records=defaultdict(list)
        for row in au.records_from(archive,au.date_value(cutoff),industry):
            records[row['source_record_sha256']].append(row)
        def source_text(key):
            source=selected_value(report,entries,records,key)
            return json.dumps(source,ensure_ascii=False,indent=2)+'\n'
        for path in existing:
            key=path.stem.removeprefix('selected-')
            require(path.is_file() and not path.is_symlink() and path.read_bytes()==source_text(key).encode(),
                    'Linked or altered source selection. Rebuild from the original archive')
        if action=='lookup':
            value=source_text(ref)
            output='selected-'+ref+'.json'
            au.write_new(dest/output,value)
    return {'status':'verified', 'model_calls':0, 'read':output,
            'survey_timestamps':report['survey_tags']['timestamps'],
            'feedback_timestamps':report['literal_mentions']['timestamps'] if terms else None,
            'independent_events_verified':False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    for action in ('count','verify','lookup','demo'):
        cmd=sub.add_parser(action)
        cmd.add_argument('--dir',type=Path,required=True)
        if action!='demo':
            cmd.add_argument('--profiles-dir')
            cmd.add_argument('--buyer-id',required=True)
            cmd.add_argument('--industry',choices=sorted(au.INDUSTRIES),required=True)
            cmd.add_argument('--since')
            cmd.add_argument('--cutoff',required=True)
            cmd.add_argument('--term',action='append',default=[])
            if action=='lookup':
                cmd.add_argument('--ref',required=True)
    args=parser.parse_args(argv)
    try:
        if args.action=='demo':
            result=run('count',args.dir,ROOT/'examples/profiles','demo-rich',
                       'domestic_hotel','2026-01-01',terms=['退改','费用','赔偿'])
            require((args.dir.expanduser()/'frequency.md').read_bytes()==(ROOT/'examples/frequency-demo.md').read_bytes(),
                    'Synthetic example output differs')
            result['synthetic']=True
        else:
            result=run(args.action,args.dir,au.resolve_root(args.profiles_dir),args.buyer_id,
                       args.industry,args.cutoff,args.since,args.term,ref=getattr(args,'ref',None))
        print(json.dumps(result,ensure_ascii=False))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError) as exc:
        parser.error(str(exc) if isinstance(exc,au.InputError) else 'Check local profile, window, terms and output files')
    return 0


if __name__=='__main__':
    raise SystemExit(main())
