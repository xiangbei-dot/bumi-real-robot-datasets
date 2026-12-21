"""Only synthetic, minimal inputs; never use a previous delivery as a fixture."""
import copy
import tempfile
import unittest
from test_review_loop import loop, v2_bundle, semantic


def data(texts=('请解释彩虹形成的原因。',)):
    b = v2_bundle(len(texts))
    for r, text in zip(b['rows'], texts):
        r['对话文本'] = text
        r['ASR 必含词'] = [text]
    b['novelty'] = {'mode':'new', 'history_scope':'first_batch',
                    'scope_note':'合成测试的首次批次，无先前数据。', 'history':[]}
    return b


def history(b, texts):
    b['novelty'].update(history_scope='provided', scope_note='仅核验下列合成历史批次。',
        history=[{'batch_id':'prior-a', 'source':'合成测试',
                  'rows':[{'Session':str(i+1), 'Turn':1, '对话文本':t} for i,t in enumerate(texts)]}])
    return b


def reviewed(b, verdict='distinct'):
    s = semantic(b)
    n = s.get('novelty_review', {})
    n.update(reviewed_ids=loop.row_ids(b),
             reviewed_sessions=list(dict.fromkeys(str(r['Session']) for r in b['rows'])),
             reviewed_history_batches=[h['batch_id'] for h in b['novelty']['history']])
    for c in n.get('candidate_decisions', []):
        c.update(verdict=verdict, reason='合成测试明确验证此判定分支。')
    s['novelty_review'] = n
    return s


class NoveltyTests(unittest.TestCase):
    def test_new_batch_requires_scope(self):
        b = data(); b.pop('novelty')
        r = loop.check_bundle(b, semantic(b))
        self.assertTrue(any(x['rule']=='NOV01' and x['blocking'] for x in r['issues']))

    def test_punctuation_normalized_exact_copy_cannot_be_called_distinct(self):
        b = history(data(), ['请解释：彩虹形成的原因！'])
        r = loop.check_bundle(b, reviewed(b))
        self.assertTrue(r['blocking'])
        self.assertTrue(any(c['exact'] for c in r['novelty']['candidates']))

    def test_exact_duplicate_inside_current_batch_is_blocked(self):
        b = data(('请解释彩虹形成的原因。','请解释彩虹形成的原因！'))
        self.assertTrue(loop.check_bundle(b, reviewed(b))['blocking'])

    def test_near_copy_needs_explicit_pair_decision(self):
        b = history(data(('公园的枫叶到了秋天为什么会变红，能简单讲讲吗？',)),
                    ['公园的枫叶到了秋天为什么会变黄，能简单讲讲吗？'])
        s = reviewed(b); s['novelty_review']['candidate_decisions'] = []
        self.assertTrue(loop.check_bundle(b, s)['blocking'])

    def test_semantic_review_must_cover_sessions_and_history(self):
        b = history(data(), ['今天搬家累得不想说话，只想静静坐一会儿。'])
        s = reviewed(b); s['novelty_review']['reviewed_history_batches'] = []
        self.assertTrue(loop.check_bundle(b, s)['blocking'])
        s = reviewed(b); s['novelty_review']['reviewed_sessions'] = []
        self.assertTrue(loop.check_bundle(b, s)['blocking'])

    def test_same_tool_names_alone_do_not_make_content_a_duplicate(self):
        b = history(data(('出发前想确认电量够不够，你查一下剩余电量。',)),
                    ['刚才充电结束了，我想知道当前电池还剩百分之多少。'])
        self.assertFalse(loop.check_bundle(b, reviewed(b))['blocking'])

    def test_unavailable_history_is_explicitly_limited_not_claimed_checked(self):
        b = data(); b['novelty'].update(history_scope='unavailable',scope_note='测试未提供历史。')
        r = loop.check_bundle(b, reviewed(b))
        self.assertFalse(r['blocking'])
        self.assertFalse(r['novelty']['cross_batch_checked'])
        self.assertTrue(any(x['rule']=='NOV01' and not x['blocking'] for x in r['issues']))

    def test_regression_mode_does_not_silently_exempt_copies(self):
        b = history(data(), ['请解释彩虹形成的原因。'])
        b['novelty']['mode'] = 'regression'
        self.assertTrue(loop.check_bundle(b, reviewed(b, 'authorized_reuse'))['blocking'])
        s = reviewed(b, 'authorized_reuse')
        for c in s['novelty_review']['candidate_decisions']:
            c['authorization'] = '合成测试：用户明确要求回归此原句。'
        self.assertFalse(loop.check_bundle(b, s)['blocking'])

    def test_history_edit_invalidates_semantic_record(self):
        b = history(data(), ['我今天学会了骑车。']); s = reviewed(b)
        b['novelty']['history'][0]['rows'][0]['对话文本'] = '改动后的合成历史。'
        self.assertTrue(loop.check_bundle(b, s)['blocking'])

    def test_bad_history_rejected_without_crashing(self):
        for value in [None, {}, [{'batch_id':'prior-a','rows':'bad'}],
                      [{'batch_id':'prior-a','rows':[{'Turn':True}]}]]:
            b = data(); b['novelty'].update(history_scope='provided',history=value)
            s=loop.semantic_template(b)
            s.update(status='completed',reviewer='synthetic-tests',reviewed_ids=loop.row_ids(b))
            self.assertTrue(loop.check_bundle(b, s)['blocking'])

    def test_human_context_summarizes_private_history_and_binds_it(self):
        b = history(data(), ['这段私有历史仅供查重，不应在每题的上下文里整批展开。'])
        c = loop.review_context(b,'1/1')
        self.assertNotIn('rows',c['global']['novelty']['history'][0])
        before = loop.fingerprints(b)
        b['novelty']['history'][0]['rows'][0]['对话文本'] = '另一条私有历史。'
        self.assertNotEqual(before,loop.fingerprints(b))

    def test_history_preload_context_change_invalidates_review_fingerprint(self):
        b=history(data(),['测试用户询问先前偏好。'])
        h=b['novelty']['history'][0]
        h['context']={'memory_preload':[{'id':'fact-a','text':'合成事实A'}]}
        before=loop.fingerprints(b)
        h['context']['memory_preload'][0]['text']='合成事实B'
        self.assertNotEqual(before,loop.fingerprints(b))

    def test_session_candidates_include_full_sequence(self):
        b = data(('第一个安排是先讲观测计划，再停下来等我。','第二个安排是按蓝色路线继续观察。'))
        b['rows'][1].update(Session='1', Turn=2)
        history(b, ['第一个安排是先讲观测计划，然后停下来等我。','第二个安排是沿蓝色路线继续观察。'])
        b['novelty']['history'][0]['rows'][1].update(Session='1', Turn=2)
        r = loop.check_bundle(b, reviewed(b))
        self.assertTrue(any(c['kind']=='session' for c in r['novelty']['candidates']))

    def test_semantic_duplicate_below_text_threshold_still_blocks(self):
        b = history(data(('我站上台演讲时脑子空白，现在一直责怪自己。',)),
                    ['上午汇报一紧张忘了词，觉得自己很没用。'])
        s = reviewed(b)
        s['findings']=[{'rule':'NOV02','row_id':'1/1','message':'同一汇报失误后的自我否定情境。',
                        'evidence':'合成对照prior-a/1/1与本批1/1。'}]
        report=loop.check_bundle(b,s)
        self.assertTrue(any(x['rule']=='NOV02' and x['message']==s['findings'][0]['message']
                            and x['blocking'] for x in report['issues']))

    def test_final_report_keeps_missing_history_limitation(self):
        b=data();b['novelty'].update(history_scope='unavailable',scope_note='合成测试未取得历史。')
        with tempfile.TemporaryDirectory() as td:
            run=loop.Path(td)/'run';loop.init_run(run,b)
            batch=loop.sample_run(run,reviewed(b))
            loop.submit_feedback(run,{'batch_id':batch['id'],'dataset_hash':batch['dataset_hash'],
                'completed':True,'reviewer':'synthetic-human',
                'entries':[{'id':rid,'result':'pass','note':''} for rid in batch['new_ids']]})
            self.assertIn('跨批次未核验',(run/'final-report.md').read_text(encoding='utf-8'))

    def test_string_turn_cannot_bypass_exact_duplicate_gate(self):
        b=history(data(),['请解释彩虹形成的原因。']);b['rows'][0]['Turn']='1'
        r=loop.check_bundle(b,reviewed(b))
        self.assertTrue(any(c['exact'] for c in r['novelty']['candidates']))
        with tempfile.TemporaryDirectory() as td:
            run=loop.Path(td)/'run';loop.init_run(run,b)
            with self.assertRaises(loop.LoopError):loop.sample_run(run,reviewed(b))

    def test_numeric_session_is_normalized_for_novelty_review(self):
        b=data();b['rows'][0]['Session']=1
        s=reviewed(b);s['novelty_review']['reviewed_sessions']=['1']
        self.assertFalse(loop.check_bundle(b,s)['blocking'])

    def test_invalid_session_containers_return_structural_issue(self):
        for value in [[],{},None,True]:
            b=data();b['rows'][0]['Session']=value
            loop.semantic_template(b)  # must be safe even before structural check
            r=loop.check_bundle(b)
            self.assertTrue(any(i['rule']=='STR01' for i in r['issues']))

    def test_revise_malformed_history_remains_reportable_and_cannot_sample(self):
        b=data()
        with tempfile.TemporaryDirectory() as td:
            run=loop.Path(td)/'run';loop.init_run(run,b)
            b['novelty'].update(history_scope='provided',history=[{'batch_id':'prior-a','rows':None}])
            state=loop.revise_run(run,b)
            self.assertEqual(state['stage'],'checking')
            r=loop.check_bundle(b)
            self.assertTrue(any(x['rule']=='NOV01' for x in r['issues']))
            with self.assertRaises(loop.LoopError):loop.sample_run(run,loop.semantic_template(b))


if __name__ == '__main__':
    unittest.main()
