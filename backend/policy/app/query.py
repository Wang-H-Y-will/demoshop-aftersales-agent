"""Keep original multilingual queries; no implicit LLM expansion."""
import re
from dataclasses import dataclass

@dataclass
class PreparedQuery:
    original: str
    language: str
    search_query: str

def _guess_language(text: str) -> str:
    if re.search(r"[\u3040-\u30ff]", text):
        return "Japanese"
    if re.search(r"[\uac00-\ud7a3]", text):
        return "Korean"
    if re.search(r"[\u4e00-\u9fff]", text):
        return "Chinese"
    return "English"

def prepare_search_query(question: str, *, use_llm: bool = True) -> PreparedQuery:
    from .normalization import normalize_terms
    return PreparedQuery(question.strip(), _guess_language(question), normalize_terms(question.strip()))

def expand_search_query(query: str) -> str:
    return rewrite_query(query)["search_query"]


def rewrite_query(query: str) -> dict:
    """Append retrieval concepts; preserve original negations, numbers and facts.

    These are query terms, never newly verified customer/order facts. No LLM or
    benchmark answers are used to construct the expansions.
    """
    original=query.strip();terms=[];focus=original
    if re.search(r"不用|不要|不想|取消",original) and (switch:=re.search(r"(?:只想问|只想了解|改问|改为咨询)(.+)",original)):
        focus=switch[1].strip()
    rules=[(r"开过机|开机|插电|通电|耳机.*退|退.*耳机","电子产品 通电状态"),(r"没.{0,2}(开机|通电)|未.{0,2}(开机|通电)","未通电"),(r"坏了|坏掉|毛病|故障|不出声|不响","产品缺陷 核实结果"),(r"买了.*天|买.*多久|几天能退|收货|七天|第七天","签收日期 退款申请期限"),(r"一千|1000|自动|审批","金额处理路径"),(r"纸质本子|纸本|本子","纸质笔记本 一般商品"),(r"包裹.*(没动|不动)|快递.*(不动|没动)","物流停滞 配送异常"),(r"保修|修一下|修理","维修支持期限 报修"),(r"店.*(卖|有).*什么|你们.*卖|有哪些商品","经营范围 商品目录"),(r"接着|接续|转人工","人工会话 智能客服接续")]
    for pattern,value in rules:
        if re.search(pattern,focus):terms.extend(value.split())
    terms=list(dict.fromkeys(t for t in terms if t not in original))
    return {"original_query":original,"search_query":focus+("\n"+" ".join(terms) if terms else ""),"rewrite_applied":bool(terms) or focus!=original,"rewrite_terms":terms,"rewrite_method":"source-independent intent focus and concept expansion v1","rewrite_note":"Query terms only, not newly verified order facts","intent_focus_applied":focus!=original}
