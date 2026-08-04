from __future__ import annotations

import re
from dataclasses import dataclass

from backend.core.config import Settings


@dataclass(frozen=True)
class QueryPlan:
    route: str
    top_k: int
    candidate_limit: int
    use_query_rewrite: bool
    reason: str


_COMPARE_RE = re.compile(r"(?:对比|比较|区别|差异|优缺点|vs\.?|versus)", re.IGNORECASE)
_BROAD_RE = re.compile(r"(?:总结|概述|综述|全面|系统介绍|有哪些|技术栈|发展|流程|架构|应用方向)", re.IGNORECASE)
_MULTIHOP_RE = re.compile(r"(?:为什么.*如何|原因.*措施|问题.*应对|关系|影响|推导|结合|分别说明)", re.IGNORECASE)
_EXACT_RE = re.compile(r"(?:[A-Z]{2,}[\w.-]*|\b\w+[_./:-]\w+\b|第\s*\d+\s*[章节页条]|\d+(?:\.\d+)+)")
_ENTITY_TOKEN_RE = re.compile(r"\b[A-Za-z][A-Za-z0-9.+#_-]{2,}\b")
_MULTI_ENTITY_TASK_RE = re.compile(r"(?:分别|各自|承担|职责|作用|组合|配合|协同)")
_PROCEDURE_RE = re.compile(
    r"(?:如何(?:实现|进行|完成|开始|训练|部署|操作|落地|微调|配置|安装|接入|"
    r"调用|使用|调试|排错|优化|调优|运行|启动|构建|开发|集成|迁移|备份|恢复|测试|"
    r"识别|解析|提取|录入|导入|上传|保存|评测|监控|排查|修复)|"
    r"怎么(?:做|配置|安装|接入|调用|使用|调试|排错|优化|运行|部署|测试|识别|解析|"
    r"提取|录入|导入|上传|评测|监控|排查|修复)|"
    r"怎样做|该怎么做|具体步骤|操作步骤|实施步骤|落地步骤|从哪里开始)"
)
_FINE_TUNING_RE = re.compile(r"(?:微调|fine[- ]?tun(?:e|ing)?|LoRA|QLoRA|SFT)", re.IGNORECASE)


def extract_query_entities(text: str) -> list[str]:
    if not _MULTI_ENTITY_TASK_RE.search(text):
        return []
    entities: list[str] = []
    seen: set[str] = set()
    for token in _ENTITY_TOKEN_RE.findall(text):
        normalized = token.lower()
        if normalized in seen:
            continue
        seen.add(normalized)
        entities.append(token)
    return entities if len(entities) >= 3 else []


def _is_multi_entity_question(text: str) -> bool:
    return bool(extract_query_entities(text))


def is_procedure_question(text: str) -> bool:
    return bool(_PROCEDURE_RE.search(text))


def is_fine_tuning_question(text: str) -> bool:
    return bool(_FINE_TUNING_RE.search(text))


def plan_query(settings: Settings, query: str, requested_top_k: int | None = None) -> QueryPlan:
    text = query.strip()
    base_k = max(2, settings.retrieval_top_k)
    broad_k = min(6, base_k + 2)
    if _is_multi_entity_question(text):
        route, adaptive_k, reason = "multi_hop", broad_k, "多个并列实体需要拆分检索并汇总各自职责"
    elif is_procedure_question(text):
        route, adaptive_k, reason = "multi_hop", broad_k, "操作型问题需要覆盖准备、执行、评测和部署步骤"
    elif _COMPARE_RE.search(text):
        route, adaptive_k, reason = "comparison", broad_k, "比较类问题需要覆盖多个对象及比较维度"
    elif _MULTIHOP_RE.search(text):
        route, adaptive_k, reason = "multi_hop", broad_k, "多条件或因果问题需要更广的证据覆盖"
    elif _BROAD_RE.search(text) or len(text) >= 80:
        route, adaptive_k, reason = "broad", broad_k, "概述类问题需要来自多个章节的证据"
    elif _EXACT_RE.search(text) or len(text) <= 14:
        route, adaptive_k, reason = "exact", min(3, base_k), "短问题或专有标识优先精确召回"
    else:
        route, adaptive_k, reason = "factual", base_k, "普通事实问题使用均衡召回"

    top_k = requested_top_k or (adaptive_k if settings.adaptive_top_k_enabled else settings.retrieval_top_k)
    top_k = max(2, min(20, top_k))
    candidate_multiplier = 5 if route in {"comparison", "multi_hop", "broad"} else 4
    return QueryPlan(
        route=route,
        top_k=top_k,
        candidate_limit=max(settings.retrieval_candidate_limit, top_k * candidate_multiplier),
        use_query_rewrite=settings.query_rewrite_enabled and route != "exact",
        reason=("用户指定 top_k；" + reason) if requested_top_k else reason,
    )
