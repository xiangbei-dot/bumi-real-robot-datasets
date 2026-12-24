"""Authoring behavior only. All inputs are synthetic."""
from pathlib import Path
import json
import tempfile
import unittest

from test_review_loop import loop, semantic
from test_six_dimensions import data, memory, select, tool, check


def pair():
    b = data()
    tool(b, 'get_robot_status')
    b['tool_catalog']['tools']['get_reminders'] = dict(entry='voice', parameters=dict(type='object'))
    b['assertions']['1/1']['tools'].append(dict(name='get_reminders', arguments={}))
    select(b, '工具调用', '调用 get_reminders。', '调用 get_robot_status。')
    return b


class Authoring(unittest.TestCase):
    def blocked(self, b, code):
        self.assertIn(code, {x['rule'] for x in check(b)['issues'] if x['blocking']})

    def test_core_only_in_reply(self):
        for dim, point in [('感知识别','【语音识别·核心】保留说话对象。'),
                           ('记忆管理','【核心】记忆检索返回测试用户甲喜欢蓝色。'),
                           ('工具调用','【核心】调用 get_robot_status。')]:
            with self.subTest(dim=dim):
                b = data()
                memory(b) if dim=='记忆管理' else tool(b)
                select(b, dim, point)
                self.blocked(b, 'SCO04')
        b = data()
        select(b, '回复质量', '【意图满意度·核心】报出本句的测试序号。')
        self.assertFalse(check(b)['blocking'])

    def test_manual_action_points_numbered_in_review(self):
        b = data()
        tool(b, 'move_robot', direction='forward', steps=3)
        select(b, '动作交互','向前走。','恰好走三步。')
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)/'run'
            loop.init_run(run,b)
            loop.sample_run(run,semantic(b))
            page = loop.review_html(run,'test')
            self.assertIn('<ol><li>向前走。</li><li>恰好走三步。</li></ol>',page)
            self.assertNotIn('直接评整维',page)

    def test_sample_ratio_uses_batch_total_rounding_up(self):
        b = data()
        b['requirements'].pop('sample_size')
        b['requirements']['sample_ratio'] = .35
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)/'run'
            loop.init_run(run,b)
            self.assertEqual(len(loop.sample_run(run,semantic(b))['new_ids']),1)
        self.assertEqual(loop.sample_count({'sample_ratio':.14},100),14)
        self.assertEqual(loop.sample_count({'sample_ratio':.25},75),19)
        self.assertEqual(loop.sample_count({},75),20)

    def test_sampling_configuration(self):
        for value in (0, -1, True, '20%', 1.1, .2):
            b = data()
            if value != .2:
                b['requirements'].pop('sample_size')
            b['requirements']['sample_ratio'] = value
            self.blocked(b, 'STR02')

    def test_independent_requests_unordered(self):
        b = pair()
        r = check(b)
        self.assertFalse(r['blocking'],r['issues'])
        self.assertEqual(r['audit']['difficulty']['1/1']['total'],2)

    def test_explicit_request_order(self):
        b = pair()
        b['assertions']['1/1']['tool_order'] = [[1,2]]
        b['rows'][0]['难易程度'] = '困难'
        points = b['rows'][0]['工具调用考点']
        self.blocked(b,'TOL03')
        points.append('顺序 get_robot_status 先于 get_reminders。')
        self.assertFalse(check(b)['blocking'])
        points[-1] = '顺序 get_reminders 先于 get_robot_status。'
        self.blocked(b,'TOL03')

    def test_mutually_exclusive_paths_with_shared_prefix(self):
        b = pair()
        a = b['assertions']['1/1']
        a['tools'].append(dict(name='get_robot_status',arguments={}))
        b['rows'][0]['工具调用考点'].append('调用 get_robot_status，再次读回。')
        a['paths'] = [dict(condition='条件甲',tools=[1,2]),dict(condition='条件乙',tools=[1,3])]
        r=check(b)
        self.assertFalse(r['blocking'],r['issues'])
        self.assertEqual(r['audit']['difficulty']['1/1']['total'],2)
        a['paths'][1]['tools']=[1,1]
        self.blocked(b,'TOL02')

    def test_bindings_imply_order(self):
        a={'tools':[dict(name='a',arguments={}),dict(name='b',arguments={'x':1},
           argument_bindings={'x':dict(kind='call',turn='1/1',call=1)})]}
        self.assertEqual(loop.quality.difficulty(a,key='1/1')['parts']['顺序'],1)

    def test_numeric_symbols_and_punctuation(self):
        for a,b in [('1.5','15'),('-5','5'),('−5','5'),('- 5','5'),('5%','5'),('1，2','12'),('1×2','12')]:
            self.assertNotEqual(loop.quality.normalize(a),loop.quality.normalize(b))
            bundle=data()
            for r,v in zip(bundle['rows'],[a,b]):
                r['对话文本']='合成测试值为'+v
            self.assertFalse(any(c['exact'] for c in loop.novelty_report(bundle)['candidates']))
        self.assertEqual(loop.quality.normalize('你好！'),loop.quality.normalize('你，好。'))

    def test_controlled_comparison_needs_reason_and_changed_truth(self):
        b=data()
        b['rows'][1]['对话文本']=b['rows'][0]['对话文本']
        self.blocked(b,'NOV02')
        audit=semantic(b)
        d=audit['novelty_review']['candidate_decisions'][0]
        d.update(verdict='contrast',reason='交换卡片以排除固定回答',variable='左右位置')
        self.assertTrue(loop.check_bundle(b,audit)['blocking'])
        d.update(expected=['左','右'])
        self.assertFalse(loop.check_bundle(b,audit)['blocking'])

    def test_no_lighting_specialist_tasks(self):
        b = data()
        tool(b, 'render_output', text='好', cues=[dict(kind='light',value='green')])
        self.blocked(b,'TOL01')

    def test_remention_resets_gap(self):
        rows={f'1/{i}':{'Session':'1','预期说话人':'甲'} for i in range(1,13)}
        a={'1/1':dict(memory=[dict(kind='long_write',owner='甲',fact='x',text='测试事实')]),
           '1/12':dict(memory=[dict(kind='long_read',owner='甲',fact='x',source='1/1',last_mention='1/2')])}
        problems=[]
        loop.quality.memory_trace(rows,a,{},dict(short_term_window=10,history_isolation_plan='测试'),
                                  lambda code,*_,**kw:problems.append(code))
        self.assertIn('MEM02',problems)

    def test_declared_step_order_only_for_real_multi_step_plans(self):
        b=data()
        tool(b, 'perform_robot_action', action='wave')
        select(b,'动作交互','完成挥手。')
        call=b['assertions']['1/1']['tools'][0]
        call['ordered_steps']=True
        self.blocked(b,'TOL02')
        call.update(name='execute_robot_plan',arguments={'steps':[{'action':'wave'},{'action':'circle'}]})
        self.assertEqual(loop.quality.difficulty({'tools':[call]})['parts']['计划顺序'],1)
        call['ordered_steps']=False
        self.assertEqual(loop.quality.difficulty({'tools':[call]})['parts']['计划顺序'],0)

    def test_mutually_exclusive_paths_cannot_drop_required_sources(self):
        a={'tools':[dict(name='read'),dict(name='write',
            argument_bindings={'value':dict(kind='call',turn='1/1',call=1)})],
            'paths':[dict(condition='甲',tools=[1]),dict(condition='乙',tools=[2])]}
        with self.assertRaises(ValueError):
            loop.quality.difficulty(a,key='1/1')

    def test_controlled_contrast_requires_two_distinct_truths(self):
        b=data()
        b['rows'][1]['对话文本']=b['rows'][0]['对话文本']
        audit=semantic(b)
        d=audit['novelty_review']['candidate_decisions'][0]
        d.update(verdict='contrast',reason='有意对照',variable='位置',expected=['左','左'])
        self.assertTrue(loop.check_bundle(b,audit)['blocking'])

    def test_reject_embedded_scores_and_action_labels(self):
        for point in ('向前走计一分。','【方向·核心】向前。','走三步得 2 分。'):
            with self.subTest(point=point):
                b=data()
                tool(b,'move_robot',direction='forward',steps=3)
                select(b,'动作交互',point)
                self.blocked(b,'SCO04')

    def test_unselected_conditional_calls_cannot_inflate_coverage(self):
        b = pair()
        b['assertions']['1/1']['paths']=[dict(condition='单一',tools=[1])]
        self.blocked(b,'TOL02')

    def test_published_minimal_input(self):
        spec = loop.RULE_FILE.with_name('bundle-format.md').read_text(encoding='utf8')
        example = json.loads(spec.split('```json')[1].split('```')[0])
        self.assertFalse(check(example)['blocking'])

    def test_step_text_does_not_create_another_outer_request(self):
        b = data()
        tool(b, 'execute_robot_plan', steps=[{'action':'wave'},{'action':'cheer'}])
        select(b, '动作交互', '挥手。', '做加油动作。')
        b['assertions']['1/1']['tools'][0]['ordered_steps']=True
        select(b,'工具调用','调用 execute_robot_plan。','步骤 挥手。','步骤 加油。','顺序 先挥手后加油。')
        self.assertFalse(check(b)['blocking'])

    def test_conditional_positive_and_forbidden_alternatives(self):
        a = dict(tools=[dict(name='lookup',arguments={}),dict(name='modify',arguments={'id':1})],
                 forbidden_tools=['modify'],
                 paths=[dict(condition='有权',forbidden_tools=[]),
                        dict(condition='无权',tools=[1])],
                 tool_order=[[1,2]])
        self.assertEqual(loop.quality.difficulty(a)['total'],4)
        a['paths'][0]['tools']=[2]
        with self.assertRaises(ValueError):
            loop.quality.difficulty(a)

    def test_distinct_context_cannot_hide_identical_sessions(self):
        b=data()
        import copy
        b['rows'] += copy.deepcopy(b['rows'])
        for i,r in enumerate(b['rows']):
            r.update(Session=str(1+i//2),Turn=1+i%2)
        b['requirements']['target_rounds']=4
        audit=semantic(b)
        for d in audit['novelty_review']['candidate_decisions']:
            d.update(verdict='contrast',reason='场景改变',variable='目标',expected=['大','小'])
        self.assertTrue(loop.check_bundle(b,audit)['blocking'])

    def test_exclude_internal_light_from_requested_coverage(self):
        b=data()
        tool(b)
        b['tool_catalog']['tools']['set_output_light']=dict(entry='voice',parameters={'type':'object'})
        b['requirements']['cover_all_voice_tools']=True
        self.assertFalse(check(b)['blocking'])

    def test_same_branch_cannot_require_and_forbid_a_request(self):
        b=data()
        tool(b)
        b['assertions']['1/1']['forbidden_tools']=['get_robot_status']
        b['rows'][0]['工具调用考点'].append('禁止调用 get_robot_status。')
        self.blocked(b,'TOL02')
        b['assertions']['1/1']['paths']=[dict(condition='甲',forbidden_tools=[]),dict(condition='乙',tools=[])]
        self.assertFalse(check(b)['blocking'])

    def test_plan_order_has_to_match_text(self):
        b=data()
        tool(b, 'execute_robot_plan', steps=[{'action':'wave'},{'action':'cheer'}])
        select(b, '动作交互', '挥手。', '做加油动作。')
        c=b['assertions']['1/1']['tools'][0]
        c['ordered_steps']=True
        self.blocked(b,'TOL03')
        b['rows'][0]['工具调用考点'].append('顺序 先挥手后加油。')
        self.assertFalse(check(b)['blocking'])
        c['ordered_steps']=False
        self.blocked(b,'TOL03')

    def test_dependency_order_in_text(self):
        b=pair()
        a=b['assertions']['1/1']
        a['tools'][1]=dict(name='adjust_volume',arguments={'value':45},
            argument_bindings={'value':dict(kind='call',turn='1/1',call=1,field='volume')},
            schema_fixture_only=['value'])
        cat=b['tool_catalog']['tools']
        cat['get_robot_status']['result_fields']=['volume']
        cat['adjust_volume']=dict(entry='voice',parameters={'type':'object'})
        select(b,'工具调用','调用 get_robot_status。','调用 adjust_volume。','顺序 get_robot_status 先于 adjust_volume。')
        b['rows'][0]['难易程度']='困难'
        self.assertFalse(check(b)['blocking'])

    def test_only_bind_restore_volume_on_same_path(self):
        calls = [dict(name='adjust_volume',arguments={'value':v}) for v in (0,30)]
        a = dict(tools=calls, paths=[dict(condition='甲',tools=[1]),dict(condition='乙',tools=[2])])
        for shared in [False, True]:
            if shared:
                del a['paths']
            issues=[]
            loop.quality.check_bindings('1/1',2,calls[1],{}, {'1/1':a},{},{'1/1':0},
                                        lambda code,*_:issues.append(code))
            self.assertEqual(issues, ['TOL04'] if shared else [])

    def test_preload_last_mention(self):
        rows={f'1/{i}':{'Session':'1','预期说话人':'甲'} for i in range(1,13)}
        m=dict(kind='long_read',owner='甲',fact='x',source='preload')
        for turn,expected in [(None,[]),('1/1',[]),('8/8',['MEM03']),('1/11',['MEM02'])]:
            with self.subTest(turn=turn):
                if turn:
                    m['last_mention']=turn
                issues=[]
                loop.quality.memory_trace(rows,{'1/12':dict(memory=[m])},
                    {'x':dict(owner='甲',text='合成偏好')},dict(short_term_window=10,history_isolation_plan='测试'),
                    lambda code,*_,**kw:issues.append(code))
                self.assertEqual(issues,expected)
