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
    domain: str = "general"
    answer_template: str = "general"
    recommended_space_types: tuple[str, ...] = ()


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
TROUBLESHOOT_RE = re.compile(
    r"(?:报错|错误|异常|失败|不可用|连接不上|超时|崩溃|故障|排查|修复|"
    r"401|403|404|500|502|503|OOM|内存溢出|日志|error|exception|failed)",
    re.IGNORECASE,
)
API_RE = re.compile(
    r"(?:API|接口|endpoint|请求参数|响应字段|状态码|鉴权|token|header|"
    r"FastAPI|OpenAPI|Swagger|SDK|curl)",
    re.IGNORECASE,
)
PRODUCT_RE = re.compile(
    r"(?:产品|需求|业务|流程|退款|审批|负责人|用户规则|使用说明|权限申请|SLA)",
    re.IGNORECASE,
)
TECHNICAL_RE = re.compile(
    r"(?:架构|技术方案|配置|部署|代码|数据库|缓存|消息队列|Redis|MySQL|"
    r"Qdrant|Docker|Kubernetes|模型|RAG|Embedding|微调|性能优化)",
    re.IGNORECASE,
)


def _domain_route(text: str) -> tuple[str, str, tuple[str, ...], str]:
    if TROUBLESHOOT_RE.search(text):
        return (
            "troubleshooting",
            "troubleshooting",
            ("bug", "engineering"),
            "问题包含错误、异常或排查意图，优先检索故障记录与工程文档",
        )
    if API_RE.search(text):
        return (
            "api",
            "technical",
            ("api", "engineering"),
            "问题涉及接口、鉴权或调用参数，优先检索 API 与后端工程文档",
        )
    if PRODUCT_RE.search(text):
        return (
            "product",
            "process",
            ("product", "business"),
            "问题涉及业务规则或流程，优先检索产品与业务知识",
        )
    if TECHNICAL_RE.search(text):
        return (
            "technical",
            "technical",
            ("engineering", "api"),
            "问题属于技术方案或工程实践，优先检索研发知识",
        )
    return (
        "general",
        "general",
        ("general", "engineering", "api", "product", "bug", "business"),
        "未命中特定业务领域，使用全部可访问知识域",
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
            domain="general",
            answer_template="summary",
            recommended_space_types=(),
        )
    if CASUAL_CHAT_RE.fullmatch(text) or ASSISTANT_INTRO_RE.fullmatch(text):
        return RouterDecision(
            intent="casual_chat",
            confidence=0.98,
            reason="问题属于寒暄、致谢或助手能力交流，不需要检索企业知识库",
            workflow=("direct_llm_chat",),
            domain="general",
            answer_template="general",
            recommended_space_types=(),
        )
    domain, template, space_types, domain_reason = _domain_route(text)
    return RouterDecision(
        intent="knowledge_query",
        confidence=0.85,
        reason=domain_reason,
        workflow=(
            "plan_retrieval",
            "hybrid_retrieval",
            "optional_rerank",
            "grounded_generation",
        ),
        domain=domain,
        answer_template=template,
        recommended_space_types=space_types,
    )
