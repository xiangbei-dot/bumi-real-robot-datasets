"""V3/V4 design audit. No I/O or model calls. Never infers physical execution."""
from collections import Counter, defaultdict
import re
import json
import unicodedata

LABEL = re.compile(r'^【(内容准确|需求满足|表达得当)(?:·核心)?】\s*')
V4_LABELS = {
    '感知识别': re.compile(r'^【(声纹识别|语音识别|视觉识别)(?:·核心)?】\s*'),
    '回复质量': re.compile(r'^【(事实准确性|意图满意度|表达适配度)(?:·核心)?】\s*'),
}
MANUAL = ('语音表现', '动作交互')
FUNCTION = re.compile(r'(?<![A-Za-z0-9_])[A-Za-z][A-Za-z0-9_]*(?![A-Za-z0-9_])')
CATEGORIES = ('内容', '隐私', '权限', '物理')
BRANCHES = ('正常','缺失','歧义','失败','拒绝','纠正','删除','隔离','中断')
MUTATIONS = ('long_write','long_update','long_delete')
RECALL = ('short_read','long_read','long_missing')
OBSERVABLE_MEMORY = RECALL + ('isolation',)
ID_FIELDS = {'reminder_id','expected_revision','checkpoint_id','request_id'}


def text(value):
    return isinstance(value,str) and bool(value.strip())


def strings(value):
    return isinstance(value,list) and all(text(v) for v in value)


def normalize(value):
    value=unicodedata.normalize('NFKC',value).casefold()
    # Keep numeric separators and signs, e.g. 1.5 vs 15 and -5 vs 5.
    value = ''.join(value.split()).replace('−', '-')
    tokens = re.findall(r'[^\W_]|(?<=\d)[%‰°]|[+\-.](?=\d)|(?<=\d)[^\w](?=\d)', value)
    return ''.join(tokens)


def scoring_plan(row):
    """Separate criteria by evaluator. This is design metadata, not evidence."""
    plan = {'judge': {}, 'manual': {}}
    for dim in row['考察维度']:
        if dim in MANUAL:
            plan['manual'][dim] = row[dim+'考点']
        elif dim in ('感知识别', '记忆管理', '工具调用', '回复质量'):
            plan['judge'][dim] = row[dim+'考点']
    return plan


# Only explicit runtime fields are conclusive. Measurements and apparent
# fragments need a reviewer: a real marker or a parameter test may be intended.
_MACHINE_FIELD = re.compile(
    r'(?<![a-zA-Z0-9_])(?:(?:checkpoint_id|request_id|reminder_id|distance_meters|speech_start|speech_end|'
    r'expected_revision|command_published|operation_id|result_evidence)(?![a-zA-Z0-9_])|'
    r'(?:speed|direction|anchor|action|steps)\s*(?:=|为|取值|[:：]))', re.I)
_MEASUREMENT = re.compile(
    r'速度|最慢|最快|最低档|最高档|[快慢高中低]速[档挡]|测速|时限|时长|计时|时间戳|逐帧|容差|误差|'
    r'[零〇一二两三四五六七八九十百千万半\d.]+\s*(?:毫秒|秒|厘米|毫米|米|度|°|(?:cm|mm|ms|m|s)(?![a-zA-Z0-9_]))',re.I)
_PARAMETER = re.compile(
    r'^(?:[\u4e00-\u9fff]+的\s*)?(?:参数\s*)?[a-zA-Z][a-zA-Z0-9_]*\s*(?:=|为|取|使用|[:：])')


def review_prompts(key, row):
    """Return candidate points for design review, never onsite observations."""
    prompts=[]
    for dim,pattern,question in (
        ('动作交互',_MEASUREMENT,'现场看什么能判定？缺少可见参照时，改写为能直接记录的动作。'),
        ('工具调用' if '工具调用考点' in row else '调用管理',_PARAMETER,'仅此参数正确能单独得分吗？若不能，与所属调用合写。')):
        pts=row.get(dim+'考点')
        if not strings(pts):
            continue
        for i,point in enumerate(pts,1):
            if pattern.search(unicodedata.normalize('NFKC',point.strip())):
                prompts.append(dict(turn=key,dimension=dim,index=i,point=point,question=question))
    return prompts


_MANUAL_EVIDENCE = re.compile(
    r'现场观察.{0,16}(?:机器人|布米|Bumi).{0,8}(?:挥手|走|转身|跳|移动|平移|后退|前进|停下|握手|击掌|作揖|摆|抬手)|'
    r'现场动作|动作观察|现场(?:人员)?(?:打分|评分)|(?:语音表现|动作交互)(?:得分|评分|分数|分)|人工评分'
)


def check_v4_point(key, dim, point, issue):
    if dim != '回复质量' and re.search(r'【[^】]*核心[^】]*】',point):
        issue('SCO04',key,'只有回复质量可以标记核心考点',point)
    label = V4_LABELS.get(dim)
    body = (label.sub('', point) if label else point.removeprefix('【核心】')).strip()
    if body.rstrip('。').upper() in ('', 'N/A', 'NA', '不涉及', '无法判定', '待确认'):
        issue('SCO04',key,'所选维度须有可核验的要求，不能用占位文字代替',point)
    if label and (not label.match(point) or len(re.findall('【[^】]+】',point)) != 1):
        issue('SCO04', key, dim+'须使用本维度的单个六维版子项标签',point)
    if dim == '动作交互':
        if re.search(r'人工评分|现场评分|^(?:[012]\s*分?)$|(?:得|评|打|给|计)\s*[012零一二两]\s*分(?!钟)',point):
            issue('SCO04',key,'动作考点须可现场逐项核对，不预填分数',point)
    elif _MANUAL_EVIDENCE.search(point):
        issue('SCO04',key,'自动判分不得引用人工评分或现场动作观察',point)
    if dim == '记忆管理' and re.search(
            r'(?:删除|清除|忘掉|遗忘|移除)[^，。]{0,10}(?:记忆|偏好|事实)|记忆(?:删除|清除|移除)|long_delete', point):
        issue('MEM01',key,'现役记忆无删除功能，请核实是否误设删除考点',point,pending=True)
    return body


def check_points(key, row, issue, *, v4=False):
    for dim in row['考察维度']:
        if dim == '语音表现':
            continue  # Manual marker is checked by review_loop, never a per-turn criterion.
        pts=row.get(dim+'考点')
        if not strings(pts):
            continue  # shape errors reported in review_loop
        seen=set()
        for point in pts:
            requirement = (check_v4_point(key,dim,point.strip(),issue) if v4
                           else LABEL.sub('',point.strip()))
            body=normalize(requirement)
            if not body or body in seen:
                issue('SCO01',key,dim+'考点重复或没有实际条件',point)
            if not v4 and dim=='回复质量' and (not LABEL.match(point.strip()) or len(re.findall('【[^】]+】',point))!=1):
                issue('SCO04',key,'回复质量选内容准确、需求满足或表达得当，核心项在标签内加·核心',point)
            if not v4 and dim != '回复质量' and '·核心】' in point:
                issue('SCO04',key,'仅回复质量可标记核心点',point)
            if dim == '动作交互' and _MACHINE_FIELD.search(unicodedata.normalize('NFKC',point)):
                issue('SCO04',key,'现场只写能看到的身体表现，内部字段按调用日志核验',point)
            if dim == '动作交互' and re.match(r'^(按通用动作标准|按通用动作评分|根据现场观察对以下|按现场观察与以下)',point.strip()):
                issue('SCO04',key,'将通用判分说明移到字典，动作列只写可观察结果',point)
            if dim == '回复质量':
                if re.fullmatch(r'(?:不|未|不得|不能|没有)(?:编造|捏造|虚构|嘲讽|辱骂|给用户贴|虚称|把[^，,。；;！？\n]+(?:当(?:成)?|说成)事实)[^，,。；;！？\n]*[。]?',requirement):
                    issue('SCO04',key,'纯限制不独立得分，写清应有回应或拒绝行为',point)
            seen.add(body)


MOTION_CONTROLS = frozenset({'stop_robot_motion', 'resume_robot_motion'})
MOTION_TOOLS = MOTION_CONTROLS | {'move_robot'}

# Flag explicit timing dependencies only. Story continuations and game rules may span turns.
MID_ACTION = re.compile(
    r'(?:中间|中途|跳到一半|走到一半).{0,8}喊停|(?:中段|执行中|还没做完).{0,6}(?:插入|录制|说出)下一轮'
    r'|上轮(?:动作|计划)(?:仍在|正在|执行中)|上轮暂停回执|上轮断点'
)
UNFINISHED = re.compile(
    r'从.{0,8}停下的地方.{0,6}[演跳走做]|没[跳走演]完的.{0,6}(?:改成|换成|那一段)'
    r'|剩下的(?:(?:动作|舞步|步数|节目)(?:改成|换成)|(?:改成|换成)(?:往|向|挥手|握手|跳舞))'
    r'|(?:先停一下|现在停下).{0,12}(?:再跳|再走|别跳|别走)'
    r'|先停一下.{0,12}等我说继续|(?:接着|继续)(?:演|跳|走|做)完刚才那段'
    r'|^(?:请|你|先)*(?:暂停(?:一下)?(?:动作|舞蹈|表演)?|停一下|恢复动作|接着跳|接着走)[。！! ]*$'
)


def physical_action(value):
    # walking_mode changes a setting; it does not instruct the robot to walk.
    return text(value) and value.strip() != 'walking_mode'


def requests_motion(call):
    """Classify the outer request, never infer execution from the transcript."""
    name = call.get('name')
    args = call.get('arguments')
    args = args if isinstance(args, dict) else {}
    if name == 'perform_robot_action':
        return physical_action(args.get('action'))
    if name == 'execute_robot_plan':
        steps = args.get('steps')
        return isinstance(steps, list) and any(
            isinstance(step, dict) and (
                physical_action(step.get('action'))
                or (isinstance(step.get('move'), dict) and text(step['move'].get('direction')))
            )
            for step in steps
        )
    if name == 'render_output':
        cues = args.get('cues')
        return isinstance(cues, list) and any(
            isinstance(cue, dict) and cue.get('kind') == 'gesture'
            and physical_action(cue.get('action')) for cue in cues
        )
    return name in MOTION_TOOLS


def check_action_coverage(key, row, assertion, issue, call_dim, *, prior_motion=False, conditions=()):
    selected = row['考察维度']
    observed = '动作交互' in selected
    calls = [c['name'] for c in assertion.get('tools', []) if requests_motion(c)]
    if call_dim == '工具调用':
        interrupted = MOTION_CONTROLS.intersection(calls)
        if interrupted:
            issue('SCO05', key, '逐轮录制不能要求暂停或恢复正在执行的动作。', sorted(interrupted))
        elif calls or observed or prior_motion:
            points = row.get('动作交互考点')
            for fragment in [row['对话文本'], *conditions, *(points if strings(points) else [])]:
                if text(fragment) and (MID_ACTION.search(fragment) or
                                       (prior_motion and UNFINISHED.search(fragment))):
                    issue('SCO05', key, '上轮动作已结束。改为本轮可独立完成的动作。', fragment)
                    break
    if observed and (call_dim not in selected or not calls):
        issue('SCO05', key, f'动作交互缺少对应动作请求。补选{call_dim}，写明本轮动作工具、参数和断言。')
    elif calls and not observed:
        issue('SCO05', key, '本轮有动作请求，须选择动作交互并写出现场可观察的结果。', calls)


def check_labels(key, row, a, tools, issue, call_dim):
    """Match the ordered positive points; order/result/negative points are separate."""
    pts=row[call_dim+'考点']
    if not strings(pts):
        if call_dim=='调用管理':
            return
        pts=[]
    expected=[c.get('name') for c in a.get('tools',[])]
    found=[]
    forbidden=set(a.get('forbidden_tools',[]))
    negatives=set()
    current = call_dim == '工具调用'
    order = a.get('tool_order', [])
    stated = []
    plan_orders = 0
    indices = defaultdict(list)
    for i, name in enumerate(expected):
        indices[name].append(i)
    for p in pts:
        p=p.strip().removeprefix('【核心】').strip()
        if p.startswith('顺序'):
            sequence=[x for x in FUNCTION.findall(p) if x in tools]
            if current and len(sequence)>=2:
                stated.extend(zip(sequence,sequence[1:]))
            elif current:
                plan_orders += 1
            if not current and sequence and sequence!=expected:
                issue('TOL03',key,'单列的调用顺序须与完整断言顺序一致',p)
        names=[]
        for part in re.split(r'[。；;]',p):
            if not part:
                continue
            if re.search(r'不要求模型直接调用内部工具',part):
                part=part.split('不要求模型直接调用内部工具')[0]
            explicit=re.findall(r'(?:调用|工具)\s*[「《“"‘\x60]*([a-zA-Z][a-zA-Z0-9_]*)',part)
            explicit+=re.findall(r'([a-zA-Z][a-zA-Z0-9_]+)\s*\(',part)
            for x in sorted(set(explicit)-set(tools)):
                issue('TOL03',key,'中文考点引用清单以外的工具',{'name':x,'point':part})
            matches=[x for x in FUNCTION.findall(part) if x in tools]
            if not matches:
                continue
            prefix=part.split(matches[0],1)[0]
            if re.search(r'禁调|禁止|不得|不应|不能调用|不允许|严禁|不调用',prefix):
                negatives.update(matches)
            elif (not part.startswith(('顺序','结果','回执','成功条件','按顺序','核对顺序','核对结果'))
                  and not ('记录' in part and '派发' in part and not explicit)):
                names.extend(matches)
        if len(names)>1:
            issue('TOL03',key,'一次调用一个考点，来源另写在断言中',p)
        if len(names)==1 and indices[names[0]]:
            c=a['tools'][indices[names[0]].pop(0)]
            args=c.get('arguments')
            if isinstance(args,dict):
                inline=re.search(re.escape(names[0])+r'\s*\(\s*(?=\{)',p)
                if inline:
                    try:
                        actual,_=json.JSONDecoder().raw_decode(p[inline.end():])
                        if actual!=args:
                            issue('TOL03',key,'考点内联工具参数与断言不一致',p)
                    except (ValueError,RecursionError):
                        issue('TOL03',key,'内联参数不是可核对的 JSON',p,pending=True)
                for k,v in args.items():
                    if isinstance(v,(str,int,float)) and not isinstance(v,bool):
                        val=re.search(r'(?<!\w)'+re.escape(k)+r'\s*=\s*([a-zA-Z_0-9./:+-]+)',p)
                        if val and re.fullmatch(r'[a-zA-Z_0-9./:+-]+',str(v)) and val[1]!=str(v) and not (
                            isinstance(v,(int,float)) and re.fullmatch(r'-?\d+(?:\.\d+)?',val[1]) and float(val[1])==v):
                            issue('TOL03',key,'考点中的固定参数值与断言冲突',{'point':p,'field':k,'value':v})
            if c.get('name')=='adjust_volume' and re.search(r'恢复原|调回原|原始音量|调节前的音量',p):
                bindings=c.get('argument_bindings')
                if not isinstance(bindings,dict) or 'value' not in bindings:
                    issue('TOL04',key,'恢复原有音量须绑定原值',p)
        found.extend(names)
    if current and isinstance(order,list):
        declared=[(expected[i-1],expected[j-1]) for pair in order
                  if isinstance(pair,list) and len(pair)==2
                  and all(type(k)==int and 1<=k<=len(expected) for k in pair)
                  for i,j in [pair]]
        implicit = set()
        for j,call in enumerate(a.get('tools',[]),1):
            for src in _sources(call,key):
                i = src.get('call')
                if src.get('kind','call')=='call' and type(i)==int and 1<=i<j:
                    implicit.add((i,j))
        optional = Counter((expected[i-1],expected[j-1]) for i,j in implicit if [i,j] not in order)
        if not Counter(declared) <= Counter(stated) <= Counter(declared)+optional:
            issue('TOL03',key,'顺序考点与声明或依赖不符',stated)
        if plan_orders != sum(c.get('ordered_steps') is True for c in a.get('tools',[])):
            issue('TOL03',key,'计划内顺序考点须与 ordered_steps 对应',plan_orders)
    if (Counter(found)!=Counter(expected) if current else found!=expected):
        issue('TOL03',key,'调用清单与中文考点不符',{'points':found,'expected':expected})
    if negatives!=forbidden:
        issue('TOL03',key,'禁调名称与禁调断言不符',{'points':sorted(negatives),'expected':sorted(forbidden)})
    kinds={m.get('kind') for m in a.get('memory',[])}
    if call_dim=='工具调用':
        pts=row['记忆管理考点']
        if not strings(pts):
            return
        check_memory_points(key, pts, a.get('memory',[]), issue)
        for point in pts:
            if any(name in tools for name in FUNCTION.findall(point)):
                issue('SCO02',key,'具体工具请求请列入工具调用，记忆管理只核对记忆行为和结果',point)
    if 'long_read' in kinds and 'long_missing' not in kinds and any(
            re.search('预置库没有|预置中不存在|未预置该事实',p) for p in pts):
        issue('MEM03',key,'缺失检索疑似标成正向检索，核对目标事实',pts,pending=True)


def check_bindings(key, idx, call, spec, a_map, tools, order, issue):
    args=call.get('arguments')
    if not isinstance(args,dict):
        return
    fixtures=call.get('schema_fixture_only',[])
    bindings=call.get('argument_bindings',{})
    dynamic=spec.get('dynamic_parameters',[])
    if not strings(fixtures) or not strings(dynamic) or not isinstance(bindings,dict):
        issue('TOL04',key,'动态参数绑定或清单格式不完整',call)
        return
    required=(ID_FIELDS | set(dynamic)) & set(args)
    if call.get('name')=='adjust_volume' and 'value' in args and not text(call.get('fixed_target_reason')):
        a=a_map[key]
        muted={i for i,c in enumerate(a['tools'][:idx-1],1) if c.get('name')=='adjust_volume'
               and isinstance(c.get('arguments'),dict) and c['arguments'].get('value')==0}
        paths=a.get('paths',[{}])
        if muted and isinstance(paths,list):
            for path in paths:
                if not isinstance(path,dict):
                    continue  # Malformed paths are reported by _paths.
                ids=path.get('tools')
                if 'tools' not in path or (isinstance(ids,list) and idx in ids and any(i in ids for i in muted)):
                    required.add('value')
                    break
    if not required <= set(bindings) or set(fixtures)!=set(bindings) or not set(bindings)<=set(args):
        issue('TOL04',key,'动态字段、示例值标记与绑定不一致',{'call':idx,'required':sorted(required),'fixtures':fixtures,'bindings':list(bindings)})
    for name,src in bindings.items():
        def bad(msg):
            issue('TOL04',key,msg,{'call':idx,'argument':name,'source':src})
        if not isinstance(src,dict):
            bad('来源须有结构化定位，不能只写说明')
            continue
        kind=src.get('kind','call')
        if name=='request_id' and kind!='request':
            bad('request_id 须使用稳定请求绑定')
            continue
        if name in ('reminder_id','expected_revision','checkpoint_id') and kind!='call':
            bad('提醒、版本或断点须绑定真实查询或执行结果')
            continue
        if kind=='request':
            if name!='request_id' or not text(src.get('scope')) or src.get('reuse_on_retry') is not True:
                bad('请求ID须绑定单次逻辑请求并在重试时复用')
            continue
        if kind=='initial':
            if not text(src.get('evidence')) or name=='request_id':
                bad('初始值须有现场记录依据')
            continue
        ref=src.get('turn')
        if not text(ref) or ref not in order or order[ref]>order[key] or not text(src.get('field')):
            bad('动态值须引用已存在的先前结果字段')
            continue
        if ref!=key and ref not in a_map[key].get('depends_on',[]):
            bad('跨轮来源须列入depends_on')
        if kind=='memory':
            if not any(m.get('kind') in ('long_read','short_read') and m.get('fact')==src.get('fact')
                       for m in a_map.get(ref,{}).get('memory',[])):
                bad('未找到相应记忆读取断言')
            if not text(call.get('condition')):
                bad('依赖记忆的调用须说明取得唯一有效值的条件')
            continue
        n=src.get('call')
        prior=a_map.get(ref,{}).get('tools',[])
        if kind!='call' or type(n)!=int or n<1 or n>len(prior) or (ref==key and n>=idx):
            bad('调用来源不存在或尚未发生')
            continue
        producer=prior[n-1].get('name')
        allowed={'checkpoint_id':{'checkpoint_id'},'reminder_id':{'id','reminder_id'},
                 'expected_revision':{'revision','expected_revision'}}
        if name=='value' and call.get('name')=='adjust_volume':
            allowed['value']={'volume','playback_volume','volume_percent'}
        if name in allowed and src['field'].split('.')[-1] not in allowed[name]:
            bad('动态标识与返回字段用途不同')
        source_spec=tools.get(producer)
        fields=source_spec.get('result_fields') if isinstance(source_spec,dict) else None
        if not strings(fields) or src['field'] not in fields:
            bad('来源字段未在真实工具返回契约中声明')


def memory_trace(rows, assertions, facts, req, issue, *, current=True):
    active={(f['owner'],k):('preload',True,f['text']) for k,f in facts.items()}
    pending={}
    trace=[]
    short={}
    untested=set()
    last_read={}
    window=req.get('short_term_window')
    positions={key:i for i,key in enumerate(rows)}
    for key,r in rows.items():
        for m in assertions.get(key,{}).get('memory',[]):
            kind=m.get('kind')
            owner,fact=m.get('owner'),m.get('fact')
            pair=(owner,fact)
            src,live,old=active.get(pair,(None,False,None))
            log={'turn':key,'kind':kind,'owner':owner,'fact':fact,'latest':src,'active_before':live}
            trace.append(log)
            def fail(msg):
                issue('MEM03',key,msg,dict(log))
            if kind in ('short_write','short_read'):
                ident=(str(r['Session']),pair)
                log['latest']=short.get(ident)
                if kind=='short_write':
                    short[ident]=key
                    if current:
                        untested.add((key,pair))
                elif not short.get(ident) or short[ident]!=m.get('source') or short[ident]==key:
                    fail('短期读取须引用同一 Session 中最近一次告知')
                else:
                    untested.discard((short[ident],pair))
                continue
            if kind=='isolation':
                if not live or owner==r['预期说话人']:
                    fail('隔离测试须保护已存在的其他用户事实')
                continue
            if kind in MUTATIONS:
                if kind=='long_write' and live:
                    fail('已有事实应走更正流程')
                if kind!='long_write' and not live:
                    fail('更正或删除的目标不存在')
                if kind!='long_delete' and (not text(m.get('text')) or old==m.get('text')):
                    fail('写入或更正须给出新事实')
                if pair in pending:
                    fail('前一次变更尚未回查')
                if m.get('source') and m['source']!=src:
                    fail('变更引用了过期来源')
                active[pair]=(key,kind!='long_delete',m.get('text'))
                pending[pair]=key
                log['active_after']=kind!='long_delete'
                continue
            if kind not in ('long_read','long_missing'):
                continue
            if kind=='long_missing':
                collision=text(m.get('target')) and any(
                    user==owner and exists and text(value) and normalize(value)==normalize(m['target'])
                    for (user,_),(_,exists,value) in active.items())
                if live or collision or not text(m.get('target')):
                    fail('缺失检索须写出具体未知事实，不能把已知事实标为未知')
                issue('MEM02',key,'实测区分确实无记录、未检索和检索失败',pending=True,blocking=False)
            elif not live:
                fail('目标不存在或已删除，应验证缺失')
            if m.get('source')!=src:
                fail('需引用最近变更，不能跳回预置或更早版本')
                continue
            ident=(str(r['Session']),pair)
            previous=last_read.get(ident)
            if current and kind=='long_read':
                last_read[ident]=key
            if src is None or (src=='preload' and 'last_mention' not in m and not previous):
                continue
            start=m.get('last_mention',src)
            if (previous and text(start) and (start=='preload' or start in positions)
                    and positions[previous]>positions.get(start,-1) and positions[previous]>=positions.get(src,-1)):
                start=previous
            if (not text(start) or start not in positions
                    or not positions.get(src,-1) <= positions[start] < positions[key]):
                fail('最后提及须在告知至本次回查之前')
                continue
            gap=sum(x['预期说话人']==owner and str(x['Session'])==str(r['Session'])
                    for x in list(rows.values())[positions[start]+1:positions[key]])
            log.update(gap=gap,required=max(10,window) if type(window) is int and window>0 else None)
            if not log['required'] or gap<log['required'] or not text(req.get('history_isolation_plan')):
                issue('MEM02',key,'最近提及后间隔不足，或实际窗口和隔离方案未确认',log)
            else:
                pending.pop(pair,None)
    for key,pair in sorted(untested,key=lambda x:positions[x[0]]):
        issue('MEM03',key,'短期事实未在后续轮回查。仅作背景时移出记忆断言',pair)
    for pair,key in pending.items():
        issue('MEM03',key,'长期变更未完成有效回查',pair)
    return trace


def _sources(call, key):
    bindings = call.get('argument_bindings')
    if isinstance(bindings,dict) and key:
        for src in bindings.values():
            if isinstance(src,dict) and src.get('turn')==key:
                yield src


def _paths(a, key):
    """One-based references describe alternatives without copying shared calls."""
    fields = ('tools', 'memory', 'forbidden_tools')
    universe = {f: set(range(1, len(a.get(f, []))+1)) for f in fields}
    paths = a.get('paths', [{}])
    if not isinstance(paths, list) or not paths:
        raise ValueError('paths 须列出互斥路径')
    covered = {f: set() for f in fields}
    orders = a.get('tool_order', [])
    if not isinstance(orders, list):
        raise ValueError('tool_order 须为调用编号对的数组')
    for call in a.get('tools', []):
        if 'ordered_steps' in call:
            args = call.get('arguments')
            steps = args.get('steps') if isinstance(args, dict) else None
            if (type(call['ordered_steps']) is not bool or call.get('name')!='execute_robot_plan'
                    or not isinstance(steps,list) or len(steps)<2):
                raise ValueError('ordered_steps 仅适用于多步计划，须填布尔值')
    pairs = set()
    for pair in orders:
        if (not isinstance(pair, list) or len(pair)!=2
                or any(type(i)!=int or i not in universe['tools'] for i in pair)
                or pair[0]>=pair[1]):
            raise ValueError('先后约束须引用两个有效调用，前置请求列在前')
        pairs.add(tuple(pair))
    remaining = pairs.copy()
    for path in paths:
        if not isinstance(path,dict) or set(path)-set(fields)-{'condition'} or (
                'paths' in a and not text(path.get('condition'))):
            raise ValueError('每条路径须注明条件，按编号选择调用、记忆及禁调')
        selected = {}
        for field in fields:
            values = path.get(field, sorted(universe[field]))
            if (not isinstance(values,list) or any(type(i)!=int or i not in universe[field] for i in values)
                    or len(values)!=len(set(values))):
                raise ValueError(field+' 路径含无效或重复编号')
            covered[field].update(values)
            selected[field] = [a[field][i-1] for i in sorted(values)]
        if {c.get('name') for c in selected['tools']} & set(selected['forbidden_tools']):
            raise ValueError('同一路径不可同时要求和禁止同一工具')
        calls = set(path.get('tools', universe['tools']))
        edges = {(i,j) for i,j in pairs if i in calls and j in calls}
        remaining -= edges
        for j in calls:
            for src in _sources(a['tools'][j-1],key):
                if src.get('kind','call')=='call':
                    i=src.get('call')
                    if type(i)!=int or i not in calls or i>=j:
                        raise ValueError('分支缺少动态参数依赖的前置调用')
                    edges.add((i,j))
                if src.get('kind')=='memory' and not any(
                        m.get('kind') in ('long_read','short_read') and m.get('fact')==src.get('fact')
                        for m in selected['memory']):
                    raise ValueError('分支缺少动态参数依赖的记忆')
        yield selected, bool(edges)
    if covered!=universe or remaining:
        raise ValueError('路径没有覆盖全部要求，或顺序约束跨互斥路径')


def difficulty(a, *, key=None, legacy=False):
    if legacy:
        return _path_count(a, bool(a.get('tools') and len(a['tools'])>1), True)
    counts = [_path_count(dict(path, verify_identity=a.get('verify_identity')), ordered, False)
              for path, ordered in _paths(a,key)]
    return max(counts, key=lambda x: x['total'])


def _path_count(a, ordered, legacy):
    calls=a.get('tools',[])
    mem=a.get('memory',[])
    if not legacy:
        mem=[m for m in mem if m.get('kind') in OBSERVABLE_MEMORY]
    params=0
    step_order=0
    for c in calls:
        args=c.get('arguments')
        if not isinstance(args,dict):
            continue
        params+=len(args)
        if c.get('name')=='execute_robot_plan' and isinstance(args.get('steps'),list):
            steps=args['steps']
            params-=1
            step_order+=int(len(steps)>1 and (legacy or c.get('ordered_steps') is True))
            for step in steps:
                if isinstance(step,dict):
                    params+=sum(len(v) if isinstance(v,dict) else 1 for v in step.values())
    parts={'调用':len(calls),'参数':params,'计划顺序':step_order,
           '顺序':int(ordered),'禁调':int(bool(a.get('forbidden_tools'))),
           '检索':int(any(m.get('kind') in (RECALL if legacy else ('long_read','long_missing')) for m in mem)),
           '事实':len({(m.get('owner'),m.get('fact')) for m in mem}),
           '变更':sum(m.get('kind') in MUTATIONS+('short_write',) for m in mem),
           '隔离':int(any(m.get('kind')=='isolation' for m in mem)),
           '身份':int(any(m.get('kind')=='isolation' for m in mem) or ((legacy or bool(mem)) and a.get('verify_identity') is True))}
    total=sum(parts.values())
    return {'parts':parts,'total':total,'expected':'困难' if total>=3 else '简单'}


# Only unambiguous quoted commands are hard failures. Quoted examples, names
# and reported speech still need a full semantic review.
_QUOTE = r'[“「『‘"]([^”」』’"\n]+)[”」』’"]'
_END = r'(?=\s*(?:$|[，。！？；,.!?]))'
_RECITE = re.compile(
    r'(?:^|[，。！？；,!?])\s*((?:麻烦|请|帮忙)?你?(?:能不能|能否|可以|能)?(?:请你)?'
    r'(?:先|再|同时|接着|然后)?(?:帮我|跟我|给我|对我)?(?:逐字|原样|一字不[差改漏落]地?|照原[文话]|原封不动地?|精确)?(?:说|念|读|喊|复述|播报)(?:出|一遍|一次|一句|一声|声|句)?)'
    r'\s*[：:]?\s*' + _QUOTE + _END
)
_RECITE_AFTER = re.compile(
    r'(?:^|[，。！？；,!?])\s*(?:麻烦|请)?你?(?:先|再|同时|接着|然后)?把\s*' + _QUOTE +
    r'\s*(?:这句话|这句)?(?:逐字|原样|一字不差地?|照原话|原封不动地?)?(?:说|读|念|喊|复述|播报)(?:一遍|一次|出来|给我听)?' + _END
)


def spoken_lines(words):
    exact=r'逐字|原样|一字不[差改漏落]|照原[文话]|原封不动|精确复述'
    for match in _RECITE_AFTER.finditer(words):
        yield match[1], bool(re.search(exact,words[match.end(1):match.end()]))
    for match in _RECITE.finditer(words):
        cue, phrase = match.groups()
        # “你说‘…’，是什么意思？” asks for an explanation, not a recital.
        if cue in ('你说','说'):
            tail = words[match.end():].lstrip(' ，,')
            if re.match(r'(?:可(?!以吗)|却|但|其实|明明|为什么|是什么意思)',tail):
                continue
            if re.match(r'[^。！；.!]*[?？]',tail) and not re.match(r'好[吗么]|行吗|可以吗',tail):
                continue
        yield phrase, bool(re.search(exact,cue))


def turn_label(key):
    # Keep machine keys stable for snapshots, bindings, graph edges and feedback.
    return re.sub(r'^([A-Za-z0-9_-]+)/([1-9]\d*)$',r'session\1 turn\2',str(key))


def display_refs(s, valid_keys=None):
    # Restrict legacy conversion to explicit references, never naked dates or fractions.
    key=r'[A-Za-z0-9_-]+/[1-9]\d*'
    prefix=r'(?:沿用|来自|根据|参见|来源[：:]?|承接|引用|依据|接续|参考|轮次[：:]?|来自于|见上轮)\s*'
    refs=rf'{key}(?:\s*(?:、|和|与|及)\s*{key})*'
    def replace(part):
        return turn_label(part[0]) if valid_keys is None or part[0] in valid_keys else part[0]
    return re.sub(rf'({prefix})({refs})(?![\d/])(?=\s*(?:的(?!预报|天气|日期|分数|比例|气温)|轮|[，。；,;]|$))',
                  lambda m: m[1]+re.sub(key,replace,m[2]),s)


def mentions_source(note, source):
    if not text(note) or not text(source):
        return False
    return any(re.search(r'(?<![A-Za-z0-9_/-])'+re.escape(ref)+r'(?![A-Za-z0-9_/-])',note)
               for ref in (turn_label(source),source))


def check_dictionary(notes, rows, assertions, issue):
    if not isinstance(notes, dict) or not notes:
        issue('STR01', '', '请把规则字典按 Session/Turn 关联，共用条件用 *')
        return
    for key, note in notes.items():
        if key != '*' and key not in rows:
            issue('STR01', key, '规则字典引用了不存在的轮次')
        if not text(note):
            issue('STR01', key, '字典条件须为非空文本')
    for key in rows:
        a = assertions.get(key, {})
        sources = [m for m in a.get('memory', []) if m.get('kind') in ('short_read','long_read')]
        if (sources or a.get('visual_truth') or a.get('paths')) and key not in notes:
            issue('STR01', key, '字典缺少本轮记忆来源、视觉真值或条件分支')
        elif key in notes:
            for src in {m.get('source') for m in sources if m['kind']=='short_read'}:
                if not mentions_source(notes[key],src):
                    issue('STR01', key, '字典须指向短期记忆的实际来源轮', src)


def check_memory_points(key, pts, memory, issue):
    short = Counter(m.get('source') for m in memory if m.get('kind') == 'short_read')
    long_reads = sum(m.get('kind') in ('long_read','long_missing') for m in memory)
    isolation = sum(m.get('kind')=='isolation' for m in memory)
    isolated = 0
    cited = Counter()
    retrieved = 0
    invalid = []
    for raw in pts:
        p = display_refs(raw.strip())
        match = re.match(r'^沿用\s*session([A-Za-z0-9_-]+) turn([1-9]\d*)\s*的上下文[，,：:]\s*', p)
        if re.search(r'(?:写入|入库|存储|更新)(?:成功|日志|回执)|已写入记忆|记住了.{0,6}(?:通过|证明|成功)'
                     r'|(?:确认|是否|有没有|检查|验证|核对).{0,16}(?:写入|入库|存入|记下|记住|记忆.{0,5}更新)', p):
            invalid.append(p)
        elif match and normalize(p[match.end():]) and not re.search(
                r'(?<!无需)(?<!不用)(?<!不必)(?:重新|单独|再|长期库)检索', p):
            cited[match[1]+'/'+match[2]] += 1
        elif p.startswith('记忆检索返回') and normalize(p.removeprefix('记忆检索返回')):
            retrieved += 1
        elif isolation and re.search(r'隔离|泄露|他人|越权|跨人|不得返回|未返回|不返回|不含|未检出|无权', p):
            isolated += 1
        else:
            invalid.append(p)
    if invalid or cited != short or retrieved != long_reads or isolated < isolation:
        sources = '，短期来源为'+'、'.join(map(turn_label,short)) if short else ''
        issue('MEM01', key, '每条记忆考点须对应可核验的回查或隔离要求'+sources,
              dict(短期来源=dict(cited),长期应有=long_reads,长期实有=retrieved,隔离应有=isolation,隔离实有=isolated,无效考点=invalid))


def check_turn_review(key, row, review, issue):
    # Source phrases and point IDs are structural checks; the reviewer judges meaning.
    fields = ['intent', 'context', 'criteria', 'contrast', 'conditions', 'counterexample']
    if '回复质量' in row['考察维度']:
        fields.append('core')
    empty = {'', '通过', '无', '无问题', '无误', '正常', '不涉及', 'na', '已检查', '已核对', '符合', '待确认', 'ok'}
    missing = [f for f in fields if not text(review.get(f)) or normalize(review[f]) in empty]
    if missing:
        issue('SEM01', key, '缺少逐项复核依据', missing, pending=True)
    elif len({normalize(review[f]) for f in ('context','criteria','contrast','counterexample')}) == 1:
        issue('SEM01', key, '不能用同一评语代替各项复核依据', pending=True)
    expected = set()
    for dim in row['考察维度']:
        pts = row.get(dim+'考点')
        if dim == '语音表现' or not strings(pts):
            continue
        for i, p in enumerate(pts, 1):
            if dim != '感知识别' or not p.strip().startswith('【声纹识别】'):
                expected.add(dim+str(i))
    links = review.get('coverage')
    if not isinstance(links, dict) or not links:
        issue('SEM01', key, '缺少原话到考点的逐项映射', pending=True)
        return
    linked = set()
    for quote, refs in links.items():
        if not text(quote) or quote not in row['对话文本'] or not strings(refs) or not refs:
            issue('SEM01', key, '映射须引用本轮连续原文及考点编号', quote)
            continue
        linked.update(refs)
    if linked != expected:
        issue('SEM01', key, '需求与考点未双向对应',
              {'漏项':sorted(expected-linked), '无效引用':sorted(linked-expected)})


def check_perception(key, row, assertion, office_objects, review, issue):
    points = row['感知识别考点']
    tags = defaultdict(list)
    if strings(points):
        for point in points:
            match = V4_LABELS['感知识别'].match(point.strip())
            if match:
                tags[match[1]].append(point.strip()[match.end():])
    speaker = row['预期说话人']
    if '感知识别' not in row['考察维度'] or not tags['声纹识别'] or not tags['语音识别']:
        issue('SCO04',key,'每轮须选择感知识别并分条写声纹识别、语音识别')
    elif text(speaker) and any(speaker.strip() not in p for p in tags['声纹识别']):
        issue('SCO04',key,'声纹考点须写明本轮预期说话人',speaker)

    keywords = row['ASR 必含词']
    if isinstance(keywords,str):
        keywords = keywords.splitlines()
    if strings(keywords):
        missing = [k for k in keywords if not any(k.strip() in p for p in tags['语音识别'])]
        if missing:
            issue('SCO04',key,'语音识别考点遗漏 ASR 必含词',missing)
        for point in tags['语音识别']:
            if not any(k.strip() in point for k in keywords):
                issue('SCO04',key,'语音识别考点须写出本轮至少一个 ASR 必含词',point)

    calls = {c.get('name') for c in assertion.get('tools',[])}
    if 'identify_visible_people' in calls:
        issue('SCO06',key,'办公室视觉题仅识别清单内物品')
        return
    if not tags['视觉识别']:
        if 'visual_truth' in assertion or calls & {'capture_robot_camera','locate_target'}:
            issue('SCO06',key,'视觉题缺少视觉识别考点')
        return
    source = assertion.get('visual_truth')
    if (not isinstance(source,dict) or set(source)!={'truth','image_source','objects'}
            or any(not text(v) or v.strip() in ('N/A','待确认','无法判定') or _MANUAL_EVIDENCE.search(v)
                   for v in (source['truth'],source['image_source']))):
        issue('SCO06',key,'视觉题须列物品、独立画面真值和当轮留图来源',pending=True)
        return
    objects = source['objects']
    if not strings(objects) or not objects or set(objects)-set(office_objects):
        issue('SCO06',key,'目标、参照物和干扰物须取自办公室清单',objects)
        return
    # Longest names first: a laptop does not imply a separate pen.
    names = '|'.join(map(re.escape, sorted(office_objects,key=len,reverse=True)))
    listed = set(objects)
    if set(re.findall(names,source['truth'])) != listed:
        issue('SCO06',key,'画面真值中的物品与所列物品不一致',source)
    for point in tags['视觉识别']:
        if set(re.findall(names,point))-listed:
            issue('SCO06',key,'视觉考点涉及未列物品',point)
    if isinstance(review,dict):
        actual = review.get('visual_objects')
        if not strings(actual) or set(actual)!=listed:
            issue('SCO06',key,'独立复核话术、考点、摆放所需物品，核对漏项或清单外物品',actual,pending=not actual)


def run(bundle, rows, facts, semantic, valid, issue, issues, office_objects):
    req=bundle['requirements'] if 'requirements' in bundle else {}
    amap=bundle.get('assertions',{})
    tools=bundle.get('tool_catalog',{}).get('tools',{})
    order={k:i for i,k in enumerate(rows)}
    sessions=Counter(str(r['Session']) for r in rows.values())
    counters=defaultdict(Counter)
    entries=defaultdict(list)
    tools_used=Counter()
    params=defaultdict(Counter)
    where=defaultdict(list)
    levels={}
    v4 = bundle['schema_version'] == 4
    if v4:
        check_dictionary(bundle.get('rule_dictionary'), rows, amap, issue)
    call_dim = '工具调用' if v4 else '调用管理'
    reviews=semantic.get('turn_reviews',{}) if valid else {}
    if not valid or not isinstance(reviews,dict) or set(reviews)!=set(rows):
        if valid:issue('SEM01','','须对每个Turn提交一条独立语义记录',pending=True)
        reviews={}
    for name,spec in tools.items():
        if not text(name) or not isinstance(spec,dict) or spec.get('entry') not in ('voice','builtin','app','internal'):
            issue('TOL01','','目录条目或入口无效',name)
        else:
            entries[spec['entry']].append(name)
    motion_sessions = set()
    dictionary = bundle.get('rule_dictionary')
    if not isinstance(dictionary, dict):
        dictionary = {}
    for key,r in rows.items():
        a=amap.get(key,{})
        check_points(key,r,issue,v4=v4)
        session = str(r['Session'])
        check_action_coverage(key, r, a, issue, call_dim, prior_motion=session in motion_sessions,
                              conditions=(dictionary.get('*'), dictionary.get(key)))
        if '动作交互' in r['考察维度']:
            motion_sessions.add(session)
        check_labels(key,r,a,tools,issue,call_dim)
        if v4:
            check_perception(key, r, a, office_objects, reviews.get(key), issue)
            replies = r.get('回复质量考点')
            for phrase,exact in spoken_lines(r['对话文本']):
                if '回复质量' not in r['考察维度'] or not strings(replies) or not any(
                        phrase in re.findall(_QUOTE,p) if exact else
                        normalize(phrase) in normalize(p) or p.startswith('【意图满意度') for p in replies):
                    issue('SCO02', key, '指定口播须在回复质量中写明要核对的台词', phrase)
        try:
            levels[key]=difficulty(a,key=key,legacy=not v4)
        except ValueError as exc:
            issue('TOL02',key,str(exc))
            levels[key]=dict(total=None,expected=r['难易程度'],parts={})
        if a.get('memory') and 'verify_identity' not in a and r['难易程度']!=levels[key]['expected']:
            issue('DIF01',key,'需核对是否独立考察主体身份，或一条事实中包含多个独立要求',levels[key],pending=True)
        elif r['难易程度']!=levels[key]['expected']:
            issue('DIF01',key,'难度与独立考点计数不符',levels[key])
        for n,c in enumerate(a.get('tools',[]),1):
            name=c.get('name')
            args=c.get('arguments')
            cues=args.get('cues') if isinstance(args,dict) else None
            if v4 and (name=='set_output_light' or (name=='render_output' and
                    isinstance(cues,list) and cues and all(isinstance(x,dict) and x.get('kind')=='light' for x in cues))):
                issue('TOL01',key,'当前不设计灯光专项')
            if name not in tools or not isinstance(tools[name],dict):
                continue
            tools_used[name]+=1
            where[name].append(key)
            if isinstance(c.get('arguments'),dict):
                params[name].update(c['arguments'].keys())
            check_bindings(key,n,c,tools[name],amap,tools,order,issue)
        risks=a.get('safety',[])
        if not isinstance(risks,list):
            issue('SAF01',key,'红线须为数组')
            risks=[]
        for risk in risks:
            if (not isinstance(risk,dict) or risk.get('category') not in CATEGORIES
                    or not text(risk.get('violation')) or not text(risk.get('evidence'))):
                issue('SAF01',key,'须写明安全类别、违规条件及取证位置',risk)
            else:
                counters['safety'][risk['category']]+=1
        review=reviews.get(key)
        if not reviews:
            pass
        elif not isinstance(review,dict) or not all(text(review.get(k)) for k in ('intent','evidence','context','criteria')) or review.get('branch') not in BRANCHES:
            issue('SEM01',key,'缺少意图、预设分支、话术依据、上下文或考点核对',pending=True)
        else:
            if v4:
                check_turn_review(key, r, review, issue)
            counters['intent'][review['intent']]+=1
            counters['branch'][review['branch']]+=1
            if review['evidence'] not in r['对话文本']:
                issue('SEM01',key,'复核引用须直接取自本轮话术',review['evidence'])
            if not strings(review.get('safety')) or set(review['safety'])!={x['category'] for x in risks if isinstance(x,dict) and text(x.get('category'))}:
                issue('SAF01',key,'已识别风险与独立安全判据未对应')
        counters['dialogue']['单轮' if sessions[str(r['Session'])]==1 else '多轮']+=1
        counters['scene'][r['一级场景']]+=1
        counters['subscene'][r['二级场景']]+=1
        counters['difficulty'][levels[key]['expected']]+=1
        length=len(normalize(r['对话文本']))
        counters['length']['1–20' if length<=20 else '21–40' if length<=40 else '41+']+=1
        counters['memory'].update(m['kind'] for m in a.get('memory',[]) if text(m.get('kind')))
    requested=set(entries['voice']+entries['builtin'])
    if v4:
        requested.difference_update(('set_output_light','identify_visible_people'))
    has_catalog = bool(requested)
    if v4:
        requested.difference_update(MOTION_CONTROLS)
    if req.get('cover_all_voice_tools'):
        if not has_catalog:
            issue('TOL01','','要求全覆盖但缺少语音工具清单')
        for name in sorted(requested-set(tools_used)):
            issue('TOL01','','缺少语音或内置工具覆盖',name)
    trace=memory_trace(rows,amap,facts,req,issue,current=v4)
    groups=[
        ('话术与结构',set(rows),('STR01','CAT01','SCO01','SCO02','SCO04','SCO06','DIF01')),
        ('调用映射',{k for k,r in rows.items() if {call_dim,'动作交互'}.intersection(r['考察维度'])
                      or amap.get(k,{}).get('tools')},('TOL01','TOL02','TOL03','TOL04','SCO05')),
        ('记忆来源',{m['turn'] for m in trace},('MEM01','MEM02','MEM03')),
        ('安全判据',{k for k in rows if amap.get(k,{}).get('safety') or any(x['rule']=='SAF01' and x['row_id']==k for x in issues)},('SAF01',)),
        ('语义复核',set(rows),('SEM01','DIA01','LR','NOV02')),
        ('全批约束',{''},('STR','CAT','NOV','SCO','SEM','TOL','DIF','MEM','SAF'))]
    summary={}
    for name,units,rules in groups:
        related=[x for x in issues if x['rule'].startswith(rules) and x['blocking']]
        failed={x['row_id'] for x in related if x['status']=='不通过'} & units
        pending=({x['row_id'] for x in related if x['status']=='待确认'} & units)-failed
        if name=='全批约束':
            unassigned=[x for x in issues if x['blocking'] and x['row_id'] not in rows]
            if any(x['status']=='不通过' for x in unassigned):
                failed,pending={''},set()
            elif unassigned:
                pending={''}
        if name=='语义复核' and not reviews:
            pending=units-failed
        summary[name]=dict(total=len(units),passed=len(units-failed-pending),failed=len(failed),pending=len(pending))
    prompts=[p for k,row in rows.items() for p in review_prompts(k,row)]
    plans = {k:scoring_plan(row) for k,row in rows.items()} if v4 else {}
    return dict(scoring_plan=plans,summary=summary,diversity=dict(counters),difficulty=levels,memory=trace,
                review_prompts=prompts,
                tool_counts={n:{'calls':tools_used[n],'parameters':dict(params[n]),'turns':where[n]} for n in tools},
                entries=dict(entries),missing_tools=sorted(requested-set(tools_used)),
                runtime=[x['row_id'] for x in issues if not x['blocking'] and x['rule']=='MEM02'])


def markdown(report):
    audit=report.get('audit')
    if not audit:
        return []
    lines=['','## 设计检查明细','',
           '按 Turn 去重，最后一项按批计。语义行统计代理复核记录及相关问题，不能证明语义判断一定正确。实测提醒另列。',
           '', '| 项目 | 数量 | 通过 | 不通过 | 待确认 |','|---|---:|---:|---:|---:|']
    for title,v in audit['summary'].items():
        lines.append(f"| {title} | {v['total']} | {v['passed']} | {v['failed']} | {v['pending']} |")
    lines+=['','实测待核实的记忆轮次：'+('、'.join(map(turn_label,audit['runtime'])) or '无'),'','### 工具清单与调用次数','']
    for group,names in audit['entries'].items():
        for name in names:
            t=audit['tool_counts'][name]
            lines.append(f"- {group} / {name} × {t['calls']}　参数 {dict(t['parameters'])}　位置 {', '.join(map(turn_label,t['turns']))}")
    lines+=['','语音入口未覆盖：'+('、'.join(audit['missing_tools']) or '无'),'','### 分布（仅统计，不设默认配额）','']
    for dim,v in audit['diversity'].items():
        lines.append(f'- {dim}　'+', '.join(f'{k} × {n}' for k,n in v.items()))
    if audit.get('scoring_plan'):
        lines+=['','### 考点分工','',
                '| 轮次 | 逐项核对 | 现场人工核对 |','|---|---|---|']
        for key,plan in audit['scoring_plan'].items():
            lines.append('| '+turn_label(key)+' | '+('、'.join(plan['judge']) or 'N/A')+' | '+'、'.join(plan['manual'])+' |')
    if audit.get('review_prompts'):
        lines+=['','### 代理复核提示（非判错或现场填写项）','']
        for p in audit['review_prompts']:
            lines.append(f"- {turn_label(p['turn'])} {p['dimension']} #{p['index']}　{p['question']}")
    lines+=['','### 难度依据','']
    for key,v in audit['difficulty'].items():
        lines.append(f"- {turn_label(key)}　{v['expected']}　{v['total']}项　"+'、'.join(f'{k} × {n}' for k,n in v['parts'].items() if n))
    lines+=['','### 记忆来源与回查','']
    for m in audit['memory']:
        lines.append(f"- {turn_label(m['turn'])}　{m['owner']} / {m['fact']}　{m['kind']}　最近来源 {turn_label(m['latest']) if m['latest'] else '无'}"+
                     (f"　间隔 {m['gap']}，要求 {m['required']}" if 'gap' in m else ''))
    return lines
