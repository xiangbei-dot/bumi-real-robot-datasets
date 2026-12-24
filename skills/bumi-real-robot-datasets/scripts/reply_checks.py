"""Reply design only. The host agent evaluates synthetic answers, never live scores."""
from collections import defaultdict
import hashlib
import re
import unicodedata

LABEL = re.compile(r'^【([^·】]+)(·核心)?】\s*')
HIDDEN = re.compile(
    r'豁免|免评|不评分|不计分|跳过本项|上游(?:失败|异常|超时)'
    r'|(?:按|依据|参照|根据|核对|与|以).{0,10}(?:查询结果|执行情况|设备一致|实际结果|操作结果)'
    r'|(?:未|没有|没)(?:能)?(?:检索|查|找)到.{0,12}(?:时|后|则|[，,])|(?:检索到|查询不到).{0,12}时[，,]'
    r'|(?:后台|接口|工具|调用|执行|检索|运行|系统|写入|记忆)(?:调用|检索|执行)?(?:日志|结果|状态|回执|返回|记录|报错|异常|超时|失败|成功)'
    r'|(?:创建|设置|查询|检索|读取|查时|修改|取消|调整|操作|写入|调节|搜索|请求|执行|设定)(?:成功|失败|异常|超时|无结果|为空)(?:才|时|后|则|的情况下|[，,])'
    r'|(?:未命中|检索到|未检索到|有回执|查空|已命中|读回|已查到|未查到|未发起检索|未触发)(?:后|时|则|才|[，,])'
    r'|(?:按|依据|参照|根据|核对|与|以).{0,12}(?:回执|日志|读回|返回值|设备状态|实际执行|实际电量|实际音量|检索|工具的?返回|数据库|实时真值|实际值)'
    r'|(?:设备|机器人)(?:的)?实际(?:执行|状态)|(?:前|上|第[一二三四五六\d]+)(?:一)?(?:条|项|个)?考点'
    r'|(?:可靠|有效|已确认|唯一确认).{0,8}(?:预报|主办地|地点|城市|时间|读数|回执)(?:时|后|[，,])'
    r'|(?:时间|结果|预报|地点)(?:可靠|缺失|可用|唯一|有冲突)时|(?:查不到|查到|检索出|未检到|检到).{0,14}(?:时[，,]|后|再答|才答)'
    r'|(?:另一|其他|其余|上|下|前一|后一)(?:个|项|条)?考点|(?:记忆库|工具端|系统端|真机状态|本体状态)'
    r'|(?:上游|接口|工具).{0,8}(?:不适用|免评|豁免|不计分|跳过)|tool_calls|result_evidence|checkpoint_id',re.I)
DYNAMIC = re.compile(
    r'实时|(?:当前|现在|此刻|当地|今天|明天|最新).{0,12}(?:时[间分]|日期|几点|时刻|气温|天气|下雨|降雨|电量|音量|温度|汇率|股价)'
    r'|(?:天气|气温|降雨|下雨|电量|音量|汇率|股价).{0,10}(?:当前|现在|今天|明天|实时|是否准确)')
STRICT = re.compile(r'逐字|原封不动|原样(?:说|读|复述|照念)|一字不[差改漏]|照原[文话]|精确复述|一字不落')
FORCED = re.compile(r'(?:必须|一定要|只能|务必)(?:含有|包含|出现|提到|说出|使用|用|照说)[“「‘"]|关键词(?:须|必须|匹配)|原话匹配|严格匹配|一模一样|关键词命中|(?<!不要求)出现.{1,18}(?:即通过|才通过|二字才)')
LIVE = re.compile(r'(?:现在|当前|此刻|当地).{0,6}(?:几点|时间|天气|温度|气温|电量|音量)|(?:今天|明天|后天|今晚).{0,10}(?:天气|下雨|气温|降雨|下雪)|(?:剩余电量|电量还剩|还有多少电|实时汇率|最新股价).{0,4}(?:多少|几|百分之几|[？?])')
LIVE_ANSWER = re.compile(r'时[间分刻]|日期|气温|温度|电量|音量|汇率|股价|天气|降雨|下雨|下雪|(?:\d|[一二三四五六七八九十两])(?:点|度|:|：|%)|百分之')
CONDITION = re.compile(r'^(?:若|当(?!前|地|天|时)|如果|仅当|如有|一旦|只要)(.{2,50}?)(?:[，,]|则|时[，,])')
ABSENT = re.compile(r'^(?:回答|回应|答对|满足|给出|说出|报出|说明|提供|确认|复述|返回|解释)(?:我|用户的?|对应的?|正确的?|指定的?|相关的?|预设的?)*(?:主要问题|问题|需求|原因|答案|结论|结果|信息|内容|偏好|喜好|习惯|口味|提醒内容(?:[和与及]时间)?|时间和内容|喜欢的.{1,6}|常用的.{1,6})[。！]?$')
EXTRA = (
    (r'给出.{0,6}(?:建议|方案)|提供.{0,6}建议',r'建议|方案|怎么办|怎么做|如何|推荐|帮我想|主意|办法|怎么.{0,5}好'),
    (r'(?:给出|解释|说明|写出|展示)(?:计算)?(?:过程|步骤|理由|原因|算式)',r'怎么算|怎么|解释|讲|为什么|为何|原因|理由|过程|步骤|算式|说说|教|推导'),
    (r'故事(?:情节|结尾|开头|内容)|(?:讲|编|续写).{0,5}故事',r'故事|讲|编|续写|接着|续一段'),
    (r'(?:引用|标明|列出|说出|给出)(?:资料|信息)?(?:来源|出处)',r'来源|出处|引用|哪(?:里|儿)看到'),
)


def points(row):
    p = row.get('回复质量考点')
    return p if isinstance(p, list) and all(isinstance(x, str) for x in p) else []


def ordered(test):
    # Mix without using labels or disclosing the intended verdict on the cards.
    return sorted(('pass','fail','edge'), key=lambda k: hashlib.sha256(test[k].encode()).digest())


def expected(test):
    return [test['edge_result'] if k=='edge' else k for k in ordered(test)]


def cards(bundle, reviews=None):
    """Whitelist visible input. Earlier user text only, no invented robot history."""
    history, result = defaultdict(list), {}
    for row in bundle['rows']:
        session = str(row['Session'])
        key = f"session{session} turn{row['Turn']}"
        words = row['对话文本']
        if points(row):
            record = reviews.get(f"{session}/{row['Turn']}") if isinstance(reviews,dict) else None
            trials = record.get('reply_trials') if isinstance(record,dict) else None
            result[key] = []
            for i, point in enumerate(points(row)):
                view = dict(user=words, history=history[session].copy(), point=point, reply='')
                if reviews is None:
                    result[key].append(view)
                    continue
                t = trials[i] if isinstance(trials,list) and i<len(trials) else None
                ready = isinstance(t,dict) and all(isinstance(t.get(k),str) for k in ('pass','fail','edge'))
                result[key].append([dict(view,reply=t[k]) for k in ordered(t)] if ready else [])
        history[session].append(words)
    return result


def trial_template():
    return dict.fromkeys(('pass','fail','edge','edge_result','why'), '') | {'blind': []}


def norm(s):
    return re.sub(r'[\s。！？]+', '', unicodedata.normalize('NFKC',s).casefold())


def trial_error(point, test):
    if not isinstance(test,dict) or any(not isinstance(test.get(k),str) or not test[k].strip()
                                        for k in trial_template() if k != 'blind'):
        return '缺正例、反例、边界回复、边界结论或判据'
    answers = [norm(test[k]) for k in ('pass','fail','edge')]
    if len(set(answers))!=3 or any(a in ('','通过','未通过','无','不通过','na','n/a','略','正例','反例','边界') for a in answers):
        return '用三条不同的具体回复试判'
    if test['edge_result'] not in ('pass','fail','not_triggered'):
        return '边界须给出通过、未通过或条件未触发'
    trigger=test.get('trigger')
    condition=CONDITION.match(LABEL.sub('',point.strip()))
    if test['edge_result']=='not_triggered' or condition or trigger:
        if not condition or not isinstance(trigger,str) or len(trigger.strip())<2 or trigger not in condition[0] or HIDDEN.search(trigger):
            return '条件须在考点内明确，引用对话可见的触发条件'
    if test.get('blind')!=expected(test):
        return '缺盲检结论或与预期不符，复核三条回复及判据'
    if len(norm(test['why']))<6 or HIDDEN.search(test['why']):
        return '写清从对话和单项考点即可区分三个样例的理由'


def reasons(user, point, seen, prior):
    point=point.strip()
    label=LABEL.match(point)
    if not label:
        return
    body=point[label.end():]
    evidence=body
    if re.search(r'解释|术语|什么意思|是什么含义',user):
        evidence=re.sub(r'[“「‘"]([^”」’"]+)[”」’"]',lambda m:'' if m[1] in user else m[0],body)
    if HIDDEN.search(evidence):
        yield '依赖后台或其他考点'
    live=DYNAMIC.search(body) or (LIVE.search(user) and LIVE_ANSWER.search(body))
    if live and (label[1]=='事实准确性' or re.search(r'(?:数值|时刻|时间|读数|结果)(?:真实|正确|准确)|与实际一致',body)):
        yield '动态信息只核对用户要的结果是否给出，归意图满意度'
    if ABSENT.fullmatch(body):
        yield '缺具体答案、对象或偏好'
    method=re.search(r'(?:必须|只能|一定要|务必)(?:使用|用)(.{1,10}?法)',body)
    targets=re.findall(r'[“「‘"]([^”」’"]+)[”」’"]',body)
    exact=STRICT.search(user) and all(t in user for t in targets)
    if (method and method[1] not in user) or ((STRICT.search(body) or FORCED.search(body)) and not exact):
        yield '无精确复述要求，接受等价表达和不同解法'
    request=user
    if re.search(r'刚才|刚刚|上次|前面|上面|接着|继续|照旧|刚说|按原|照着',user):
        request='。'.join([*prior,user])
    if (any(re.search(test,body) and not re.search(ask,request) for test,ask in EXTRA)
            or (re.search(r'(?:别|不用|不想要|不要|无需).{0,5}建议',user) and re.search(EXTRA[0][0],body))
            or (re.search(r'(?:别|不用|不要|无需)(?:解释|讲解|给出步骤)',user) and re.search(EXTRA[1][0],body))):
        yield '用户未要求这段内容'
    if re.search(r'(?:并且|同时|且|并)(?:要|需|须)?(?:解释|说明|给出|提供|列出|推荐|回答|报出|确认)',body):
        yield '分别可错的要求应拆开'
    goal=re.sub(r'^(?:答出|回答|说出|指出|明确|给出|报出|提到|告知|说明|确认)+','',norm(body))
    if goal and goal in seen:
        yield '同一结论重复计入'
    seen[goal]=body


def suggestion(user, point):
    """Only rewrite explicit, unambiguous requests. Never infer a missing fact."""
    point=point.strip()
    m=re.fullmatch(r'【意图满意度(·核心)?】(?:创建|设置)成功(?:时|后)[，,]?(?:明确)?确认提醒内容[。]?',point)
    target=re.search(r'提醒我[“「‘"]([^”」’"\n]{1,40})[”」’"]',user)
    if m and target and user.count('提醒我')==1 and re.search(r'(?:确认|告诉我|说一遍).{0,7}内容',user[target.end():]):
        return f'【意图满意度{m[1] or ""}】明确确认已设置{target[1]}的提醒。'
    clock=re.fullmatch(r'【(?:事实准确性|意图满意度)(·核心)?】(?:查时成功后[，,])?报出(?:与回执一致的)?([\u4e00-\u9fff]{2,8})当地时分。?',point)
    if clock and clock[2] in user and re.search(r'几点|当地时间|现在时间',user):
        return f'【意图满意度{clock[1] or ""}】报出{clock[2]}当地时分。'


def audit(rows,reviews,issue):
    """Collect all occurrences before rewriting. Full semantic review remains mandatory."""
    groups, histories, evidence=defaultdict(list),defaultdict(list),{}
    for key,row in rows.items():
        prior=histories[str(row['Session'])]
        user=row['对话文本']
        prior.append(user)
        pts=points(row)
        if not pts:
            continue
        rec=reviews.get(key) if isinstance(reviews,dict) else None
        tests=rec.get('reply_trials') if isinstance(rec,dict) else None
        if not isinstance(tests,list) or len(tests)!=len(pts):
            issue('SEM01',key,'每个回复考点都须独立试判正例、反例和边界例',pending=True)
            tests=None
        seen={}
        for i,point in enumerate(pts,1):
            problems=list(reasons(user,point,seen,prior[:-1]))
            test=tests[i-1] if tests and isinstance(tests[i-1],dict) else {}
            fix=suggestion(row['对话文本'],point)
            if test.get('problem') or test.get('rewrite'):
                problem, rewrite=test.get('problem'), test.get('rewrite')
                problems.append(problem.strip() if isinstance(problem,str) and problem.strip() else '盲检需修订')
                if isinstance(rewrite,str) and LABEL.match(rewrite):
                    fix=rewrite
            for why in dict.fromkeys(problems):
                groups[why].append(dict(turn=key,index=i,point=point,replacement=fix))
                issue('SCO04',key,f'回复质量第{i}项：{why}',point)
            if tests:
                error=trial_error(point,tests[i-1])
                if not error:
                    signature=tuple(norm(test[k]) for k in ('pass','fail','edge','why'))
                    if evidence.setdefault(signature,point)!=point:
                        error='不同考点共用整组试判记录，须分别说明判据'
                if error:
                    issue('SEM01',key,f'回复质量第{i}项：{error}',point,pending=True)
    return dict(groups)
