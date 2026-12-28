import copy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import replay_updates as replay


class PublicReplay(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name) / 'changes'

    def test_offline_only_and_no_private_profiles(self):
        with patch('socket.socket', side_effect=AssertionError('no network')), \
             patch('authentic_user.resolve_root', side_effect=AssertionError('no private profiles')):
            result = replay.replay(self.directory)
        self.assertEqual((result['raw_pass'], result['final_pass'], result['posthoc_pass']), (16, 16, 16))
        self.assertEqual(result['review_decisions']['kept'], 24)
        self.assertEqual(result['model_calls'], 0)
        self.assertFalse(result['semantic_accuracy_certified'])
        self.assertEqual(len(list(self.directory.glob('A*/interview.md'))), 16)
        self.assertEqual((self.directory/'change-demo.md').read_bytes(), replay.EXAMPLE.read_bytes())
        for file in self.directory.glob('A*/interview.md'):
            text = file.read_text()
            for forbidden in ('HIDDEN_FUTURE_SYNTHETIC', 'buyer_id', '仅凭所选资料无法确定个人优先顺序', '脚本对照'):
                self.assertNotIn(forbidden, text)
        with self.assertRaises(replay.au.InputError):
            replay.replay(self.directory)

    def test_current_report_reuses_only_frozen_synthetic_answers(self):
        with patch('socket.socket',side_effect=AssertionError('no network')), \
             patch('authentic_user.resolve_root',side_effect=AssertionError('no private profiles')):
            result=replay.replay(self.directory,current_report=True)
        self.assertEqual(result['model_calls'],0)
        self.assertEqual(result['final_pass'],16)
        self.assertEqual(result['current_report_citations'],
                         dict(judgments=24,clauses=48,candidate_only=1,split_citations=2,
                              target_quote_used=24,unknown_without_claims=4))
        jobs,saved = replay.inputs()
        for rid,job in jobs.items():
            d = self.directory/rid
            read = replay.au.read_object
            self.assertEqual(read(d/'evidence.json')['evidence'],job['bundle']['evidence'])
            self.assertEqual(read(d/'answer.json')['wire_answer'],saved[rid]['answer'])
            review=read(d/'review.json')
            if job['phase']!='unknown':
                self.assertEqual(read(d/'review.original.json'),saved[rid]['review'])
                self.assertEqual(result['hand_authored_personal_checks'],12)
                for item in review['items']:
                    item.pop('personal_check')
                    mark = item.pop('detail_check')
                    self.assertEqual(mark['state'],'retained' if item['atom_index']==1 else 'not_applicable')
                self.assertEqual(read(d/'review-audit.json')['lead_only_count'],0)
            self.assertEqual(review,saved[rid]['review'])
            self.assertEqual(read(d/'evidence.json')['skill_version'],replay.au.VERSION)
            body=(d/'interview.md').read_text()
            self.assertNotIn('HIDDEN_FUTURE_SYNTHETIC',body)
            if job['phase']=='unknown':
                self.assertNotIn('核实提示',body)
                self.assertNotIn('历史证据',body)
            else:
                hint=body.split('给访谈员的核实提示')[1].split('## 历史证据')[0]
                self.assertIn(job['ref'],hint)
        example=(self.directory/'A012/interview.md').read_text()
        first,history=example.split('## 对历史记录的概括')
        self.assertNotIn('F012',first)
        self.assertIn('2024年8月〔F012〕，本人',history)
        self.assertIn('异地还车〔F010〕。',history)

    def test_reject_modified_review_before_writing(self):
        saved = replay.au.read_object(replay.FIXTURE)
        saved['cases']['A001']['review']['items'].append({})
        altered = self.directory.parent/'wrong.json'
        altered.write_text(json.dumps(saved))
        with patch.object(replay, 'FIXTURE', altered), self.assertRaises(replay.au.InputError):
            replay.replay(self.directory)
        self.assertFalse(self.directory.exists())

    def test_comparison_uses_actual_final_text_and_time_scoped_uncertainty(self):
        jobs, _ = replay.inputs()
        replay.replay(self.directory)
        page = (self.directory/'change-demo.md').read_text()
        for rid, job in jobs.items():
            if job['bundle']['industry_filter'] != 'domestic_hotel':
                continue
            report = (self.directory/rid/'interview.md').read_text()
            self.assertIn(rid+'/interview.md', page)
            if job['phase'] == 'unknown':
                self.assertNotIn('## 历史证据', report)
                self.assertIn('可见资料不足以确认具体金额', report)
                continue
            wire = replay.au.read_object(self.directory/rid/'answer.final.json')['wire_answer']
            text = wire['hypotheses'][0]['text']
            self.assertIn(text, page)
            self.assertIn(text, report)
            if 'no_clear_priority' in wire['unknowns']:
                self.assertIn('本人这次会把什么放在第一位', report)

    def test_posthoc_is_stricter_and_does_not_replace_original(self):
        jobs, saved = replay.inputs()
        for rid, job in jobs.items():
            wire = copy.deepcopy(saved[rid]['answer'])
            if job['phase'] == 'unknown':
                wire['unknowns'] = ['missing_amount']
            elif job['phase'] == 'companion':
                wire['summaries'][0]['source_refs'] = ['F022']
            else:
                continue
            self.assertTrue(replay.uc.measure(job, wire)['pass'])
            self.assertFalse(replay.extra_check(job, wire))


if __name__ == '__main__':
    unittest.main()
