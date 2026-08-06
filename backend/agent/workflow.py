from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from backend.core.schemas import ChatMessage
from backend.rag.generation import (
    PROCESS_SYSTEM_PROMPT,
    SUMMARY_SYSTEM_PROMPT,
    TECHNICAL_SYSTEM_PROMPT,
    TROUBLESHOOTING_SYSTEM_PROMPT,
    answer_question,
)
from backend.rag.retrieval import SearchHit

from .general_chat import answer_general_chat
from .intent_classifier import QueryPlan, plan_query
from .router import RouterDecision, classify_intent

if TYPE_CHECKING:
    from backend.rag.pipeline import RAGService


@dataclass
class WorkflowResult:
    answer: str
    hits: list[SearchHit]
    grounded: bool
    mode: str
    plan: QueryPlan
    router: RouterDecision


class RouterAgent:
    """Controlled three-route workflow without autonomous tool planning."""

    def __init__(self, service: RAGService) -> None:
        self.service = service

    def execute(
        self,
        question: str,
        history: list[ChatMessage],
        top_k: int | None = None,
        document_ids: list[str] | None = None,
        owner_id: str = "local-demo",
        decision: RouterDecision | None = None,
    ) -> WorkflowResult:
        decision = decision or classify_intent(question, document_ids)
        if decision.intent == "casual_chat":
            answer, mode = answer_general_chat(
                self.service.settings,
                question,
                history,
            )
            return WorkflowResult(
                answer=answer,
                hits=[],
                grounded=False,
                mode=mode,
                plan=plan_query(self.service.settings, question, top_k),
                router=decision,
            )
        if decision.intent == "document_summary":
            return self._summarize_document(
                decision,
                question,
                history,
                top_k,
                document_ids,
                owner_id,
            )

        answer, hits, grounded, mode, plan = self.service.chat_detailed(
            question,
            history,
            top_k,
            document_ids,
            owner_id,
            self._system_prompt(decision.answer_template),
        )
        return WorkflowResult(answer, hits, grounded, mode, plan, decision)

    @staticmethod
    def route(
        question: str,
        document_ids: list[str] | None = None,
    ) -> RouterDecision:
        return classify_intent(question, document_ids)

    @staticmethod
    def _system_prompt(answer_template: str) -> str | None:
        return {
            "technical": TECHNICAL_SYSTEM_PROMPT,
            "troubleshooting": TROUBLESHOOTING_SYSTEM_PROMPT,
            "process": PROCESS_SYSTEM_PROMPT,
        }.get(answer_template)

    def _summarize_document(
        self,
        decision: RouterDecision,
        question: str,
        history: list[ChatMessage],
        top_k: int | None,
        document_ids: list[str] | None,
        owner_id: str,
    ) -> WorkflowResult:
        plan = plan_query(self.service.settings, question, top_k or 12)
        documents = self._resolve_documents(question, document_ids, owner_id)
        if not documents:
            return WorkflowResult(
                answer=(
                    "请先明确要总结的文档。你可以在界面中选择文档，"
                    "或在问题中写出完整文件名。"
                ),
                hits=[],
                grounded=False,
                mode="extractive-demo",
                plan=plan,
                router=decision,
            )

        hits = self._representative_hits(
            documents,
            max_chunks=min(3, plan.top_k),
            owner_id=owner_id,
        )
        if not hits:
            return WorkflowResult(
                answer="所选文档没有可用于总结的文本切片。",
                hits=[],
                grounded=False,
                mode="extractive-demo",
                plan=plan,
                router=decision,
            )
        prompt = (
            f"{question}\n\n请总结所选文档的主题、核心观点、关键方法和结论；"
            "仅依据提供的文档证据，保持结构清晰，并保留引用。"
            "总计不超过 220 个汉字，优先覆盖关键信息并完整收尾。"
        )
        for hit in hits:
            hit.content = hit.content[:260]
        answer, mode = answer_question(
            self.service.settings,
            prompt,
            history,
            hits,
            max_tokens=280,
            max_continuations=0,
            system_prompt=SUMMARY_SYSTEM_PROMPT,
        )
        return WorkflowResult(answer, hits, True, mode, plan, decision)

    def _resolve_documents(
        self,
        question: str,
        document_ids: list[str] | None,
        owner_id: str,
    ) -> list[dict]:
        available = self.service.list_documents(owner_id)
        if document_ids:
            allowed = set(document_ids)
            return [
                document for document in available if document["id"] in allowed
            ][:3]

        normalized_question = self._normalize(question)
        matched = []
        for document in available:
            filename = document["name"]
            stem = Path(filename).stem
            if (
                self._normalize(filename) in normalized_question
                or self._normalize(stem) in normalized_question
            ):
                matched.append(document)
        if matched:
            return matched[:3]
        return available if len(available) == 1 else []

    def _representative_hits(
        self,
        documents: list[dict],
        max_chunks: int,
        owner_id: str,
    ) -> list[SearchHit]:
        selected_rows: list[dict] = []
        per_document = max(2, max_chunks // len(documents))
        for document in documents:
            rows = self.service.db.list_chunks(document["id"], owner_id)
            if len(rows) <= per_document:
                selected_rows.extend(rows)
                continue
            positions = {
                round(index * (len(rows) - 1) / (per_document - 1))
                for index in range(per_document)
            }
            selected_rows.extend(rows[position] for position in sorted(positions))

        names = {document["id"]: document["name"] for document in documents}
        return [
            SearchHit(
                chunk_id=row["id"],
                document_id=row["document_id"],
                document_name=names[row["document_id"]],
                chunk_index=row["chunk_index"],
                heading=row.get("heading"),
                page_start=row.get("page_start"),
                page_end=row.get("page_end"),
                content=row["content"],
                score=1.0,
                semantic_score=1.0,
                keyword_score=0.0,
                rerank_score=None,
            )
            for row in selected_rows[:max_chunks]
        ]

    @staticmethod
    def _normalize(value: str) -> str:
        return re.sub(r"[^\w\u3400-\u9fff]+", "", value).lower()
