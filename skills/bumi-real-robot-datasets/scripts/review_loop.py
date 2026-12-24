#!/usr/bin/env python3
"""Transparent local dataset QA and human-review loop. Python 3.10+, stdlib only.

The host agent generates text, conducts semantic review and repairs similar
defects. This program never calls a robot or a model and never publishes data.
"""
import argparse
import importlib.util
import contextlib
import copy
from decimal import Decimal, ROUND_CEILING
import difflib
import hashlib
import html
import http.server
import json
import os
from pathlib import Path
import random
import re
import secrets
import tempfile
import unicodedata
from urllib.parse import parse_qs

def _sibling(name):
    spec = importlib.util.spec_from_file_location('bumi_'+name, Path(__file__).with_name(name+'.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


quality = _sibling('quality')
reply = _sibling('reply_checks')

DIMENSIONS = ('感知理解', '工具调用', '回复质量', '语音表现', '动作交互')
V4_SCENARIOS = ('知识与学习', '闲聊与陪伴', '玩乐与互动', '行动与办事')
V4_DIMENSIONS = ('感知识别', '记忆管理', '工具调用', '回复质量', '语音表现', '动作交互')
V3_DIMENSIONS = ('感知理解', '调用管理', '回复质量', '语音表现', '动作交互')
FIELDS = ['Session', 'Turn', '一级场景', '二级场景', '对话文本', '难易程度',
          'ASR 必含词', '预期说话人', '考察维度', '评测考点']
LEGACY_FIELDS = FIELDS[:8] + ['客观考点', '主观考点']
RULE_FILE = Path(__file__).resolve().parents[1] / 'references/quality-rules.json'
MEMORY_KINDS = {'long_read', 'long_write', 'long_update', 'long_delete',
                'short_read', 'short_write', 'isolation'}


class LoopError(ValueError):
    pass


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode('utf-8')).hexdigest()


def read_json(path):
    def reject(value):
        raise LoopError('JSON中不允许NaN或Infinity：' + value)
    return json.loads(Path(path).read_text(encoding='utf-8-sig'), parse_constant=reject)


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    fd, temp = tempfile.mkstemp(prefix='.write-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as stream:
            stream.write(raw)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def rulebook():
    base = read_json(RULE_FILE)
    learned_file = RULE_FILE.with_name('learned-rules.json')
    try:
        learned = read_json(learned_file)
    except FileNotFoundError as exc:
        raise LoopError('缺少共享经验规则文件，不能跳过后继续检查') from exc
    if not isinstance(learned, list):raise LoopError('共享经验规则须为数组')
    known = {r['id'] for r in base}
    text_fields = ['id','name','scope','rule','generation','check','bad_example','good_example','source']
    for rule in learned:
        if (not isinstance(rule,dict)
                or any(not isinstance(rule.get(k),str) or not rule[k].strip() for k in text_fields)
                or rule.get('method') not in ('semantic','program','program+semantic')):
            raise LoopError('经验规则须有适用范围、生成约束、检查判据、正反例及脱敏来源')
        if rule['id'] in known:raise LoopError('经验规则ID重复：'+rule['id'])
        if not re.fullmatch(r'LR[0-9]{3,6}',rule['id']):raise LoopError('经验规则ID须为LR加3—6位数字')
        known.add(rule['id'])
    return base + learned


def rules_snapshot():
    root = RULE_FILE.parents[1]
    paths = [root/'SKILL.md'] + sorted(p for p in (root/'references').rglob('*')
                                      if p.is_file() and p.suffix in ('.md','.json'))
    paths += sorted(p for p in (root/'scripts').glob('*') if p.suffix in ('.py','.js') and p.name!='review_loop.py')
    metadata = root/'agents/openai.yaml'
    if metadata.exists():paths.append(metadata)
    instructions = {p.relative_to(root).as_posix():p.read_text(encoding='utf-8-sig') for p in paths}
    return {'rules':rulebook(), 'instructions':instructions,
            'checker':Path(__file__).read_text(encoding='utf-8-sig')}


def rules_hash():
    return digest(rules_snapshot())


def row_id(row):
    return f"{row['Session']}/{int(row['Turn'])}"


def valid_identity(row):
    return (isinstance(row,dict) and isinstance(row.get('Session'),(str,int))
            and not isinstance(row['Session'],bool)
            and re.fullmatch(r'[A-Za-z0-9_-]{1,64}',str(row['Session'])) is not None
            and isinstance(row.get('Turn'),(str,int)) and not isinstance(row['Turn'],bool)
            and re.fullmatch(r'[1-9][0-9]*',str(row['Turn'])) is not None)


def row_ids(bundle):
    return [row_id(row) for row in bundle['rows']]


def is_v2(bundle):
    """Dimension-scoped formats (v2 and newer); v1 remains historical."""
    return bundle.get('schema_version') in (2, 3, 4)


def dimensions(bundle):
    if bundle.get('schema_version') == 4:
        return V4_DIMENSIONS
    return V3_DIMENSIONS if bundle.get('schema_version') == 3 else DIMENSIONS


def criteria_for(bundle, row):
    if bundle.get('schema_version') in (3, 4):
        return {d: row.get(d+'考点') for d in dimensions(bundle)}
    return row.get('评测考点', {})


def row_fields(bundle):
    if bundle.get('schema_version') in (3, 4):
        return FIELDS[:9] + [d+'考点' for d in dimensions(bundle)]
    return FIELDS if is_v2(bundle) else LEGACY_FIELDS


def dimension_stats(rows, names=DIMENSIONS, mandatory_speech=False):
    counts={d:sum(d in r.get('考察维度',[]) for r in rows) for d in names}
    balanced=[d for d in names if not mandatory_speech or d not in ('语音表现','感知识别')]
    return ({d:{'turns':n,'ratio':n/len(rows)} for d,n in counts.items()},
            {'spread':max(counts[d] for d in balanced)-min(counts[d] for d in balanced),
             'dimensions':balanced,
             'missing':[d for d,n in counts.items() if not n]})


def semantic_template(bundle, batch_rules=None):
    result = {'dataset_hash': digest(bundle), 'rules_hash': rules_hash(),
            'batch_rules_hash': digest(batch_rules or []), 'status': 'pending',
            'reviewer': '', 'reviewed_ids': [], 'findings': [],
            'instruction': '读取共享经验规则，逐条读全部当前话术、上下文、考点、来源及本批反馈。完成后填写reviewed_ids、结论和证据；不要伪造人工审核。'}
    if bundle.get('schema_version') in (3,4):
        result['turn_reviews']={row_id(r):dict(intent='',branch='',evidence='',context='',criteria='',safety=[])
                                for r in bundle['rows'] if valid_identity(r)}
    if bundle.get('schema_version') == 4:
        rows_by_key = {row_id(r): r for r in bundle['rows'] if valid_identity(r)}
        for key, review in result['turn_reviews'].items():
            review.update(coverage={},contrast='',conditions='',counterexample='')
            if '回复质量' in rows_by_key[key].get('考察维度',[]):
                review['core']=''
                review['reply_trials']=[reply.trial_template() for _ in reply.points(rows_by_key[key])]
            if 'visual_truth' in bundle.get('assertions',{}).get(key,{}):
                review['visual_objects']=[]
    novelty = novelty_report(bundle)
    if novelty['active']:
        result['novelty_review'] = {
            'comparison_hash': digest(novelty), 'reviewed_ids': [], 'reviewed_sessions': [],
            'reviewed_history_batches': [],
            'candidate_decisions': [{'candidate_id':c['candidate_id'], 'verdict':'pending', 'reason':''}
                                    for c in novelty['candidates']],
            'instruction':'全量对照当前及历史话术、整个 Session 的情境、事实组合与剧情；文字候选并非全部语义重复。'
                          '逐对写结论与理由。批内对照或不同语境的承接句用 contrast，说明变量和预期差异。'
                          '低文字相似的语义重复也写入findings，rule=NOV02，附双方位置及原文。'}
    return result


def novelty_report(bundle):
    """Text candidate screening only. Semantic novelty is reviewed by the host agent.

    Private historical snapshots are supplied in the private bundle. Never read
    arbitrary source paths, call a model, or load examples from the Skill package.
    """
    meta = bundle.get('novelty')
    active = is_v2(bundle) or meta is not None
    report = {'active':active, 'mode':None, 'history_scope':None, 'scope_note':'',
              'history_sources':[], 'cross_batch_checked':False, 'candidates':[], 'errors':[]}
    if not active:return report  # Preserve legacy v1 evidence; not a novelty certification.
    if not isinstance(meta,dict):
        report['errors'].append('须声明生成模式及查重范围');return report
    mode,scope,history = meta.get('mode'),meta.get('history_scope'),meta.get('history')
    report.update(mode=mode,history_scope=scope,scope_note=meta.get('scope_note',''))
    if mode not in ('new','revision','regression','asr_rewrite'):
        report['errors'].append('mode须为new/revision/regression/asr_rewrite')
    if scope not in ('first_batch','provided','unavailable'):
        report['errors'].append('history_scope须为first_batch/provided/unavailable')
    if not isinstance(meta.get('scope_note'),str) or not meta['scope_note'].strip():
        report['errors'].append('须说明历史对照范围；无历史时说明实际原因')
    if not isinstance(history,list):
        report['errors'].append('history须为数组');return report
    if (scope=='provided' and not history) or (scope in ('first_batch','unavailable') and history):
        report['errors'].append('历史快照数量与history_scope声明冲突')
    seen_batches = set()
    for h in history:
        if not isinstance(h,dict) or not isinstance(h.get('batch_id'),str) or not h['batch_id'].strip():
            report['errors'].append('每份历史须有非空batch_id');continue
        bid = h['batch_id']
        if bid in seen_batches or bid=='current':report['errors'].append('历史batch_id须唯一且不能为current')
        seen_batches.add(bid)
        if 'context' in h and not isinstance(h['context'],dict):
            report['errors'].append('历史context须为预置、条件等原始对照资料对象')
        hs=h.get('rows'); seen_rows=set()
        if not isinstance(hs,list) or not hs:
            report['errors'].append('历史rows须为非空数组');continue
        for r in hs:
            if (not valid_identity(r)
                    or not isinstance(r.get('对话文本'),str) or not r['对话文本'].strip()):
                report['errors'].append('历史行须有有效Session、正整数Turn及对话文本');continue
            rid=row_id(r)
            if rid in seen_rows:report['errors'].append('同一历史批次内Session/Turn重复')
            seen_rows.add(rid)
        report['history_sources'].append({'batch_id':bid,'source':h.get('source',''),
                                           'turns':len(hs),'content_hash':digest(h)})
    if report['errors']:return report
    current=bundle.get('rows',[])
    if not isinstance(current,list) or any(not valid_identity(r) or not isinstance(r.get('对话文本'),str) for r in current):
        report['errors'].append('当前行的编号或话术无效，未执行查重');return report
    report['cross_batch_checked'] = scope=='provided'
    def clean(text):
        return quality.normalize(text)
    def add(kind,left,right,bid):
        lt='\n'.join(r['对话文本'] for r in left);rt='\n'.join(r['对话文本'] for r in right)
        a,b=clean(lt),clean(rt)
        if not a or not b:return
        # Candidate threshold, not an originality score or semantic pass threshold.
        score=difflib.SequenceMatcher(None,a,b,autojunk=False).ratio()
        if a!=b and score<0.65:return
        item={'kind':kind,'current_ids':[row_id(r) for r in left],
              'reference_batch':bid,'reference_ids':[row_id(r) for r in right],
              'current_text':lt,'reference_text':rt,'similarity':round(score,4),'exact':a==b,
              'match':'verbatim' if lt==rt else 'normalized' if a==b else 'similar'}
        item['candidate_id']=digest(item)[:24];report['candidates'].append(item)
    for i,left in enumerate(current):
        for right in current[i+1:]:add('turn',[left],[right],'current')
        for h in history:
            for right in h['rows']:add('turn',[left],[right],h['batch_id'])
    def groups(rows):
        out={}
        for r in rows:out.setdefault(str(r['Session']),[]).append(r)
        return [rs for rs in out.values() if len(rs)>1]
    cg=groups(current)
    for i,left in enumerate(cg):
        for right in cg[i+1:]:add('session',left,right,'current')
        for h in history:
            for right in groups(h['rows']):add('session',left,right,h['batch_id'])
    return report


def check_novelty(bundle, semantic, report, issue):
    if not report['active']:return
    for error in report['errors']:issue('NOV01','',error)
    if report['errors']:return
    fresh=bundle.get('schema_version') in (3,4) and report['mode']=='new'
    if fresh and report['history_scope']=='unavailable':
        issue('NOV01','','全新批次未取得历史，跨批次查重未完成',pending=True)
    elif report['history_scope']=='unavailable':
        issue('NOV01','','历史资料未取得：仅完成本批内部查重，不能声称跨批次已去重',pending=True,blocking=False)
    review=semantic.get('novelty_review') if isinstance(semantic,dict) else None
    ids=row_ids(bundle);sessions=list(dict.fromkeys(str(r['Session']) for r in bundle['rows']))
    batches=[h['batch_id'] for h in report['history_sources']]
    def covers(value,wanted):
        return isinstance(value,list) and all(isinstance(v,str) for v in value) and len(value)==len(wanted) and set(value)==set(wanted)
    valid=(isinstance(review,dict) and review.get('comparison_hash')==digest(report)
           and covers(review.get('reviewed_ids'),ids) and covers(review.get('reviewed_sessions'),sessions)
           and covers(review.get('reviewed_history_batches'),batches))
    if not valid:
        issue('NOV02','','须逐Turn及整Session核对内容新颖性，并覆盖声明的全部历史批次',pending=True)
    decisions=review.get('candidate_decisions',[]) if isinstance(review,dict) else []
    if not isinstance(decisions,list):
        issue('NOV02','','candidate_decisions须为数组');decisions=[]
    by_id={d.get('candidate_id'):d for d in decisions if isinstance(d,dict) and isinstance(d.get('candidate_id'),str)}
    if len(by_id)!=len(decisions) or set(by_id)-{c['candidate_id'] for c in report['candidates']}:
        issue('NOV02','','查重候选判定重复、格式错误或引用了旧候选')
    for c in report['candidates']:
        d=by_id.get(c['candidate_id'],{});v=d.get('verdict')
        reason=d.get('reason');auth=d.get('authorization')
        if not fresh and v=='authorized_reuse' and isinstance(reason,str) and reason.strip() and isinstance(auth,str) and auth.strip():
            c['decision']={'verdict':v,'reason':reason,'authorization':auth};continue
        if (v=='contrast' and bundle['schema_version']==4 and c['kind']=='turn'
                and c['reference_batch']=='current'
                and all(quality.text(d.get(k)) for k in ('reason','variable'))
                and quality.strings(d.get('expected')) and len(d['expected'])==2
                and len({quality.normalize(x) for x in d['expected']})==2):
            c['decision']={k:d[k] for k in ('verdict','reason','variable','expected')}
            continue
        if v=='distinct' and not c['exact'] and isinstance(reason,str) and reason.strip():
            c['decision']={'verdict':v,'reason':reason};continue
        c['decision']={'verdict':v or 'pending','reason':reason or ''}
        message=('内容重复：完全相同的话术不能判为不同题' if c['exact'] else
                 '发现内容重复' if v=='duplicate' else '查重候选须明确处理；授权复用须记录实际授权依据')
        issue('NOV02',c['current_ids'][0],message,c,pending=v not in ('distinct','duplicate'))


def schema_problems(value, schema, path='arguments'):
    try:
        return _schema_problems(value, schema, path)
    except (TypeError, AttributeError, KeyError, RecursionError):
        return [(None, path + ' 的Schema结构无效，需要核对原始契约')]


def _schema_problems(value, schema, path='arguments'):
    """Conservative JSON Schema subset; unsupported keywords never pass silently."""
    if schema is True:
        return []
    if schema is False:
        return [(False, path + ' 被契约禁止')]
    if not isinstance(schema, dict):
        return [(None, path + ' 缺少可检查的Schema')]
    supported = {'type', 'properties', 'required', 'additionalProperties', 'enum', 'minimum', 'maximum',
                 'minLength', 'maxLength', 'minItems', 'maxItems', 'items', 'oneOf', 'anyOf', 'allOf', 'not',
                 'description', 'title', 'default', 'examples', '$schema'}
    problems = [(None, path + ' 存在未支持Schema关键字：' + key) for key in schema if key not in supported]
    types = {'object': isinstance(value, dict), 'array': isinstance(value, list),
             'string': isinstance(value, str), 'integer': type(value) is int,
             'number': type(value) in (int, float), 'boolean': type(value) is bool, 'null': value is None}
    expected = schema.get('type')
    if expected is not None:
        choices = expected if isinstance(expected, list) else [expected]
        if any(x not in types for x in choices):
            problems.append((None, path + ' 包含未知类型'))
        elif not any(types[x] for x in choices):
            return problems + [(False, path + ' 类型错误')]
    if 'enum' in schema and not any(type(value) is type(x) and value == x for x in schema['enum']):
        problems.append((False, path + ' 不在允许枚举内'))
    for low, high, size in [('minimum', 'maximum', value if type(value) in (int, float) else None),
                            ('minLength', 'maxLength', len(value) if isinstance(value, str) else None),
                            ('minItems', 'maxItems', len(value) if isinstance(value, list) else None)]:
        if size is not None and ((low in schema and size < schema[low]) or (high in schema and size > schema[high])):
            problems.append((False, path + ' 超出契约范围'))
    if isinstance(value, dict):
        props = schema.get('properties', {})
        for key in schema.get('required', []):
            if key not in value:
                problems.append((False, path + '.' + key + ' 必填'))
        for key, item in value.items():
            if key in props:
                problems.extend(schema_problems(item, props[key], path + '.' + key))
            elif schema.get('additionalProperties') is False:
                problems.append((False, path + '.' + key + ' 不是允许参数'))
            elif isinstance(schema.get('additionalProperties'), dict):
                problems.extend(schema_problems(item, schema['additionalProperties'], path + '.' + key))
    if isinstance(value, list) and 'items' in schema:
        for i, item in enumerate(value):
            problems.extend(schema_problems(item, schema['items'], f'{path}[{i}]'))
    for op in ('oneOf', 'anyOf', 'allOf'):
        if op not in schema:
            continue
        branches = [schema_problems(value, branch, path) for branch in schema[op]]
        outcomes = [None if any(p[0] is None for p in branch) else not branch for branch in branches]
        if None in outcomes:
            problems.append((None, path + ' 的' + op + '分支存在未支持约束'))
        elif not ({'oneOf': sum(outcomes) == 1, 'anyOf': any(outcomes), 'allOf': all(outcomes)}[op]):
            problems.append((False, path + ' 不满足' + op))
    if 'not' in schema:
        branch = schema_problems(value, schema['not'], path)
        if any(p[0] is None for p in branch):
            problems.append((None, path + ' 的not分支无法判定'))
        elif not branch:
            problems.append((False, path + ' 违反互斥／禁止约束'))
    return problems


def shape_problems(bundle):
    """Reject malformed container shapes before semantic/graph checks use them."""
    bad = []
    req = bundle.get('requirements', {})
    if not isinstance(req, dict):
        bad.append('requirements须为对象')
    elif 'scenarios' in req and (not isinstance(req['scenarios'], list)
                                or any(not isinstance(s, str) for s in req['scenarios'])):
        bad.append('requirements.scenarios须为文本数组')
    for i, row in enumerate(bundle['rows']):
        if not isinstance(row, dict):
            bad.append(f'rows[{i}]须为对象'); continue
        if not valid_identity(row):bad.append(f'rows[{i}]的Session或Turn无效')
        for key in row_fields(bundle)[2:]:
            criterion_columns=[d+'考点' for d in dimensions(bundle)] if bundle.get('schema_version') in (3,4) else []
            if key in row and key not in ['ASR 必含词','考察维度','评测考点']+criterion_columns and not isinstance(row[key], str):
                bad.append(f'rows[{i}].{key}须为文本')
        if is_v2(bundle):
            if '考察维度' in row and (not isinstance(row['考察维度'],list)
                                     or any(not isinstance(d,str) for d in row['考察维度'])):
                bad.append(f'rows[{i}].考察维度须为文本数组')
            if '评测考点' in row and not isinstance(row['评测考点'],dict):
                bad.append(f'rows[{i}].评测考点须为按维度分组的对象')
    assertions = bundle.get('assertions', {})
    if not isinstance(assertions, dict):
        bad.append('assertions须为对象')
    else:
        for identity, assertion in assertions.items():
            if not isinstance(assertion, dict):
                bad.append(f'assertions.{identity}须为对象'); continue
            for key in ['depends_on', 'forbidden_tools']:
                values = assertion.get(key, [])
                if not isinstance(values, list) or any(not isinstance(v, str) for v in values):
                    bad.append(f'assertions.{identity}.{key}须为文本数组')
            for key in ['memory', 'tools']:
                values = assertion.get(key, [])
                if not isinstance(values, list) or any(not isinstance(v, dict) for v in values):
                    bad.append(f'assertions.{identity}.{key}须为对象数组'); continue
                for value in values:
                    for name in (['kind', 'owner', 'fact', 'source'] if key == 'memory' else ['name']):
                        if name in value and not isinstance(value[name], str):
                            bad.append(f'assertions.{identity}.{key}.{name}须为文本')
    catalog = bundle.get('tool_catalog', {})
    if not isinstance(catalog, dict) or not isinstance(catalog.get('tools', {}), dict):
        bad.append('tool_catalog及tools须为对象')
    return bad


def dependency_graph(bundle):
    """Row edges; case expansion is done separately when computing fingerprints."""
    graph = {identity: set() for identity in row_ids(bundle)}
    for identity, assertion in bundle.get('assertions', {}).items():
        if identity not in graph:
            continue
        graph[identity].update(assertion.get('depends_on', []))
        graph[identity].update(m['source'] for m in assertion.get('memory', [])
                               if m.get('source') and m['source'] != 'preload')
    return graph


def sample_count(req, total):
    if 'sample_ratio' in req:
        if 'sample_size' in req:
            raise LoopError('抽检数量与比例只填一项')
        ratio = req['sample_ratio']
        if type(ratio) not in (int, float) or not 0 < ratio <= 1:
            raise LoopError('抽检比例须大于 0 且不超过 1')
        return int((Decimal(str(ratio)) * total).to_integral_value(rounding=ROUND_CEILING))
    size = req.get('sample_size', 20)
    if type(size) is not int or size < 1:
        raise LoopError('抽检数量须为正整数')
    return size


def check_bundle(bundle, semantic=None, batch_rules=None):
    issues = []
    def issue(rule, identity, message, evidence=None, pending=False, blocking=True, origin='程序'):
        issues.append({'origin':origin if blocking else '现场', 'rule': rule, 'row_id': identity, 'status': '待确认' if pending else '不通过',
                       'message': message, 'evidence': evidence, 'blocking': blocking})
    if not isinstance(bundle, dict) or not isinstance(bundle.get('rows'), list) or not bundle['rows']:
        return {'blocking': True, 'issues': [{'rule': 'STR01', 'message': 'rows必须为非空数组', 'blocking': True}], 'checked_rounds': 0}
    if type(bundle.get('schema_version')) is not int or bundle['schema_version'] not in (1,2,3,4):
        return {'blocking':True,'issues':[{'rule':'STR01','message':'检查文件需指定 schema_version=4','blocking':True}],'checked_rounds':len(bundle['rows'])}
    malformed = shape_problems(bundle)
    if malformed:
        for message in malformed:issue('STR01', '', message)
        return {'blocking': True, 'issues': issues, 'checked_rounds': len(bundle['rows'])}
    rows = bundle['rows']; req = bundle.get('requirements', {})
    if not isinstance(req, dict):
        issue('STR01', '', 'requirements必须是对象'); req = {}
    try:
        sample_count(req, len(rows))
    except LoopError as exc:
        issue('STR02', '', str(exc))
    ids = []; by_id = {}; cases = {}; positions = {}
    for index, row in enumerate(rows):
        if not isinstance(row, dict) or any(k not in row for k in row_fields(bundle)):
            issue('STR01', str(index + 1), '缺少规定字段：'+str(len(row_fields(bundle)))); continue
        if not valid_identity(row):
            issue('STR01', str(index + 1), 'Session或Turn无效'); continue
        identity = row_id(row)
        if bundle['schema_version']==4 and not re.fullmatch(r'[1-9][0-9]*',str(row['Session'])):
            issue('STR01', identity, 'Session 须为无前导零的正整数')
        if identity in by_id:
            issue('STR01', identity, '编号重复')
        ids.append(identity); by_id[identity] = row; positions[identity] = index
        cases.setdefault(str(row['Session']), []).append(row)
        for key in ['一级场景', '二级场景', '对话文本', '预期说话人'] + ([] if is_v2(bundle) else ['主观考点']):
            if not isinstance(row[key], str) or not row[key].strip():
                issue('STR01', identity, key + '不能为空')
        if row['难易程度'] not in ('简单', '困难'):
            issue('STR01', identity, '难易程度只支持简单／困难')
        if not isinstance(row['二级场景'], str) or not 4 <= len(row['二级场景']) <= 5:
            issue('CAT01', identity, '二级场景应为4—5字通用类别')
        keywords = row['ASR 必含词']
        if isinstance(keywords, str):keywords = keywords.splitlines()
        if not isinstance(keywords, list) or not keywords or any(not isinstance(x, str) or not x.strip() for x in keywords):
            issue('SCO01', identity, 'ASR热词须为非空文本列表或逐行文本')
        else:
            normalize=lambda value:re.sub(r'\s+', '', unicodedata.normalize('NFKC',value)).casefold()
            for keyword in keywords:
                if normalize(keyword) not in normalize(row['对话文本']):
                    issue('SCO01', identity, 'ASR热词应直接取原话词组，不能用概括或改写替代', keyword)
        for key in ([] if is_v2(bundle) else ['客观考点', '主观考点']):
            text = row[key]
            if not isinstance(text, str):issue('SCO01', identity, key + '应为编号文本'); continue
            nums = [int(x) for x in re.findall(r'(?m)^\s*([0-9]+)[.．、]', text)]
            if text.strip() and (not nums or nums != list(range(1, len(nums) + 1))):
                issue('SCO01', identity, key + '须从1连续分条编号')
        if is_v2(bundle):
            selected=row['考察维度'];criteria=criteria_for(bundle,row);names=dimensions(bundle)
            if not selected or len(selected)!=len(set(selected)) or set(selected)-set(names):
                issue('SCO02',identity,'考察维度须为至少一个有效且不重复的维度名称')
            if set(criteria)!=set(names):issue('SCO02',identity,'评测考点须明确包含全部维度，未选填N/A')
            if bundle['schema_version'] in (3,4):
                if bundle['schema_version'] == 4:
                    if any(k in row for k in ('感知理解考点','调用管理考点','感知理解','调用管理')):
                        issue('SCO02',identity,'六维数据禁止混用旧版感知理解或调用管理列')
                    for k in set(row)-set(row_fields(bundle)):
                        issue('SCO04' if k.startswith('动作') else 'SCO02',identity,'仅保留 15 列，不预填成绩或观察',k)
                if '语音表现' not in selected:issue('SCO04',identity,'语音表现每轮必评，不能为N/A')
                if any(isinstance(k,str) and k.startswith('语音') and k!='语音表现考点' for k in row):
                    issue('SCO04',identity,'飞书语音表现应映射为唯一标记字段，不附带语音分数或观察')
                if criteria.get('语音表现') != ['人工评分']:
                    issue('SCO04',identity,'语音表现列固定为人工评分，不能预填分数、观察或逐题考点')
                if '评测考点' in row:issue('SCO02',identity,'须使用独立维度列，不保留合并考点列')
            for d in names:
                points=criteria.get(d)
                if d not in selected:
                    if points!='N/A':issue('SCO02',identity,'未选维度须为N/A且不得设置考点',d)
                elif (not isinstance(points,list) or not points
                      or any(not isinstance(p,str) or not p.strip() or p.strip() in ('N/A','无法判定') for p in points)):
                    issue('SCO02',identity,'选中维度须有非空考点列表，不得填N/A',d)
            if '客观考点' in row or '主观考点' in row:issue('SCO02',identity,'请按维度分列')
        member = req.get('member_speaker')
        if member and row['预期说话人'] not in (member, req.get('visitor_label', '未登记访客')):
            issue('HUM01', identity, '说话人与本批登记主体／访客不符')
    for sid, group in cases.items():
        if [int(r['Turn']) for r in group] != list(range(1, len(group) + 1)):
            issue('STR01', sid, '同 Session 轮次不连续')
        idx = [i for i, r in enumerate(rows) if isinstance(r, dict) and str(r.get('Session')) == sid]
        if idx != list(range(min(idx), max(idx) + 1)):
            issue('STR01', sid, '同 Session 不相邻')
        if not is_v2(bundle) and len({r['一级场景'] for r in group}) != 1:
            issue('CAT01', sid, '一个 Session 跨越多个一级场景')
        if not is_v2(bundle) and len({r['难易程度'] for r in group}) != 1:
            issue('SCO01', sid, '同 Session 难度不一致')
    if 'target_sessions' in req:
        count=req['target_sessions']
        if type(count) is not int or count!=len(cases):
            issue('STR02','','Session数不符',{'expected':count,'actual':len(cases)})
    target = req.get('target_rounds'); tolerance = req.get('round_tolerance', 0)
    if target is None and 'target_sessions' in req:
        target=len(rows)
    if type(target) is not int or target < 1 or type(tolerance) is not int or tolerance < 0:
        issue('STR02', '', '须明确目标话术轮数和非负容差')
    elif abs(len(rows) - target) > tolerance:
        issue('STR02', '', '实际话术轮数不符合本批要求', {'target': target, 'actual': len(rows), 'tolerance': tolerance})
    scenarios = req.get('scenarios', [])
    if not isinstance(scenarios, list) or not scenarios or len(set(scenarios)) != len(scenarios):
        issue('CAT01', '', '须明确本批场景列表及顺序'); scenarios = []
    if bundle['schema_version'] == 4:
        invalid = [s for s in scenarios if s not in V4_SCENARIOS]
        if invalid:
            issue('CAT01', '', '本批场景只能从以下四类选择：' + '、'.join(V4_SCENARIOS), invalid)
        for identity, row in by_id.items():
            if row['一级场景'] not in V4_SCENARIOS:
                issue('CAT01', identity, '按本轮用户目标选择一级场景，记忆考点单列在记忆管理', row['一级场景'])
    order = [scenarios.index(r['一级场景']) for r in by_id.values() if r['一级场景'] in scenarios]
    if any(r['一级场景'] not in scenarios for r in by_id.values()) or (not is_v2(bundle) and order != sorted(order)):
        issue('CAT01', '', '场景不在本批范围或排列乱序')
    for scene in scenarios:
        if not any(r['一级场景'] == scene for r in by_id.values()):issue('CAT01', '', '缺少本批要求场景：' + scene)

    assertions = bundle.get('assertions', {})
    if not isinstance(assertions, dict):issue('SCO01', '', 'assertions必须是对象'); assertions = {}
    if set(assertions) - set(ids):issue('STR01', '', '结构化考点引用不存在的轮次', sorted(set(assertions) - set(ids)))
    if len(ids) == len(rows):
        graph = dependency_graph(bundle)
        for identity, deps in graph.items():
            for dep in deps:
                if dep in graph and positions[dep]>=positions[identity] and bundle['schema_version'] in (3,4):
                    issue('STR01',identity,'依赖须早于本轮',dep)
                if dep not in graph:issue('STR01', identity, '依赖轮次不存在', dep)
        # A topological elimination detects cycles without recursion depth limits.
        remaining = {k:set(v) & set(graph) for k,v in graph.items()}
        while remaining:
            ready = {k for k,v in remaining.items() if not v}
            if not ready:
                issue('STR01', '', '轮次依赖存在循环', sorted(remaining));break
            remaining = {k:v-ready for k,v in remaining.items() if k not in ready}
    catalog = bundle.get('tool_catalog', {})
    tools = catalog.get('tools', {}) if isinstance(catalog, dict) else {}
    if not isinstance(tools, dict):tools = {};issue('TOL01', '', '工具目录必须为对象')
    preload = bundle.get('memory_preload', [])
    facts = {}
    if not isinstance(preload, list):issue('MEM01', '', 'memory_preload必须是数组'); preload = []
    for fact in preload:
        if not isinstance(fact, dict) or not all(isinstance(fact.get(k), str) and fact[k] for k in ['id', 'owner', 'text']):
            issue('MEM01', '', '每条预置须有完整id、owner、text'); continue
        if fact['id'] in facts:issue('MEM01', '', '预置事实ID重复')
        facts[fact['id']] = fact
    positive = set(); covered = set()
    for identity, row in by_id.items():
        assertion = assertions.get(identity, {})
        if not isinstance(assertion, dict):issue('SCO01', identity, '结构化考点无效'); continue
        if not is_v2(bundle) and row['客观考点'].strip() and not assertion:
            issue('SCO01', identity, '中文客观考点尚未规范化，不能视为已检查', pending=True)
        memories = assertion.get('memory', []); calls = assertion.get('tools', [])
        if not isinstance(memories, list) or not isinstance(calls, list):issue('SCO01', identity, 'memory/tools须为数组');continue
        if is_v2(bundle):
            if bundle['schema_version'] == 4:
                observable = any(isinstance(m,dict) and m.get('kind') in quality.OBSERVABLE_MEMORY for m in memories)
                bindings = {'记忆管理': observable,
                            '工具调用': bool(calls or assertion.get('forbidden_tools'))}
            else:
                dim = '调用管理' if bundle['schema_version'] == 3 else '工具调用'
                bindings = {dim: bool(memories or calls or assertion.get('forbidden_tools'))}
            for dim, present in bindings.items():
                if dim in row['考察维度'] and not present:
                    if dim=='记忆管理' and memories:
                        issue('SCO02',identity,'只告知或更正时不选记忆管理，考点填 N/A')
                    else:
                        issue('SCO01',identity,dim+'缺少对应的结构化断言',pending=True)
                if present and dim not in row['考察维度']:
                    issue('SCO02',identity,'存在对应断言，须选择'+dim+'并填写考点')
        if bundle['schema_version'] != 4 and memories and row['一级场景'] != req.get('memory_scenario', '个性化记忆'):
            issue('CAT01', identity, '长期／短期记忆专项须归记忆场景')
        for memory in memories:
            if not isinstance(memory, dict) or memory.get('kind') not in (MEMORY_KINDS | ({'long_missing'} if bundle['schema_version'] in (3,4) else set())):
                issue('MEM01', identity, '未知记忆类型'); continue
            kind = memory['kind']; owner = memory.get('owner'); fact = memory.get('fact')
            if bundle['schema_version'] == 4 and kind == 'long_delete':
                issue('MEM01',identity,'当前版本不支持记忆删除，不生成删除任务')
                continue
            if not owner or not fact:issue('MEM01', identity, '记忆须指定主体与事实ID')
            if kind != 'isolation' and owner != row['预期说话人']:issue('MEM01', identity, '记忆主体与当前说话人不符')
            if kind in ('short_read','long_read') or (bundle['schema_version']!=4 and kind not in ('isolation','long_missing')):
                positive.add(identity)
            if kind not in ('long_read', 'short_read'):continue
            source = memory.get('source')
            if source == 'preload':
                if kind == 'short_read':issue('MEM01', identity, '短期专项不能把预置长期库当告知来源')
                if fact not in facts or facts[fact].get('owner') != owner:issue('MEM01', identity, '预置缺少对应主体和事实')
            elif source not in by_id or positions.get(source, float('inf')) >= positions[identity]:
                issue('MEM01', identity, '没有可核对的先前告知来源')
            else:
                prior = assertions.get(source, {}).get('memory', [])
                wanted = ('long_write', 'long_update', 'long_delete') if kind == 'long_read' else ('short_write',)
                if not any(m.get('kind') in wanted and m.get('owner') == owner and m.get('fact') == fact for m in prior):
                    issue('MEM01', identity, '来源轮没有对应类型、主体与事实的告知／变更')
                if kind == 'short_read':
                    window = req.get('short_term_window')
                    if str(by_id[source]['Session']) != str(row['Session']):
                        issue('MEM01', identity, '短期专项不能依赖其他 Session 的短期上下文')
                    elif type(window) is not int or window < 1:
                        issue('MEM01', identity, '短期专项实际窗口未确认', pending=True)
                    else:
                        gap = positions[identity] - positions[source] - 1
                        if gap >= window:issue('MEM01', identity, '短期来源已超出声明的滚动窗口', {'gap':gap,'window':window})
                if kind == 'long_read':
                    window = req.get('short_term_window')
                    if type(window) is not int or window < 1:issue('MEM02', identity, '实际短期窗口未确认', pending=True)
                    else:
                        gap = sum(isinstance(r, dict) and r.get('预期说话人') == owner and str(r.get('Session')) == str(row['Session'])
                                  for r in rows[positions[source]+1:positions[identity]])
                        needed = max(10, window)
                        if gap < needed:issue('MEM02', identity, '完整同身份间隔轮不足', {'actual': gap, 'required': needed})
                    if not req.get('history_isolation_plan'):issue('MEM02', identity, '缺少排除短期／恢复历史的验收方案', pending=True)
            if kind == 'long_read':
                issue('MEM02', identity, '实测仍须核对实际模型输入和长期来源；轮数不证明已隔离', pending=True, blocking=False)
        if (calls or assertion.get('forbidden_tools')) and (not catalog.get('source') or not catalog.get('version')):
            issue('TOL01', identity, '缺少本批工具清单来源／版本', pending=True)
        for call in calls:
            if not isinstance(call, dict):issue('TOL01', identity, '工具考点应为对象');continue
            name = call.get('name'); contract = tools.get(name)
            if not isinstance(contract, dict):issue('TOL01', identity, '工具不在本批清单中', name);continue
            if contract.get('entry') not in ('voice', 'builtin'):
                issue('TOL01', identity, '系统内部或App工具不能作为语音模型直接调用', name)
            if contract.get('entry') == 'builtin' and not call.get('condition'):
                issue('TOL01', identity, '条件开放的内置能力需注明实际声明条件', pending=True)
            if not isinstance(call.get('arguments'), dict):
                issue('TOL02', identity, '工具参数尚未明确', pending=True);continue
            for verdict, message in schema_problems(call['arguments'], contract.get('parameters')):
                issue('TOL02', identity, message, pending=verdict is None)
            covered.add(name);positive.add(identity)
        for name in assertion.get('forbidden_tools', []):
            if name not in tools:issue('TOL01', identity, '禁调工具名也须有真实契约依据', name)
    ratio = req.get('memory_tool_ratio')
    if ratio is not None:
        if type(ratio) not in (int, float) or not 0 <= ratio <= 1:issue('STR02', '', '覆盖比例须在0到1之间')
        elif len(positive) / len(rows) < ratio:issue('STR02', '', '记忆或工具正向覆盖未达到本批比例', {'actual': len(positive)/len(rows), 'required': ratio})
    if req.get('cover_all_voice_tools') and bundle['schema_version'] not in (3,4):
        missing = {k for k,v in tools.items() if isinstance(v, dict) and v.get('entry') == 'voice'} - covered
        if missing:issue('TOL01', '', '存在未覆盖的普通语音工具', sorted(missing))

    coverage,balance=dimension_stats(list(by_id.values()),dimensions(bundle),bundle['schema_version'] in (3,4)) if is_v2(bundle) and by_id else ({},{})
    if coverage:
        spread=req.get('max_dimension_spread')
        if spread is not None:
            if type(spread) is not int or spread<0:issue('SCO03','','max_dimension_spread须为明确的非负整数')
            elif balance['spread']>spread:issue('SCO03','','维度覆盖差距超过本批明确阈值',balance)
        targets=req.get('dimension_targets')
        tolerance=req.get('dimension_tolerance',0)
        if targets is not None:
            if (not isinstance(targets,dict) or not targets or set(targets)-set(dimensions(bundle))
                    or any(type(n) is not int or not 0<=n<=len(rows) for n in targets.values())
                    or type(tolerance) is not int or tolerance<0):
                issue('SCO03','','维度目标须为有效维度到Turn数的映射，容差为非负整数')
            else:
                for d,n in targets.items():
                    if abs(coverage[d]['turns']-n)>tolerance:issue('SCO03','','维度覆盖未达到明确目标',{'dimension':d,'target':n,'actual':coverage[d]['turns']})
        balance['hard_threshold_set']=spread is not None or targets is not None
    expected_semantic = semantic_template(bundle, batch_rules)
    valid_semantic = (isinstance(semantic, dict) and semantic.get('status') == 'completed'
                      and isinstance(semantic.get('reviewer'), str) and bool(semantic['reviewer'].strip())
                      and all(semantic.get(k) == expected_semantic[k] for k in ['dataset_hash','rules_hash','batch_rules_hash'])
                      and isinstance(semantic.get('reviewed_ids'), list) and all(isinstance(x,str) for x in semantic['reviewed_ids'])
                      and len(semantic['reviewed_ids']) == len(ids)
                      and set(semantic['reviewed_ids']) == set(ids) and isinstance(semantic.get('findings'), list))
    rules = {r['id']:r for r in rulebook()}
    if not valid_semantic:
        issue('SEM01', '', '缺少覆盖当前全部轮次及本批反馈规则的语义复核记录', pending=True)
    else:
        for finding in semantic['findings']:
            if (not isinstance(finding, dict) or not isinstance(finding.get('rule'),str) or not isinstance(finding.get('row_id'),str) or finding.get('rule') not in rules
                    or finding.get('row_id') not in by_id or not finding.get('message') or not finding.get('evidence')):
                issue('SEM01', '', '语义发现缺少有效规则、位置、原文／判定证据');continue
            issue(finding['rule'], finding['row_id'], finding['message'], finding['evidence'], pending=finding.get('status') == '待确认',origin='代理语义复核')
    novelty = novelty_report(bundle)
    check_novelty(bundle,semantic,novelty,issue)
    audit={}
    if bundle['schema_version'] in (3,4) and len(by_id)==len(rows):
        groups={}
        if bundle['schema_version']==4:
            reviews=semantic.get('turn_reviews') if valid_semantic else {}
            groups=reply.audit(by_id,reviews,issue)
        audit=quality.run(bundle,by_id,facts,semantic,valid_semantic,issue,issues,rules['SCO06']['objects'])
        if groups:
            audit['reply_issues']=groups
        for x in issues:
            if x['row_id'] in by_id:
                x['utterance']=by_id[x['row_id']]['对话文本']
    valid_semantic=valid_semantic and len(by_id)==len(rows) and not any(x['rule']=='SEM01' for x in issues)
    return {'audit':audit,'dataset_hash': digest(bundle), 'rules_hash': rules_hash(), 'checked_rounds': len(rows), 'cases': len(cases),
            'positive_memory_tool_rounds': len(positive), 'covered_tools': sorted(covered),
            'schema_version':bundle['schema_version'],'dimension_coverage':coverage,'dimension_balance':balance,'novelty':novelty,
            'issues': issues, 'blocking': any(x['blocking'] for x in issues),
            'semantic_review_recorded': valid_semantic, 'synthetic': bool(bundle.get('synthetic'))}


@contextlib.contextmanager
def run_lock(run):
    run = Path(run)
    if not (run / 'state.json').exists():raise LoopError('运行不存在，请先init')
    with (run / '.lock').open('a+b') as stream:
        stream.seek(0, os.SEEK_END)
        if not stream.tell():stream.write(b'0');stream.flush()
        stream.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:raise LoopError('当前运行正由另一个检查／审核进程写入') from exc
        try:yield run
        finally:
            stream.seek(0)
            if os.name == 'nt':msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:fcntl.flock(stream, fcntl.LOCK_UN)


def load_run(run):
    state = read_json(Path(run) / 'state.json')
    bundle = read_json(Path(run) / 'versions' / f"v{state['version']:03d}.bundle.json")
    if digest(bundle) != state['dataset_hash']:raise LoopError('版本文件已被外部修改，请保留历史并使用revise')
    return state, bundle


def repair_snapshot(bundle, key, row):
    result = {'row':row, 'assertion':bundle.get('assertions',{}).get(key,{})}
    if bundle.get('schema_version') == 4 and 'rule_dictionary' in bundle:
        notes = bundle['rule_dictionary']
        result['dictionary'] = {k:notes[k] for k in ('*',key) if k in notes}
    return result


def review_context(bundle, identity):
    """The exact context both invalidation and human review use."""
    cases = {}
    for row in bundle['rows']:cases.setdefault(str(row['Session']), []).append(row)
    graph = dependency_graph(bundle)
    case_graph = {sid:set() for sid in cases}
    for current, dependencies in graph.items():
        case_graph[current.split('/')[0]].update(d.split('/')[0] for d in dependencies if d in graph)
    deps = set(); pending = [identity.split('/')[0]]
    while pending:
        sid = pending.pop()
        if sid in deps:continue
        deps.add(sid);pending.extend(case_graph[sid] - deps)
    contexts = [r for sid in sorted(deps) for r in cases.get(sid, [])]
    global_context=copy.deepcopy({k:v for k,v in bundle.items() if k not in ('rows','assertions')})
    notes = global_context.get('rule_dictionary')
    if isinstance(notes,dict):
        local = {row_id(r) for r in contexts} | {'*'}
        global_context['rule_dictionary'] = {k:v for k,v in notes.items() if k in local}
    if isinstance(global_context.get('novelty'),dict):
        history=global_context['novelty'].get('history')
        if isinstance(history,list):
            global_context['novelty']['history']=[
                {'batch_id':h.get('batch_id'),'source':h.get('source',''),
                 'turns':len(h['rows']) if isinstance(h.get('rows'),list) else 0,'content_hash':digest(h)}
                for h in history if isinstance(h,dict)]
    return {'context':contexts,
            'assertions':{row_id(r):bundle.get('assertions',{}).get(row_id(r),{}) for r in contexts},
            'global':global_context}


def fingerprints(bundle):
    return {identity:digest(review_context(bundle,identity)) for identity in row_ids(bundle)}


def check_structure(report):
    for problem in report['issues']:
        if problem['rule'] == 'STR01':
            raise LoopError('请先修正基本结构与编号。' + str(problem.get('row_id','')) + ' ' + problem['message'])


def delivery_data(bundle):
    rows=copy.deepcopy(bundle['rows'])
    valid_keys=set(row_ids(bundle))
    for row in rows:
        row['Session'],row['Turn']=int(row['Session']),int(row['Turn'])
        for k,items in row.items():
            if k.endswith('考点') and quality.strings(items):
                row[k]=[quality.display_refs(p,valid_keys) for p in items]
        row['语音表现']=row.pop('语音表现考点')[0]
    return dict(rows=rows,rule_dictionary={
        quality.turn_label(k):quality.display_refs(v,valid_keys) for k,v in bundle['rule_dictionary'].items()})


def review_files(run,bundle,report,semantic=None):
    if bundle.get('schema_version')!=4:
        return
    write_json(run/'reply-cards.json',reply.cards(bundle))
    reviews={}
    if isinstance(semantic,dict) and semantic.get('dataset_hash')==digest(bundle):
        reviews=semantic.get('turn_reviews') or {}
    write_json(run/'reply-probes.json',reply.cards(bundle,reviews) if reviews else {})
    groups=report.get('audit',{}).get('reply_issues',{})
    draft=copy.deepcopy(bundle)
    rows={row_id(r):r for r in draft['rows']}
    for hits in groups.values():
        for h in hits:
            if h['replacement']:
                rows[h['turn']]['回复质量考点'][h['index']-1]=h['replacement']
    # Preserve local edits and previous drafts. Only revise may activate a draft.
    path=run/'repair-draft.json'
    if path.exists() and (not groups or read_json(path)!=draft):
        archive=run/'drafts'/(digest(read_json(path))+'.json')
        archive.parent.mkdir(parents=True,exist_ok=True)
        path.replace(archive)
    if groups:
        write_json(path,draft)


def init_run(run, bundle):
    run = Path(run)
    if run.exists():raise LoopError('运行目录已存在，不覆盖数据或审核证据；请选择新的运行目录')
    report = check_bundle(bundle)
    check_structure(report)
    run.mkdir(parents=True)
    state = {'version':1,'dataset_hash':digest(bundle),'stage':'checking','batches':[], 'reviews':{},
             'ever_seen':[], 'regression':[], 'batch_rules':[], 'pending_batch':None,
             'synthetic':bool(bundle.get('synthetic'))}
    write_json(run/'versions/v001.bundle.json',bundle)
    write_json(run/'state.json',state)
    write_json(run/'semantic-template.json',semantic_template(bundle))
    review_files(run,bundle,report)
    write_json(run/'check-report.json',report)
    return state


def status(run):
    with run_lock(run):return load_run(run)[0]


def failed_review_ids(state, ids):
    """Only explicit outstanding failures return to human review; passes stay closed."""
    return [identity for identity in ids
            if state['reviews'].get(identity, {}).get('result') == 'fail']


def sample_tags(bundle, identity):
    r=next(r for r in bundle['rows'] if row_id(r)==identity)
    a=bundle.get('assertions',{}).get(identity,{})
    count=sum(str(x['Session'])==str(r['Session']) for x in bundle['rows'])
    tags={'scene:'+r['一级场景'],'difficulty:'+r['难易程度'],'dialogue:'+('multi' if count>1 else 'single')}
    if is_v2(bundle):tags|={'dimension:'+d for d in r['考察维度']}
    tags |= {'memory:'+m['kind'] for m in a.get('memory',[])}
    for call in a.get('tools',[]):
        tags.add('tool:'+call['name'])
        tags.add('entry:'+bundle['tool_catalog']['tools'][call['name']]['entry'])
    return tags


def stratified_sample(bundle, pool, size, cycle, covered_ids=()):
    rng = random.Random(str(bundle['requirements'].get('seed', 0)) + ':' + str(cycle))
    candidates = list(pool);rng.shuffle(candidates)
    tags = {identity:sample_tags(bundle,identity) for identity in candidates}
    chosen=[];covered=set().union(*(sample_tags(bundle,identity) for identity in covered_ids))
    while candidates and len(chosen)<size:
        best=max(candidates,key=lambda x:len(tags[x]-covered))
        chosen.append(best);covered |= tags[best];candidates.remove(best)
    return chosen


def write_report(run, report, batch=None):
    lines=['# 数据集质量检查','',f"全量检查：{report['checked_rounds']}轮／{report.get('cases',0)} 个 Session。",
           '检查尚未通过。' if report['blocking'] else '当前设计检查通过，不代表机器人实测通过。',
           '合成演示／测试运行：'+str(report.get('synthetic',False)),
           '', '| 规则 | 位置 | 结论 | 判定依据 |','| --- | --- | --- | --- |']
    for issue in report['issues']:
        rule=issue['rule']
        evidence=json.dumps(issue['evidence'],ensure_ascii=False) if issue.get('evidence') is not None else ''
        kind=issue.get('origin','程序')
        vals=[rule+' · '+kind,quality.turn_label(issue.get('row_id','')),issue.get('status','不通过') if issue.get('blocking') else '实测提醒',
              '　'.join(x for x in [issue['message'],issue.get('utterance'),evidence] if x)]
        lines.append('| '+' | '.join(str(v).replace('|','／').replace('\n','<br>') for v in vals)+' |')
    lines+=quality.markdown(report)
    novelty=report.get('novelty',{})
    if novelty.get('active'):
        lines+=['','## 内容查重范围','',
                f"模式：{novelty.get('mode')}；历史范围：{novelty.get('history_scope')}。",
                str(novelty.get('scope_note','')),
                '历史资料只用于对照，不作为生成题库。文字相似度只是候选筛查，不是语义重复率。',
                '| 历史批次 | 轮数 | 内容摘要 |','| --- | --- | --- |']
        for h in novelty['history_sources']:
            lines.append(f"| {h['batch_id']} | {h['turns']} | {h['content_hash']} |")
        if not novelty['cross_batch_checked']:
            lines+=['','本次没有历史数据对照；不能声称已完成跨批次去重。']
        lines+=['','| 当前位置 | 对照位置 | 当前原文 | 对照原文 | 判定与理由 |',
                '| --- | --- | --- | --- | --- |']
        for c in novelty['candidates']:
            d=c.get('decision',{})
            vals=[','.join(map(quality.turn_label,c['current_ids'])),c['reference_batch']+':'+','.join(map(quality.turn_label,c['reference_ids'])),
                  c['current_text'],c['reference_text'],str(d.get('verdict','pending'))+'；'+str(d.get('reason',''))]
            lines.append('| '+' | '.join(str(v).replace('|','／').replace('\n','<br>') for v in vals)+' |')
    if report.get('dimension_coverage'):
        lines+=['','| 考察维度 | 覆盖Turn数 | 占总Turn比例 |','| --- | --- | --- |']
        for d,c in report['dimension_coverage'].items():lines.append(f"| {d} | {c['turns']} | {c['ratio']:.1%} |")
        lines+=['','多选维度分别计数，比例总和可超过100%。',
                f"参与均衡比较：{'、'.join(report['dimension_balance']['dimensions'])}；最大覆盖差距：{report['dimension_balance']['spread']}；未覆盖维度："+('、'.join(report['dimension_balance']['missing']) or '无'),
                '未指定硬阈值时，均衡性结合本批条件逐轮语义复核，不自行发明容差。']
    if batch:lines+=['',f"本轮合计{len(batch['new_ids'])+len(batch['regression_ids'])}个Turn：修复复核{len(batch['regression_ids'])}个，新样本{len(batch['new_ids'])}个；共用{batch.get('sample_limit',20)}个名额。",
                      '本批未抽到的标签（不等于全量数据未覆盖）：'+('、'.join(batch.get('unrepresented_tags',[])) or '无'),
                      '本轮需显式提交全部待审项。没有评论不代表通过。']
    (Path(run)/'check-report.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')


def write_final_report(run, state, bundle, recheck_only=False):
    if bundle.get('schema_version')==4:
        write_json(run/'dataset.json', delivery_data(bundle))
    current_fps=fingerprints(bundle)
    valid=sum(e['result']=='pass' and e['fingerprint']==current_fps.get(identity)
              for identity,e in state['reviews'].items())
    passed=sum(e['result']=='pass' for e in state['reviews'].values())
    novelty=read_json(run/'check-report.json').get('novelty',{})
    novelty_note=''
    if novelty.get('active'):
        names='、'.join(h['batch_id'] for h in novelty['history_sources'])
        novelty_note=('内容查重范围：'+str(novelty.get('scope_note',''))+'；'+
                      ('仅对照以下历史批次：'+names if novelty['cross_batch_checked'] else
                       '跨批次未核验；仅有本批内部检查，不能声称跨批次已去重。')+'\n\n')
    conclusion=('自动全量检查通过；按用户明确要求跳过人工抽检，本版本没有新增人工通过记录。' if state.get('human_review_waiver') else
                '自动全量检查通过；全部条目已有历史人工通过，本次仅代理重审，未新增人工覆盖。' if recheck_only else
                '自动全量检查通过；当前人工抽检及修复回归全部通过。')
    (run/'final-report.md').write_text(
        '# 数据集审核交付\n\n'+conclusion+'\n\n'
        f"数据：{len(bundle['rows'])}轮；实际提交核验{len(state['reviews'])}轮；最近人工结论通过{passed}轮，其中直接核验当前内容{valid}轮。\n\n"
        '历史通过记录不改写，按用户策略不再次抽检；内容变化不冒充人工已重评。历史展示数不等于实际人工覆盖数。\n\n'
        f"数据摘要：`{state['dataset_hash']}`；规则摘要：`{rules_hash()}`。\n\n"
        f"合成演示／测试运行：{state['synthetic']}。\n\n"+novelty_note+
        '抽检通过不等于全部语句已人工审核；实机条件仍按执行前置核验。\n',encoding='utf-8')


def finalize_without_review(run, semantic, authorization):
    """Explicit user waiver skips sampling, never static/semantic validation."""
    if not isinstance(authorization,str) or not authorization.strip():
        raise LoopError('跳过人工抽检须记录用户明确要求')
    with run_lock(run) as run:
        state,bundle=load_run(run)
        if state['stage']!='checking' or failed_review_ids(state,row_ids(bundle)):
            raise LoopError('仅可在checking阶段完成；已提交失败须先修复，不能跳过')
        snapshot=rules_snapshot();snapshot_hash=digest(snapshot)
        report=check_bundle(bundle,semantic,state['batch_rules'])
        review_files(run,bundle,report,semantic)
        write_json(run/'check-report.json',report);write_report(run,report)
        if report['blocking'] or not (snapshot_hash==report['rules_hash']==rules_hash()):
            raise LoopError('全量检查或当前语义复核尚未通过，不能完成')
        snapshot_path=f'rule-snapshots/{snapshot_hash}.json'
        if (run/snapshot_path).exists() and digest(read_json(run/snapshot_path))!=snapshot_hash:
            raise LoopError('规则快照已被修改')
        write_json(run/snapshot_path,snapshot)
        write_json(run/'semantic-reviews'/f'v{state["version"]:03d}.json',semantic)
        state['human_review_waiver']={'authorization':authorization.strip(), 'version':state['version'],
            'dataset_hash':state['dataset_hash'],'rules_hash':snapshot_hash,'rules_snapshot':snapshot_path,
            'human_feedback_added':False,'report_hash':digest(report)}
        state.update(stage='completed',pending_batch=None,regression=[])
        write_json(run/'state.json',state);write_final_report(run,state,bundle)
        return {'stage':'completed','human_review_skipped':True,'version':state['version']}


def sample_run(run, semantic):
    with run_lock(run) as run:
        state,bundle=load_run(run)
        if state['stage']=='awaiting_review':
            pending=read_json(run/'batches'/f"{state['pending_batch']}.json")
            if pending['rules_hash']!=rules_hash():raise LoopError('规则已更新，先refresh保留旧批次并重新全量复核')
            return pending
        if state['stage']!='checking':raise LoopError('先处理人工反馈并revise；已完成的运行不重新抽样')
        snapshot=rules_snapshot();snapshot_hash=digest(snapshot)
        report=check_bundle(bundle,semantic,state['batch_rules'])
        if not report['blocking'] and not (snapshot_hash==report['rules_hash']==semantic['rules_hash']==rules_hash()):
            report['blocking']=True
            report['issues'].append({'rule':'SEM01','row_id':'','status':'待确认','blocking':True,
                                     'message':'抽样期间规则或提示词变化，请按当前版本重新全量复核','evidence':None})
        review_files(run,bundle,report,semantic)
        write_json(run/'check-report.json',report);write_report(run,report)
        if report['blocking']:raise LoopError('全量检查尚有不通过或阻断性待确认项，请查看check-report.md')
        ids = row_ids(bundle)
        size = sample_count(bundle['requirements'], len(ids))
        number=len(state['batches'])+1;identity=f'batch-{number:03d}'
        failed=failed_review_ids(state,ids)
        if bundle['schema_version'] in (3,4):
            mapping={row_id(r):r for r in bundle['rows']}
            for key in failed:
                source=state['reviews'][key]['batch_id']
                resolution=read_json(run/'resolutions'/f'{source}.json')
                rec=resolution.get('repairs',{}).get(key,{})
                current=repair_snapshot(bundle,key,mapping[key])
                if not any('dictionary' in rec.get(side,{}) for side in ('before','after')):
                    current.pop('dictionary', None)  # Compare historical snapshots on recorded fields.
                if not rec or (current==rec['before'] and not quality.text(rec.get('unchanged_reason'))):
                    raise LoopError('修订已撤回或缺少修订依据，不能提交复核：'+key)
        regression=failed[:size]
        # Displayed but superseded, unsubmitted items have no human verdict.
        pool=[x for x in ids if x not in state['reviews']]
        fresh=stratified_sample(bundle,pool,size-len(regression),number,regression)
        if not fresh and not regression:
            if not all(state['reviews'].get(x,{}).get('result')=='pass' for x in ids):
                raise LoopError('无可审核条目且缺少完整历史人工结论，不能自动完成')
            snapshot_path=f'rule-snapshots/{snapshot_hash}.json'
            if (run/snapshot_path).exists():
                if digest(read_json(run/snapshot_path))!=snapshot_hash:raise LoopError('历史规则快照已被修改')
            else:write_json(run/snapshot_path,snapshot)
            write_json(run/'semantic-reviews'/f'v{state["version"]:03d}.json',semantic)
            state.setdefault('agent_rechecks',[]).append({
                'version':state['version'],'dataset_hash':state['dataset_hash'],
                'rules_hash':snapshot_hash,'rules_snapshot':snapshot_path,
                'report_hash':digest(report),'human_feedback_added':False})
            state.update(stage='completed',pending_batch=None,regression=[])
            write_json(run/'state.json',state)
            write_final_report(run,state,bundle,recheck_only=True)
            return {'stage':'completed','human_review_required':False,'version':state['version']}
        fps=fingerprints(bundle)
        batch={'id':identity,'version':state['version'],'dataset_hash':state['dataset_hash'],
               'rules_hash':snapshot_hash,'rules_snapshot':f'rule-snapshots/{snapshot_hash}.json',
               'batch_rules_hash':digest(state['batch_rules']),
               'new_ids':fresh,'regression_ids':regression,
                'deferred_regression_ids':failed[size:], 'sample_limit':size,
                'sample_policy':'total-cap-failed-first-v1',
                'review_round':1+sum((run/'feedback'/f'{b}.json').exists() for b in state['batches']),
               'fingerprints':{x:fps[x] for x in fresh+regression},
               'report_hash':digest(report),'synthetic':state['synthetic']}
        all_tags=set().union(*(sample_tags(bundle,x) for x in ids))
        selected_tags=set().union(*(sample_tags(bundle,x) for x in fresh+regression))
        batch['unrepresented_tags']=sorted(all_tags-selected_tags)
        snapshot_file=run/batch['rules_snapshot']
        if snapshot_file.exists():
            if digest(read_json(snapshot_file))!=snapshot_hash:raise LoopError('历史规则快照已被修改，不能覆盖')
        else:write_json(snapshot_file,snapshot)
        write_json(run/'batch-reports'/f'{identity}.json',report)
        write_json(run/'batches'/f'{identity}.json',batch)
        write_json(run/'semantic-reviews'/f'v{state["version"]:03d}.json',semantic)
        feedback={'batch_id':identity,'dataset_hash':state['dataset_hash'],'completed':False,'reviewer':'',
                  'entries':[{'id':x,'result':'pending','note':''} for x in fresh+regression]}
        write_json(run/'feedback-template.json',feedback)
        state.update(stage='awaiting_review',pending_batch=identity)
        state['batches'].append(identity)
        state['ever_seen']=list(dict.fromkeys(state['ever_seen']+fresh))
        write_json(run/'state.json',state);write_report(run,report,batch)
        return batch


def submit_feedback(run, feedback):
    with run_lock(run) as run:
        state,bundle=load_run(run)
        if state['stage']!='awaiting_review':raise LoopError('没有待提交的人工批次')
        batch=read_json(run/'batches'/f"{state['pending_batch']}.json")
        if not isinstance(feedback,dict) or feedback.get('completed') is not True:raise LoopError('请明确完成本批核验')
        if feedback.get('batch_id')!=batch['id'] or feedback.get('dataset_hash')!=state['dataset_hash']:raise LoopError('审核来自旧批次／旧版本')
        if not isinstance(feedback.get('reviewer'),str) or not feedback['reviewer'].strip():raise LoopError('请填写实际审核人；自动化测试须标合成测试')
        draft=run/'drafts'/f"{batch['id']}.json"
        if draft.exists() and feedback.get('revision')!=read_json(draft)['revision']:
            raise LoopError('草稿版本已变化，请核对后再提交。')
        entries=feedback.get('entries');wanted=batch['new_ids']+batch['regression_ids']
        if not isinstance(entries,list) or any(not isinstance(e,dict) for e in entries):raise LoopError('审核条目格式错误')
        found=[e.get('id') for e in entries]
        if len(found)!=len(wanted) or set(found)!=set(wanted):raise LoopError('必须逐项提交全部新样本及回归项，不得重复或漏项')
        for entry in entries:
            if entry.get('result') not in ('pass','fail'):raise LoopError('每条均须明确通过或有问题')
            if entry['result']=='fail' and (not isinstance(entry.get('note'),str) or not entry['note'].strip()):raise LoopError('有问题的条目须说明问题')
        if batch['rules_hash']!=rules_hash():raise LoopError('检查器规则已改变，请保留当前审核并重新开启核验')
        snapshot=read_json(run/batch['rules_snapshot'])
        frozen=read_json(run/'batch-reports'/f"{batch['id']}.json")
        current=read_json(run/'check-report.json')
        if (batch['version']!=state['version'] or batch['dataset_hash']!=state['dataset_hash']
                or batch['batch_rules_hash']!=digest(state['batch_rules'])
                or digest(snapshot)!=batch['rules_hash'] or frozen.get('blocking')
                or frozen.get('dataset_hash')!=state['dataset_hash'] or frozen.get('rules_hash')!=batch['rules_hash']
                or digest(frozen)!=batch['report_hash'] or digest(current)!=batch['report_hash']):
            raise LoopError('审核证据与当前批次不一致，不能完成')
        write_json(run/'feedback'/f"{batch['id']}.json",feedback)
        for entry in entries:
            state['reviews'][entry['id']]={**entry,'fingerprint':batch['fingerprints'][entry['id']],
                                          'reviewer':feedback['reviewer'],'batch_id':batch['id']}
        bad=[e['id'] for e in entries if e['result']=='fail']
        remaining=failed_review_ids(state,row_ids(bundle))
        state['stage']='needs_revision' if bad else 'checking' if remaining else 'completed'
        state['regression']=remaining;state['pending_batch']=None
        write_json(run/'state.json',state)
        if state['stage']=='completed':
            write_final_report(run,state,bundle)
        return state


def revise_run(run, bundle, resolution=None):
    with run_lock(run) as run:
        state,old=load_run(run)
        if state['stage'] not in ('needs_revision','checking'):raise LoopError('当前阶段不可静默修订，请先完成人工提交')
        if old['schema_version'] in (3,4) and (not isinstance(bundle,dict) or bundle.get('schema_version')!=old['schema_version']):
            raise LoopError('不能通过降级格式绕过检查')
        report=check_bundle(bundle)
        check_structure(report)
        if state['ever_seen'] and not set(row_ids(old))<=set(row_ids(bundle)):raise LoopError('不得静默删除／重编号已进入人工审核的条目')
        if state['stage']=='needs_revision':
            if (not isinstance(resolution,dict) or resolution.get('batch_id')!=state['batches'][-1]
                    or len(resolution.get('inspected_ids',[]))!=len(row_ids(bundle))
                    or set(resolution['inspected_ids'])!=set(row_ids(bundle))
                    or not resolution.get('summary') or not isinstance(resolution.get('rules'),list) or not resolution['rules']):
                raise LoopError('须记录上批反馈、全量同类排查范围、修复摘要及适用规则')
            if any(not isinstance(r,dict) or not r.get('description') or not r.get('evidence') for r in resolution['rules']):
                raise LoopError('适用规则须有描述及人工反馈依据')
            if old['schema_version'] in (3,4):
                repairs=resolution.get('repairs')
                latest=read_json(run/'feedback'/f"{state['batches'][-1]}.json")
                failed={x['id']:x['note'] for x in latest['entries'] if x['result']=='fail'}
                if not isinstance(repairs,dict) or set(repairs)!=set(failed):
                    raise LoopError('须逐条记录本轮问题与修复依据')
                resolution=copy.deepcopy(resolution)
                records=resolution['repairs']
                valid_rules={r['id'] for r in rulebook()}
                for key,note in failed.items():
                    rec=records[key]
                    if (not isinstance(rec,dict) or not quality.text(rec.get('cause'))
                            or not quality.text(rec.get('rule')) or rec['rule'] not in valid_rules
                            or not quality.strings(rec.get('scope')) or key not in rec['scope']
                            or set(rec['scope'])-set(row_ids(bundle))):
                        raise LoopError('修复须有原因、规则编号和受影响轮次：'+key)
                    before,after=[repair_snapshot(b,key,next(r for r in b['rows'] if row_id(r)==key))
                                  for b in (old,bundle)]
                    if before==after and not quality.text(rec.get('unchanged_reason')):
                        raise LoopError('未见本轮修订，须说明保留原因并交人工复核：'+key)
                    rec.update(original_feedback=note,before=before,after=after)
            write_json(run/'resolutions'/f"{state['batches'][-1]}.json",resolution)
            state['batch_rules'] += [{'source_batch':state['batches'][-1],**r} for r in resolution['rules']]
        state['regression']=failed_review_ids(state,row_ids(bundle))
        state['version']+=1;state['dataset_hash']=digest(bundle);state['stage']='checking'
        write_json(run/'versions'/f"v{state['version']:03d}.bundle.json",bundle)
        write_json(run/'state.json',state)
        write_json(run/'semantic-template.json',semantic_template(bundle,state['batch_rules']))
        review_files(run,bundle,report)
        return state


def refresh_run(run, reason):
    """Reopen after checker upgrade, preserving immutable batches and feedback."""
    if not isinstance(reason,str) or not reason.strip():raise LoopError('refresh须说明重开原因')
    with run_lock(run) as run:
        state,bundle=load_run(run)
        previous = read_json(run/'batches'/f"{state['batches'][-1]}.json") if state['batches'] else {}
        candidates=[previous,state.get('human_review_waiver',{}),*state.get('agent_rechecks',[])]
        previous=max(candidates,key=lambda x:x.get('version',0))
        if state['stage'] not in ('awaiting_review','completed','needs_revision') or not previous or previous['rules_hash']==rules_hash():
            raise LoopError('规则未变化；正常反馈修订使用revise，不重新抽掉当前批次')
        if state['stage']=='needs_revision':raise LoopError('已有人工问题需先通过revise全量排查，不能用refresh跳过')
        final=run/'final-report.md'
        if final.exists():
            archive=run/'final-reports'/f'before-refresh-v{state["version"]:03d}.md'
            archive.parent.mkdir(parents=True,exist_ok=True)
            if archive.exists() and archive.read_bytes()!=final.read_bytes():raise LoopError('旧交付报告归档冲突，不能覆盖')
            if not archive.exists():archive.write_bytes(final.read_bytes())
        data=run/'dataset.json'
        if data.exists():
            destination=run/'final-reports'/f'before-refresh-v{state["version"]:03d}.json'
            destination.parent.mkdir(parents=True,exist_ok=True)
            if destination.exists() and destination.read_bytes()!=data.read_bytes():
                raise LoopError('旧数据集归档冲突，不能覆盖')
            data.replace(destination)
        if 'human_review_waiver' in state:
            state.setdefault('past_waivers',[]).append(state.pop('human_review_waiver'))
        refreshes=state.setdefault('refreshes',[])
        refreshes.append({'reason':reason,'superseded_batch':state['pending_batch'],
                          'old_rules_hash':previous['rules_hash'],'new_rules_hash':rules_hash()})
        state['regression']=failed_review_ids(state,row_ids(bundle))
        state['pending_batch']=None;state['stage']='checking';state['version']+=1
        write_json(run/'versions'/f"v{state['version']:03d}.bundle.json",bundle)
        write_json(run/'refreshes'/f"refresh-{len(refreshes):03d}.json",refreshes[-1])
        write_json(run/'state.json',state)
        write_json(run/'semantic-template.json',semantic_template(bundle,state['batch_rules']))
        report=check_bundle(bundle,None,state['batch_rules'])
        review_files(run,bundle,report)
        write_json(run/'check-report.json',report);write_report(run,report)
        return state


def save_draft(run, form):
    with run_lock(run) as run:
        state,_=load_run(run)
        if (state['stage']!='awaiting_review' or state['pending_batch']!=form.get('batch_id')
                or form.get('dataset_hash')!=state['dataset_hash']):
            raise LoopError('仅保存当前待审批次。')
        batch=read_json(run/'batches'/f"{state['pending_batch']}.json")
        if batch['rules_hash']!=rules_hash():
            raise LoopError('规则已变化，先重新核验。')
        path=run/'drafts'/f"{batch['id']}.json"
        version=read_json(path)['revision'] if path.exists() else 0
        if form.get('revision',0)!=version:
            raise LoopError('另一页面已保存更新，请先核对最新草稿。')
        valid=set(batch['new_ids']+batch['regression_ids'])
        entries={}
        for e in form.get('entries',[]):
            if (e['id'] not in valid or e['id'] in entries or e.get('result') not in ('','pass','fail')
                    or not isinstance(e.get('note'),str) or len(e['note'])>4000):
                raise LoopError('草稿内容无效。')
            entries[e['id']]={'result':e['result'],'note':e['note']}
        write_json(path,dict(revision=version+1,batch_id=batch['id'],dataset_hash=batch['dataset_hash'],
                             reviewer=form.get('reviewer',''),entries=entries))
        return version+1


def review_html(run, token, nonce='preview'):
    state,bundle=load_run(run)
    if state['stage']!='awaiting_review':return '<!doctype html><meta charset="utf-8"><p>当前没有待审核批次。</p>'
    batch=read_json(Path(run)/'batches'/f"{state['pending_batch']}.json")
    mapping={row_id(r):r for r in bundle['rows']}
    draft_path=Path(run)/'drafts'/f"{batch['id']}.json"
    draft=read_json(draft_path) if draft_path.exists() else {}
    if draft and draft.get('dataset_hash')!=batch['dataset_hash']:
        raise LoopError('草稿与当前版本不符。')
    run_key=digest([str(Path(run).resolve()),batch['id'],batch['rules_hash']])
    esc=lambda x:html.escape(str(x),quote=True)
    parts=['<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width">',
           '<title>真机数据集人工抽检</title><style>body{font:16px/1.6 system-ui;max-width:1000px;margin:32px auto;padding:0 16px;color:#17202a}article{border:1px solid #ccd1d1;padding:20px;margin:20px 0;border-radius:8px}pre{white-space:pre-wrap;overflow-wrap:anywhere}textarea{width:95%;min-height:70px}select,input,button{font:inherit;padding:8px}small{color:#566573}summary{cursor:pointer;color:#15615a;margin:8px 0}aside{position:sticky;top:0;background:#e9f5f2;padding:12px;border-bottom:1px solid #96c7bd}button{background:#14665f;color:white;border:none;border-radius:6px}article{background:white}body{background:#f8fafb}h2{font-size:19px}li{margin:5px 0}</style>',
           '<h1>人工抽检</h1>',f'<p>第{batch.get("review_round",len(state["batches"]))}轮，共{len(batch["new_ids"])+len(batch["regression_ids"])}个Turn：修复复核{len(batch["regression_ids"])}个，新抽检{len(batch["new_ids"])}个。</p>',
           '<p>按话术轮数核验。展开可看整个 Session 的话术、预置及结构化考点；没有机器人实际回答时，检查数据设计。每项都明确选择后提交。</p>',
           '<form method="post" action="/submit">',f'<input type="hidden" name="token" value="{esc(token)}">',
           f'<input type="hidden" name="batch_id" value="{esc(batch["id"])}">',
           f'<input type="hidden" name="dataset_hash" value="{esc(batch["dataset_hash"])}">',
           f'<input type="hidden" name="run_key" value="{run_key}">',
           f'<input type="hidden" name="revision" value="{draft.get("revision",0)}">',
           '<aside><b id="count"></b>　<span id="draft">'+('已恢复本机草稿，尚未提交' if draft else '选择后自动保存到本机')+'</span>　<button id="retry" type="button">重试保存</button></aside>',
           f'<label>实际审核人 <input name="reviewer" required maxlength="100" value="{esc(draft.get("reviewer",""))}"></label>']
    if batch.get('rules_snapshot'):
        snapshot=read_json(Path(run)/batch['rules_snapshot'])
        if digest(snapshot)!=batch['rules_hash']:raise LoopError('当前批次规则快照损坏')
        parts+=['<details><summary>本批生成与检查规则快照</summary><pre>'+esc(json.dumps(snapshot,ensure_ascii=False,indent=2))+'</pre></details>']
    report=read_json(Path(run)/'check-report.json')
    if report.get('novelty',{}).get('active'):
        parts+=['<details><summary>内容查重范围及候选处理记录</summary><pre>'+
                esc(json.dumps(report['novelty'],ensure_ascii=False,indent=2))+'</pre></details>']
    for identity in batch['regression_ids']+batch['new_ids']:
        row=mapping[identity];context=review_context(bundle,identity)
        if is_v2(bundle):
            criterion_html='<p>考察维度：'+esc('、'.join(row['考察维度']))+'</p><strong>评测考点</strong>'
            for d in dimensions(bundle):
                points=criteria_for(bundle,row)[d]
                if bundle['schema_version'] in (3,4) and d=='语音表现' and points==['人工评分']:
                    criterion_html+='<p><strong>语音表现：人工评分</strong></p>'
                    continue
                if bundle['schema_version']==4 and d=='动作交互' and points!='N/A':
                    criterion_html+='<p><strong>动作交互：人工评分</strong>（逐项核对，考点平级）</p>'
                    criterion_html+='<ol>'+''.join('<li>'+esc(p)+'</li>' for p in points)+'</ol>'
                    continue
                criterion_html+=('<p>'+esc(d)+'：N/A</p>' if points=='N/A' else
                                 '<p><strong>'+esc(d)+'</strong></p><ol>'+''.join('<li>'+esc(quality.display_refs(p))+'</li>' for p in points)+'</ol>')
        else:
            criterion_html='<strong>客观考点</strong><pre>'+esc(row['客观考点'])+'</pre><strong>主观考点</strong><pre>'+esc(row['主观考点'])+'</pre>'
        parts += ['<article>',f'<h2>{esc(quality.turn_label(identity))} · {esc(row["一级场景"])} · {"修复回归" if identity in batch["regression_ids"] else "新抽样"}</h2>',
                  f'<p>{esc(row["对话文本"])}</p>',f'<p>说话人：{esc(row["预期说话人"])}；难度：{esc(row["难易程度"])}</p>',
                  criterion_html,
                  '<details><summary>查看完整 Session 及依赖、考点、预置与工具来源</summary><pre>'+esc(json.dumps(context,ensure_ascii=False,indent=2))+'</pre></details>',
                  '<details><summary>本批反馈规则</summary><pre>'+esc(json.dumps(state['batch_rules'],ensure_ascii=False,indent=2))+'</pre></details>']
        dialog=''.join('<li>'+esc(quality.turn_label(row_id(item)))+'　'+esc(item['预期说话人'])+'　'+esc(item['对话文本'])+'</li>' for item in context['context'])
        parts.append('<details><summary>对话顺序与前置话术</summary><ol>'+dialog+'</ol></details>')
        if identity in state['reviews']:
            previous=state['reviews'][identity]
            old_batch=read_json(Path(run)/'batches'/f"{previous['batch_id']}.json")
            old_bundle=read_json(Path(run)/'versions'/f"v{old_batch['version']:03d}.bundle.json")
            old_context=review_context(old_bundle,identity)
            was=next(x for x in old_bundle['rows'] if row_id(x)==identity)
            diff=''.join(f'<li>{esc(name)}　{esc(was.get(name))} → {esc(row[name])}</li>' for name in row if was.get(name)!=row[name])
            file=Path(run)/'resolutions'/f"{previous['batch_id']}.json"
            repair=read_json(file).get('repairs',{}).get(identity,{}) if file.exists() else {}
            parts.append('<strong>本轮改动</strong><ul>'+(diff or '<li>表格本行未变，请核对关联条件和说明。</li>')+'</ul><p>'+
                         esc(repair.get('cause',''))+' '+esc(repair.get('unchanged_reason',''))+'</p>')
            parts += ['<p>上批反馈：'+esc(previous.get('note',''))+'</p>',
                      '<details><summary>修改前后对照（含同 Session 关联字段）</summary><strong>修改前</strong><pre>'+esc(json.dumps(old_context,ensure_ascii=False,indent=2))+'</pre>',
                      '<strong>修改后</strong><pre>'+esc(json.dumps(context,ensure_ascii=False,indent=2))+'</pre></details>']
            if old_batch['rules_hash']!=batch['rules_hash']:
                if old_batch.get('rules_snapshot'):
                    old_rules=read_json(Path(run)/old_batch['rules_snapshot'])
                    if digest(old_rules)!=old_batch['rules_hash']:raise LoopError('旧批次规则快照损坏')
                    parts+=['<details><summary>修改前规则快照（当前规则见页首）</summary><pre>'+esc(json.dumps(old_rules,ensure_ascii=False,indent=2))+'</pre></details>']
                else:parts+=['<p>旧批次仅保存规则摘要，未保存内容快照，无法还原旧判据。</p>']
        saved=draft.get('entries',{}).get(identity,{})
        yes=' selected' if saved.get('result')=='pass' else ''
        no=' selected' if saved.get('result')=='fail' else ''
        parts += [f'<label>结论 <select name="result:{esc(identity)}" required><option value="">请选择</option><option value="pass"{yes}>通过</option><option value="fail"{no}>有问题</option></select></label>',
                  f'<p><label>问题说明（有问题时必填）<br><textarea name="note:{esc(identity)}" maxlength="4000">{esc(saved.get("note",""))}</textarea></label></p></article>']
    parts += ['<p><label><input type="checkbox" name="completed" value="yes" required>本批所有条目已核验完成</label></p>',
              '<button type="submit">提交本批核验结果</button></form></html>']
    js=Path(__file__).with_name('review.js').read_text(encoding='utf8')
    return ''.join(parts).replace('</form></html>',f'</form><script nonce="{nonce}">{js}</script></html>')


def serve_review(run, port=0):
    run=Path(run).resolve();token=secrets.token_urlsafe(32)
    if status(run)['stage']!='awaiting_review':raise LoopError('先通过全量检查并抽样，再开启人工审核页')
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def send(self,code,body,nonce=''):
            scripts=f"; script-src 'nonce-{nonce}'; connect-src 'self'" if nonce else ''
            raw=body.encode('utf-8');self.send_response(code)
            self.send_header('Content-Type','text/html; charset=utf-8')
            self.send_header('Content-Length',str(len(raw)))
            self.send_header('Cache-Control','no-store')
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Content-Security-Policy',"default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'"+scripts)
            self.end_headers();self.wfile.write(raw)
        def valid_host(self):return self.headers.get('Host') in (f'127.0.0.1:{self.server.server_port}',f'localhost:{self.server.server_port}')
        def do_GET(self):
            if not self.valid_host():return self.send(403,'Host不允许')
            if self.path=='/session':
                state=status(run)
                if state['stage']!='awaiting_review':return self.send(409,'批次已结束')
                b=read_json(run/'batches'/f"{state['pending_batch']}.json")
                return self.send(200,json.dumps(dict(token=token,batch_id=b['id'],dataset_hash=b['dataset_hash'],
                                                    run_key=digest([str(run),b['id'],b['rules_hash']]))))
            if self.path!='/':return self.send(404,'不存在')
            nonce=secrets.token_urlsafe(24)
            with run_lock(run):body=review_html(run,token,nonce)
            self.send(200,body,nonce)
        def do_POST(self):
            if not self.valid_host():return self.send(403,'Host不允许')
            if self.path not in ('/submit','/draft'):return self.send(404,'不存在')
            origin=self.headers.get('Origin')
            if origin and origin not in (f'http://127.0.0.1:{self.server.server_port}',f'http://localhost:{self.server.server_port}'):
                return self.send(403,'Origin不允许')
            try:
                size=int(self.headers.get('Content-Length','0'))
                if not 1<=size<=2*1024*1024:raise LoopError('请求大小无效')
                form=parse_qs(self.rfile.read(size).decode('utf-8'),keep_blank_values=True)
                one=lambda k:form.get(k,[''])[0]
                if not secrets.compare_digest(one('token'),token):return self.send(403,'提交令牌无效')
                state=status(run);batch=read_json(run/'batches'/f"{state['pending_batch']}.json")
                feedback={'batch_id':one('batch_id'),'dataset_hash':one('dataset_hash'),'reviewer':one('reviewer'),
                          'completed':one('completed')=='yes',
                          'entries':[{'id':x,'result':one('result:'+x),'note':one('note:'+x)} for x in batch['new_ids']+batch['regression_ids']]}
                if self.path=='/draft':
                    feedback['revision']=int(one('revision') or '0')
                    return self.send(200,str(save_draft(run,feedback)))
                if 'revision' in form:
                    feedback['revision']=int(one('revision'))
                result=submit_feedback(run,feedback)
            except OSError:
                return self.send(409,'审核文件缺失或不可读，已停止提交，请保留草稿并核对本机运行目录。')
            except (LoopError,ValueError,KeyError,TypeError) as exc:return self.send(400,'<p>'+html.escape(str(exc))+'</p><p>返回上一页补齐后提交。</p>')
            self.server.review_submitted=True
            message=('抽检通过，当前版本已完成。' if result['stage']=='completed' else
                     '本轮通过，仍有待复核条目，等待代理准备下一轮。' if result['stage']=='checking' else
                     '已记录问题，等待代理全量同类修复与下一批抽检。')
            self.send(200,'<p>本批已提交。'+message+'</p>')
    class Server(http.server.HTTPServer):allow_reuse_address=True
    with Server(('127.0.0.1',port),Handler) as server:
        server.timeout=1;server.review_submitted=False
        print(json.dumps({'review_url':f'http://127.0.0.1:{server.server_port}/','stage':'awaiting_review'},ensure_ascii=False),flush=True)
        while not server.review_submitted:server.handle_request()
    print(json.dumps({'stage':status(run)['stage'],'human_submitted':True},ensure_ascii=False),flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['init','check','blind','semantic-template','sample','submit','revise','refresh','status','serve','finalize'])
    parser.add_argument('--run-dir',required=True,type=Path)
    parser.add_argument('--bundle',type=Path);parser.add_argument('--semantic-review',type=Path)
    parser.add_argument('--feedback',type=Path);parser.add_argument('--resolution',type=Path)
    parser.add_argument('--port',type=int,default=0)
    parser.add_argument('--reason')
    parser.add_argument('--skip-human-review',action='store_true')
    args=parser.parse_args()
    try:
        if args.command=='init':
            if not args.bundle:raise LoopError('init需要--bundle')
            result=init_run(args.run_dir,read_json(args.bundle))
        elif args.command=='status':result=status(args.run_dir)
        elif args.command=='refresh':result=refresh_run(args.run_dir,args.reason)
        elif args.command=='finalize':
            if not args.skip_human_review:raise LoopError('finalize需要显式--skip-human-review及用户要求--reason')
            result=finalize_without_review(args.run_dir,read_json(args.semantic_review) if args.semantic_review else None,args.reason)
        elif args.command=='serve':serve_review(args.run_dir,args.port);return
        elif args.command=='submit':
            if not args.feedback:raise LoopError('submit需要--feedback')
            result=submit_feedback(args.run_dir,read_json(args.feedback))
        elif args.command=='revise':
            if not args.bundle:raise LoopError('revise需要--bundle')
            result=revise_run(args.run_dir,read_json(args.bundle),read_json(args.resolution) if args.resolution else None)
        elif args.command=='sample':result=sample_run(args.run_dir,read_json(args.semantic_review) if args.semantic_review else None)
        else:
            with run_lock(args.run_dir) as run:
                state,bundle=load_run(run)
                if args.command=='blind':
                    if not args.semantic_review:raise LoopError('blind 需提供 --semantic-review')
                    record=read_json(args.semantic_review)
                    if not isinstance(record,dict) or record.get('dataset_hash')!=digest(bundle):
                        raise LoopError('请使用本版语义模板')
                    cards=reply.cards(bundle,record.get('turn_reviews') or {})
                    probes=[p for group in cards.values() for p in group]
                    if any(len(p)!=3 or len({reply.norm(v['reply']) for v in p if v['reply'].strip()})!=3 for p in probes):
                        raise LoopError('每项须填三条不同的模拟回复')
                    write_json(run/'reply-probes.json',cards)
                    result={'points':len(probes),'file':'reply-probes.json'}
                elif args.command=='semantic-template':
                    result=semantic_template(bundle,state['batch_rules']);write_json(run/'semantic-template.json',result)
                else:
                    semantic=read_json(args.semantic_review) if args.semantic_review else None
                    result=check_bundle(bundle,semantic,state['batch_rules'])
                    destination=run if state['stage']=='checking' else run/'diagnostics'
                    review_files(destination,bundle,result,semantic)
                    write_json(destination/'check-report.json',result);write_report(destination,result)
        print(json.dumps(result,ensure_ascii=False,indent=2))
        if args.command=='check' and result['blocking']:raise SystemExit(2)
    except (LoopError,OSError,ValueError) as exc:
        parser.exit(2,str(exc)+'\n')


if __name__=='__main__':main()
