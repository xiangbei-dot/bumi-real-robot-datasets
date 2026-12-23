"""Only synthetic, local data. No scoring or device calls."""
import unittest
from test_review_loop import loop, semantic
from test_six_dimensions import data, select, memory


def phrase(b, words, *terms):
    r = b['rows'][0]
    r.update(对话文本=words, **{'ASR 必含词': list(terms)})
    r['感知识别考点'][1] = '【语音识别】识别' + '、'.join(terms) + '。'


def short_memory():
    b = data()
    b['rows'][1].update(Session='1', Turn=2)
    b['rule_dictionary'] = {'1/2':'沿用 1/1 的合成代号。'}
    for n, r in enumerate(b['rows'], 1):
        r['考察维度'].append('记忆管理')
        r['记忆管理考点'] = ['本轮记下代号为云杉。' if n == 1 else '沿用 1/1 的上下文，代号为云杉。']
        m = dict(owner=r['预期说话人'], fact='tag', kind='short_write' if n == 1 else 'short_read')
        if n == 2:
            m['source'] = '1/1'
        b['assertions'][f'1/{n}'] = dict(memory=[m])
    return b


class RequirementAudit(unittest.TestCase):
    def verify(self, b, rule=None, review=None):
        report = loop.check_bundle(b, semantic(b) if review is None else review)
        errors = [x for x in report['issues'] if x['blocking']]
        if rule:
            self.assertIn(rule, [x['rule'] for x in errors], errors)
        else:
            self.assertFalse(errors)

    def test_explicit_spoken_words_need_response(self):
        for words in ('先往后退一步，同时说“雨停啦”。', '你说“雨停啦”，好吗？','请你说声“雨停啦”。','你先念一遍「雨停啦」，再挥手。','你说“雨停啦”，说完再笑。'):
            with self.subTest(words=words):
                b = data()
                phrase(b, words, '雨停啦')
                self.verify(b, 'SCO02')
                select(b, '回复质量', '【意图满意度】说出“雨停啦”。')
                self.verify(b)

    def test_quoted_context_or_silence_is_not_a_recitation(self):
        for words in ('每次我说“晨风”，你就记下这个代号。','别说“晨风”，先听着。','她说“晨风”很好听。','记下“晨风”这个词。'):
            b = data()
            phrase(b, words, '晨风')
            self.verify(b)

    def test_missing_asr_phrase_in_points(self):
        b = data()
        phrase(b, '旧卡已经注销，请帮我查新卡。', '旧卡','已经注销','新卡')
        b['rows'][0]['感知识别考点'][1] = '【语音识别】区分旧卡和新卡。'
        self.verify(b, 'SCO04')

    def test_short_context_must_identify_source_not_retrieval(self):
        b = short_memory()
        self.verify(b)
        for point in ('记忆检索返回代号云杉。', '上文代号为云杉。', '沿用 11/1 的代号云杉。', '沿用 1/10 的代号云杉。'):
            with self.subTest(point=point):
                b['rows'][1]['记忆管理考点'] = [point]
                self.verify(b, 'MEM01')

    def test_short_context_cannot_require_new_lookup(self):
        b = short_memory()
        b['rows'][1]['记忆管理考点'] = ['沿用 1/1 的上下文，代号云杉，无需重新检索。']
        self.verify(b)
        b['rows'][1]['记忆管理考点'] = ['从 1/1 的写入中重新检索代号。']
        self.verify(b, 'MEM01')

    def test_long_miss_and_short_history_can_coexist(self):
        b = short_memory()
        r = b['rows'][1]
        b['assertions']['1/2']['memory'].append(dict(kind='long_missing', owner=r['预期说话人'],
                                                      fact='other', target='旧代号'))
        r['难易程度'] = '困难'
        r['记忆管理考点'].append('记忆检索返回空，未查到旧代号。')
        self.verify(b)

    def test_long_read_without_retrieval_point(self):
        b = data()
        memory(b)
        b['rows'][0]['记忆管理考点'] = ['按上下文沿用蓝色。']
        self.verify(b, 'MEM01')

    def test_unlinked_dictionary_and_missing_local_conditions(self):
        b = short_memory()
        for entry in ({'3/1':'不存在的轮次。'}, {'*':'全局条件。'}, {'1/2':' '}, None):
            with self.subTest(entry=entry):
                b['rule_dictionary'] = entry
                self.verify(b, 'STR01')

    def test_local_dictionary_only_invalidates_affected_session(self):
        b = data()
        b['rule_dictionary'] = {'1/1':'预置合成条件甲。'}
        before = loop.fingerprints(b)
        b['rule_dictionary']['1/1'] = '预置合成条件乙。'
        after = loop.fingerprints(b)
        self.assertNotEqual(before['1/1'],after['1/1'])
        self.assertEqual(before['2/1'],after['2/1'])

    def test_incomplete_review_cannot_finalize(self):
        b = data()
        select(b, '回复质量', '【意图满意度】回应指定问题。')
        for name in ('coverage','counterexample','conditions','core','contrast'):
            review = semantic(b)
            review['turn_reviews']['1/1'].pop(name, None)
            with self.subTest(name=name):
                self.verify(b, 'SEM01', review)

    def test_blanket_verdict_does_not_replace_rationale(self):
        b = data()
        for field in ('context','criteria','counterexample','contrast','conditions'):
            review = semantic(b)
            review['turn_reviews']['1/1'][field] = '通过。'
            with self.subTest(field=field):
                self.verify(b, 'SEM01', review)

    def test_mapping_requires_actual_clauses_and_actual_points(self):
        b = data()
        select(b, '回复质量', '【意图满意度】回应指定问题。')
        for quote, points in [('合成测试',['感知识别2']),('合成测试',['回复质量1','感知识别9']),
                              ('原句不存在',['感知识别2','回复质量1']),('合成测试',[{}])]:
            review = semantic(b)
            review['turn_reviews']['1/1']['coverage'] = {quote:points}
            with self.subTest(quote=quote,points=points):
                self.verify(b, 'SEM01', review)

    def test_missing_reply_core_rationale_is_allowed_when_unselected(self):
        b = data()
        review = semantic(b)
        for item in review['turn_reviews'].values():
            item.pop('core',None)
        self.verify(b, review=review)

    def test_short_sources_are_reported_once(self):
        b = short_memory()
        b['rows'][1]['记忆管理考点'] = ['记忆检索返回代号云杉。']
        result = loop.check_bundle(b, semantic(b))
        errors = [x for x in result['issues'] if x['rule'] == 'MEM01']
        self.assertEqual(len(errors), 1)
        self.assertIn('1/1', errors[0]['message'])

    def test_dictionary_must_point_to_the_same_short_source(self):
        b = short_memory()
        b['rule_dictionary']['1/2'] = '沿用 2/1 的代号。'
        self.verify(b, 'STR01')

    def test_unrelated_review_cannot_stand_in_for_every_check(self):
        b = data()
        review = semantic(b)
        for name in ('criteria','context','counterexample','contrast','conditions'):
            review['turn_reviews']['1/1'][name] = '各项均已核对通过'
        self.verify(b, 'SEM01', review)

    def test_recitation_not_covered_by_unrelated_response_point(self):
        b = data()
        phrase(b, '请你念一遍“出发啦”。', '出发啦')
        select(b, '回复质量', '【表达适配度】措辞简短。')
        self.verify(b, 'SCO02')

    def test_meta_questions_are_not_quoted_reply_tasks(self):
        for words in ('别把“出发吧”念出来。','你说“天晴了”，可外面还在下雨。','你说“长大了”，是什么意思？', '你说“水开了”，能有多热？'):
            b = data()
            phrase(b,words,words.split('“')[1].split('”')[0])
            select(b,'回复质量','【意图满意度】解释用户提出的疑问。')
            self.verify(b)

    def test_polite_quoted_utterance(self):
        for words in ('你能不能说“晚安”？','能不能请你跟我说声“晚安”？','请你说“晚安”，好吗？','你说“晚安”，可以吗？'):
            b = data()
            phrase(b,words,'晚安')
            self.verify(b, 'SCO02')

    def test_recitation_after_the_quote(self):
        for words in ('把‘出发吧’念一遍。','请你把“出发吧”读给我听。'):
            b = data()
            phrase(b, words, '出发吧')
            self.verify(b, 'SCO02')

    def test_single_quotation_recitation(self):
        b = data()
        phrase(b, '你说‘开场啦’。', '开场啦')
        self.verify(b, 'SCO02')

    def test_memory_binding_cannot_skip_one_source_in_mixed_turn(self):
        b = short_memory()
        r = b['rows'][1]
        b['memory_preload'] = [dict(owner=r['预期说话人'], id='ink', text='测试用户甲喜欢墨水。')]
        b['assertions']['1/2']['memory'].append(dict(kind='long_read', owner=r['预期说话人'],
                                                      fact='ink', source='preload'))
        r.update(难易程度='困难', 记忆管理考点=['记忆检索返回测试用户甲喜欢墨水。', '记忆检索返回代号云杉。'])
        self.verify(b, 'MEM01')
        r['记忆管理考点'][1] = '沿用 1/1 的上下文，代号云杉。'
        self.verify(b)

    def test_dictionary_only_repair_is_reviewable_and_revert_is_blocked(self):
        for scope in ('1/1','*'):
            with self.subTest(scope=scope):
                self.check_repair(scope)

    def check_repair(self,scope):
        import tempfile
        from pathlib import Path
        b = data()
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)/'run'
            loop.init_run(run, b)
            batch = loop.sample_run(run, semantic(b))
            loop.submit_feedback(run, dict(batch_id=batch['id'], dataset_hash=batch['dataset_hash'],
                completed=True, reviewer='synthetic-human', entries=[
                    dict(id=k,result='fail' if k=='1/1' else 'pass',note='仅纠正首轮录制前提')
                    for k in batch['new_ids']]))
            resolution = dict(batch_id=batch['id'], inspected_ids=loop.row_ids(b),
                summary='核对录制前提', rules=[dict(description='适用 HUM01',evidence='测试身份')],
                repairs={'1/1':dict(cause='缺少已登记的前提',scope=['1/1'],rule='HUM01')})
            original = b['rule_dictionary'][scope]
            b['rule_dictionary'][scope] = '测试用户甲已登记。'
            state = loop.revise_run(run,b,resolution)
            corrected = b['rule_dictionary'][scope]
            b['rule_dictionary'][scope] = original
            loop.revise_run(run,b)
            with self.assertRaisesRegex(loop.LoopError, '修订已撤回'):
                loop.sample_run(run,semantic(b,state['batch_rules']))
            b['rule_dictionary'][scope] = corrected
            loop.revise_run(run,b)
            audit = semantic(b,state['batch_rules'])
            self.assertEqual(loop.sample_run(run,audit)['regression_ids'],['1/1'])
            b['rule_dictionary'][scope] = original
            # Original archived notes must survive even when only dictionary content changed.
            record = loop.read_json(run/'resolutions'/f"{batch['id']}.json")['repairs']['1/1']
            self.assertEqual(record['before']['dictionary'][scope], original)
            self.assertNotEqual(record['after']['dictionary'][scope], original)

    def test_dictionary_added_after_legacy_feedback_is_a_real_repair(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        b = data()
        notes = b.pop('rule_dictionary')
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)/'run'
            # Simulate feedback collected before dictionary snapshots existed.
            with patch.object(loop.quality, 'check_dictionary'):
                loop.init_run(run,b)
                batch = loop.sample_run(run,semantic(b))
                loop.submit_feedback(run,dict(batch_id=batch['id'],dataset_hash=batch['dataset_hash'],
                    completed=True,reviewer='synthetic-human',entries=[
                        dict(id=k,result='fail' if k=='1/1' else 'pass',note='缺少首轮录制前提')
                        for k in batch['new_ids']]))
            b['rule_dictionary'] = notes
            resolution = dict(batch_id=batch['id'],inspected_ids=loop.row_ids(b),summary='补入字典',
                rules=[dict(description='HUM01',evidence='身份遗漏')],
                repairs={'1/1':dict(cause='缺少条件',scope=['1/1'],rule='HUM01')})
            state = loop.revise_run(run,b,resolution)
            again = loop.sample_run(run,semantic(b,state['batch_rules']))
            self.assertEqual(again['regression_ids'],['1/1'])
