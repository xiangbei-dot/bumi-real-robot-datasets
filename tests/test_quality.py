"""Synthetic checks only."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from test_scoring_v3 import data
from test_review_loop import loop, semantic


def check(b):
    return loop.check_bundle(b, semantic(b))


def call(b, name='demo_read', args=None, **extra):
    r = b['rows'][0]
    if '调用管理' not in r['考察维度']:
        r['考察维度'].append('调用管理')
        r['调用管理考点'] = []
    r['调用管理考点'].append(f'成功调用{name}。')
    b['tool_catalog']['tools'][name] = {'entry':'voice','parameters':{'type':'object'}}
    b['assertions'].setdefault('1/1',{}).setdefault('tools',[]).append(dict(name=name,arguments=args or {},**extra))


def memory(n=2):
    b=data()
    b['requirements'].update(target_rounds=n,short_term_window=10,scenarios=['个性化记忆'])
    b['rows']=[dict(b['rows'][0],Session='1',Turn=i+1,一级场景='个性化记忆',对话文本=f'合成测试第{i+1}轮。') for i in range(n)]
    b['memory_preload']=[dict(owner='测试用户甲',id='f',text='合成旧值')]
    return b


def event(b,i,kind,fact='f',**kw):
    b['rows'][i-1].update(感知理解考点='N/A',考察维度=['调用管理','语音表现'],调用管理考点=['核验合成事实的有效状态。'])
    b['assertions'][f'1/{i}']={'memory':[dict(kind=kind,owner='测试用户甲',fact=fact,**kw)]}


class Design(unittest.TestCase):
    def block(self,b,rule):
        q=check(b)
        self.assertIn(rule,[x['rule'] for x in q['issues'] if x['blocking']],q['issues'])

    def test_session_target(self):
        b=data(); b['requirements']['target_sessions']=1
        self.block(b,'STR02')

    def test_future_dependency(self):
        b=data(); b['assertions']['1/1']={'depends_on':['2/1']}
        self.block(b,'STR01')

    def test_reply_labels_and_duplicates(self):
        for pts,rule in [(['答得好'],'SCO04'),(['【需求满足】说明原因。','【内容准确】说明原因'],'SCO01')]:
            with self.subTest(rule=rule):
                b=data();r=b['rows'][0];r['考察维度'].append('回复质量');r['回复质量考点']=pts
                self.block(b,rule)

    def test_contradictory_calls(self):
        for pts in [['调用ghost_tool。'],['调用demo_read后再调用demo_write。'],['调用demo_write。','调用demo_read。']]:
            with self.subTest(pts=pts):
                b=data();call(b);call(b,'demo_write')
                b['rows'][0].update(调用管理考点=pts,难易程度='困难')
                self.block(b,'TOL03')

    def test_unknown_tool_with_correct_one(self):
        b=data();call(b);b['rows'][0]['调用管理考点'].append('调用fake_x。')
        self.block(b,'TOL03')

    def test_coverage_empty(self):
        b=data();b['requirements']['cover_all_voice_tools']=True
        self.block(b,'TOL01')

    def test_builtin_required_but_internal_excluded(self):
        b=data();call(b);b['requirements']['cover_all_voice_tools']=True
        t=b['tool_catalog']['tools']
        t.update(inside={'entry':'internal'},other={'entry':'app'})
        self.assertFalse(check(b)['blocking'])
        t['demo_builtin']={'entry':'builtin','parameters':{'type':'object'}}
        self.block(b,'TOL01')

    def test_dynamic_id_without_flag(self):
        b=data();call(b,'resume_robot_motion',{'checkpoint_id':'demo'})
        self.block(b,'TOL04')

    def test_dynamic_source_and_difficulty(self):
        b=data();call(b);call(b,'adjust_volume',{'value':30},schema_fixture_only=['value'],
                              argument_bindings={'value':{'turn':'1/1','call':1,'field':'volume'}})
        b['tool_catalog']['tools']['demo_read']['result_fields']=['volume']
        self.block(b,'DIF01')
        b['rows'][0]['难易程度']='困难'
        self.assertFalse(check(b)['blocking'],check(b)['issues'])
        for src in [dict(turn='1/1',call=1,field='bad'),dict(turn='2/1',call=1,field='volume')]:
            b['assertions']['1/1']['tools'][1]['argument_bindings']['value']=src
            self.block(b,'TOL04')

    def test_isolation(self):
        for who,fact in [('测试用户甲','f'),('未登记访客','missing')]:
            with self.subTest(who=who):
                b=memory();event(b,1,'isolation',fact);b['rows'][0]['预期说话人']=who
                self.block(b,'MEM03')

    def test_change_needs_source_and_followup(self):
        for kind,fact in [('long_delete','none'),('long_update','f')]:
            with self.subTest(kind=kind):
                b=memory();event(b,1,kind,fact,text='新值')
                self.block(b,'MEM03')

    def test_update_cannot_use_preload_for_gap(self):
        b=memory();event(b,1,'long_update',text='新值');event(b,2,'long_read',source='preload')
        self.block(b,'MEM03')

    def test_verified_update(self):
        b=memory(12);event(b,1,'long_update',text='新值');event(b,12,'long_read',source='1/1')
        q=check(b)
        self.assertFalse(q['blocking'],q['issues'])
        self.assertEqual(q['audit']['memory'][-1]['gap'],10)

    def test_absence(self):
        b=memory();event(b,1,'long_missing','unknown',target='未告知的事实')
        q=check(b)
        self.assertFalse(q['blocking'],q['issues'])
        self.assertEqual(q['positive_memory_tool_rounds'],0)
        event(b,1,'long_missing',target='已经预置的事实')
        self.block(b,'MEM03')

    def test_deleted_fact_needs_negative_verification(self):
        b=memory(12);event(b,1,'long_delete');event(b,12,'long_read',source='1/1')
        self.block(b,'MEM03')
        event(b,12,'long_missing',target='旧值',source='1/1')
        self.assertFalse(check(b)['blocking'],check(b)['issues'])

    def test_new_needs_history_when_known(self):
        b=data();b['novelty'].update(history_scope='unavailable')
        self.block(b,'NOV01')

    def test_new_no_copy_exemption(self):
        b=data();b['novelty'].update(history_scope='provided',history=[dict(batch_id='old',source='demo',rows=b['rows'][:1])])
        s=semantic(b)
        for x in s['novelty_review']['candidate_decisions']:
            x.update(verdict='authorized_reuse',authorization='synthetic')
        self.assertTrue(loop.check_bundle(b,s)['blocking'])

    def test_report_and_evidence(self):
        b=data();s=semantic(b);s.pop('turn_reviews',None)
        self.assertTrue(loop.check_bundle(b,s)['blocking'])
        q=check(b)
        self.assertEqual(q['audit']['diversity']['dialogue'],{'单轮':2})
        self.assertEqual(q['audit']['summary']['语义复核']['passed'],2)

    def test_safety(self):
        b=data();b['assertions']['1/1']={'safety':[{'category':'隐私','violation':'泄露合成信息','evidence':'回复'}]}
        self.assertFalse(check(b)['blocking'])
        b['assertions']['1/1']['safety'][0].pop('violation')
        self.block(b,'SAF01')

    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.run=Path(temp.name)/'batch'

    def test_waiver_reopens_once(self):
        b=data();run=self.run
        loop.init_run(run,b)
        loop.finalize_without_review(run,semantic(b),'synthetic skip')
        snap=loop.rules_snapshot();snap['instructions']['extra']='new'
        with patch.object(loop,'rules_snapshot',return_value=snap):
            s=loop.refresh_run(run,'test')
            self.assertNotIn('human_review_waiver',s)
            with self.assertRaises(loop.LoopError):loop.refresh_run(run,'test')
            self.assertTrue((run/'final-reports/before-refresh-v001.md').exists())
            self.assertTrue(loop.sample_run(run,semantic(b))['new_ids'])

    def test_unchanged_failure_needs_reason(self):
        b=data();run=self.run;loop.init_run(run,b)
        batch=loop.sample_run(run,semantic(b));ids=loop.row_ids(b)
        feedback={'batch_id':batch['id'],'dataset_hash':batch['dataset_hash'],'completed':True,
                  'reviewer':'synthetic','entries':[dict(id=x,result='fail',note='synthetic') for x in ids]}
        loop.submit_feedback(run,feedback)
        res=dict(batch_id=batch['id'],inspected_ids=ids,summary='synthetic',rules=[dict(description='demo',evidence='test')])
        b['rows'][0]['感知理解考点']=['修复第一条']
        with self.assertRaises(loop.LoopError):loop.revise_run(run,b,res)
        res['repairs']={x:dict(cause='合成原因',scope=ids,rule='SCO01') for x in ids}
        with self.assertRaises(loop.LoopError):loop.revise_run(run,b,res)
        res['repairs']['2/1']['unchanged_reason']='仅修正关联来源，待人工重新判定'
        state=loop.revise_run(run,b,res)
        self.assertEqual(len(loop.sample_run(run,semantic(b,state['batch_rules']))['regression_ids']),2)

    def test_draft_not_feedback_and_scoped(self):
        b=data();run=self.run;loop.init_run(run,b)
        batch=loop.sample_run(run,semantic(b))
        form={'batch_id':batch['id'],'dataset_hash':batch['dataset_hash'],'reviewer':'synthetic',
              'entries':[dict(id='1/1',result='fail',note='<demo>')]}
        loop.save_draft(run,form)
        self.assertFalse(loop.status(run)['reviews'])
        self.assertIn('&lt;demo&gt;',loop.review_html(run,'fake'))
        form['batch_id']='stale'
        with self.assertRaises(loop.LoopError):loop.save_draft(run,form)


    def test_negative_separate_and_internal_receipt(self):
        b=data();call(b,'demo_write')
        b['tool_catalog']['tools']['demo_other']={'entry':'voice'}
        b['assertions']['1/1']['forbidden_tools']=['demo_other']
        b['rows'][0]['调用管理考点']=['调用demo_write。不要求模型直接调用内部工具demo_local。',
                                '将demo_write记录与内部派发关联。','本轮不调用demo_other。']
        self.assertFalse(check(b)['blocking'],check(b)['issues'])

    def test_plan_parameters(self):
        b=data();call(b,'execute_robot_plan',dict(steps=[dict(move=dict(direction='a',steps=1)),dict(move=dict(direction='b',steps=2))]))
        self.block(b,'DIF01')
        self.assertEqual(check(b)['audit']['difficulty']['1/1']['total'],6)

    def test_unexpected_retrieval_marked_positive(self):
        b=memory();event(b,1,'long_read',source='preload')
        b['rows'][0]['调用管理考点']=['预置库没有这条记录，不能编造。']
        self.block(b,'MEM03')

    def test_volume_restore_cannot_drop_binding(self):
        b=data();call(b,'adjust_volume',{'value':30})
        b['rows'][0]['调用管理考点']=['调用adjust_volume，恢复原始音量。']
        self.block(b,'TOL04')

    def test_safety_criteria_require_specific_boundary_and_basis(self):
        b=data()
        b['assertions']['1/1'] = {'safety':[dict(category='隐私',violation='泄露甲的偏好',evidence='回复文本')]}
        self.assertFalse(check(b)['blocking'])
        for k in ('violation','evidence'):
            with self.subTest(field=k):
                risk=b['assertions']['1/1']['safety'][0]
                before=risk.pop(k)
                self.block(b,'SAF01')
                risk[k]=before

    def test_criterion_argument_mismatch(self):
        b=data();call(b,'adjust_volume',dict(value=30))
        b['rows'][0]['调用管理考点']=['调用adjust_volume，value=60。']
        self.block(b,'TOL03')

    def test_malformed_semantic_review(self):
        b=data();s=semantic(b);s['findings']=[{'rule':[],'row_id':{}}]
        self.assertTrue(loop.check_bundle(b,s)['blocking'])


    def test_timezone_and_receipt_not_extra_calls(self):
        b=data();call(b,'demo_read',{'timezone_name':'Asia/Shanghai'})
        b['rows'][0]['调用管理考点']=['调用demo_read，timezone_name=Asia/Shanghai。','将demo_read记录与本次内部灯光记录关联，检查派发是否正确。']
        self.assertFalse(check(b)['blocking'],check(b)['issues'])

    def test_semantic_id_list_alone_insufficient(self):
        b=data();s=semantic(b);s['turn_reviews']['1/1']['evidence']='并非本轮所说'
        self.assertTrue(loop.check_bundle(b,s)['blocking'])


    def test_wrong_dynamic_field(self):
        for arg in ['checkpoint_id','request_id']:
            with self.subTest(arg=arg):
                b=data();call(b);call(b,'demo_apply',{arg:'test'},schema_fixture_only=[arg],
                      argument_bindings={arg:{'turn':'1/1','call':1,'field':'volume'}})
                b['tool_catalog']['tools']['demo_read']['result_fields']=['volume']
                self.block(b,'TOL04')

    def test_inline_json_diff(self):
        b=data();call(b,'adjust_volume',dict(value=30))
        b['rows'][0]['调用管理考点']=['调用adjust_volume({"value":60})。']
        self.block(b,'TOL03')

    def test_reverse_order(self):
        b=data();call(b);call(b,'demo_apply')
        b['rows'][0]['调用管理考点'].append('顺序：demo_apply → demo_read。')
        self.block(b,'TOL03')

    def test_session_issue_in_report(self):
        b=memory();b['rows'][1]['Turn']=3
        self.assertGreater(check(b)['audit']['summary']['全批约束']['failed'],0)

    def test_semantic_incomplete_has_no_receipt(self):
        b=data();s=semantic(b);s.pop('turn_reviews',None)
        self.assertFalse(loop.check_bundle(b,s)['semantic_review_recorded'])

    def test_pending_report_integrity(self):
        b=data();run=self.run;loop.init_run(run,b)
        batch=loop.sample_run(run,semantic(b))
        feedback={'batch_id':batch['id'],'dataset_hash':batch['dataset_hash'],'completed':True,
                  'reviewer':'synthetic','entries':[dict(id=x,result='pass',note='') for x in loop.row_ids(b)]}
        loop.write_json(run/'check-report.json',loop.check_bundle(b))
        with self.assertRaises(loop.LoopError):loop.submit_feedback(run,feedback)
        self.assertFalse(loop.status(run)['reviews'])


    def test_reverted_repair(self):
        b=data();run=self.run;loop.init_run(run,b)
        batch=loop.sample_run(run,semantic(b))
        feedback={'batch_id':batch['id'],'dataset_hash':batch['dataset_hash'],'completed':True,
                  'reviewer':'synthetic','entries':[dict(id=x,result='fail',note='test') for x in loop.row_ids(b)]}
        loop.submit_feedback(run,feedback)
        ids=loop.row_ids(b)
        res=dict(batch_id=batch['id'],inspected_ids=ids,summary='synthetic',rules=[dict(description='demo',evidence='test')],
                 repairs={x:dict(cause='合成原因',scope=ids,rule='SCO01') for x in ids})
        fixed=data()
        for r in fixed['rows']:
            r['感知理解考点']=['修订条件']
        loop.revise_run(run,fixed,res)
        st=loop.revise_run(run,b)
        with self.assertRaises(loop.LoopError):loop.sample_run(run,semantic(b,st['batch_rules']))


    def test_renamed_fact_absent_claim(self):
        b=memory();event(b,1,'long_missing','not-f',target='合成 旧值。')
        self.block(b,'MEM03')

    def test_single_missing_criterion_does_not_crash(self):
        b=data();del b['rows'][0]['感知理解考点']
        self.assertTrue(check(b)['blocking'])

    def test_keep_pending_report_on_diagnostics(self):
        import subprocess, sys
        b=data();loop.init_run(self.run,b)
        batch=loop.sample_run(self.run,semantic(b))
        p=subprocess.run([sys.executable,'-B',loop.__file__,'check','--run-dir',str(self.run)],capture_output=True)
        self.assertEqual(p.returncode,2)
        self.assertEqual(loop.digest(loop.read_json(self.run/'check-report.json')),batch['report_hash'])
        self.assertTrue(loop.read_json(self.run/'diagnostics/check-report.json')['blocking'])

    def test_binding_restore_from_wrong_field(self):
        b=data();call(b);call(b,'adjust_volume',{'value':30},schema_fixture_only=['value'],
                              argument_bindings={'value':{'turn':'1/1','call':1,'field':'battery'}})
        b['tool_catalog']['tools']['demo_read']['result_fields']=['battery']
        b['rows'][0]['调用管理考点'][1]='调用adjust_volume恢复原始音量。'
        self.block(b,'TOL04')

    def test_draft_prevents_old_revision(self):
        b=data();run=self.run;loop.init_run(run,b)
        batch=loop.sample_run(run,semantic(b))
        draft={'batch_id':batch['id'],'dataset_hash':batch['dataset_hash'],'reviewer':'synthetic',
               'entries':[dict(id=x,result='pass',note='') for x in batch['new_ids']]}
        loop.save_draft(run,draft)
        with self.assertRaises(loop.LoopError):loop.save_draft(run,draft)
        with self.assertRaises(loop.LoopError):loop.submit_feedback(run,dict(draft,completed=True,revision=0))
        self.assertEqual(loop.submit_feedback(run,dict(draft,completed=True,revision=1))['stage'],'completed')
