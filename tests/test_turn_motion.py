"""Synthetic tests for actions that must finish within one recorded turn."""
import unittest

from test_six_dimensions import check, data, select, tool


def sequence(first, second):
    b = data()
    for n, (row, words) in enumerate(zip(b['rows'], (first, second)), 1):
        row.update(Session='1', Turn=n, 对话文本=words, **{'ASR 必含词': [words]})
        row['感知识别考点'][1] = '【语音识别】' + words
    tool(b, 'perform_robot_action', action='dance_1')
    select(b, '动作交互', '完整跳完第一套舞。')
    return b


class TurnMotionTests(unittest.TestCase):
    def assert_blocked(self, b, key):
        issues = check(b)['issues']
        self.assertTrue(any(x['blocking'] and x['rule']=='SCO05' and x['row_id']==key
                            for x in issues), issues)

    def test_positive_pause_or_resume_cannot_be_observed_across_turns(self):
        for name in ('stop_robot_motion', 'resume_robot_motion'):
            with self.subTest(name=name):
                b = data()
                tool(b, name)
                select(b, '动作交互', '观察舞段变化。')
                self.assert_blocked(b, '1/1')

    def test_no_interruption_even_without_an_explicit_control_tool(self):
        self.assert_blocked(sequence('你跳第一套舞，中间我会喊停。', '我来报幕。'), '1/1')
        for text in ('从刚才停下的地方接着演。', '等等，剩下的动作改成挥手。', '先停一下，等我说继续。',
                     '暂停一下动作。', '剩下的改成往左走。', '先停一下，等主持人说完再跳。',
                     '现在停下，别跳了。', '接着跳没跳完的那一段。', '把没走完的两步改成向右。'):
            with self.subTest(text=text):
                self.assert_blocked(sequence('先跳第一套舞。', text), '1/2')

    def test_mixed_session_id_types_still_share_context(self):
        b = sequence('请跳第一套舞。', '先停一下。')
        b['rows'][0]['Session'] = 1
        self.assert_blocked(b, '1/2')

    def test_no_mid_dance_recording_instruction_in_dictionary(self):
        b = sequence('开场跳第一套舞吧。', '该抽奖了。')
        for key in ('*', '1/1'):
            with self.subTest(key=key):
                b['rule_dictionary'] = {key: '在第一套舞中段插入下一轮。'}
                self.assert_blocked(b, '1/1')

    def test_finished_action_and_unrelated_continuation_are_valid(self):
        for text in ('下一段请你说句祝福。', '你接着讲刚才的故事吧。', '刚才的舞叫什么名字？',
                     '小狗跳舞的故事，剩下的改成第一人称来讲。', '继续排练吧，这次跳第二套舞。'):
            b = sequence('跳完第一套舞就停。', text)
            report = check(b)
            self.assertFalse(report['blocking'], report['issues'])

    def test_catalog_kept_but_recording_controls_are_outside_coverage(self):
        b = data()
        tool(b)
        b['requirements']['cover_all_voice_tools'] = True
        catalog = b['tool_catalog']['tools']
        for name in ('stop_robot_motion', 'resume_robot_motion'):
            catalog[name] = dict(entry='voice', parameters=dict(type='object'))
        report = check(b)
        self.assertFalse(report['blocking'], report['issues'])
        self.assertFalse(report['audit']['missing_tools'])
        self.assertIn('resume_robot_motion', report['audit']['entries']['voice'])
        catalog['perform_robot_action'] = dict(entry='voice', parameters=dict(type='object'))
        self.assertEqual(check(b)['audit']['missing_tools'], ['perform_robot_action'])
