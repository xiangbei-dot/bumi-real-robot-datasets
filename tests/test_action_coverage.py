"""Synthetic v3 checks for the link between action requests and observations."""
from pathlib import Path
import tempfile
import unittest

from test_quality import call, check
from test_review_loop import loop, semantic
from test_scoring_v3 import data


def observe(b):
    row = b['rows'][0]
    row['考察维度'].append('动作交互')
    row['动作交互考点'] = ['动作与指定的示范一致。']


def request(name, **args):
    b = data()
    call(b, name, args)
    b['rows'][0]['难易程度'] = loop.quality.difficulty(b['assertions']['1/1'])['expected']
    return b


class ActionCoverageTests(unittest.TestCase):
    def assert_gap(self, b):
        result = check(b)
        self.assertTrue(any(i['rule'] == 'SCO05' and i['row_id'] == '1/1' and i['blocking']
                            for i in result['issues']), result['issues'])
        self.assertEqual(result['audit']['summary']['调用映射']['failed'], 1)

    def test_omitting_both_call_column_and_assertion_is_blocking(self):
        b = data()
        observe(b)
        self.assert_gap(b)

    def test_unrelated_call_and_light_only_cannot_cover_action(self):
        for b in (request('get_robot_status'), request('render_output', text='好',
                                                      cues=[dict(kind='light', value='blue')])):
            self.assertFalse(check(b)['blocking'])
            observe(b)
            self.assert_gap(b)

    def test_motion_and_gesture_require_a_physical_observation(self):
        for b in (request('perform_robot_action', action='wave'),
                  request('move_robot', direction='forward', steps=1),
                  request('execute_robot_plan', steps=[dict(action='wave'), dict(action='cheer')]),
                  request('stop_robot_motion'),
                  request('render_output', text='好', cues=[dict(kind='light', value='blue'),
                                                            dict(kind='gesture', action='wave')])):
            with self.subTest(calls=b['assertions']):
                self.assert_gap(b)
                observe(b)
                report = check(b)
                self.assertFalse(report['blocking'], report['issues'])
                for d in ('动作交互', '调用管理'):
                    self.assertEqual(report['dimension_coverage'][d]['turns'], 1)

    def test_resume_also_requires_observation(self):
        self.assert_gap(request('resume_robot_motion', checkpoint_id='test'))

    def test_walking_mode_alone_does_not_request_visible_motion(self):
        for b in (request('perform_robot_action', action='walking_mode'),
                  request('execute_robot_plan', steps=[dict(action='walking_mode')]),
                  request('render_output', text='好', cues=[dict(kind='gesture', action='walking_mode')])):
            with self.subTest(calls=b['assertions']):
                self.assertFalse(check(b)['blocking'])
                observe(b)
                self.assert_gap(b)

    def test_empty_action_cannot_cover_observation_with_permissive_schema(self):
        for b in (request('perform_robot_action'),
                  request('execute_robot_plan', steps=[{}, dict(move={})]),
                  request('render_output', text='好', cues=[dict(kind='gesture')])):
            with self.subTest(calls=b['assertions']):
                observe(b)
                self.assert_gap(b)

    def test_forbidden_is_not_a_positive_action(self):
        b = data()
        b['tool_catalog']['tools']['move_robot'] = dict(entry='voice', parameters={'type':'object'})
        b['assertions']['1/1'] = dict(forbidden_tools=['move_robot'])
        b['rows'][0]['考察维度'].append('调用管理')
        b['rows'][0]['调用管理考点'] = ['禁止调用 move_robot。']
        self.assertFalse(check(b)['blocking'])
        observe(b)
        self.assert_gap(b)

    def test_manual_waiver_cannot_bypass_missing_action_call(self):
        b = data()
        observe(b)
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / 'run'
            loop.init_run(run, b)
            with self.assertRaises(loop.LoopError):
                loop.finalize_without_review(run, semantic(b), '合成测试免抽检')
