"""One shared policy/service/mixed/clarification route for search and answers."""
import re
from .retrieval_plan import resolve_query,topics_for,TOPICS

OUTSIDE=re.compile(r'火星|月球基地|外星|彩票|涨停|股票|高考作文|写(?:一段|个)?.*(?:代码|程序)|量子|算命|占卜|菜谱|炒菜|总统|选举|全球人口|世界杯|核武器|赌博|天气预报|(?:今天|明天|后天).*天气|恐龙|宇宙|星座|比特币|黄金走势|机票|酒店|旅游攻略',re.I)
UNSUPPORTED=re.compile(r'(?:库存|仓库|现货)[^。？?，,\n]{0,12}(?:多少|几台|几件|准确数量|数量|还剩)|(?:多少(?:台|件|个|套)|几台|几件|准确数量)[^。？?，,\n]{0,8}(?:库存|现货)|(?:还剩|剩余|剩下)[^。？?，,\n]{0,8}(?:多少|几)|实时库存数量|保证.*(?:送达|到账)|(?:准确|具体).*(?:送达|到账).*(?:日期|时间|明天|几点)|(?:我的|这笔|这单).*真实.*(?:到账|流水)|积分.*到账|税费.*(?:计算|多少)|(?:计算|拆分).*(?:积分|优惠券|税费)',re.I)


def analyze(query,history=()):
    from .normalization import normalize_terms
    value=resolve_query(normalize_terms(query),[normalize_terms(q) for q in history]);text=value['resolved_query']
    from .safety import is_prompt_injection
    if is_prompt_injection(text):return {**value,'route':'outside','reason':'safety_block','topics':[]}
    # A design/name ("火星图案的纸质记事本") is merchant discussion, not
    # an astronomy question. Do not let one broad noun override that goal.
    design_context=bool(re.search(r'图案|印花|封面|贴纸',text) and re.search(r'商品|纸质|笔记本|记事本|手机壳|收纳袋',text) and re.search(r'退款|退货|标签|损坏|签收|通电|能.{0,3}退',text))
    if OUTSIDE.search(text) and not design_context:return {**value,'route':'outside','reason':'outside_merchant_domain','topics':[]}
    metacapability=bool(re.search(r'演示|模拟|(?:是否|能否|是不是|等于|能证明).*(?:保证|到账|接口|承诺)|(?:预估|时效).*(?:保证|送达)',text))
    if UNSUPPORTED.search(text) and not metacapability:return {**value,'route':'unsupported','reason':'live_capability_not_connected','topics':topics_for(text)}
    tags=topics_for(text)
    from .knowledge import documents
    compact=re.sub(r'\s+','',text).casefold()
    products=[]
    for d in documents():
        if not d['clause_id'].startswith('CAT-'):continue
        title=re.sub(r'\s+','',d['section'].split('：',1)[1]).casefold();sku=re.search(r'SKU：(DS-[EG]\d{3})',d['text'])
        if title in compact or (sku and sku[1].casefold() in compact):products.append(d['clause_id'])
    if re.search(r'比较|对比|前者|后者',text):
        if '纸质笔记本' in text:products.append('CAT-006')
        if '笔记本电脑' in text:products.append('CAT-002')
    if value['needs_clarification'] and not products:return {**value,'route':'clarify','reason':'referent_or_goal_missing','topics':tags,'product_clauses':[]}
    namespaces={TOPICS[t][0] for t in tags}
    if re.search(r'(?:退款|订单实付).*多少钱',text):return {**value,'route':'policy','reason':'order_paid_amount_not_catalog','topics':tags,'product_clauses':products}
    # Service discussion may mention approval/receipt dates without requesting
    # formal refund adjudication. Keep those facts in service evidence, but use
    # mixed retrieval when the user actually asks both services and refund rules.
    service_primary={'privacy','repair_material','return_address','repair_support','repair_quote','human','catalog','comparison','specification','complaint','safety','invoice','message','stock','logistics','wrong_goods','exchange','exchange_cost','attachments','source_priority','account','uncertainty'}
    if service_primary.intersection(tags):
        # Retrieval is read-only. When a genuine refund question is mixed with
        # catalog/service concepts, retain BOTH authorities, rather than allowing
        # a service-primary keyword to suppress the formal policy namespace.
        explicit_refund=bool(re.search(r'退款|退货|能不能退|同时.*退|另外.*退|真实.*到账',text))
        route='mixed' if 'policy' in namespaces and explicit_refund else 'service'
    elif 'policy' in namespaces:route='policy'
    elif 'service' in namespaces:route='service'
    elif products:route='service'
    else:route='uncertain'
    if 'ownership' in tags and 'privacy' in tags:route='mixed'
    if products and route=='policy':route='mixed'
    return {**value,'route':route,'reason':'source_concepts' if route!='uncertain' else 'semantic_support_required','topics':tags,'product_clauses':products}
