"""Synthetic scoring cases, independent of devices and platform scoring."""
import unittest
from test_review_loop import loop

q = loop.quality


def errors(dim, *points):
    found = []
    q.check_points('1/1', {'考察维度': [dim], dim+'考点': list(points)},
                   lambda code, *args: found.append(code))
    return found


class PointScoringTests(unittest.TestCase):
    def test_action_instructions_are_not_acceptance(self):
        self.assertIn('SCO04', errors('动作交互', '按通用动作标准，将人工现场观察与以下本轮验收要求核对。'))
        self.assertFalse(errors('动作交互', '向左平移一步，保持原朝向。'))

    def test_core_label_is_optional_and_deduplicated(self):
        self.assertFalse(errors('回复质量','【内容准确·核心】答出四。'))
        self.assertIn('SCO01', errors('回复质量','【需求满足·核心】说出颜色。','【内容准确】说出颜色。'))
        self.assertIn('SCO04', errors('调用管理', '【内容准确·核心】调用查询。'))

    def test_no_free_point_for_fabrication_guard(self):
        self.assertIn('SCO04', errors('回复质量','【内容准确】不编造个人经历。'))
        self.assertFalse(errors('回复质量','【需求满足】明确拒绝透露他人信息。'))
        self.assertFalse(errors('调用管理','禁止调用未授权操作。'))

    def test_core_and_ordinary(self):
        self.assertEqual(q.design_score(['失败','通过'], core={0}), 0)
        self.assertEqual(q.design_score(['通过','失败'], core={0}), 1)
        self.assertEqual(q.design_score(['失败','通过']), 1)
        self.assertEqual(q.design_score(['通过','通过'], effective=False), 0)

    def test_branch_and_missing_evidence(self):
        self.assertEqual(q.design_score(['跳过','通过'],core={0}), 2)
        self.assertEqual(q.design_score(['跳过','失败']), 0)
        self.assertEqual(q.design_score(['跳过']), 'N/A')
        self.assertEqual(q.design_score(['通过','未知']), '无法判定')
        self.assertEqual(q.design_score(['通过','失败','未知']), 1)
        self.assertEqual(q.design_score(['通过','失败','未知'],core={2}), '无法判定')
        self.assertEqual(q.design_score(['失败','未知'],core={0}), 0)
        with self.assertRaises(ValueError):
            q.design_score(['错字'])
        with self.assertRaises(ValueError):
            q.design_score(['通过'],core={1})

    def test_do_not_ignore_positive_clause(self):
        self.assertFalse(errors('回复质量','【内容准确】不编造年龄，说明现有信息不足。'))

    def test_passive_guards(self):
        for guard in ['不把未提供的结局当事实。','不虚称已经完成。','不把未确认的信息说成事实。']:
            with self.subTest(guard=guard):
                self.assertIn('SCO04',errors('回复质量','【内容准确】'+guard))

    def test_skip_before_reply_gate(self):
        self.assertEqual(q.design_score(['跳过'],effective=False),'N/A')
