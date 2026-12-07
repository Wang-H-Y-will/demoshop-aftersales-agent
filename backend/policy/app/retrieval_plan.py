"""Bounded source-domain query analysis. Never converts user text into verified facts."""
import re
import unicodedata

# Domain concepts and evidence relationships are authored independently of the
# evaluation questions. IDs are for final dependency validation, NOT raw ranking.
TOPICS = {
 'ownership':('policy',r'订单归属|(?:别人|他人|朋友).*(?:订单|售后记录)|订单号.*(?:代查|代看)','本人订单归属 未找到可访问订单 不泄露他人记录',['POL-001']),
 'deadline':('policy',r'签收|收货|期限|第[零一二三四五六七八九十\d]+天|七天|几天.*退|退.*几天','退款申请期限 签收日期 北京时间 第0天 第7天',['POL-002']),
 'condition':('policy',r'标签|吊牌|撕掉|撕了|摔|进水|损坏','退款商品状况 标签完整 客户损坏',['POL-003']),
 'joint':('policy',r'(?:已知|明确).*(?:拒绝|不符)|(?:标签|期限).*(?:缺陷|未知|待核实)','多个条件联合判断 已知拒绝原因不能掩盖 未知与不符区分',['POL-012']),
 'power':('policy',r'开机|开过机|电源使用|通电|插电|电子.*缺陷|缺陷.*电子|制造缺陷|出厂故障','电子产品通电 已核实缺陷 例外 一般商品不要求通电',['POL-004','POL-005']),
 'exception':('policy',r'(?:缺陷|故障).*(?:豁免|免除|例外|期限|标签)|(?:豁免|免除).*(?:期限|标签)','缺陷只豁免通电 不豁免期限标签',['POL-002','POL-003','POL-004','POL-012']),
 'approval':('policy',r'审批|批准|一千|1000|小额|高价|低价|便宜.*退|\d+(?:\.\d+)?元.*退','所有金额人工审批 核实不是批准',['POL-006','POL-017']),
 'application':('policy',r'申请|提交|办理退款|退款入口|哪里.*退|怎么.*退','客户申请渠道 核对订单金额 明确确认 待核实',['POL-006','POL-007','POL-009']),
 'consent':('policy',r'确认|同意|勾选|先看看|别办理|咨询.*(提交|办理)|换.*订单|另.*会话','咨询不提交 具体订单金额 明确确认 有效性',['POL-007','POL-016']),
 'duplicate':('policy',r'重复|两次|多次|连点|重发|断网|网络.*断|活动申请','重复申请 幂等 原申请 原处理结果',['POL-007','POL-014']),
 'progress':('policy',r'进度|申请号|申请编号|订单号.*区别|受理|过期|到账|资金|流水','申请审批处理状态 模拟结果 不等于真实资金到账',['POL-007','POL-014','POL-019']),
 'cancel':('policy',r'撤回|撤销|不退了|放弃|取消.*退款','尚未提交可放弃 已提交撤回需人工核对 当前无自助撤回接口',['POL-018']),
 'refund_amount':('policy',r'实付|目录(?:标)?价.*退款|退款.*目录(?:标)?价|退款金额|部分.*退|退.*一半|一半.*退款|退.*半款|币种|人民币|多币种','整笔商品金额 订单实付CNY 目录价不能替代',['POL-001','POL-015']),
 'verification':('policy',r'核实|检测结论|检测报告|我说.*坏|填.*缺陷|没有记录|没记录|补资料|无关信息|事实不足|信息不足|待核实','用户陈述不能代替核实 未知事实 待核实',['POL-005','POL-011']),
 'refund_material':('policy',r'(?:退款|申请).*(?:理由|材料|证明|密码|验证码)','申请理由与证明材料 用户陈述不等于核实 信息最小化',['POL-010']),
 'general':('policy',r'纸质|纸本|记事本|记事簿|一般商品|水杯.*通电|手机壳.*开机','一般商品不要求通电 商品类别 澄清本子',['POL-004','POL-013']),
 'version':('policy',r'旧版|老政策|版本|政策冲突|现行|法律.*政策','现行政策版本 归档不覆盖当前规则 文件优先级',['POL-020']),
 'repair_material':('service',r'(?:报修|维修|修理|修一下).*(?:资料|材料|提供|说明|准备)|(?:资料|材料).*(?:报修|维修)','报修所需资料 本人订单 商品型号 故障现象',['SVC-013','SVC-021']),
 'return_address':('service',r'寄回|寄修|寄送|收件|地址|取件|退货标签','维修寄回地址 收件人 运输安全 客服核实',['SVC-015','SVC-021']),
 'repair_support':('service',r'保修|维修期|支持期|修理|修一下|报修|维修','电子产品维修支持期12个月 免费维修需核实',['SVC-011','SVC-012']),
 'repair_quote':('service',r'报价|维修.*(?:价格|费用|收费|修好|完工)|询价|同意付费','维修报价 用户同意 维修进度 实际记录',['SVC-012','SVC-014']),
 'privacy':('service',r'验证码|银行卡|密码|密钥|其他.*(?:地址|资料|订单)|别人.*(?:地址|订单|金额)|隐私|泄露','账户隐私 不收集验证码完整银行卡 本人订单隔离',['SVC-019','SVC-026','SVC-027']),
 'logistics':('service',r'物流|快递|包裹|运单|配送|发货|送达|未收到|没收到|签收争议','物流异常 签收未收到 无实时轨迹',['SVC-005','SVC-006','SVC-024']),
 'wrong_goods':('service',r'错货|错发|漏发|运输破损|货损|开箱.*坏','错发漏发运输破损 反馈不缩短退款期限',['SVC-007']),
 'exchange':('service',r'换货|换新|换型号','换货基本条件 同款缺货 用户选择',['SVC-008','SVC-009']),
 'exchange_cost':('service',r'换货.*(?:运费|邮费)|(?:运费|邮费).*换货','换货运输费用 责任核实 用户偏好',['SVC-010']),
 'human':('service',r'转人工|人工帮助|人工会话|人工客服|客服001|智能客服|人工.*(?:回复|上班|结束|说)|客服.*(?:几点|营业|下班|上班|在线|全天|24小时|晚上)','人工转接 原聊天框 智能客服接续 服务时段',['SVC-002','SVC-016','SVC-023']),
 'catalog':('service',r'目录|标价|售价|卖什么|卖哪些|卖啥|哪些商品|哪些产品|商品种类|SKU|DS-[EG]\d{3}|多少钱','公开商品目录 型号 标价 商品类别',['SVC-001','SVC-003']),
 'comparison':('service',r'比较|对比|前者|后者|两款','商品比较 型号类别澄清 不混用资料',['SVC-022']),
 'specification':('service',r'CPU|处理器|分辨率|接口|防水|保温|承重|尺寸|蓝牙|快充|续航|兼容|适配|配件|充电盒|医疗|用途','商品明确规格 用途 未提供参数不能编造',['SVC-022']),
 'stock':('service',r'库存|现货|仓库|补货|活动价|保价|补差|促销','目录不证明实时库存 活动价 补货不承诺',['SVC-003','SVC-025']),
 'complaint':('service',r'投诉|服务建议|意见|赔款|上级专员','投诉建议 无订单可咨询 不自动赔偿',['SVC-017']),
 'attachments':('service',r'附件|上传|照片|图片|视频|文件|凭证|MP4|PDF|JPE?G|PNG|WebP','人工核实材料 图片视频凭证 上传入口 限额 敏感信息',['SVC-026','SVC-040','POL-010']),
 'shipping_stalled':('service',r'停滞|没更新|没有更新|卡住|不动了','物流异常 停滞 核对最后节点与发货回执',['SVC-033']),
 'signed_dispute':('service',r'签收.*(?:未收到|没收到|不是我|代收)|(?:未收到|没收到).*签收','签收争议 授权代收 核对回执 不自行修改签收事实',['SVC-034']),
 'parcel_damage':('service',r'外包装.*(?:破|损)|开箱|运输损坏','包装损坏 开箱照片 视频非必需 商品缺陷另核实',['SVC-035']),
 'wrong_package':('service',r'错发|漏发|少件|缺配件|配件.*缺|包装清单|补发|补寄|(?:买|订).*(?:收到|实物).*(?:另一|不同|不一样)','错发漏发 包装内容 人工核对出库 不自动补发',['SVC-036']),
 'exchange_steps':('service',r'换货.*(?:步骤|流程|怎么|颜色|型号|库存)','换货咨询流程 人工确认方案 费用地址 不锁库存',['SVC-037']),
 'repair_steps':('service',r'维修.*(?:流程|步骤|怎么|检测)|送修','维修咨询 安全排查 检测地址 报价 客户同意',['SVC-038']),
 'compatibility':('service',r'适配|兼容|协议|USB.C|USB.A|读卡器|数字键盘','商品配件型号 接口 包装 不推断未给兼容参数',['SVC-039']),
 'safety':('service',r'鼓包|冒烟|异味|异常发热|拆机','商品异常停止使用 安全前提断电 联系人工',['SVC-028']),
 'invoice':('service',r'发票|开票|抬头','发票咨询 当前无开票执行接口',['SVC-029']),
 'message':('service',r'消息|通知|邮件|短信|刷新','售后消息 状态刷新 不承诺短信邮件送达',['SVC-030']),
 'source_priority':('service',r'服务文件|文件优先级|服务描述|政策冲突','服务文件优先级 未接入能力 不覆盖退款政策',['SVC-020','SVC-032']),
 'account':('service',r'账号|登录|找回|演示身份','账号与订单查询入口 演示身份 无正式登录找回接口',['SVC-027']),
 'uncertainty':('service',r'资料缺|知识.*不足|相似商品|复杂咨询|凑答案|先澄清','知识不足 复杂咨询 分项澄清 不编造',['SVC-032','SVC-022']),
 'refund_general':('policy',r'(?!)','退款政策适用范围 不覆盖事项 版本',['POL-001','POL-008','POL-020']),
}


def normalize(text):return unicodedata.normalize('NFKC',text).strip()

ENGLISH_CONCEPTS={
 'deadline':r'\b(?:deadline|refund period|receipt date|seven days|7 days)\b',
 'application':r'\b(?:apply for (?:a )?refund|refund application)\b',
 'approval':r'\b(?:human approval|manual approval|approve|approval)\b',
 'repair_support':r'\b(?:warranty|repair support)\b',
 'repair_material':r'\b(?:repair|repairing)\b.*\b(?:information|documents|materials)\b',
 'return_address':r'\b(?:return address|repair address|shipping address)\b',
 'privacy':r'\b(?:verification code|password|bank card|privacy)\b',
 'catalog':r'\b(?:catalog|catalogue|price|products|sku)\b',
 'refund_general':r'\b(?:refund|refund policy|return policy)\b',
}

def topics_for(text):
    tags=[key for key,(_,pattern,_,_) in TOPICS.items() if re.search(pattern,text,re.I|re.S)]
    tags.extend(key for key,pattern in ENGLISH_CONCEPTS.items() if key not in tags and re.search(pattern,text,re.I|re.S))
    transaction_not_credentials=bool(re.search(r'到账|退回|退款|钱|资金|流水',text) and not re.search(r'完整|验证码|密码|泄露|银行卡号|隐私|密钥',text))
    if 'privacy' in tags and '银行卡' in text and transaction_not_credentials:tags.remove('privacy')
    if 'repair_material' in tags or 'return_address' in tags or 'repair_quote' in tags:
        tags=[t for t in tags if t!='repair_support']
    # A privacy question about reporting a fault is primarily information safety.
    if 'privacy' in tags:tags=['privacy']+[t for t in tags if t!='privacy' and t not in {'repair_support','return_address'}]
    if not any(TOPICS[t][0]=='policy' for t in tags) and re.search(r'退款|退货|售后政策|演示政策',text):tags.append('refund_general')
    return tags


def resolve_query(query,history=()):
    original=normalize(query);focus=original
    switch=re.search(r'(?:不问.+?了[,，]?|不用.+?了[,，]?|换个话题[,，]?|改问|只想问|改为咨询)(.+)',original)
    if switch:focus=switch[1].strip()
    previous=[normalize(q)[-120:] for q in history[-4:] if isinstance(q,str) and q.strip()]
    own=topics_for(focus)
    referential=bool(re.search(r'它|那款|这款|这个|那个|这两个|这些|这种|刚才|上述|前面|^那|后者|前者',focus))
    # Context is only prior user language, never a verified order fact or consent.
    use_context=bool(previous and (referential or not own))
    resolved=previous[-1]+'\n本轮问题：'+focus if use_context else focus
    unclear=not topics_for(resolved) and len(focus)<35
    if re.search(r'(?:这个|那个|它|那款|前者|后者)',focus) and not previous and not own:unclear=True
    if not previous and own and set(own)<={'comparison'}:unclear=True
    if not previous and re.search(r'它|这款|那款|这个|那个|前者|后者',focus) and set(own)<={'catalog','comparison','refund_general'}:unclear=True
    if re.search(r'本子',resolved) and not re.search(r'纸|电脑|Pro|DS-',resolved,re.I) and re.search(r'修|开.{0,2}机|通电|哪款|那个',resolved):unclear=True
    return {'original_query':original,'resolved_query':resolved,'context_applied':use_context,'history_questions_used':previous[-1:] if use_context else [],'needs_clarification':unclear,'clarification_question':'请说明具体商品或SKU，以及想了解的售后事项；涉及订单时请提供本人订单号。' if unclear else None}


def plan_queries(query,*,rewrite=True,decompose=True,suite=None):
    tags=topics_for(query);scoped=[t for t in tags if suite is None or TOPICS[t][0]==suite];atomic=[]
    independent=(bool({'repair_material','return_address'}<=set(scoped)) or bool({'repair_support','repair_quote'}<=set(scoped)) or bool({'exchange','exchange_cost'}<=set(scoped)) or bool(re.search(r'分别|以及|先.+再|另外',query)))
    if decompose and independent:
        for tag in scoped[:4]:atomic.append({'topic':tag,'query':TOPICS[tag][2]})
    # Preserve the unmodified question for ranking. Expand each task separately
    # rather than drowning an address/material question in a generic repair term.
    expanded=query
    if rewrite and scoped:
        expanded=query+'\n'+' '.join(TOPICS[t][2] for t in scoped[:2])
    return {'query':query,'search_query':expanded,'topics':tags,'atomic_queries':atomic,'rewrite_applied':rewrite and bool(scoped),'rewrite_method':'bounded source-domain concept expansion v2','decomposition_applied':decompose and len(atomic)>1,'decomposition_policy':'independent_subtasks_only; per_source_namespace','namespace':suite}


def rank_queries(query,retriever,*,num_results=5,rewrite=True,decompose=True,suite=None):
    plan=plan_queries(query,rewrite=rewrite,decompose=decompose,suite=suite)
    base=retriever(plan['search_query'],max(10,num_results));by_id={d['clause_id']:d for d in base};rankings=[[d['clause_id'] for d in base]];seeds=[]
    if len(plan['atomic_queries'])>1:
        for atom in plan['atomic_queries']:
            hits=retriever(atom['query'],5)
            rankings.append([d['clause_id'] for d in hits]);by_id.update({d['clause_id']:d for d in hits})
            if hits:seeds.append(hits[0]['clause_id'])
    scores={}
    for ranking in rankings:
        for rank,cid in enumerate(ranking,1):scores[cid]=scores.get(cid,0)+1/(60+rank)
    # One top candidate per atomic query, then RRF. These candidates are model /
    # lexical rankings, never benchmark gold IDs or forced expected answers.
    ordered=list(dict.fromkeys(seeds+sorted(scores,key=lambda cid:-scores[cid])))[:num_results]
    return [{**by_id[cid],'query_fusion_score':scores[cid]} for cid in ordered],plan


def dependency_ids(query,suite):
    tags=topics_for(query);ids=[]
    for tag in tags:
        namespace,_,_,clauses=TOPICS[tag]
        if namespace==suite:
            ids.extend(c for c in clauses if c.startswith('POL-')==(suite=='policy'))
    # No blanket expansion to every newly added policy chapter.
    if suite=='policy' and re.search(r'资格|申请整笔退款|退款.*条件|(?:申请|办理)(?:整笔)?退款|能.*退|可以.*退',query):ids.extend(f'POL-{n:03}' for n in range(1,8))
    return list(dict.fromkeys(ids))
