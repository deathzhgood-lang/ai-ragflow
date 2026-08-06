from backend.core.schemas import (
    DocumentSummary,
    QueryPlanView,
    RouterDecisionView,
    SourceView,
)


def document_view(document: dict) -> DocumentSummary:
    return DocumentSummary(**document)


def source_view(hit) -> SourceView:
    return SourceView(**hit.__dict__)


def plan_view(plan) -> QueryPlanView:
    return QueryPlanView(**plan.__dict__)


def router_view(decision) -> RouterDecisionView:
    return RouterDecisionView(
        intent=decision.intent,
        confidence=decision.confidence,
        reason=decision.reason,
        workflow=list(decision.workflow),
        domain=decision.domain,
        answer_template=decision.answer_template,
        recommended_space_types=list(decision.recommended_space_types),
    )
