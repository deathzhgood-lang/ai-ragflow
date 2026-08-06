from fastapi import APIRouter, Depends, HTTPException

from backend.api.dependencies import editor, jobs, service, viewer
from backend.core.auth import Principal
from backend.core.schemas import EvaluationRunRequest, IndexJobView
from backend.evaluation.dataset import dataset_manifest
from backend.evaluation.evaluation_pipeline import load_evaluation_set, run_evaluation
from backend.evaluation.experiment_runner import ExperimentRunner
from backend.evaluation.models import RAGExperimentRequest


router = APIRouter(tags=["Evaluation"])


@router.get("/api/evaluation/questions")
def evaluation_questions(_principal: Principal = Depends(viewer)) -> dict:
    questions = load_evaluation_set()
    return {
        "name": "ai_standard_v1",
        "count": len(questions),
        "categories": sorted({item.category for item in questions}),
        "questions": [item.__dict__ for item in questions],
    }


@router.post("/api/evaluation/run")
def evaluate(
    request: EvaluationRunRequest,
    principal: Principal = Depends(viewer),
) -> dict:
    return run_evaluation(
        service,
        limit=request.limit,
        category=request.category,
        generate_answers=request.generate_answers,
        owner_id=principal.tenant_id,
    )


@router.get("/api/evaluation/datasets/{name}")
def evaluation_dataset(
    name: str,
    _principal: Principal = Depends(viewer),
) -> dict:
    try:
        return dataset_manifest(name)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/api/evaluation/experiments")
def run_parameter_experiment(
    request: RAGExperimentRequest,
    principal: Principal = Depends(editor),
) -> dict:
    try:
        return ExperimentRunner(service, principal.tenant_id).run(request)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post(
    "/api/evaluation/experiments/background",
    response_model=IndexJobView,
    status_code=202,
)
def run_parameter_experiment_background(
    request: RAGExperimentRequest,
    principal: Principal = Depends(editor),
) -> IndexJobView:
    payload = request.model_copy(deep=True)
    job = jobs.submit(
        kind="rag_evaluation",
        filename=payload.dataset,
        document_id=None,
        work=lambda: ExperimentRunner(service, principal.tenant_id).run(payload),
        owner_id=principal.tenant_id,
    )
    return IndexJobView(**job)


@router.get("/api/evaluation/experiments")
def list_parameter_experiments(
    principal: Principal = Depends(viewer),
) -> dict:
    results = ExperimentRunner(service, principal.tenant_id).list_results()
    return {"count": len(results), "results": results}


@router.get("/api/evaluation/experiments/{run_id}")
def get_parameter_experiment(
    run_id: str,
    principal: Principal = Depends(viewer),
) -> dict:
    result = ExperimentRunner(service, principal.tenant_id).get_result(run_id)
    if result is None:
        raise HTTPException(status_code=404, detail="实验结果不存在")
    return result
