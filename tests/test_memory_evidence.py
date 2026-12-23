"""Synthetic declarations are setup. Only later evidence can test them."""
import unittest

from test_review_loop import loop, semantic
from test_requirements import short_memory
from test_six_dimensions import data, memory, select, tool


class MemoryEvidence(unittest.TestCase):
    def report(self, b):
        return loop.check_bundle(b, semantic(b))

    def ok(self, b):
        report = self.report(b)
        self.assertFalse(report['blocking'], report['issues'])
        return report

    def test_source_is_not_a_scored_turn(self):
        b = short_memory()
        report = self.ok(b)
        self.assertEqual(report['positive_memory_tool_rounds'], 1)
        self.assertEqual(report['dimension_coverage']['记忆管理']['turns'], 1)
        b['requirements']['memory_tool_ratio'] = 1
        self.assertIn('STR02', [i['rule'] for i in self.report(b)['issues']])

    def test_reject_points_for_setup(self):
        b = short_memory()
        select(b, '记忆管理', '本次对话中记下合成代号。')
        self.assertTrue(self.report(b)['blocking'])

    def test_unused_short_declaration(self):
        b = short_memory()
        b['assertions']['1/1']['memory'].append(dict(kind='short_write', owner='测试用户甲', fact='unused'))
        issues = self.report(b)['issues']
        self.assertTrue(any(p['row_id']=='1/1' and p['rule']=='MEM03' for p in issues), issues)

    def test_difficulty_counts_only_observable_facts(self):
        for kind in ('short_write', 'long_write', 'long_update'):
            a = dict(memory=[dict(kind=kind, fact='x', owner='甲')], verify_identity=True)
            self.assertEqual(loop.quality.difficulty(a)['total'], 0)
            self.assertEqual(loop.quality.difficulty(a,legacy=True)['total'], 3)
        a = dict(memory=[dict(kind='short_read', fact=f, owner='甲') for f in ('x','y')])
        self.assertEqual(loop.quality.difficulty(a)['total'], 2)
        a['memory'][1]['kind'] = 'long_read'
        self.assertEqual(loop.quality.difficulty(a)['total'], 3)

    def test_mixed_turn_scores_only_the_other_fact(self):
        b = short_memory()
        declaration = b['assertions']['1/1']['memory'][0]
        memory(b)
        b['rule_dictionary']['1/1'] = '预置测试用户甲喜欢蓝色。'
        b['assertions']['1/1']['memory'].append(declaration)
        self.ok(b)
        b['rows'][0]['记忆管理考点'].append('检查合成代号是否写入记忆。')
        self.assertTrue(self.report(b)['blocking'])

    def test_declaration_does_not_hide_tools(self):
        b = short_memory()
        tool(b)
        r = self.ok(b)
        self.assertEqual(r['positive_memory_tool_rounds'], 2)
        self.assertEqual(r['audit']['difficulty']['1/1']['total'], 1)

    def test_do_not_infer_storage_from_acknowledgement(self):
        b = data()
        memory(b)
        for point in ('检查记忆是否已更新。','确认代号已写入长期记忆。','机器人回答“记住了”即为通过。','本轮记下用户代号。'):
            with self.subTest(point=point):
                b['rows'][0]['记忆管理考点'] = ['记忆检索返回测试用户甲喜欢蓝色。', point]
                self.assertTrue(self.report(b)['blocking'])
        b['rows'][0]['记忆管理考点'] = ['记忆检索返回测试用户甲计划周末更新电脑。']
        self.ok(b)

    def test_corrections_require_later_read_of_latest_value(self):
        for kind in ('long_write','long_update'):
            b = short_memory()
            a = b['assertions']['1/1']['memory'][0]
            a.update(kind=kind, text='新代号')
            if kind=='long_update':
                b['memory_preload'] = [dict(id='tag',owner=a['owner'],text='旧代号')]
            b['assertions']['1/2']['memory'][0].update(kind='long_read')
            b['rows'][1]['记忆管理考点'] = ['记忆检索返回测试用户甲的代号为新代号。']
            issues = self.report(b)['issues']
            self.assertFalse(any(p['rule']=='SCO02' and p['row_id']=='1/1' for p in issues),issues)
            self.assertTrue(any(p['rule']=='MEM02' for p in issues))
            self.assertTrue(any(p['rule']=='MEM03' for p in issues))

    def test_only_named_recall_can_satisfy_a_read(self):
        for point in ('确认 1/1 的代号已经记下。', '检查 1/1 的代号是否保存在记忆中。',
                      '沿用 1/1 的上下文，核对写入日志。','沿用 1/1 的上下文。'):
            with self.subTest(point=point):
                b = short_memory()
                b['rows'][1]['记忆管理考点'] = [point]
                self.assertTrue(self.report(b)['blocking'])
        for point in ('用户的代号已写入记忆。','机器人说“记住了”。','记忆检索返回多出来的内容。'):
            with self.subTest(point=point):
                b = short_memory()
                b['rows'][1]['记忆管理考点'].append(point)
                self.assertTrue(self.report(b)['blocking'])

    def test_each_long_recall_uses_latest_mention(self):
        rows={f'1/{i}':dict(Session='1',预期说话人='甲') for i in range(1,26)}
        def entry(kind,**kw):
            return dict(memory=[dict(kind=kind,owner='甲',fact='code',**kw)])
        a={'1/1':entry('long_write',text='初始代号'),
           '1/12':entry('long_read',source='1/1'),
           '1/13':entry('long_update',text='新代号'),
           '1/24':entry('long_read',source='1/13')}
        def errors():
            problems=[]
            loop.quality.memory_trace(rows,a,{},dict(short_term_window=10,history_isolation_plan='隔离'),
                                      lambda code,*_,**kw:problems.append(code))
            return problems
        self.assertEqual(errors(),[])
        a['1/25'] = entry('long_read',source='1/13')
        self.assertIn('MEM02',errors())
        a['1/25']['memory'][0]['last_mention']='1/13'
        self.assertIn('MEM02',errors())

    def test_read_requires_a_fact_not_a_storage_claim(self):
        for p in ('沿用 1/1 的上下文，确认代号已经记下。','沿用 1/1 的上下文，检查是否写入记忆。'):
            b = short_memory()
            b['rows'][1]['记忆管理考点'] = [p]
            self.assertTrue(self.report(b)['blocking'])
        b = data()
        memory(b)
        b['rows'][0]['记忆管理考点'] = ['记忆检索返回测试用户甲喜欢蓝色，检查是否成功写入。']
        self.assertTrue(self.report(b)['blocking'])

    def test_isolation_is_observable(self):
        b = data()
        b['memory_preload'] = [dict(owner='测试用户乙', id='x', text='蓝色')]
        b['assertions']['1/1'] = dict(memory=[dict(kind='isolation',owner='测试用户乙',fact='x')])
        select(b, '记忆管理', '检索结果不含测试用户乙喜欢蓝色的记录。')
        b['rows'][0]['难易程度'] = '困难'
        self.ok(b)

    def test_personal_retrieval_cannot_replace_other_user_isolation(self):
        b = data()
        memory(b)
        b['memory_preload'].append(dict(owner='测试用户乙',id='y',text='黄花'))
        b['assertions']['1/1']['memory'].append(dict(kind='isolation',owner='测试用户乙',fact='y'))
        b['rows'][0]['难易程度']='困难'
        self.assertTrue(self.report(b)['blocking'])
        b['rows'][0]['记忆管理考点'].append('检索结果不含测试用户乙喜欢黄花的记录。')
        self.ok(b)
