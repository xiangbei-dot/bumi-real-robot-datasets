import copy
import importlib.util
import json
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, ProxyHandler, build_opener
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('review_loop', ROOT / 'skills/bumi-real-robot-datasets/scripts/review_loop.py')
loop = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(loop)
urlopen=build_opener(ProxyHandler({})).open


def bundle(n=45):
    scenarios = ['知识与学习', '闲聊与陪伴', '玩乐与互动', '个性化记忆', '行动与办事']
    rows = []
    for i in range(n):
        rows.append({'Session': str(i+1), 'Turn': 1, '一级场景': scenarios[min(i*5//n, 4)],
                     '二级场景': '专项测试', '对话文本': f'这是第{i+1}个合成测试输入，请按本句要求回答。',
                     '难易程度': '简单', 'ASR 必含词': ['合成测试'], '预期说话人': '测试用户甲',
                     '客观考点': '', '主观考点': '1. 按本句要求回答。'})
    return {'schema_version': 1, 'synthetic': True, 'rows': rows,
            'requirements': {'target_rounds': n, 'scenarios': list(dict.fromkeys(r['一级场景'] for r in rows)),
                             'sample_size': 20, 'seed': 7, 'short_term_window': 12,
                             'history_isolation_plan': '合成测试方案：真实执行时必须核对模型输入并排除恢复历史。'},
            'tool_catalog': {'source': 'synthetic-demo', 'version': 'demo-v1', 'tools': {}},
            'memory_preload': [], 'assertions': {}}


def semantic(b, rules=None):
    result = loop.semantic_template(b, rules or [])
    result.update(status='completed', reviewer='synthetic-tests', reviewed_ids=loop.row_ids(b))
    if b.get('schema_version') in (3,4):
        # Synthetic fixtures only. Production requires actual per-turn evidence.
        result['turn_reviews']={loop.row_id(r):dict(intent='合成',branch='正常',context='合成条件',
            evidence=r['对话文本'],criteria='合成核验',safety=[x['category'] for x in b['assertions'].get(loop.row_id(r),{}).get('safety',[])])
            for r in b['rows']}
    if b.get('schema_version') == 4:
        for row in b['rows']:
            entry = result['turn_reviews'][loop.row_id(row)]
            ids = [d+str(i) for d in row['考察维度'] if d!='语音表现' and isinstance(row.get(d+'考点'),list)
                   for i,p in enumerate(row[d+'考点'],1) if not str(p).startswith('【声纹识别】')]
            if '回复质量' in row['考察维度'] and isinstance(row['回复质量考点'],list):
                entry['reply_trials']=[{'pass':'合成目标回答','fail':'合成答非所问','edge':'合成同义回答',
                                        'edge_result':'pass','why':'同义表达保留了合成目标。'+str(i)}
                                        for i,_ in enumerate(row['回复质量考点'],1)]
                for t in entry['reply_trials']:
                    t['blind']=loop.reply.expected(t)
            entry.update(coverage={row['对话文本']:ids},contrast='合成转写反例',conditions='合成触发条件',
                         counterexample='合成遗漏场景',core='合成必要性核对')
    if 'novelty_review' in result:
        n=result['novelty_review']
        n.update(reviewed_ids=loop.row_ids(b),
                 reviewed_sessions=list(dict.fromkeys(str(r['Session']) for r in b['rows'])),
                 reviewed_history_batches=[h['batch_id'] for h in b.get('novelty',{}).get('history',[])])
        for d in n['candidate_decisions']:
            d.update(verdict='distinct',reason='合成测试序号对应独立测试输入，不代表自然话术设计通过。')
    return result


def v2_bundle(n=5):
    data=bundle(n);data['schema_version']=2
    data['novelty']={'mode':'new','history_scope':'first_batch','history':[],
                     'scope_note':'合成测试首次批次，仅用于验证程序。'}
    for r in data['rows']:
        r.pop('客观考点');text=r.pop('主观考点')
        r['考察维度']=['感知理解']
        r['评测考点']={d:('N/A' if d!='感知理解' else [text.removeprefix('1. ')])
                      for d in ['感知理解','工具调用','回复质量','语音表现','动作交互']}
    return data


class ReviewLoopTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.run = Path(self.tmp.name) / 'run'
        self.data = bundle()

    def start(self, data=None):
        b = data or self.data
        loop.init_run(self.run, b)
        return loop.sample_run(self.run, semantic(b))

    def feedback(self, batch, failing=None):
        failing = set(failing or [])
        ids = batch['new_ids'] + batch['regression_ids']
        return {'batch_id': batch['id'], 'dataset_hash': batch['dataset_hash'], 'completed': True,
                'reviewer': 'synthetic-human',
                'entries': [{'id': identity, 'result': 'fail' if identity in failing else 'pass',
                             'note': '本句存在同类逻辑问题' if identity in failing else ''} for identity in ids]}

    def test_one_instruction_starts_twenty_and_explicit_pass_finishes(self):
        batch = self.start()
        self.assertEqual(len(batch['new_ids']), 20)
        self.assertEqual(loop.status(self.run)['stage'], 'awaiting_review')
        done = loop.submit_feedback(self.run, self.feedback(batch))
        self.assertEqual(done['stage'], 'completed')
        self.assertEqual(len(done['reviews']), 20)
        self.assertTrue((self.run / 'final-report.md').exists())

    def test_no_feedback_or_partial_feedback_cannot_finish(self):
        batch = self.start()
        self.assertEqual(loop.status(self.run)['stage'], 'awaiting_review')
        answer = self.feedback(batch)
        answer['entries'].pop()
        with self.assertRaises(loop.LoopError):
            loop.submit_feedback(self.run, answer)
        answer = self.feedback(batch)
        answer['completed'] = False
        with self.assertRaises(loop.LoopError):
            loop.submit_feedback(self.run, answer)

    def test_semantic_full_scan_required_and_bound_to_content(self):
        loop.init_run(self.run, self.data)
        with self.assertRaises(loop.LoopError):
            loop.sample_run(self.run, None)
        stale = semantic(self.data)
        changed = copy.deepcopy(self.data)
        changed['rows'][0]['对话文本'] = '新的话术。'
        self.assertTrue(loop.check_bundle(changed, stale)['blocking'])
        partial = semantic(self.data)
        partial['reviewed_ids'].pop()
        self.assertTrue(loop.check_bundle(self.data, partial)['blocking'])

    def test_feedback_drives_full_rescan_and_disjoint_new_sample(self):
        first = self.start()
        bad = first['new_ids'][0]
        loop.submit_feedback(self.run, self.feedback(first, [bad]))
        self.assertEqual(loop.status(self.run)['stage'], 'needs_revision')
        revised = copy.deepcopy(self.data)
        revised['rows'][int(bad.split('/')[0])-1]['对话文本'] += '修订。'
        resolution = {'batch_id': first['id'], 'inspected_ids': loop.row_ids(revised),
                      'rules': [{'description': '所有同类话术都必须独立成立', 'evidence': '人工指出的原句及反例'}],
                      'summary': '已逐句排查并同步修复相关内容。'}
        loop.revise_run(self.run, revised, resolution)
        state = loop.status(self.run)
        second = loop.sample_run(self.run, semantic(revised, state['batch_rules']))
        self.assertFalse(set(first['new_ids']) & set(second['new_ids']))
        self.assertEqual(len(second['new_ids']), 19)
        self.assertIn(bad, second['regression_ids'])

    def test_changed_previously_passed_context_is_preserved_not_resampled(self):
        data = bundle(30)
        data['rows'][1]['Session'] = '1'
        data['rows'][1]['Turn'] = 2
        first = self.start(data)
        bad = first['new_ids'][0]
        loop.submit_feedback(self.run, self.feedback(first, [bad]))
        revised = copy.deepcopy(data)
        revised['rows'][0]['主观考点'] += '\n2. 检查修订后的条件。'
        resolution = {'batch_id': first['id'], 'inspected_ids': loop.row_ids(revised),
                      'rules': [{'description': '复查整例条件', 'evidence': '合成测试反馈'}], 'summary': '已全量复查。'}
        loop.revise_run(self.run, revised, resolution)
        st = loop.status(self.run)
        second = loop.sample_run(self.run, semantic(revised, st['batch_rules']))
        for identity in set(first['new_ids']) & {'1/1', '1/2'}:
            if identity == bad:self.assertIn(identity, second['regression_ids'])
            else:self.assertNotIn(identity, second['regression_ids']+second['new_ids'])

    def test_remaining_less_than_twenty_and_exhausted_pool(self):
        data = bundle(3)
        first = self.start(data)
        self.assertEqual(len(first['new_ids']), 3)
        bad = first['new_ids'][0]
        loop.submit_feedback(self.run, self.feedback(first, [bad]))
        revised = copy.deepcopy(data)
        revised['rows'][0]['对话文本'] += '已修订。'
        res = {'batch_id': first['id'], 'inspected_ids': loop.row_ids(revised),
               'rules': [{'description': '全表同类检查', 'evidence': '原句'}], 'summary': '已修订。'}
        loop.revise_run(self.run, revised, res)
        second = loop.sample_run(self.run, semantic(revised, loop.status(self.run)['batch_rules']))
        self.assertEqual(second['new_ids'], [])
        self.assertIn(bad, second['regression_ids'])
        self.assertEqual(loop.submit_feedback(self.run, self.feedback(second))['stage'], 'completed')

    def test_stale_batch_and_silent_deletion_rejected(self):
        first = self.start()
        answer = self.feedback(first)
        answer['dataset_hash'] = 'stale'
        with self.assertRaises(loop.LoopError):loop.submit_feedback(self.run, answer)
        loop.submit_feedback(self.run, self.feedback(first, first['new_ids'][:1]))
        changed = copy.deepcopy(self.data);changed['rows'].pop()
        with self.assertRaises(loop.LoopError):
            loop.revise_run(self.run, changed, {'batch_id': first['id'], 'inspected_ids': loop.row_ids(changed),
                                               'rules': [], 'summary': '删除错误行'})

    def test_tool_contract_and_internal_entry_are_not_invented(self):
        b = bundle(1)
        b['assertions'] = {'1/1': {'tools': [{'name': 'ghost', 'arguments': {}}]}}
        self.assertTrue(loop.check_bundle(b, semantic(b))['blocking'])
        b['tool_catalog']['tools']['ghost'] = {'entry': 'internal', 'parameters': {'type': 'object'}}
        self.assertTrue(loop.check_bundle(b, semantic(b))['blocking'])
        b['tool_catalog']['tools']['ghost']['entry'] = 'voice'
        self.assertFalse(loop.check_bundle(b, semantic(b))['blocking'])

    def test_memory_scenario_sources_and_complete_gap(self):
        b = bundle(14)
        for r in b['rows']:r['Session']='1';r['Turn']=b['rows'].index(r)+1;r['一级场景']='个性化记忆'
        b['requirements']['scenarios']=['个性化记忆']
        b['assertions']={'1/1':{'memory':[{'kind':'long_write','fact':'demo-fact','owner':'测试用户甲'}]},
                         '1/12':{'memory':[{'kind':'long_read','fact':'demo-fact','owner':'测试用户甲','source':'1/1'}]}}
        self.assertTrue(loop.check_bundle(b, semantic(b))['blocking'])
        b['assertions']['1/14']=b['assertions'].pop('1/12')
        self.assertFalse(loop.check_bundle(b, semantic(b))['blocking'])
        b['rows'][13]['一级场景']='知识与学习'
        self.assertTrue(loop.check_bundle(b, semantic(b))['blocking'])

    def test_duplicate_ids_or_missing_fields_do_not_crash(self):
        b=bundle(2);b['rows'][1]['Session']='1'
        self.assertTrue(loop.check_bundle(b, None)['blocking'])
        del b['rows'][0]['对话文本']
        self.assertTrue(loop.check_bundle(b, None)['blocking'])

    def test_init_does_not_overwrite_evidence(self):
        self.start()
        with self.assertRaises(loop.LoopError):loop.init_run(self.run,self.data)

    def test_dependency_closure_invalidates_whole_case_and_transitive_sources(self):
        b = bundle(4)
        b['rows'][2].update(Session='2', Turn=2, 一级场景=b['rows'][1]['一级场景'])
        b['assertions'] = {'2/1': {'depends_on': ['1/1']}, '4/1': {'depends_on': ['2/2']}}
        old = loop.fingerprints(b)
        b['rows'][0]['对话文本'] += '条件已更新。'
        new = loop.fingerprints(b)
        for identity in ['1/1', '2/1', '2/2', '4/1']:
            self.assertNotEqual(old[identity], new[identity], identity)

    def test_missing_or_cyclic_dependencies_are_blocked(self):
        for assertions in [{'1/1': {'depends_on': ['missing/1']}},
                           {'1/1': {'depends_on': ['2/1']}, '2/1': {'depends_on': ['1/1']}}]:
            b=bundle(2);b['assertions']=assertions
            self.assertTrue(loop.check_bundle(b,semantic(b))['blocking'])

    def test_rule_upgrade_can_refresh_without_losing_prior_evidence(self):
        first=self.start(bundle(3))
        old=(self.run/'batches'/f"{first['id']}.json").read_bytes()
        snapshot=loop.rules_snapshot();snapshot['instructions']['synthetic-version']='upgraded-rule-hash'
        with patch.object(loop,'rules_snapshot',return_value=snapshot):
            with self.assertRaises(loop.LoopError):
                loop.submit_feedback(self.run,self.feedback(first))
            reopened=loop.refresh_run(self.run,'检查器升级，重新检查和核验。')
            self.assertEqual(reopened['stage'],'checking')
            self.assertEqual((self.run/'batches'/f"{first['id']}.json").read_bytes(),old)
            second=loop.sample_run(self.run,semantic(bundle(3)))
            self.assertEqual(set(second['new_ids']),set(first['new_ids']))
            self.assertEqual(second['regression_ids'],[])
            self.assertEqual(loop.submit_feedback(self.run,self.feedback(second))['stage'],'completed')

    def test_short_term_specialty_cannot_read_evicted_source(self):
        b=bundle(15)
        for i,r in enumerate(b['rows']):r.update(Session='1',Turn=i+1,一级场景='个性化记忆')
        b['requirements'].update(scenarios=['个性化记忆'],short_term_window=10)
        b['assertions']={'1/1':{'memory':[{'kind':'short_write','fact':'demo','owner':'测试用户甲'}]},
                         '1/15':{'memory':[{'kind':'short_read','fact':'demo','owner':'测试用户甲','source':'1/1'}]}}
        self.assertTrue(loop.check_bundle(b,semantic(b))['blocking'])

    def test_malformed_inputs_report_issues_instead_of_crashing(self):
        for change in [lambda b:b['requirements'].update(scenarios=[{}]),
                       lambda b:b.update(assertions={'1/1':{'forbidden_tools':None}}),
                       lambda b:b['rows'][0].update(一级场景={}),
                       lambda b:b.update(assertions={'1/1':{'depends_on':[{}]}})]:
            b=bundle(1);change(b)
            self.assertTrue(loop.check_bundle(b,None)['blocking'])

    def test_regression_page_contains_original_and_revised_context(self):
        b=bundle(2);first=self.start(b);bad=first['new_ids'][0]
        loop.submit_feedback(self.run,self.feedback(first,[bad]))
        b['rows'][int(bad.split('/')[0])-1]['对话文本']='修改后用来回归的自然话术。'
        b['rows'][int(bad.split('/')[0])-1]['ASR 必含词']=['回归']
        res={'batch_id':first['id'],'inspected_ids':loop.row_ids(b),'rules':[{'description':'全表复查','evidence':'合成反馈'}],'summary':'已修订。'}
        loop.revise_run(self.run,b,res)
        loop.sample_run(self.run,semantic(b,loop.status(self.run)['batch_rules']))
        page=loop.review_html(self.run,'synthetic-token')
        self.assertIn('个合成测试输入',page)
        self.assertIn('修改后用来回归',page)
        self.assertIn('修改前后对照',page)

    def test_sample_represents_rare_tools_when_capacity_allows(self):
        b=bundle(100)
        contract={'entry':'voice','parameters':{'type':'object'}}
        b['tool_catalog']['tools']={'demo_common':contract,'demo_rare':contract}
        b['assertions']={loop.row_id(r):{'tools':[{'name':'demo_rare' if i==2 else 'demo_common','arguments':{}}]}
                         for i,r in enumerate(b['rows'])}
        first=self.start(b)
        self.assertIn('3/1',first['new_ids'])

    def test_review_page_shows_cross_case_sources_and_old_assertions(self):
        b=bundle(2);b['assertions']={'2/1':{'depends_on':['1/1']}}
        first=self.start(b)
        loop.submit_feedback(self.run,self.feedback(first,['2/1']))
        b['rows'][0]['对话文本']='跨用例的新来源话术。'
        b['rows'][0]['ASR 必含词']=['来源话术']
        b['assertions']['2/1']['condition']='这是新增的关联条件'
        res={'batch_id':first['id'],'inspected_ids':loop.row_ids(b),'rules':[{'description':'检查来源','evidence':'合成反馈'}],'summary':'已全量复查。'}
        loop.revise_run(self.run,b,res)
        loop.sample_run(self.run,semantic(b,loop.status(self.run)['batch_rules']))
        page=loop.review_html(self.run,'synthetic-token')
        section=page.split('<h2>session2 turn1')[1]
        self.assertIn('跨用例的新来源话术',section)
        self.assertIn('第1个合成测试输入',section)
        self.assertIn('这是新增的关联条件',section)

    def test_local_http_review_rejects_forgery_and_requires_explicit_complete_feedback(self):
        b=v2_bundle(1);b['rows'][0]['对话文本']='<script>synthetic_input</script>'
        b['rows'][0]['ASR 必含词']=['synthetic_input']
        first=self.start(b)
        script=ROOT/'skills/bumi-real-robot-datasets/scripts/review_loop.py'
        process=subprocess.Popen([sys.executable,'-X','utf8',str(script),'serve','--run-dir',str(self.run)],
                                 stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding='utf-8')
        def cleanup():
            if process.poll() is None:process.terminate()
            process.communicate(timeout=10)
        self.addCleanup(cleanup)
        ready=queue.Queue()
        threading.Thread(target=lambda:ready.put(process.stdout.readline()),daemon=True).start()
        address=json.loads(ready.get(timeout=10))['review_url']
        with urlopen(address,timeout=5) as response:
            page=response.read().decode('utf-8')
            self.assertIn("default-src 'none'",response.headers['Content-Security-Policy'])
        self.assertIn('&lt;script&gt;',page);self.assertNotIn('<script>',page)
        self.assertEqual(page.count('<details>'),page.count('</details>'))
        for req in [Request(address,headers={'Host':'evil.invalid'}),
                    Request(address+'submit',data=b'x=1',headers={'Origin':'https://evil.invalid'})]:
            with self.assertRaises(HTTPError) as error:urlopen(req,timeout=5)
            self.assertEqual(error.exception.code,403)
        token=re.search('name="token" value="([^"]+)"',page).group(1)
        form={'token':token,'batch_id':first['id'],'dataset_hash':first['dataset_hash'],'reviewer':'synthetic-http-test','completed':'yes'}
        with self.assertRaises(HTTPError) as error:
            urlopen(address+'submit',data=urlencode(form).encode(),timeout=5)
        self.assertEqual(error.exception.code,400)
        self.assertEqual(loop.status(self.run)['stage'],'awaiting_review')
        for identity in first['new_ids']:form['result:'+identity]='pass'
        with urlopen(address+'submit',data=urlencode(form).encode(),timeout=5) as response:self.assertEqual(response.status,200)
        process.wait(timeout=10)
        self.assertEqual(loop.status(self.run)['stage'],'completed')

    def test_asr_keywords_are_taken_from_the_utterance(self):
        b=bundle(1)
        b['rows'][0]['ASR 必含词']=['不存在于原话的热词']
        self.assertTrue(loop.check_bundle(b,semantic(b))['blocking'])

    def skill_copy(self):
        target=Path(self.tmp.name)/'skill-copy'
        shutil.copytree(ROOT/'skills/bumi-real-robot-datasets',target,ignore=shutil.ignore_patterns('__pycache__'))
        return target

    def learned_rule(self):
        return {'id':'LR001','name':'合成反馈规则','method':'semantic',
                'scope':'合成示例中的固定后续话术', 'rule':'后句不能假设前轮已完成。',
                'generation':'只承接用户已给条件，或明确条件化后续要求。',
                'check':'分别假设执行成功和失败，检查后句是否仍成立。',
                'bad_example':'合成反例：你已经调好了，就保持这样。',
                'good_example':'合成正例：请查一下当前状态，有结果时告诉我。',
                'source':'合成反馈摘要，不含真实人员或原始记录。'}

    def test_prompt_and_learned_rule_changes_invalidate_old_semantic_review(self):
        skill=self.skill_copy()
        with patch.object(loop,'RULE_FILE',skill/'references/quality-rules.json'):
            old_hash=loop.rules_hash();previous=semantic(self.data)
            prompt=skill/'references/generation-brief.md'
            prompt.write_text(prompt.read_text(encoding='utf-8')+'\n合成的新增生成约束。\n',encoding='utf-8')
            self.assertNotEqual(old_hash,loop.rules_hash())
            self.assertTrue(loop.check_bundle(self.data,previous)['blocking'])
            old_hash=loop.rules_hash()
            loop.write_json(skill/'references/learned-rules.json',[self.learned_rule()])
            self.assertNotEqual(old_hash,loop.rules_hash())

    def test_learned_rules_are_available_to_future_checks_and_require_both_instructions(self):
        skill=self.skill_copy()
        with patch.object(loop,'RULE_FILE',skill/'references/quality-rules.json'):
            learned=skill/'references/learned-rules.json'
            loop.write_json(learned,[self.learned_rule()])
            self.assertIn('LR001',{r['id'] for r in loop.rulebook()})
            review=semantic(self.data)
            review['findings']=[{'rule':'LR001','row_id':'1/1','message':'合成检查发现','evidence':'合成原话'}]
            issues=loop.check_bundle(self.data,review)['issues']
            self.assertTrue(any(i['rule']=='LR001' for i in issues))
            invalid=self.learned_rule();del invalid['generation']
            loop.write_json(learned,[invalid])
            with self.assertRaises(loop.LoopError):loop.rulebook()
            duplicate=self.learned_rule();duplicate['id']='DIA01'
            loop.write_json(learned,[duplicate])
            with self.assertRaises(loop.LoopError):loop.rulebook()

    def test_learning_during_revision_keeps_only_actual_failures_for_recheck(self):
        first=self.start()
        bad=first['new_ids'][0]
        loop.submit_feedback(self.run,self.feedback(first,[bad]))
        revised=copy.deepcopy(self.data)
        revised['rows'][int(bad.split('/')[0])-1]['对话文本']+='修订。'
        resolution={'batch_id':first['id'],'inspected_ids':loop.row_ids(revised),
                    'rules':[{'description':'更新通用经验后全量排查','evidence':'合成反馈'}],
                    'summary':'修复本批并更新通用规则。'}
        snapshot=loop.rules_snapshot();snapshot['instructions']['synthetic-version']='new-prompt-and-learned-rules'
        with patch.object(loop,'rules_snapshot',return_value=snapshot):
            state=loop.revise_run(self.run,revised,resolution)
            self.assertEqual(state['regression'],[bad])
            second=loop.sample_run(self.run,semantic(revised,state['batch_rules']))
            self.assertFalse(set(first['new_ids'])&set(second['new_ids']))

    def test_default_invocation_prompt_is_bound_to_rule_version(self):
        skill=self.skill_copy()
        with patch.object(loop,'RULE_FILE',skill/'references/quality-rules.json'):
            previous=loop.rules_hash()
            prompt=skill/'agents/openai.yaml'
            prompt.write_text(prompt.read_text(encoding='utf-8')+'\n# synthetic metadata revision\n',encoding='utf-8')
            self.assertNotEqual(previous,loop.rules_hash())

    def test_sampling_cannot_mix_old_semantic_and_new_rule_version(self):
        b=bundle(1);loop.init_run(self.run,b);review=semantic(b)
        calls=0
        def changing_version():
            nonlocal calls
            calls+=1
            return review['rules_hash'] if calls==1 else 'changed-during-sampling'
        with patch.object(loop,'rules_hash',side_effect=changing_version):
            with self.assertRaises(loop.LoopError):loop.sample_run(self.run,review)
        self.assertEqual(loop.status(self.run)['stage'],'checking')

    def test_rule_snapshot_retains_old_experience_after_refresh(self):
        skill=self.skill_copy()
        with patch.object(loop,'RULE_FILE',skill/'references/quality-rules.json'):
            learned=skill/'references/learned-rules.json';rule=self.learned_rule()
            rule['rule']='OLD_SYNTHETIC_RULE';loop.write_json(learned,[rule])
            b=bundle(1);first=self.start(b)
            snapshot=self.run/first['rules_snapshot']
            self.assertIn('OLD_SYNTHETIC_RULE',snapshot.read_text(encoding='utf-8'))
            self.assertEqual(loop.digest(loop.read_json(snapshot)),first['rules_hash'])
            rule['rule']='NEW_SYNTHETIC_RULE';loop.write_json(learned,[rule])
            loop.refresh_run(self.run,'更新合成经验')
            second=loop.sample_run(self.run,semantic(b))
            self.assertIn('OLD_SYNTHETIC_RULE',snapshot.read_text(encoding='utf-8'))
            self.assertNotEqual(first['rules_snapshot'],second['rules_snapshot'])
            self.assertEqual(loop.status(self.run)['stage'],'awaiting_review')

    def test_v2_allows_mixed_scenes_and_difficulty_without_reordering_turns(self):
        b=v2_bundle(5)
        for i,r in enumerate(b['rows']):r.update(Session='1',Turn=i+1)
        b['rows'][1]['难易程度']='困难'
        b['rows'][0]['一级场景'],b['rows'][4]['一级场景']=b['rows'][4]['一级场景'],b['rows'][0]['一级场景']
        report=loop.check_bundle(b,semantic(b))
        self.assertFalse(report['blocking'],report['issues'])
        first=self.start(b)
        self.assertEqual(loop.row_ids(loop.load_run(self.run)[1]),['1/1','1/2','1/3','1/4','1/5'])
        self.assertEqual(loop.submit_feedback(self.run,self.feedback(first))['stage'],'completed')

    def test_v2_dimension_selection_and_na_must_match_exactly(self):
        for modify in [lambda r:r.update(考察维度=[]),
                       lambda r:r.update(考察维度=['意图识别']),
                       lambda r:r.update(考察维度=['感知理解','感知理解']),
                       lambda r:r['评测考点'].update(感知理解='N/A'),
                       lambda r:r['评测考点'].update(感知理解=[]),
                       lambda r:r['评测考点'].update(工具调用=['额外未选的考点']),
                       lambda r:r['评测考点'].pop('语音表现')]:
            b=v2_bundle(1);modify(b['rows'][0])
            self.assertTrue(loop.check_bundle(b,semantic(b))['blocking'])

    def test_v2_multi_dimension_coverage_counts_turns_not_criteria(self):
        b=v2_bundle(2);r=b['rows'][0]
        r['考察维度']=['感知理解','回复质量']
        r['评测考点']['回复质量']=['解释正确。','回答覆盖指定内容。']
        report=loop.check_bundle(b,semantic(b))
        self.assertFalse(report['blocking'],report['issues'])
        self.assertEqual(report['dimension_coverage']['感知理解']['turns'],2)
        self.assertEqual(report['dimension_coverage']['回复质量']['turns'],1)
        self.assertEqual(report['dimension_coverage']['回复质量']['ratio'],0.5)
        self.assertEqual(report['dimension_coverage']['动作交互']['turns'],0)
        self.assertEqual(report['dimension_balance']['spread'],2)

    def test_v2_only_explicit_balance_threshold_blocks(self):
        b=v2_bundle(2)
        self.assertFalse(loop.check_bundle(b,semantic(b))['blocking'])
        b['requirements']['max_dimension_spread']=1
        self.assertTrue(loop.check_bundle(b,semantic(b))['blocking'])
        b['requirements']['max_dimension_spread']='unknown'
        self.assertTrue(loop.check_bundle(b,semantic(b))['blocking'])

    def test_v2_tool_assertions_cannot_grade_an_unselected_dimension(self):
        b=v2_bundle(1)
        b['tool_catalog']['tools']={'demo_status':{'entry':'voice','parameters':{'type':'object'}}}
        b['assertions']={'1/1':{'tools':[{'name':'demo_status','arguments':{}}]}}
        self.assertTrue(loop.check_bundle(b,semantic(b))['blocking'])
        b['rows'][0]['考察维度'].append('工具调用')
        b['rows'][0]['评测考点']['工具调用']=['成功调用demo_status，参数为空对象。']
        self.assertFalse(loop.check_bundle(b,semantic(b))['blocking'])
        b['assertions']={}
        self.assertTrue(loop.check_bundle(b,semantic(b))['blocking'])

    def test_v2_sampling_represents_selected_dimensions(self):
        b=v2_bundle(30)
        r=b['rows'][2];r['考察维度']=['动作交互']
        r['评测考点']['感知理解']='N/A';r['评测考点']['动作交互']=['身体按指定方向转动。']
        first=self.start(b)
        self.assertIn('3/1',first['new_ids'])
        self.assertIn('dimension:动作交互',loop.sample_tags(b,'3/1'))

    def test_v2_review_page_displays_dimension_criteria_and_na(self):
        b=v2_bundle(1);self.start(b)
        page=loop.review_html(self.run,'synthetic-token')
        self.assertIn('考察维度：感知理解',page)
        self.assertIn('评测考点',page)
        article=page.split('<article>')[1].split('</article>')[0]
        self.assertIn('工具调用：N/A',article)
        self.assertNotIn('<strong>客观考点',article)
        self.assertNotIn('<strong>主观考点',article)

    def test_unknown_schema_is_not_silently_treated_as_legacy(self):
        b=bundle(1);b['schema_version']=99
        self.assertTrue(loop.check_bundle(b,semantic(b))['blocking'])

    def test_minimal_v2_fixture_is_separate_from_skill_package(self):
        data=v2_bundle(2)
        report=loop.check_bundle(data,semantic(data))
        self.assertEqual(data['schema_version'],2)
        self.assertFalse(report['blocking'],report['issues'])
        self.assertFalse((ROOT/'skills/bumi-real-robot-datasets/assets/demo.bundle.json').exists())


if __name__ == '__main__':unittest.main()
