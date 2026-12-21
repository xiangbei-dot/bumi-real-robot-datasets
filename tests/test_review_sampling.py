"""Synthetic behavioral tests for a single shared review budget."""
import copy
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

from test_review_loop import loop, bundle, semantic


class ReviewSamplingTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.run = Path(directory.name) / 'run'

    def start(self, count=75):
        self.data = bundle(count)
        loop.init_run(self.run, self.data)
        return loop.sample_run(self.run, semantic(self.data))

    def submit(self, batch, failures=()):
        failures = set(failures)
        return loop.submit_feedback(self.run, {
            'batch_id': batch['id'], 'dataset_hash': batch['dataset_hash'],
            'reviewer': 'synthetic-human', 'completed': True,
            'entries': [{'id': key, 'result': 'fail' if key in failures else 'pass',
                         'note': '合成质量问题' if key in failures else ''}
                        for key in batch['regression_ids'] + batch['new_ids']]})

    def revise(self, batch, sample_size=None):
        revised = copy.deepcopy(self.data)
        if sample_size is not None:
            revised['requirements']['sample_size'] = sample_size
        # Simulates whole-dataset same-class repairs, including already passed rows.
        for row in revised['rows']:
            number = len(row['主观考点'].splitlines()) + 1
            row['主观考点'] += f'\n{number}. 合成修订的明确判据。'
        resolution = {'batch_id': batch['id'], 'inspected_ids': loop.row_ids(revised),
                      'rules': [{'description': '全量同类复核', 'evidence': '合成人工反馈'}],
                      'summary': '全量排查并修订，历史人工结论不改写。'}
        state = loop.revise_run(self.run, revised, resolution)
        self.data = revised
        return loop.sample_run(self.run, semantic(revised, state['batch_rules']))

    def test_five_repairs_and_fifteen_new_turns_share_twenty_slots(self):
        first = self.start()
        failed = first['new_ids'][:5]
        self.submit(first, failed)
        second = self.revise(first)
        self.assertEqual(set(second['regression_ids']), set(failed))
        self.assertEqual(len(second['new_ids']), 15)
        self.assertEqual(len(second['regression_ids'] + second['new_ids']), 20)
        self.assertFalse(set(first['new_ids']) & set(second['new_ids']))
        page = loop.review_html(self.run, 'synthetic-token')
        self.assertEqual(len(re.findall(r'<select[^>]*name="result:', page)), 20)

    def test_changed_passed_rows_and_new_rules_do_not_reenter_human_sample(self):
        first = self.start()
        failed = first['new_ids'][:2]
        self.submit(first, failed)
        original_reviews = copy.deepcopy(loop.status(self.run)['reviews'])
        snapshot = loop.rules_snapshot()
        snapshot['instructions']['synthetic-new-rule'] = 'new semantic requirements'
        with patch.object(loop, 'rules_snapshot', return_value=snapshot):
            second = self.revise(first)
        state = loop.status(self.run)
        passed = set(first['new_ids']) - set(failed)
        self.assertFalse(passed & set(second['regression_ids'] + second['new_ids']))
        self.assertEqual(state['reviews'], original_reviews)
        self.assertEqual(set(state['regression']), set(failed))

    def test_repaired_turn_once_passed_is_excluded_from_later_rounds(self):
        first = self.start()
        repaired = first['new_ids'][0]
        self.submit(first, [repaired])
        second = self.revise(first)
        new_failure = second['new_ids'][0]
        self.submit(second, [new_failure])
        third = self.revise(second)
        self.assertNotIn(repaired, third['regression_ids'] + third['new_ids'])
        self.assertEqual(third['regression_ids'], [new_failure])
        self.assertEqual(len(third['new_ids']), 19)

    def test_small_remaining_pool_does_not_pad_with_passed_turns(self):
        first = self.start(25)
        failed = first['new_ids'][:5]
        self.submit(first, failed)
        second = self.revise(first)
        self.assertEqual(len(second['regression_ids']), 5)
        self.assertEqual(len(second['new_ids']), 5)

    def test_deferred_repairs_are_retained_and_prevent_premature_completion(self):
        first = self.start(50)
        self.submit(first, first['new_ids'])
        second = self.revise(first, sample_size=7)
        self.assertEqual(len(second['regression_ids']), 7)
        self.assertEqual(second['new_ids'], [])
        self.assertEqual(len(second['deferred_regression_ids']), 13)
        state = self.submit(second)
        self.assertEqual(state['stage'], 'checking')
        self.assertEqual(len(state['regression']), 13)
        third = loop.sample_run(self.run, semantic(self.data, state['batch_rules']))
        self.assertEqual(len(third['regression_ids']), 7)
        self.assertFalse(set(second['regression_ids']) & set(third['regression_ids']))

    def test_refresh_requeues_unsubmitted_turns_and_preserves_feedback(self):
        first = self.start(25)
        failed = first['new_ids'][:5]
        self.submit(first, failed)
        second = self.revise(first)
        original = (self.run / 'batches' / (second['id'] + '.json')).read_bytes()
        feedback = (self.run / 'feedback' / (first['id'] + '.json')).read_bytes()
        snapshot = loop.rules_snapshot()
        snapshot['instructions']['synthetic-upgrade'] = 'updated sampling policy'
        with patch.object(loop, 'rules_snapshot', return_value=snapshot):
            refreshed = loop.refresh_run(self.run, '用户要求重建尚未提交的第二轮抽检')
            current = loop.sample_run(self.run, semantic(self.data, refreshed['batch_rules']))
            with self.assertRaises(loop.LoopError):
                self.submit(second)
        self.assertEqual(current['review_round'], 2)
        self.assertEqual(set(current['regression_ids']), set(failed))
        self.assertEqual(set(current['new_ids']), set(second['new_ids']))
        self.assertEqual((self.run / 'batches' / (second['id'] + '.json')).read_bytes(), original)
        self.assertEqual((self.run / 'feedback' / (first['id'] + '.json')).read_bytes(), feedback)
        self.assertFalse((self.run / 'feedback' / (second['id'] + '.json')).exists())

    def test_final_report_separates_historical_passes_from_current_version(self):
        first = self.start(25)
        self.submit(first, first['new_ids'][:1])
        second = self.revise(first)
        self.submit(second)
        report = (self.run / 'final-report.md').read_text(encoding='utf-8')
        self.assertIn('实际提交核验25轮', report)
        self.assertIn('历史通过记录不改写', report)

    def test_all_human_passes_can_finish_rule_refresh_without_fake_feedback(self):
        first = self.start(3)
        self.submit(first)
        before = copy.deepcopy(loop.status(self.run)['reviews'])
        original_report = (self.run / 'final-report.md').read_bytes()
        snapshot = loop.rules_snapshot()
        snapshot['instructions']['synthetic-final-upgrade'] = 'agent-only recheck'
        with patch.object(loop, 'rules_snapshot', return_value=snapshot):
            state = loop.refresh_run(self.run, '规则升级，全量代理重审')
            result = loop.sample_run(self.run, semantic(self.data, state['batch_rules']))
        self.assertEqual(result['stage'], 'completed')
        self.assertFalse(result['human_review_required'])
        state = loop.status(self.run)
        self.assertEqual(state['reviews'], before)
        self.assertEqual(state['batches'], [first['id']])
        self.assertEqual(len(list((self.run / 'feedback').glob('*.json'))), 1)
        self.assertIn('本次仅代理重审，未新增人工覆盖', (self.run / 'final-report.md').read_text(encoding='utf-8'))
        self.assertIn(original_report, [f.read_bytes() for f in (self.run / 'final-reports').glob('*.md')])


if __name__ == '__main__':
    unittest.main()
