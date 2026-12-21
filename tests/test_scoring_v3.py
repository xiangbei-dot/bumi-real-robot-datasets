"""Synthetic inputs for split criteria and explicitly waived human review."""
import copy
import tempfile
import unittest
from pathlib import Path
from test_review_loop import loop, v2_bundle, semantic


def data():
    b = v2_bundle(2)
    b['schema_version'] = 3
    for row in b['rows']:
        old = row.pop('评测考点')
        row['考察维度'] = ['感知理解', '语音表现']
        for name in ['感知理解', '调用管理', '回复质量', '语音表现', '动作交互']:
            row[name + '考点'] = (['人工评分'] if name == '语音表现'
                                   else old.get(name, 'N/A'))
    return b


class ScoringV3Tests(unittest.TestCase):
    def test_split_columns_and_mandatory_speech_are_valid(self):
        b = data()
        report = loop.check_bundle(b, semantic(b))
        self.assertFalse(report['blocking'], report['issues'])
        self.assertEqual(report['dimension_coverage']['语音表现']['turns'], 2)
        self.assertNotIn('语音表现', report['dimension_balance']['dimensions'])


    def test_manual_marker_is_the_only_speech_entry(self):
        for value in (['按通用语音标准填写现场观察。'], ['人工评分','发音清晰'], ['1. 人工评分'], ['2'], ['待评'], ['N/A'], 'N/A', [], [2], '人工评分'):
            with self.subTest(value=value):
                b = data()
                b['rows'][0]['语音表现考点'] = value
                report = loop.check_bundle(b, semantic(b))
                self.assertTrue(report['blocking'])
                self.assertTrue(any(x['rule']=='SCO04' and x['row_id']=='1/1' for x in report['issues']))

    def test_voice_score_or_second_column_cannot_be_preset(self):
        for key, value in [('语音表现', '人工评分'), ('语音表现分数', 0), ('语音评分', 2), ('语音现场观察', '无问题')]:
            with self.subTest(key=key):
                b = data()
                b['rows'][0][key] = value
                report = loop.check_bundle(b, semantic(b))
                self.assertTrue(any(x['rule']=='SCO04' and x['row_id']=='1/1' and x['blocking'] for x in report['issues']))

    def test_manual_voice_review_has_no_numbered_voice_target(self):
        b = data()
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)/'run'
            loop.init_run(run,b)
            loop.sample_run(run,semantic(b))
            page = loop.review_html(run,'test-only')
            self.assertIn('语音表现：人工评分',page)
            self.assertNotIn('<li>人工评分</li>',page)

    def test_missing_speech_and_merged_criteria_are_rejected(self):
        b = data()
        b['rows'][0]['考察维度'].remove('语音表现')
        b['rows'][0]['语音表现考点'] = 'N/A'
        self.assertTrue(loop.check_bundle(b, semantic(b))['blocking'])
        b = data()
        b['rows'][0]['评测考点'] = {}
        self.assertTrue(loop.check_bundle(b, semantic(b))['blocking'])

    def test_call_management_maps_real_assertions_without_renaming_tools(self):
        b = data()
        b['rows'][0]['考察维度'].append('调用管理')
        b['rows'][0]['调用管理考点'] = ['成功调用demo_read。']
        b['tool_catalog']['tools']['demo_read'] = {
            'entry': 'voice', 'parameters': {'type': 'object', 'properties': {}, 'additionalProperties': False}}
        b['assertions']['1/1'] = {'tools': [{'name': 'demo_read', 'arguments': {}}]}
        self.assertFalse(loop.check_bundle(b, semantic(b))['blocking'])
        b['rows'][0]['考察维度'].remove('调用管理')
        b['rows'][0]['调用管理考点'] = 'N/A'
        self.assertTrue(loop.check_bundle(b, semantic(b))['blocking'])

    def test_wrong_column_type_is_rejected_without_crash(self):
        b = data()
        b['rows'][0]['语音表现考点'] = {'invalid': 'object'}
        self.assertTrue(loop.check_bundle(b, semantic(b))['blocking'])

    def test_legacy_v2_is_not_silently_migrated(self):
        b = v2_bundle(2)
        before = copy.deepcopy(b)
        self.assertFalse(loop.check_bundle(b, semantic(b))['blocking'])
        self.assertEqual(b, before)
        self.assertIn('工具调用', loop.check_bundle(b, semantic(b))['dimension_coverage'])

    def test_finalize_needs_authorization_and_current_full_review(self):
        b = data()
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / 'run'
            loop.init_run(run, b)
            for reason, review in [('', semantic(b)), ('User explicitly requested no sample.', None)]:
                with self.assertRaises(loop.LoopError):
                    loop.finalize_without_review(run, review, reason)
            stale = semantic(b)
            stale['dataset_hash'] = 'stale'
            with self.assertRaises(loop.LoopError):
                loop.finalize_without_review(run, stale, 'User explicitly requested no sample.')
            self.assertEqual(loop.status(run)['stage'], 'checking')

    def test_explicit_skip_preserves_zero_human_coverage_and_rule_snapshot(self):
        b = data()
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / 'run'
            loop.init_run(run, b)
            result = loop.finalize_without_review(run, semantic(b), 'User explicitly requested no sample.')
            self.assertEqual(result['stage'], 'completed')
            state = loop.status(run)
            self.assertEqual(state['reviews'], {})
            self.assertEqual(state['batches'], [])
            self.assertTrue((run / state['human_review_waiver']['rules_snapshot']).exists())
            self.assertIn('跳过人工抽检', (run / 'final-report.md').read_text(encoding='utf-8'))

    def test_skip_cannot_bypass_submitted_failures(self):
        b = data()
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / 'run'
            loop.init_run(run, b)
            batch = loop.sample_run(run, semantic(b))
            feedback = {'batch_id': batch['id'], 'dataset_hash': batch['dataset_hash'],
                        'completed': True, 'reviewer': 'synthetic-human',
                        'entries': [{'id': key, 'result': 'fail', 'note': 'Synthetic unresolved issue.'}
                                    for key in batch['new_ids']]}
            loop.submit_feedback(run, feedback)
            with self.assertRaises(loop.LoopError):
                loop.finalize_without_review(run, semantic(b), 'Skip review.')


if __name__ == '__main__':
    unittest.main()
