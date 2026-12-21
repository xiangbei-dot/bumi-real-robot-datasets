"""Synthetic design checks. No hardware or production data."""
import unittest
from test_review_loop import loop, semantic
from test_scoring_v3 import data
from test_quality import call


def inspect_actions(*points):
    bundle = data()
    call(bundle, 'perform_robot_action', {'action': 'wave'})
    row = bundle['rows'][0]
    row['考察维度'].append('动作交互')
    row['动作交互考点'] = list(points)
    return loop.check_bundle(bundle, semantic(bundle))


class ObservationTests(unittest.TestCase):
    def test_machine_fields_do_not_belong_on_observer_card(self):
        for point in ['实测 speed=0.35。', '核对 checkpoint_id。', 'direction=forward。', '确认 anchor 为 speech_end。']:
            with self.subTest(point=point):
                report = inspect_actions(point)
                self.assertTrue(any(x['rule']=='SCO04' and x['row_id']=='1/1'
                                    and x['blocking'] for x in report['issues']))

    def test_observer_can_answer_without_instruments(self):
        report = inspect_actions('向自身左边平移一步。', '到蓝色标线处停住。',
                                 '说完最后一个字再挥手一次。', '暂停后保持原地不动。')
        self.assertFalse(report['blocking'], report['issues'])
        self.assertEqual(report['audit']['review_prompts'], [])

    def test_measurement_prompts_point_to_exact_item(self):
        report = inspect_actions('举起左手。','实测速度符合最低档。','停在40厘米处。',
                                 '原地转动两秒。','向右转九十度。')
        cues=report['audit']['review_prompts']
        self.assertEqual([(c['turn'],c['index']) for c in cues],[('1/1',i) for i in range(2,6)])
        self.assertIn('动作交互 #2','\n'.join(loop.quality.markdown(report)))
        self.assertFalse(report['blocking'], report['issues'])

    def test_call_fragment_is_a_review_prompt_not_a_fixed_score(self):
        pts=['调用 demo_move。','direction 为 forward。','speed=0.3。']
        row={'调用管理考点':pts,'动作交互考点':'N/A'}
        cues=loop.quality.review_prompts('4/2',row)
        self.assertEqual([c['index'] for c in cues],[2,3])
        row['调用管理考点']=['调用 demo_move，direction 为 forward、speed=0.3。']
        self.assertEqual(loop.quality.review_prompts('4/2',row),[])

    def test_split_parameters_with_context(self):
        row={'调用管理考点':['先调用 demo_set，action=set、value=0。','静音请求的 action 为 set。',
                             '恢复请求的 value 取本轮原值。','右移段的 distance_meters 为 1。']}
        self.assertEqual([c['index'] for c in loop.quality.review_prompts('3/1',row)], [2,3,4])

    def test_attached_units_and_unmeasured_claims(self):
        report=inspect_actions('向前移动0.5m后停止。','原地转2s后停下。','按慢速档走到门口。',
                               '时长符合要求。','绕开第2扇门。','看向第3个目标。')
        self.assertEqual([c['index'] for c in report['audit']['review_prompts']], [1,2,3,4])

    def test_request_and_reminder_ids_are_not_observations(self):
        for field in loop.quality.ID_FIELDS:
            with self.subTest(field=field):
                report=inspect_actions('核对 '+field+'。')
                self.assertTrue(any(i['rule']=='SCO04' and i['blocking'] for i in report['issues']))
