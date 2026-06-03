import logging
from fastapi import APIRouter, HTTPException, BackgroundTasks
from app.models.schemas import GenerateRequest, GenerateResponse, GenerateStatusResponse
from app.agents.graph import get_graph
from app.agents.state import AgentState
import uuid

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/generate", tags=["generate"])

# ── In-memory job store (replace with Redis for production) ───────────────────
_jobs: dict[str, dict] = {}


def _run_pipeline(job_id: str, request: GenerateRequest):
    """Background task — runs the LangGraph pipeline."""
    import asyncio

    async def _run():
        _jobs[job_id]["status"] = "running"
        _jobs[job_id]["message"] = "Pipeline started"

        graph = get_graph()

        initial_state: AgentState = {
            "repo_url":           request.repo_url,
            "language":           request.language,
            "include_docstrings": request.include_docstrings,
            "include_readme":     request.include_readme,
            "include_api_docs":   request.include_api_docs,
            "max_files":          request.max_files,
            "repo_name":          "",
            "raw_files":          [],
            "parsed_files":       [],
            "documented_files":   [],
            "readme_content":     "",
            "api_docs_content":   "",
            "status":             "fetching",
            "progress":           0,
            "error":              None,
            "messages":           [],
        }

        try:
            final_state = await graph.ainvoke(initial_state)

            if final_state.get("status") == "error":
                _jobs[job_id]["status"]  = "error"
                _jobs[job_id]["message"] = final_state.get("error", "Unknown error")
                return

            documented = final_state.get("documented_files", [])
            parsed     = final_state.get("parsed_files", [])

            result = GenerateResponse(
                repo_url        = request.repo_url,
                repo_name       = final_state.get("repo_name", ""),
                status          = "done",
                files_processed = len(documented),
                readme_content  = final_state.get("readme_content", ""),
                api_docs_content= final_state.get("api_docs_content", ""),
                file_docs       = [
                    {
                        "path":                 d["path"],
                        "language":             d["language"],
                        "original_content":     d.get("original_content", ""),
                        "documented_content":   d.get("documented_content", ""),
                        "functions_documented": d.get("functions_documented", 0),
                        "classes_documented":   d.get("classes_documented", 0),
                    }
                    for d in documented
                ],
                total_functions = sum(len(p["functions"]) for p in parsed),
                total_classes   = sum(len(p["classes"]) for p in parsed),
            )

            _jobs[job_id]["status"]  = "done"
            _jobs[job_id]["message"] = f"Done — {len(documented)} files documented"
            _jobs[job_id]["result"]  = result

        except Exception as e:
            logger.error(f"Pipeline error for job {job_id}: {e}", exc_info=True)
            _jobs[job_id]["status"]  = "error"
            _jobs[job_id]["message"] = str(e)

    asyncio.run(_run())


@router.post("/", response_model=GenerateStatusResponse, status_code=202)
async def start_generation(
    request: GenerateRequest,
    background_tasks: BackgroundTasks,
):
    """Start the documentation generation pipeline for a GitHub repository."""
    job_id = str(uuid.uuid4())[:8]
    _jobs[job_id] = {
        "status":  "pending",
        "progress": 0,
        "message": "Job queued",
        "result":  None,
    }

    background_tasks.add_task(_run_pipeline, job_id, request)

    return GenerateStatusResponse(
        job_id   = job_id,
        status   = "pending",
        progress = 0,
        message  = "Documentation generation started",
    )


@router.get("/{job_id}", response_model=GenerateStatusResponse)
async def get_job_status(job_id: str):
    """Poll job status and retrieve result when done."""
    if job_id not in _jobs:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")

    job = _jobs[job_id]
    return GenerateStatusResponse(
        job_id   = job_id,
        status   = job["status"],
        progress = job.get("progress", 0),
        message  = job.get("message", ""),
        result   = job.get("result"),
    )


@router.get("/", response_model=list[dict])
async def list_jobs():
    """List all jobs and their statuses."""
    return [
        {"job_id": jid, "status": j["status"], "message": j["message"]}
        for jid, j in _jobs.items()
    ]