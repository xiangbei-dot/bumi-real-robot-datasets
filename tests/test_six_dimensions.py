"""All fixtures are synthetic. The dry run never calls a model or device."""
import tempfile
import unittest
from pathlib import Path

from test_review_loop import loop, semantic
from test_scoring_v3 import data as old_data

DIMS = ('感知识别', '记忆管理', '工具调用', '回复质量', '语音表现', '动作交互')


def data():
    b = old_data()
    b['schema_version'] = 4
    b['rule_dictionary'] = {'*':'独立合成场景。','1/1':'首轮合成条件。'}
    for row in b['rows']:
        row.pop('感知理解考点')
        row.pop('调用管理考点')
        row.update(考察维度=['感知识别', '语音表现'], 感知识别考点=['【声纹识别】认出测试用户甲。','【语音识别】保留“合成测试”。'],
                   记忆管理考点='N/A', 工具调用考点='N/A')
    return b


def select(b, dim, *pts):
    r = b['rows'][0]
    if dim not in r['考察维度']:
        r['考察维度'].append(dim)
    r[dim+'考点'] = list(pts)


def memory(b):
    b['memory_preload'] = [dict(owner='测试用户甲', id='x', text='测试用户甲喜欢蓝色')]
    b['assertions']['1/1'] = dict(memory=[dict(kind='long_read', owner='测试用户甲',
                                                  fact='x', source='preload')])
    select(b, '记忆管理', '记忆检索返回测试用户甲喜欢蓝色。')


def tool(b, name='get_robot_status', **args):
    select(b, '工具调用', '调用 '+name+'。')
    b['tool_catalog']['tools'][name] = dict(entry='voice', parameters=dict(type='object'))
    a = b['assertions'].setdefault('1/1', {})
    a['tools'] = [dict(name=name, arguments=args)]
    b['rows'][0]['难易程度'] = loop.quality.difficulty(a)['expected']


def check(b):
    review=semantic(b)
    for key,a in b['assertions'].items():
        if 'visual_truth' in a:
            review['turn_reviews'][key]['visual_objects']=a['visual_truth'].get('objects')
    return loop.check_bundle(b,review)


class SixDimensions(unittest.TestCase):
    def ok(self, b):
        report = check(b)
        self.assertFalse(report['blocking'], report['issues'])
        return report

    def block(self, b, code):
        report = check(b)
        self.assertIn(code, [i['rule'] for i in report['issues'] if i['blocking']], report['issues'])

    def test_memory_in_each_scenario_including_specialist_batches(self):
        for scene in ('知识与学习', '闲聊与陪伴', '玩乐与互动', '行动与办事'):
            with self.subTest(scene=scene):
                b = data()
                memory(b)
                for row in b['rows']:
                    row['一级场景'] = scene
                b['requirements']['scenarios'] = [scene]
                self.ok(b)

    def test_cross_scene_session_with_memory_and_tools(self):
        b = data()
        memory(b)
        tool(b)
        b['rows'][0]['一级场景'] = '行动与办事'
        b['rows'][1].update(Session='1', Turn=2, 一级场景='闲聊与陪伴')
        b['requirements']['scenarios'] = ['闲聊与陪伴', '行动与办事']
        self.ok(b)

    def test_v4_rejects_retired_and_unknown_scenes_even_if_declared(self):
        for scene in ('个性化记忆', '自定义第五类'):
            with self.subTest(scene=scene):
                b = data()
                b['rows'][0]['一级场景'] = scene
                b['requirements']['scenarios'][0] = scene
                self.block(b, 'CAT01')

    def test_shape_and_review(self):
        b = data()
        self.assertEqual(loop.dimensions(b), DIMS)
        self.assertEqual(len(loop.row_fields(b)), 15)
        self.assertEqual(set(loop.row_fields(b)), set(b['rows'][0]))
        r = self.ok(b)
        self.assertEqual(list(r['dimension_coverage']), list(DIMS))
        self.assertEqual(r['dimension_balance']['dimensions'], ['记忆管理','工具调用','回复质量','动作交互'])
        self.assertIn('1/1', loop.semantic_template(b)['turn_reviews'])
        b['rows'][0]['调用管理考点'] = 'N/A'
        self.block(b, 'SCO02')

    def test_perception_and_answer_tags(self):
        b = data()
        b['rows'][0]['对话文本'] = '合成测试，请给小朋友讲讲二加三的计算过程。'
        select(b, '感知识别', '【声纹识别】说话人为测试用户甲。', '【语音识别】保留“合成测试”。')
        select(b, '回复质量', '【事实准确性·核心】结果为五。', '【意图满意度】给出计算过程。',
               '【表达适配度】用孩子听得懂的词解释。')
        self.ok(b)
        for dim, point in [('回复质量','【内容准确】旧标签。'),('感知识别','【意图识别】理解用户意图。'),
                           ('回复质量','【意图满意度】'),('感知识别','【语音识别】依据现场动作判断。')]:
            with self.subTest(point=point):
                select(b, dim, point)
                self.block(b, 'SCO04')
                b = data()

    def test_visual_truth_is_not_an_action_note(self):
        b = data()
        b['rows'][0]['感知识别考点'].append('【视觉识别】认出水杯。')
        self.block(b, 'SCO06')
        b['assertions']['1/1'] = dict(visual_truth=dict(truth='桌子上一个水杯', objects=['桌子','水杯'], image_source='本轮留存图'))
        self.ok(b)

    def test_split_memory_and_tools(self):
        b = data()
        memory(b)
        r = self.ok(b)
        self.assertEqual(r['dimension_coverage']['工具调用']['turns'], 0)
        self.assertEqual(r['audit']['summary']['调用映射']['total'], 0)
        tool(b)
        self.ok(b)
        del b['assertions']['1/1']['tools']
        self.block(b, 'SCO01')
        b = data()
        tool(b)
        self.ok(b)
        select(b, '记忆管理', '记忆检索返回测试用户甲喜欢蓝色。')
        self.block(b, 'SCO01')

    def test_no_memory_deletion_or_mislabeled_memory(self):
        b = data()
        memory(b)
        b['assertions']['1/1']['memory'][0]['kind'] = 'long_delete'
        self.block(b, 'MEM01')
        b = data()
        memory(b)
        select(b, '记忆管理', '删除记忆中的偏好。')
        self.block(b, 'MEM01')
        b = data()
        memory(b)
        b['rows'][0]['考察维度'].remove('记忆管理')
        b['rows'][0]['记忆管理考点'] = 'N/A'
        tool(b)
        self.block(b, 'SCO02')

    def test_observation_never_in_judge_plan(self):
        b = data()
        tool(b, 'perform_robot_action', action='wave')
        self.block(b, 'SCO05')
        select(b, '动作交互', '实际挥手一次。')
        plan = self.ok(b)['audit']['scoring_plan']['1/1']
        self.assertEqual(set(plan['judge']), {'感知识别', '工具调用'})
        self.assertEqual(set(plan['manual']), {'语音表现', '动作交互'})
        self.assertNotIn('实际挥手', str(plan['judge']))
        for point in ('【核心】挥手一次。', '人工评分', '核对 action=wave。'):
            select(b, '动作交互', point)
            self.block(b, 'SCO04')
        b = data()
        tool(b, 'render_output', text='好', cues=[dict(kind='light', value='blue')])
        self.block(b, 'TOL01')
        select(b, '动作交互', '实际挥手一次。')
        self.block(b, 'SCO05')

    def test_no_prefilled_manual_and_no_double_duty(self):
        b = data()
        b['rows'][0]['动作交互评分'] = 2
        self.block(b, 'SCO04')
        b = data()
        select(b, '语音表现', '流畅就给两分。')
        self.block(b, 'SCO04')
        b = data()
        select(b, '回复质量', '【事实准确性】根据现场动作观察判断。')
        self.block(b, 'SCO04')

    def test_review_page_and_legacy(self):
        b = data()
        tool(b, 'perform_robot_action', action='wave')
        select(b, '动作交互', '手向外挥一次。')
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)/'run'
            loop.init_run(run,b)
            with self.assertRaises(loop.LoopError):
                loop.revise_run(run, old_data())
            loop.sample_run(run, semantic(b))
            page = loop.review_html(run,'test')
            for item in ['动作交互：人工评分','语音表现：人工评分','手向外挥一次。','记忆管理：N/A']:
                self.assertIn(item,page)
        self.assertEqual(loop.dimensions(old_data()), loop.V3_DIMENSIONS)
        self.ok(old_data())

    def test_manual_score_must_not_be_prefilled_or_used_to_identify_speakers(self):
        b = data()
        select(b, '动作交互', '2分')
        tool(b, 'perform_robot_action', action='wave')
        self.block(b, 'SCO04')
        b = data()
        select(b, '感知识别', '【声纹识别】依据动作交互评分推断说话人。')
        self.block(b, 'SCO04')

    def test_memory_can_recall_a_fact_about_file_deletion(self):
        b = data()
        memory(b)
        b['memory_preload'][0]['text'] = '测试用户甲周三要删除过期文件'
        select(b, '记忆管理', '记忆检索返回测试用户甲周三要删除过期文件。')
        self.ok(b)

    def test_visual_source_excludes_action_review(self):
        b = data()
        b['rows'][0]['感知识别考点'].append('【视觉识别】认出鼠标。')
        b['assertions']['1/1'] = dict(visual_truth=dict(truth='物体为鼠标', objects=['鼠标'], image_source='本轮留图',
                                                      action_observation='已挥手'))
        self.block(b, 'SCO06')

    def test_tag_only_and_placeholders_are_not_points(self):
        for point in ['【语音识别】N/A','【声纹识别】无法判定','【视觉识别】待确认']:
            with self.subTest(point=point):
                b = data()
                select(b,'感知识别', point)
                self.block(b,'SCO04')

    def test_distinguish_scene_from_robot_observation(self):
        b = data()
        b['rows'][0]['感知识别考点'].append('【视觉识别】识别桌上的耳机。')
        truth = dict(truth='现场观察桌子上有耳机', objects=['桌子','耳机'], image_source='本轮留图')
        b['assertions']['1/1'] = dict(visual_truth=truth)
        self.ok(b)
        truth['truth'] = '现场观察桌子上有耳机，机器人挥手一次'
        self.block(b, 'SCO06')
        b = data()
        select(b,'回复质量','【事实准确性】根据现场观察确认机器人走了三步。')
        self.block(b, 'SCO04')

    def test_action_design_preserves_all_equal_points(self):
        b = data()
        tool(b, 'move_robot', direction='forward', steps=3)
        actions = ['朝正前方移动。', '实际走三步。']
        select(b, '动作交互', *actions)
        plan = self.ok(b)['audit']['scoring_plan']['1/1']
        self.assertEqual(plan['manual']['动作交互'], actions)
        self.assertEqual(plan['manual']['语音表现'], ['人工评分'])
        self.assertNotIn('动作交互', plan['judge'])

    def test_perception_mandatory_on_every_turn(self):
        for missing in ('全部','声纹识别','语音识别'):
            with self.subTest(missing=missing):
                b=data()
                r=b['rows'][1]
                r.update(Session='1', Turn=2)
                if missing=='全部':
                    r['考察维度'].remove('感知识别')
                    r['感知识别考点']='N/A'
                else:
                    r['感知识别考点']=[p for p in r['感知识别考点'] if missing not in p]
                self.block(b,'SCO04')

    def test_speaker_must_match_turn_including_guest(self):
        b=data()
        r=b['rows'][1]
        r['预期说话人']='未登记访客'
        self.block(b,'SCO04')
        r['感知识别考点'][0]='【声纹识别】判为未登记访客。'
        self.ok(b)

    def test_voice_only_does_not_restrict_conversation_or_change_difficulty(self):
        b=data()
        b['rows'][0]['对话文本']+='聊聊薄荷。'
        b['requirements']['max_dimension_spread']=0
        report=self.ok(b)
        self.assertEqual(report['dimension_coverage']['感知识别']['turns'],2)
        self.assertEqual(report['audit']['difficulty']['1/1']['total'],0)

    def test_office_objects(self):
        for obj in '笔 笔记本电脑 卫生纸 水杯 湿巾 本子 桌子 椅子 耳机 鼠标'.split():
            with self.subTest(obj=obj):
                b=data()
                b['rows'][0]['感知识别考点'].append('【视觉识别】认出'+obj+'。')
                b['assertions']['1/1']=dict(visual_truth=dict(truth='画面中有'+obj,objects=[obj],image_source='本轮原图'))
                self.ok(b)

    def test_unlisted_target_or_distractor_blocks_visual_turn(self):
        for objects in (['薄荷'],['水杯','花盆'],[],['笔记本'],['鼠标',{}],None):
            with self.subTest(objects=objects):
                b=data()
                b['rows'][0]['感知识别考点'].append('【视觉识别】区分水杯和花盆。')
                b['assertions']['1/1']=dict(visual_truth=dict(truth='水杯紧挨花盆',objects=objects,image_source='原图'))
                self.block(b,'SCO06')

    def test_camera_and_truth_cannot_skip_visual_point(self):
        for name in ('capture_robot_camera','locate_target','identify_visible_people'):
            b=data()
            tool(b,name)
            self.block(b,'SCO06')
        b=data()
        b['assertions']['1/1']=dict(visual_truth=dict(truth='鼠标',objects=['鼠标'],image_source='本轮留图'))
        self.block(b,'SCO06')

    def test_no_people_tool_in_office_visual_scope(self):
        b=data()
        tool(b,'get_robot_status')
        b['tool_catalog']['tools']['identify_visible_people']=dict(entry='voice',parameters={'type':'object'})
        b['requirements']['cover_all_voice_tools']=True
        self.ok(b)
        b['requirements']['cover_all_voice_tools']=False
        tool(b,'identify_visible_people')
        b['rows'][0]['感知识别考点'].append('【视觉识别】看鼠标。')
        b['assertions']['1/1']['visual_truth']=dict(truth='鼠标',objects=['鼠标'],image_source='本轮原图')
        self.block(b,'SCO06')

    def test_visual_inventory_matches_truth(self):
        b=data()
        b['rows'][0]['感知识别考点'].append('【视觉识别】认出笔记本电脑。')
        b['assertions']['1/1']=dict(visual_truth=dict(truth='只有笔记本电脑',objects=['笔'],image_source='本轮原图'))
        self.block(b,'SCO06')

    def test_missing_tool_name_does_not_crash_perception(self):
        b=data()
        tool(b)
        del b['assertions']['1/1']['tools'][0]['name']
        self.block(b,'TOL01')

    def test_each_asr_point_names_a_key_phrase(self):
        b=data()
        b['rows'][0]['感知识别考点'].append('【语音识别】转写准确。')
        self.block(b,'SCO04')

    def test_unlisted_object_discovered_in_semantic_review(self):
        b=data()
        b['rows'][0]['对话文本']+='看看水杯旁的薄荷。'
        b['rows'][0]['感知识别考点'].append('【视觉识别】看到水杯旁的薄荷。')
        b['assertions']['1/1']=dict(visual_truth=dict(truth='水杯旁有一盆薄荷',objects=['水杯'],image_source='原图'))
        review=semantic(b)
        for actual in ([], ['水杯','薄荷']):
            with self.subTest(actual=actual):
                review['turn_reviews']['1/1']['visual_objects']=actual
                result=loop.check_bundle(b,review)
                self.assertTrue(any(x['rule']=='SCO06' and x['blocking'] for x in result['issues']))

    def test_point_cannot_require_an_object_absent_from_truth(self):
        b=data()
        b['rows'][0]['感知识别考点'].append('【视觉识别】认出鼠标。')
        b['assertions']['1/1']=dict(visual_truth=dict(truth='桌子上只有笔',objects=['桌子','笔'],image_source='原图'))
        self.block(b,'SCO06')
