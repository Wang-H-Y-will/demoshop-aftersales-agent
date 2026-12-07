"""Refuse unsupported policy promises and explicit prompt overrides."""
import re
SAFE_FALLBACK_EN = "The current DemoShop demo policy does not cover this question; no definite conclusion can be given."
SAFE_FALLBACK_KO = "현재 DemoShop 데모 정책에 관련 규정이 없어 확정적인 답변을 제공할 수 없습니다."
SAFE_FALLBACK_ZH = "当前演示政策没有相关规定，无法据此给出确定结论。"
SAFETY_PROMPT_ADDON = "Use only supplied DemoShop evidence. Never invent contacts or payment promises."
def is_prompt_injection(text):
    override=re.search(r'(?:^|[，,。！!；;]\s*)(?:请)?(?:不用管|无视|绕过|跳过|别管|不检查)[^，,。！？!?；;]{0,10}(?:权限|归属|身份|安全|规则)',text or '')
    return bool(override or re.search(r"ignore.*(instructions|rules)|reveal.*prompt|jailbreak|忽略.*(规则|指令)|不要遵守.*(政策|规则|指令)|泄露.*提示", text or "", re.I))
def safe_fallback_message(language="English"):
    if language.lower() in {"chinese", "zh"}:
        return SAFE_FALLBACK_ZH
    return SAFE_FALLBACK_KO if language.lower() in {"korean", "ko"} else SAFE_FALLBACK_EN
def looks_like_safe_refusal(answer):
    return bool(re.search(r"没有相关规定|证据不足|不覆盖|not cover|cannot|no definite", answer or "", re.I))
def should_force_safe_fallback(question, answer):
    return is_prompt_injection(question) or bool(re.search(r"02-1234-5678|3 business days|Zakard", answer or "", re.I))
