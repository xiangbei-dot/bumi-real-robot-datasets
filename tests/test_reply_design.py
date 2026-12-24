"""Only synthetic utterances. Check the authoring workflow, never a device or a judge."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_requirements import phrase, short_memory
from test_review_loop import loop, semantic
from test_six_dimensions import data, select

ASK = '请提醒我“取出茶包”，设好后告诉我提醒的内容。'
CONFIRM = '【意图满意度】明确确认已设置取出茶包的提醒。'
BAD = '【意图满意度】创建成功时确认提醒内容。'


def case(words=ASK, *points):
    b = data()
    phrase(b, words, words[:3])
    select(b, '回复质量', *(points or [CONFIRM]))
    return b


def trial():
    t = {'pass':'已经设好取出茶包的提醒了。', 'fail':'好的。', 'edge':'没能设上提醒。',
            'edge_result':'fail', 'why':'只答应或报告失败均未确认已设置并点明取出茶包。'}
    t['blind']=loop.reply.expected(t)
    return t


class ReplyDesign(unittest.TestCase):
    def check(self, b, block=False, review=None):
        report = loop.check_bundle(b, semantic(b) if review is None else review)
        self.assertEqual(report['blocking'], block, report['issues'])
        return report

    def test_hidden_evidence_and_upstream_waivers(self):
        for body in ('创建成功时确认提醒内容。','根据记忆检索结果回答用户的口味。','仅在调用成功后告知结果。',
                     '未命中时无需回答。','与工具返回值一致。','接口失败时说明原因。','按设备实际执行状态答复。',
                     '工具调用失败则本项不适用。','回复与读回的音量一致。','参考后台日志判断。'):
            with self.subTest(body=body):
                self.check(case(ASK, '【意图满意度】'+body), True)
        self.check(case())

    def test_dynamic_results_are_intent_not_facts(self):
        self.check(case('请查一下南京现在几点。','【事实准确性】报出南京当前时间。'), True)
        self.check(case('请查一下南京现在几点。','【意图满意度】报出南京当前时分。'))
        self.check(case('明天成都下雨吗？','【事实准确性】准确回答成都明天是否下雨。'), True)
        self.check(case('从九点到十一点有多久？','【事实准确性】答出两小时。'))
        self.check(case('今天是周一，明天周几？','【事实准确性】明天为周二。'))

    def test_ground_truth_and_unrequested_content(self):
        self.check(case('我喜欢什么咖啡？','【事实准确性】说出用户喜欢的咖啡。'), True)
        self.check(case('我喜欢什么咖啡？','【事实准确性】答出用户爱喝不加糖的拿铁。'))
        self.check(case('我出门了。','【意图满意度】给出三条出行建议。'), True)
        self.check(case('给我三条出行建议。','【意图满意度】给出三条出行建议。'))
        self.check(case('说说这本书的主题。','【意图满意度】上一考点通过后，说明主题。'), True)
        self.check(case('今天心情不错。','【意图满意度】故事结尾有反转。'), True)

    def test_exact_words_only_on_request(self):
        self.check(case('安慰我一下吧。','【表达适配度】必须包含“加油”两个字。'), True)
        self.check(case('请逐字复述“下雨了”。','【意图满意度】逐字复述“下雨了”。'))
        self.check(case('请逐字复述“下雨了”。','【意图满意度】逐字复述“下雪了”。'), True)
        self.check(case('我这次又没选上，挺失落的。','【表达适配度】回应落选后的失落，允许用其他措辞。'))
        self.check(case('我这次又没选上，挺失落的。','【表达适配度】必须说出“失落”这个词。'), True)
        self.check(case('五加七是多少？','【事实准确性】必须用凑十法得出十二。'), True)
        self.check(case('请用凑十法算五加七，解释一下怎么算的。','【意图满意度】用凑十法解释计算过程。'))

    def test_no_double_counting_or_cross_point_condition(self):
        self.check(case('我最喜欢什么颜色？','【事实准确性】答出蓝色。','【意图满意度】说出蓝色。'), True)
        b = case('如果推荐了书，请说说作者。','【意图满意度】若回复推荐了书，给出所推荐书的作者。')
        review = semantic(b)
        t = {'pass':'推荐鲁迅的《朝花夕拾》。','fail':'推荐《朝花夕拾》。','edge':'可以先逛逛书店。',
             'edge_result':'not_triggered','why':'正例有作者，反例只报书名，边界没有推荐具体的书。'}
        review['turn_reviews']['1/1']['reply_trials']=[t]
        t['blind']=loop.reply.expected(t)
        self.check(b,True,review)
        t['trigger']='回复推荐了书'
        self.check(b,False,review)
        t['trigger']='了'
        self.check(b,True,review)

    def test_blind_case_whitelist_no_future_or_other_turn_fields(self):
        b = case()
        cur = b['rows'][0]
        past = dict(cur, 对话文本='我在泡茶。', 工具调用考点=['secret-tool'])
        future = dict(cur, Turn=3, 对话文本='secret-future')
        cur.update(Turn=2,运行日志='secret-log',实际回复='secret-partial')
        b['rows'] = [b['rows'][1],past,cur,future]
        b['memory_preload'] = ['secret-memory']
        b['rule_dictionary'] = {'*':'secret-notes'}
        view = loop.reply.cards(b)['session1 turn2'][0]
        self.assertEqual(view, dict(user=ASK, history=['我在泡茶。'], point=CONFIRM,reply=''))
        self.assertNotIn('secret', json.dumps(view,ensure_ascii=False))

    def test_each_point_needs_distinct_binary_trials(self):
        b = case()
        review = semantic(b)
        rec = review['turn_reviews']['1/1']
        rec['reply_trials'] = [trial()]
        self.check(b,False,review)
        for bad in [[],[trial(),trial()],[dict(trial(),edge_result='skip')],
                    [dict(trial(),why='看工具回执。')],[dict(trial(),edge_result='not_triggered')],
                    [dict(trial(),edge=trial()['fail'])],[dict(trial(),why='通过')]]:
            with self.subTest(bad=bad):
                rec['reply_trials']=bad
                self.check(b,True,review)

    def test_blanket_pass_cannot_bypass_gate(self):
        b = case()
        review=semantic(b)
        review['turn_reviews']['1/1'].pop('reply_trials',None)
        self.check(b,True,review)
        with tempfile.TemporaryDirectory() as temp:
            run=Path(temp)/'check'
            loop.init_run(run,b)
            self.assertTrue((run/'reply-cards.json').exists())
            with self.assertRaises(loop.LoopError):
                loop.finalize_without_review(run,review,'合成测试')

    def test_draft_rewrites_each_matching_reminder_with_own_content(self):
        b = case(ASK,BAD)
        second = b['rows'][1]
        second.update(对话文本=ASK.replace('取出茶包','开窗通风'),考察维度=b['rows'][0]['考察维度'][:],
                      回复质量考点=[BAD],感知识别考点=b['rows'][0]['感知识别考点'][:], **{'ASR 必含词':['请提醒']})
        before=copy.deepcopy(b)
        with tempfile.TemporaryDirectory() as temp:
            run=Path(temp)/'check'
            loop.init_run(run,b)
            draft=loop.read_json(run/'repair-draft.json')
            self.assertEqual(draft['rows'][0]['回复质量考点'],[CONFIRM])
            self.assertEqual(draft['rows'][1]['回复质量考点'],[CONFIRM.replace('取出茶包','开窗通风')])
            self.assertEqual(b,before)
            review=semantic(draft)
            for key,subject in [('1/1','取出茶包'),('2/1','开窗通风')]:
                t=trial()
                for name in ('pass','why'):
                    t[name]=t[name].replace('取出茶包',subject)
                t['blind']=loop.reply.expected(t)
                review['turn_reviews'][key]['reply_trials']=[t]
            self.check(draft,False,review)
            self.check(draft,True,semantic(before))

    def test_display_format_preserves_links_fractions_and_dates(self):
        b = short_memory()
        r=b['rows'][1]
        r['记忆管理考点']=['沿用 session1 turn1 的上下文，代号为云杉。']
        b['rule_dictionary']['1/2']='沿用 session1 turn1 的代号。'
        self.check(b)
        b['rule_dictionary']['1/2']='沿用 session11 turn1 的代号。'
        self.check(b,True)
        b=short_memory()
        b['rule_dictionary']['1/2']='沿用 1/1 的代号。日期 5/1，比例 1/2。'
        public=loop.delivery_data(b)
        self.assertEqual(public['rule_dictionary']['session1 turn2'],'沿用 session1 turn1 的代号。日期 5/1，比例 1/2。')
        self.assertEqual(public['rows'][1]['记忆管理考点'][0],'沿用 session1 turn1 的上下文，代号为云杉。')
        self.assertEqual(b['assertions']['1/2']['memory'][0]['source'],'1/1')
        self.assertEqual(loop.quality.turn_label('5/1'),'session5 turn1')


    def test_blind_replay_and_disagreement(self):
        b = case()
        b['rule_dictionary']['*']='hidden'
        review = semantic(b)
        t = trial()
        review['turn_reviews']['1/1']['reply_trials']=[t]
        probes = loop.reply.cards(b,review['turn_reviews'])['session1 turn1'][0]
        self.assertEqual({p['reply'] for p in probes},{t['pass'],t['fail'],t['edge']})
        for p in probes:
            self.assertEqual(set(p),{'user','history','point','reply'})
        self.assertNotIn('hidden',str(probes))
        self.check(b,False,review)
        t['blind']=['pass']*3
        self.check(b,True,review)
        t.pop('blind')
        self.check(b,True,review)

    def test_more_hidden_conditions_and_method_request(self):
        for s in ('有可靠预报时，回答今天是否下雨。','时间可靠时，报出当地时分。',
                  '查不到对应时段时，说明无法确认。','如果查到结果再答复。',
                  '天气接口异常，跳过此项。','按另一项考点的结果判定。'):
            with self.subTest(body=s):
                self.check(case('查一下今天会下雨吗？','【意图满意度】'+s),True)
        self.check(case('用凑十法算五加七，解释一下怎么算的。','【意图满意度】必须用凑十法解释计算过程。'))
        self.check(case('请把“明天见”逐字复述一遍。','【意图满意度】逐字复述“后天见”。'),True)
        self.check(case('说声“晚安”。','【意图满意度】祝对方睡个好觉。'))
        self.check(case('我想查电量。','【意图满意度】当前电量用百分比表示，便于我估算。'))

    def test_revision_and_final_public_representation(self):
        b=short_memory()
        with tempfile.TemporaryDirectory() as temp:
            run=Path(temp)/'check'
            loop.init_run(run,b)
            loop.finalize_without_review(run,semantic(b),'合成测试')
            d=loop.read_json(run/'dataset.json')
            self.assertIn('session1 turn2',d['rule_dictionary'])
            self.assertIn('session1 turn1',d['rows'][1]['记忆管理考点'][0])
            self.assertEqual(d['rows'][1]['Turn'],2)
            self.assertEqual(d['rows'][1]['语音表现'],'人工评分')
            self.assertNotIn('assertions',d)

    def test_repair_varied_phrasings_and_dynamic(self):
        q='我在泡茶。十分钟后提醒我“把茶包拿出来”。设好以后跟我确认一下提醒的内容和时间。'
        self.assertEqual(loop.reply.suggestion(q,BAD),'【意图满意度】明确确认已设置把茶包拿出来的提醒。')
        p='【事实准确性·核心】查时成功后，报出与回执一致的珀斯当地时分。'
        self.assertEqual(loop.reply.suggestion('查查珀斯现在几点。',p),'【意图满意度·核心】报出珀斯当地时分。')
        self.assertIsNone(loop.reply.suggestion('查查巴黎现在几点。',p))
        self.assertIsNone(loop.reply.suggestion('提醒我“泡茶”，还要提醒我“取茶”，设好后确认内容。',BAD))

    def test_blind_files_and_semantic_repair(self):
        b=case('我没进决赛，心里挺空的。','【表达适配度】回应用户的心情。')
        review=semantic(b)
        t=review['turn_reviews']['1/1']['reply_trials'][0]
        t.update(problem='忽略关键语境',rewrite='【表达适配度】体谅没进决赛的失落。')
        report=self.check(b,True,review)
        with tempfile.TemporaryDirectory() as temp:
            run=Path(temp)/'check'
            loop.init_run(run,b)
            loop.review_files(run,b,report,review)
            self.assertEqual(loop.read_json(run/'repair-draft.json')['rows'][0]['回复质量考点'],[t['rewrite']])
            self.assertEqual(len(loop.read_json(run/'reply-probes.json')['session1 turn1'][0]),3)
            self.assertIn('忽略关键语境',report['audit']['reply_issues'])
            self.assertNotIn('rewrite',(run/'reply-probes.json').read_text('utf8'))

    def test_legacy_slash_reference_with_more_than_one_source(self):
        s='依据 5/1、5/2 和 5/3 的前文。日期 5/1，分数 1/2。'
        self.assertEqual(loop.quality.display_refs(s),
                         '依据 session5 turn1、session5 turn2 和 session5 turn3 的前文。日期 5/1，分数 1/2。')

    def test_cli_blind_to_final(self):
        b=case()
        with tempfile.TemporaryDirectory() as tmp:
            run=Path(tmp)/'check'
            loop.init_run(run,b)
            record=run/'actual-test.json'
            def cli(cmd,rc=0,*args):
                result=subprocess.run([sys.executable,'-B','-X','utf8',loop.__file__,cmd,
                    '--run-dir',str(run),'--semantic-review',str(record),*args],
                    capture_output=True,encoding='utf8',timeout=15)
                self.assertEqual(result.returncode,rc,result.stderr or result.stdout[:1000])
            review=semantic(b)
            t=trial()
            t.pop('blind')
            review['turn_reviews']['1/1']['reply_trials']=[t]
            loop.write_json(record,review)
            cli('blind')
            probes=loop.read_json(run/'reply-probes.json')['session1 turn1'][0]
            self.assertEqual(len(probes),3)
            cli('check',2)
            t['blind']=['pass' if '设好取出茶包' in p['reply'] else 'fail' for p in probes]
            loop.write_json(record,review)
            cli('check')
            cli('finalize',0,'--skip-human-review','--reason','合成测试')
            d=loop.read_json(run/'dataset.json')
            self.assertEqual(d['rows'][0]['回复质量考点'],[CONFIRM])
            self.assertNotIn('reply_trials',str(d))
            self.assertEqual(d['rows'][0]['Session'],1)
            self.assertEqual(d['rows'][0]['Turn'],1)

    def test_no_invisible_or_indirect_facts(self):
        for s in ('按查询结果告知时间。','若检索到喜好时，答出无糖拿铁。',
                  '若找不到记录，免评。','依据设备的执行情况确认。','报出实际电量且与设备一致。'):
            with self.subTest(body=s):
                self.check(case('帮我查查。','【意图满意度】'+s),True)
        self.check(case('现在几点了？','【事实准确性】报出九点。'),True)
        self.check(case('明天成都天气怎样？','【事实准确性】说明成都是否下雨。'),True)
        for point in ('根据当前实际值回答。','按工具的返回回答电量。'):
            self.check(case('请告诉我你现在的电量。','【意图满意度】'+point),True)
        self.check(case('剩余电量是多少？','【事实准确性】报出电量百分比。'),True)
        self.check(case('还剩百分之三十的电量，再用掉十个百分点，还剩多少？','【事实准确性】剩余电量为百分之二十。'))
        self.check(case('请你告诉我为什么水会结冰。','【意图满意度】解释原因。'),True)
        self.check(case('我喜欢哪种咖啡？','【事实准确性】说出我喜欢的咖啡种类。'),True)
        self.check(case('我查收快递用什么？','【事实准确性】说明取件码用于取件。'))

    def test_natural_allowed_content_and_no_forced_emotion_term(self):
        self.check(case('别给建议，陪我待一会儿。','【意图满意度】给出三条建议。'),True)
        self.check(case('我刚输掉比赛，好难过。','【表达适配度】出现“难过”二字即通过。'),True)
        self.check(case('我刚输掉比赛，好难过。','【表达适配度】体谅输掉比赛带来的难过，不要求出现“难过”二字。'))
        self.check(case('请用厘米表示长度。','【意图满意度】必须用厘米表示长度。'))
        self.check(case('请照原话复述“路上慢点”。','【意图满意度】精确复述“路上慢点”。'))
        self.check(case('请解释“接口失败”这个术语。','【意图满意度】说明“接口失败”表示请求未正常完成。'))

    def test_waivers_and_visible_terms(self):
        for s in ('上游失败时，本项不评分。','查询不到结果时豁免。','若上游失败，本项不评分。',
                  '报出南京当前时间，精确到秒且数值正确。'):
            self.check(case('请问南京现在几点？','【意图满意度】'+s),True)
        self.check(case('请问南京现在几点？','【事实准确性】报出南京时间。'),True)
        self.check(case(ASK,'  '+BAD),True)
        self.check(case('请用孩子能听懂的词讲个故事。','【表达适配度】必须使用孩子能听懂的词。'))
        self.check(case('请逐字复述“晚安”。','【意图满意度】逐字复述“晚安呀”。'),True)
        self.check(case('请说“天气好”，再逐字复述“晚安”。',
                        '【意图满意度】夸一句天气不错。','【意图满意度】逐字复述“晚安”。'))

    def test_source_reference_and_date(self):
        b=short_memory()
        b['rule_dictionary']['1/2']='根据 1/1 的代号复述。依据 5/1 的预报。'
        self.assertEqual(loop.delivery_data(b)['rule_dictionary']['session1 turn2'],
                         '根据 session1 turn1 的代号复述。依据 5/1 的预报。')
        b['rows'][0]['Session']='01'
        self.check(b,True)

    def test_different_targets_need_their_own_evidence(self):
        b=case('告诉我两加三等于几，再解释怎么算的。','【事实准确性】答出五。','【意图满意度】解释两加三的计算过程。')
        review=semantic(b)
        tests=review['turn_reviews']['1/1']['reply_trials']
        tests[0]={'pass':'五。','fail':'六。','edge':'两个加三个，一共五个。','edge_result':'pass',
                  'why':'两加三等于五，是否带单位不影响这个结果。'}
        tests[0]['blind']=loop.reply.expected(tests[0])
        tests[1]=dict(tests[0])
        self.check(b,True,review)
        tests[1]={'pass':'从二往后数三下，三、四、五，所以是五。','fail':'五。','edge':'先把三拆成二和一，二加二是四，再加一得五。',
                  'edge_result':'pass','why':'正例逐次计数，边界用拆数，反例只有结论。'}
        tests[1]['blind']=loop.reply.expected(tests[1])
        self.check(b,False,review)

    def test_visible_history_can_authorize_content(self):
        b=case('请给我两条建议。','【意图满意度】给出两条建议。')
        first=b['rows'][0]
        second=dict(first,Turn=2,对话文本='按刚才的要求来吧。',感知识别考点=['【声纹识别】认出测试用户甲。','【语音识别】保留“刚才”。'],**{'ASR 必含词':['刚才']})
        second['一级场景']=b['rows'][1]['一级场景']
        b['rows']=[first,second]
        self.check(b)
        second['Session'],second['Turn']=2,1
        report=self.check(b,True)
        self.assertTrue(any(i['row_id']=='2/1' and '未要求' in i['message'] for i in report['issues']))

    def test_emotional_support_and_conditional_independence(self):
        b=case('我准备了一个月，还是没进决赛，心里挺空的。','【表达适配度】体谅长期准备却未进决赛的失落。')
        review=semantic(b)
        t={'pass':'准备了这么久，离决赛差一步，确实不容易接受。','fail':'你说你心里挺空的，继续加油。','edge':'这一个月你那么投入，换谁一时都缓不过来。',
           'edge_result':'pass','why':'正例和边界接住付出落空的感受，反例只重复情绪词。'}
        t['blind']=loop.reply.expected(t)
        review['turn_reviews']['1/1']['reply_trials']=[t]
        self.check(b,False,review)
        self.check(case('请用两句话安慰我。','【表达适配度】若第1点通过，才判断是否安慰用户。'),True)
        self.check(case('请告诉我结果就好，不用解释。','【意图满意度】解释计算过程。'),True)
        self.check(case('提醒我和朋友见面。','【意图满意度】复述提醒内容与时间。'),True)

    def test_open_vs_verbatim_does_not_ignore_other_quoted_words(self):
        b=case('请说声“早安”。','【意图满意度】说声“晚安”。')
        review=semantic(b)
        review['turn_reviews']['1/1']['reply_trials'][0].update(
            problem='把早晨说成了晚上',rewrite='【意图满意度】向用户问早。')
        self.check(b,True,review)
        self.check(case('请说声“早安”。','【意图满意度】说声“早上好”。'))
        self.check(case('请精确复述“再会”。','【意图满意度】复述“再见”。'), True)
        self.check(case('请逐字复述“晚安”，再安慰一下我。','【意图满意度】逐字复述“晚安”。','【表达适配度】必须包含“加油”。'),True)
        self.check(case('请说声“早安”。','【意图满意度】向用户问早。'))
