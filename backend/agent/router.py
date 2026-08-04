from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal


RouterIntent = Literal["knowledge_query", "document_summary", "casual_chat"]


@dataclass(frozen=True)
class RouterDecision:
    intent: RouterIntent
    confidence: float
    reason: str
    workflow: tuple[str, ...]


SUMMARY_ACTION_RE = re.compile(
    r"(?:总结|概括|摘要|提炼|归纳|梳理|summari[sz]e|summary)",
    re.IGNORECASE,
)
DOCUMENT_OBJECT_RE = re.compile(
    r"(?:文档|文件|报告|论文|材料|手册|合同|上传的|这篇|这份|上述|附件|"
    r"document|file|report|paper)",
    re.IGNORECASE,
)
CASUAL_CHAT_RE = re.compile(
    r"^(?:你好|您好|嗨|哈喽|hello|hi|谢谢|感谢|再见|拜拜|你是谁|"
    r"你叫什么|你能做什么|介绍一下你自己|讲个笑话|聊聊天|早上好|"
    r"下午好|晚上好|晚安)[！!。.？?\s]*$",
    re.IGNORECASE,
)
ASSISTANT_INTRO_RE = re.compile(
    r"^(?:(?:你好|您好|嗨|哈喽|hello|hi)[，,！!。.？?\s]*)?"
    r"(?:请|麻烦)?(?:用一句话|简单|简要)?(?:地)?"
    r"(?:介绍(?:一下)?(?:你自己|自己|你|您)|你是谁|您是谁|"
    r"你叫什么|您叫什么|你能做什么|您能做什么)[！!。.？?\s]*$",
    re.IGNORECASE,
)


def classify_intent(
    query: str,
    document_ids: list[str] | None = None,
) -> RouterDecision:
    text = query.strip()
    if SUMMARY_ACTION_RE.search(text) and (
        document_ids or DOCUMENT_OBJECT_RE.search(text)
    ):
        return RouterDecision(
            intent="document_summary",
            confidence=0.96 if document_ids else 0.9,
            reason="问题包含文档对象和总结动作，需要限定文档范围后生成摘要",
            workflow=(
                "resolve_documents",
                "select_representative_chunks",
                "grounded_summary",
            ),
        )
    if CASUAL_CHAT_RE.fullmatch(text) or ASSISTANT_INTRO_RE.fullmatch(text):
        return RouterDecision(
            intent="casual_chat",
            confidence=0.98,
            reason="问题属于寒暄、致谢或助手能力交流，不需要检索企业知识库",
            workflow=("direct_llm_chat",),
        )
    return RouterDecision(
        intent="knowledge_query",
        confidence=0.85,
        reason="问题需要事实或专业知识，默认进入知识库检索问答链路",
        workflow=(
            "plan_retrieval",
            "hybrid_retrieval",
            "optional_rerank",
            "grounded_generation",
        ),
    )
