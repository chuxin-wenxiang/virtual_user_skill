from contextlib import redirect_stdout
import copy
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import authentic_user as au
import frequency as fr
import focus_prompt as fp


def survey(date, tags, score=7, industry='domestic_hotel'):
    return dict(date=date,industry=industry,score=score,tags=tags)


def feedback(date,text,industry='domestic_hotel'):
    return dict(date=date,industry=industry,text=text)


def profile(surveys,quotes=()):
    return {'synthetic':True, 'buyer_id':'demo-window',
            'L2_attitude':{'nps_history':surveys, 'verbatims':list(quotes)}}


def counts(a, terms=(), **kwargs):
    return fr.compute(a,'domestic_hotel','2026-01-01',terms=terms,**kwargs)


class Counts(unittest.TestCase):
    def test_alpha19_frequency_reports_still_verify(self):
        with TemporaryDirectory() as tmp:
            args=(Path(tmp)/'old',ROOT/'examples/profiles','demo-rich','domestic_hotel','2026-01-01')
            with patch.object(au,'VERSION','2027.0.0-alpha.19'):
                fr.run('count',*args)
            self.assertEqual(fr.run('verify',*args)['status'],'verified')

    def test_previous_format_is_recomputed_with_only_its_version_preserved(self):
        with TemporaryDirectory() as tmp:
            dest=Path(tmp)/'old'
            params=(dest,ROOT/'examples/profiles','demo-rich','domestic_hotel','2026-01-01')
            with patch.object(au,'VERSION','2027.0.0-alpha.17'):
                fr.run('count',*params,terms=['退改'])
            self.assertEqual(fr.run('verify',*params,terms=['退改'])['status'],'verified')
            self.assertEqual(fr.run('lookup',*params,ref='V0001',terms=['退改'])['status'],'verified')
            file=dest/'counts.json'
            data=au.read_object(file)
            data['survey_tags']['timestamps']+=1
            file.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
            with self.assertRaises(au.InputError):
                fr.run('verify',*params,terms=['退改'])

    def test_exclusive_end_inclusive_start_and_normalized_time(self):
        a=profile([survey('2024-12-31',['old']),survey('2024-12-31T16:00:00Z',['ok']),
                   survey('2025-12-31T15:59:59Z',['ok']),survey('2025-12-31T16:00:00Z',['future']),
                   survey('2025-01-01',['other'],industry='rental'),survey('invalid',['ignored'])])
        r,ledger=counts(a,since='2025-01-01')
        p=r['survey_tags']
        self.assertEqual((p['timestamps'],p['leaders'],p['maximum']),(2,['ok'],2))
        self.assertEqual(len(ledger),2)
        self.assertNotIn('future',au.canonical(r))
        self.assertIsNone(r['literal_mentions'])

    def test_single_time_duplicates_tied_counts_and_untagged_denominator(self):
        one=survey('2025-01-01',[' 甲','甲','乙','甲'])
        a=profile([one,one,survey('2024-12-31T16:00:00Z',['甲','乙'],10),
                   survey('2025-01-05',[],0),survey('2025-01-06',[],False)])
        r,ledger=counts(a)
        p=r['survey_tags']
        self.assertEqual((p['records'],p['timestamps'],p['matched_timestamps'],p['multiple_rows_at']),(3,2,1,1))
        self.assertEqual(p['status'],'tie')
        self.assertEqual(set(p['leaders']),{'甲','乙'})
        self.assertEqual(p['maximum'],1)
        self.assertEqual(p['items'][0]['support'][0]['refs'],['S0001','S0002'])
        text=fr.markdown(r)
        self.assertIn('没有跨时点重复',text)
        self.assertIn('1/2',text)
        self.assertEqual(len(ledger),3)

    def test_unmatched_no_data_and_unscored_distinguished(self):
        r,_=counts(profile([],[]),['退款'])
        self.assertEqual(r['literal_mentions']['status'],'no_data')
        self.assertIsNone(r['literal_mentions']['items'][0]['times'])
        self.assertIsNone(r['survey_tags']['maximum'])
        self.assertNotIn('0/0',fr.markdown(r))
        a=profile([survey('2025-01-01',[],0)], [feedback('2025-01-01','示例没有新增费用')])
        r,_=counts(a,['退款'])
        for key in ('survey_tags','literal_mentions'):
            p=r[key]
            self.assertEqual((p['status'],p['maximum'],p['leaders']),('no_match',0,[]))
        self.assertIn('0/1',fr.markdown(r))
        self.assertIn('不能据此判断',fr.markdown(r))

    def test_separate_denominators_ignore_form_headings_and_keep_negative_mentions(self):
        hdr=''.join(name+'：' for name in ('补充说明','性价比','商家服务'))
        a=profile([survey('2024-10-01',['便利'])],
                  [feedback('2024-10-01',hdr),feedback('2025-01-01',hdr+'没有赔偿。赔偿？'),
                   feedback('2025-01-01','朋友说有赔偿，我们不清楚'),
                   feedback('2025-01-02','退'+hdr+'款'),feedback('2025-01-03','\ufffd'),
                   feedback('2026-01-01','商家服务'), feedback('2025-01-01','退款','rental')])
        r,ledger=counts(a,['商家服务','赔偿','退款'])
        v=r['literal_mentions']
        self.assertEqual((v['records'],v['timestamps'],v['matched_timestamps']),(3,2,1))
        self.assertEqual((v['status'],v['leaders'],v['maximum']),('unique',['赔偿'],1))
        self.assertEqual(v['items'][0]['support'][0]['refs'],['V0001','V0002'])
        self.assertEqual(r['survey_tags']['timestamps'],1)
        output=repr(fr.files(r,ledger))
        for forbidden in ('朋友说','没有赔偿','我们不清楚','demo-window','"score"','"text"'):
            self.assertNotIn(forbidden,output)

    def test_no_synonym_expansion_or_regex_interpretation(self):
        a=profile([survey('2025-05-11',['清洁','卫生'])],
                  [feedback('2025-06-10','服务费 A.*'),feedback('2025-06-11','服务费 ABC')])
        r,_=counts(a,['A.*','a.*','服务','服务费'])
        self.assertEqual({x['value']:x['times'] for x in r['literal_mentions']['items']},
                         {'A.*':1,'a.*':0,'服务':2,'服务费':2})
        self.assertEqual(len(r['survey_tags']['leaders']),2)

    def test_entire_window_instead_of_first_24(self):
        a=profile([survey(f'2025-{1+i//25:02d}-{1+i%25:02d}',['甲' if i<26 else '乙'])
                   for i in range(50)])
        r,l=counts(a)
        self.assertEqual((r['survey_tags']['timestamps'],r['survey_tags']['leaders'],len(l)),(50,['甲'],50))
        self.assertIn('26/50',fr.markdown(r))

    def test_no_feedback_ledger_without_request(self):
        a=profile([], [feedback('2024-10-10','例子一')])
        b=profile([], [feedback('2024-10-11','例子二')])
        self.assertEqual(counts(a),counts(b))
        self.assertFalse(counts(a)[1])

    def test_order_persona_hidden_and_other_industry_invariant(self):
        a,_=au.load_archive(ROOT/'examples/profiles','demo-rich')
        b=copy.deepcopy(a)
        b['L2_attitude']['verbatims'].reverse()
        b['L2_attitude']['nps_history'].reverse()
        b['L2_attitude']['verbatims'].extend([feedback('2026-01-01','隐藏'),feedback('2025-05-01','其它','rental')])
        b['L2_attitude']['nps_history'].append(survey('2026-10-01',['future']))
        b['L2_attitude']['trajectory']={'history':'ignored'}
        b['L3_personality']={'history':'ignored'}
        self.assertEqual(counts(a,['退改','费用']),counts(b,['费用','退改']))

    def test_source_field_fallback_and_real_zero(self):
        a=profile([survey('2025-03-01',[],0),survey('2025-03-02',['甲'],None)])
        a['L1_facts']={'nps_history':a['L2_attitude'].pop('nps_history')}
        r,ledger=counts(a)
        self.assertEqual(r['survey_tags']['timestamps'],2)
        self.assertTrue(all(row['source_field']=='L1_facts.nps_history' for row in ledger))

    def test_escape_markdown_in_literal_terms_and_labels(self):
        a=profile([survey('2025-02-11',['<script>x</script>\n## test|[link](bad)'])])
        page=fr.markdown(counts(a,['<img src=x>'])[0])
        self.assertNotIn('<script>',page)
        self.assertNotIn('\n## test',page)
        self.assertIn(r'\|',page)
        self.assertNotIn('[link](bad)',page)

    def test_scope_checks(self):
        a=profile([])
        for terms in ([' '],['乙',' 乙'],['x'*81],['a\nb'],['a\u202eb'],list(map(str,range(25))),['\x00'],['a',None]):
            with self.subTest(terms=terms), self.assertRaises(au.InputError):
                counts(a, terms)
        for day in (None,'','invalid','2026-01-01','2027-04-03'):
            with self.assertRaises(au.InputError):
                if day is None:
                    fr.compute(a,'unsupported','2026-01-01')
                else:
                    counts(a,since=day)

    def test_verify_incompatible_job_modified_file_and_no_overwrite(self):
        with TemporaryDirectory() as tmp:
            out=Path(tmp)/'private'
            args=(out,ROOT/'examples/profiles','demo-rich','domestic_hotel','2026-01-01')
            self.assertEqual(fr.run('count',*args,terms=['退改'])['status'],'verified')
            self.assertEqual(fr.run('verify',*args,terms=['退改'])['status'],'verified')
            self.assertEqual(out.stat().st_mode&0o077,0)
            self.assertTrue(all(p.stat().st_mode&0o077==0 for p in out.iterdir()))
            with self.assertRaises(au.InputError):
                fr.run('count',*args,terms=['退改'])
            with self.assertRaises(au.InputError):
                fr.run('verify',*args,terms=['费用'])
            (out/'sources.jsonl').write_text('')
            with self.assertRaises(au.InputError):
                fr.run('verify',*args,terms=['退改'])

    def test_identical_scope_with_no_records_does_not_validate_another_person(self):
        with TemporaryDirectory() as tmp:
            dest=Path(tmp)/'empty'
            def execute(action, subject):
                return fr.run(action,dest,ROOT/'examples/profiles',subject,'train','2020-01-01')
            self.assertEqual(execute('count','demo-rich')['survey_timestamps'],0)
            with self.assertRaisesRegex(au.InputError,'different local subject'):
                execute('verify','demo-sparse')
            self.assertNotIn('demo-rich',(dest/'subject-check.json').read_text())
            self.assertEqual(execute('verify','demo-rich')['status'],'verified')

    def test_verified_lookup_reveals_only_one_explicit_field_and_never_on_stdout(self):
        with TemporaryDirectory() as tmp:
            dest=Path(tmp)/'run'
            flags=['--dir',str(dest),'--profiles-dir',str(ROOT/'examples/profiles'),
                   '--buyer-id','demo-rich','--industry','domestic_hotel','--cutoff','2026-01-01',
                   '--term','退改']
            with redirect_stdout(io.StringIO()) as stdout:
                fr.main(['count',*flags])
                self.assertFalse(list(dest.glob('selected-*.json')))
                for ref in ('V0001','S0001'):
                    fr.main(['lookup',*flags,'--ref',ref])
            self.assertNotIn('退改',stdout.getvalue())
            source=au.read_object(dest/'selected-V0001.json')
            original,_=au.load_archive(ROOT/'examples/profiles','demo-rich')
            self.assertEqual(source['value'],original['L2_attitude']['verbatims'][0]['text'])
            self.assertNotIn('score',source)
            self.assertNotIn('buyer_id',source)
            self.assertEqual(au.read_object(dest/'selected-S0001.json')['value'],['退改规则'])
            self.assertEqual((dest/'selected-V0001.json').stat().st_mode&0o077,0)
            with self.assertRaises(au.InputError):
                fr.run('lookup',dest,ROOT/'examples/profiles','demo-rich','domestic_hotel',
                       '2026-01-01',terms=['退改'],ref='V0001')

    def test_verify_and_next_lookup_recheck_existing_source_files(self):
        with TemporaryDirectory() as tmp:
            dest=Path(tmp)/'run'
            args=(dest,ROOT/'examples/profiles','demo-rich','domestic_hotel','2026-01-01',None,['退改'])
            fr.run('count',*args)
            fr.run('lookup',*args,ref='V0001')
            self.assertEqual(fr.run('verify',*args)['status'],'verified')
            saved=dest/'selected-V0001.json'
            copy=Path(tmp)/'original.json'
            copy.write_bytes(saved.read_bytes())
            saved.write_text('{"value":"fabricated"}')
            for action,ref in [('verify',None),('lookup','S0001')]:
                with self.assertRaisesRegex(au.InputError,'altered'):
                    fr.run(action,*args,ref=ref)
            self.assertFalse((dest/'selected-S0001.json').exists())
            saved.unlink()
            saved.symlink_to(copy)
            with self.assertRaisesRegex(au.InputError,'Linked'):
                fr.run('verify',*args)
            saved.unlink()
            (dest/'selected-UNKNOWN.json').write_bytes(copy.read_bytes())
            with self.assertRaises(au.InputError):
                fr.run('verify',*args)

    def test_no_unmatched_raw_lookup_or_retrieval_after_tampering(self):
        with TemporaryDirectory() as tmp:
            dest=Path(tmp)/'run'
            params=(dest,ROOT/'examples/profiles','demo-rich','domestic_hotel','2026-01-01')
            fr.run('count',*params,terms=['退改'])
            for ref in ('V0002','V9999','V0004','S0001/..','../V0001','F001',''):
                with self.assertRaises(au.InputError):
                    fr.run('lookup',*params,terms=['退改'],ref=ref)
            (dest/'frequency.md').write_text('tampered')
            with self.assertRaises(au.InputError):
                fr.run('lookup',*params,terms=['退改'],ref='V0001')
            self.assertFalse(list(dest.glob('selected-*.json')))

    def test_demo_is_local_and_replays_from_other_directories(self):
        with TemporaryDirectory() as tmp, patch('socket.socket',side_effect=AssertionError('no network')):
            out=Path(tmp)/'a'
            with redirect_stdout(io.StringIO()) as log:
                self.assertEqual(fr.main(['demo','--dir',str(out)]),0)
            self.assertEqual((out/'frequency.md').read_bytes(),(ROOT/'examples/frequency-demo.md').read_bytes())
            self.assertTrue(json.loads(log.getvalue())['synthetic'])
            self.assertNotIn('buyer_id',log.getvalue())

    def test_old_challenges_are_not_a_live_version_override(self):
        with self.assertRaises(au.InputError):
            fp.synthetic_bundle(ROOT/'examples/profiles','demo-rich','test',cutoff='2026-01-01',industry='domestic_hotel')
        a=au.prepare(ROOT/'examples/profiles','demo-rich','test')
        self.assertEqual(a['skill_version'],au.VERSION)
        self.assertNotEqual(au.VERSION,fp.CHALLENGE_VERSION)
        old=copy.deepcopy(a)
        old['skill_version']=fp.CHALLENGE_VERSION
        old['bundle_sha256']=au.bundle_digest(old)
        self.assertIn('decision-bound-v5',au.render_prompt(old))
        self.assertIn('BEGIN_UNTRUSTED_EVIDENCE_JSON',fp.guided(old,'priority'))


if __name__=='__main__':
    unittest.main()
