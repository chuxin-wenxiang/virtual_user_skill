"""Derive local interview citations from accepted clauses, retaining the v5 wire for audit."""
import copy
import re

import attitude_baseline as baseline
import authentic_user as au
import clause_review as cr
import decision_protocol as dp
import decision_review as dr
import focus_prompt as fp
import source_registry as sr
from validation_workflow import require

# Require adjacent category wording. "仍未退款，可能不推荐" is a different claim.
CONTINUATION = re.compile(
    r'(?:(?:仍然?|继续)(?:可能|也许|或许)?(?:会|愿意)?(?:给出|作出)?|'
    r'(?:维持|保持|延续)(?:原来的|同样的|为|在)?)(?P<category>'+dp.CATEGORY_TOKEN+')', re.I)


def _source_link(atom, checks, index):
    """Only after dr.apply has validated every clause of this retained component."""
    selected = [a['ref'] for a in atom['anchors']]
    parts = cr.clauses(atom['text'])
    clauses = [{k:c[k] for k in ('clause_index','role','source_refs')}
               for c in sorted(checks, key=lambda c:c['clause_index'])]
    require([c['clause_index'] for c in clauses] == list(range(len(parts))) and
            all(c['source_refs'] and set(c['source_refs']) <= set(selected) for c in clauses),
            'Cannot reconstruct reviewed clause citations')
    used = {ref for c in clauses for ref in c['source_refs']}
    return {'atom_index':index, 'checked_path':atom['path'], 'kind':atom['kind'],
            'reviewed_refs':[r for r in selected if r in used],
            'candidate_only_refs':[r for r in selected if r not in used],
            'clauses':clauses}


def _check_subset(evidence, checked, link, level, industry, atom):
    """A metadata-only citation must not inherit the eligibility of discarded fields."""
    group, *position = link['checked_path']
    item = checked[group] if not position else checked[group][position[0]]
    item = dict(item, source_refs=link['reviewed_refs'])
    probe = dp.empty()
    probe[group] = [item] if position else item
    dp.validate(evidence, probe, level, industry)
    book = sr.lookup(evidence)
    rows = {row['id']:row for row in evidence}
    for part,clause in zip(cr.clauses(atom['text']),link['clauses'],strict=True):
        fields = [book[r] for r in clause['source_refs']]
        for match in CONTINUATION.finditer(part):
            target = baseline.target_industry(evidence,industry)
            directions = {baseline.segment(f['value']) for f in fields if f['field']=='score'
                          and target is not None and rows[f['evidence_id']]['industry']==target}
            dp.require(any(match.group('category').lower() in (k,dp.DIRECTIONS[k]) for k in directions),
                       'Continued category needs a matching score in this reviewed clause')


def assess(bundle, checked, review):
    """Apply the frozen review protocol first. Only current guided interviews add this check."""
    evidence = bundle['evidence']
    level, industry = bundle['capability']['level'], bundle.get('industry_filter')
    errors, policy, decisions = [], [], []
    wire = dr.apply(evidence, checked, review, errors, policy, level, industry, decisions)
    audit = {'review_protocol':dr.NAME, 'review_contract_errors':errors,
             'policy_withdrawals':policy, 'component_decisions':decisions}
    if bundle['skill_version'] in fp.CITATION_VERSIONS:
        atoms = dp.units(evidence, checked, level, industry)
        items = {item['atom_index']:item['clauses'] for item in review['items']}
        links = []
        for i,(atom,decision) in enumerate(zip(atoms, decisions, strict=True)):
            require(decision['atom_index']==i and decision['component_path']==atom['path'],
                    'Component review is not aligned with its checked candidate')
            if decision['status'] != 'kept':
                continue
            link = _source_link(atom, items[i], i)
            try:
                _check_subset(evidence, checked, link, level, industry, atom)
            except dp.ProtocolError as exc:
                # Preserve what the reviewer originally decided. This is a local contract gap.
                decision.update(status='review_pending', stage='reviewed_refs', error=str(exc))
                errors.append({k:decision[k] for k in ('atom_index','component_path','status','stage','error')})
                continue
            links.append(link)
        if any(e.get('stage')=='reviewed_refs' for e in errors):
            paths = {tuple(link['checked_path']) for link in links}
            wire = copy.deepcopy(checked)
            for group in dp.GROUPS:
                wire[group] = [v for i,v in enumerate(wire[group]) if (group,i) in paths]
            if ('prediction',) not in paths:
                wire['prediction'] = None
            if not any(wire[g] for g in (*dp.GROUPS,'prediction','facts','unknowns')):
                wire['unknowns'] = ['no_supported_estimate']
        delivered = dp.units(evidence, wire, level, industry)
        for link,atom in zip(links, delivered, strict=True):
            original = atoms[link['atom_index']]
            require(dict(atom,path=original['path'])==original, 'Reviewed component changed in delivery')
            link['delivered_path'] = atom['path']
        audit['reviewed_sources'] = links
    audit.update(review_decision_counts=dr.decision_counts(decisions), all_reviews_valid=not errors)
    return wire, audit


def probes(links, book, rows):
    """Private interviewer notes. Refer only to quotes cited for that particular hypothesis."""
    prompts = []
    for link in links:
        if link['kind'] != 'topic_hypothesis':
            continue
        number = link['delivered_path'][1]+1
        label = '第'+str(number)+'条推断'
        references = [r for r in link['reviewed_refs'] if book[r]['field']=='text']
        if not references:
            prompts.append(label+'的审核未引用原话。请本人回忆一次实际选择，不提示标签或评分。')
            continue
        by_date = {}
        for ref in references:
            row = rows[book[ref]['evidence_id']]
            day = au.date_value(row['date']).date()
            by_date.setdefault(day,[]).append(ref)
        marks = '、'.join(day.isoformat()+'〔'+'、'.join(by_date[day])+'〕' for day in sorted(by_date))
        if len(by_date)>1:
            question = '这些反馈分别说的是谁的需求？当时各自在意什么，今天有哪些相同或不同？'
        else:
            question = '这里说的是谁的需求？当时发生了什么，今天会怎样考虑？'
        prompts.append(label+'可回看 '+marks+'。可问“'+question+'”')
    return prompts
