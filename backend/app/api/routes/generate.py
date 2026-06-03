import logging
from fastapi import APIRouter, HTTPException, BackgroundTasks, Depends
from app.models.schemas import GenerateRequest, GenerateResponse, GenerateStatusResponse
from app.agents.graph import get_graph
from app.agents.state import AgentState
from app.utils.drive_storage import get_storage, DriveStorage
from pydantic import BaseModel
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
            current_state = initial_state
            
            # Use astream to process the pipeline step-by-step
            async for event in graph.astream(initial_state):
                for node_name, state in event.items():
                    # Accumulate state updates
                    current_state = {**current_state, **state}
                    
                    # Update status in the job store
                    progress = state.get("progress", _jobs[job_id].get("progress", 0))
                    status_msg = state.get("status", "processing")
                    
                    _jobs[job_id]["progress"] = progress
                    _jobs[job_id]["message"] = f"Agent '{node_name}' - {status_msg}"
                    
                    # Update files list status in real-time
                    if "raw_files" in state:
                        # Fetch node sets raw_files
                        _jobs[job_id]["files"] = [{"path": f["path"], "status": "scanning"} for f in state["raw_files"]]
                    elif "parsed_files" in state:
                        # Parse node sets parsed_files
                        _jobs[job_id]["files"] = [{"path": f["path"], "status": "parsing"} for f in state["parsed_files"]]
                    elif "documented_files" in state:
                        # Docstrings node sets documented_files
                        _jobs[job_id]["files"] = [
                            {
                                "path": f["path"],
                                "status": "done" if f.get("functions_documented", 0) > 0 or f.get("classes_documented", 0) > 0 else "parsing"
                            }
                            for f in state["documented_files"]
                        ]
                    
                    logger.info(f"[Pipeline Job {job_id}] Node: {node_name}, Progress: {progress}%, Status: {status_msg}")

            final_state = current_state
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

            # Mark files as all done in final stage
            if "files" in _jobs[job_id]:
                for f in _jobs[job_id]["files"]:
                    f["status"] = "done"

            _jobs[job_id]["status"]  = "done"
            _jobs[job_id]["progress"] = 100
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


@router.get("/jobs", response_model=list[dict])
async def list_jobs():
    """List all jobs and their statuses."""
    return [
        {"job_id": jid, "status": j["status"], "message": j["message"]}
        for jid, j in _jobs.items()
    ]


@router.get("/repos", response_model=list[str])
async def get_user_repositories(username: str = "admin", db: DriveStorage = Depends(get_storage)):
    """Fetch repositories for the linked GitHub/GitLab account (with mock fallback)."""
    from app.config import get_settings
    config = get_settings()
    
    repos = []
    
    # 1. Try to fetch from GitHub if github_token is set
    if config.github_token:
        try:
            from github import Github
            g = Github(config.github_token)
            repos = [repo.full_name for repo in g.get_user().get_repos()[:10]]
            if repos:
                return repos
        except Exception as e:
            logger.warning(f"Failed to fetch GitHub repos: {e}")
            
    # 2. Try to fetch from GitLab if gitlab_token is set
    if config.gitlab_token:
        try:
            import httpx
            headers = {"PRIVATE-TOKEN": config.gitlab_token}
            r = httpx.get("https://gitlab.com/api/v4/projects?membership=true&per_page=10", headers=headers)
            if r.status_code == 200:
                repos = [item["path_with_namespace"] for item in r.json()]
                if repos:
                    return repos
        except Exception as e:
            logger.warning(f"Failed to fetch GitLab repos: {e}")
            
    # 3. Fallback mock list representing developer repositories
    return [
        "nibir-ai/arxiv-research-assistant",
        "nibir-ai/autodoc-agent",
        "nibir-ai/smart-code-linter",
        "nibir-ai/llm-code-reviewer",
        "nibir-ai/developer-agent-workspace"
    ]


class PushRequest(BaseModel):
    repo_url: str
    readme_content: str
    api_docs_content: str


@router.post("/push")
async def push_documentation(request: PushRequest):
    """Commit and push documentation directly to the repository (GitHub or GitLab)."""
    from app.config import get_settings
    config = get_settings()
    
    provider = "github" if "github.com" in request.repo_url or "github" in request.repo_url else "gitlab"
    logger.info(f"Received push request for {request.repo_url} via {provider}")
    
    # 1. Handle GitHub Push
    if provider == "github" and config.github_token:
        try:
            from github import Github
            g = Github(config.github_token)
            
            from app.agents.node import _parse_repo_url
            _, owner, repo_name = _parse_repo_url(request.repo_url)
            
            repo = g.get_repo(f"{owner}/{repo_name}")
            branch_name = "documentation"
            
            default_branch = repo.default_branch
            sb = repo.get_branch(default_branch)
            
            try:
                repo.create_git_ref(ref=f"refs/heads/{branch_name}", sha=sb.commit.sha)
                logger.info(f"Created branch {branch_name}")
            except Exception:
                logger.info(f"Branch {branch_name} already exists")
                
            try:
                contents = repo.get_contents("README.md", ref=branch_name)
                repo.update_file("README.md", "docs: update auto-generated README.md [skip ci]", request.readme_content, contents.sha, branch=branch_name)
            except Exception:
                repo.create_file("README.md", "docs: create auto-generated README.md [skip ci]", request.readme_content, branch=branch_name)
                
            try:
                contents = repo.get_contents("docs/API_REFERENCE.md", ref=branch_name)
                repo.update_file("docs/API_REFERENCE.md", "docs: update auto-generated API reference [skip ci]", request.api_docs_content, contents.sha, branch=branch_name)
            except Exception:
                repo.create_file("docs/API_REFERENCE.md", "docs: create auto-generated API reference [skip ci]", request.api_docs_content, branch=branch_name)
                
            try:
                repo.create_pull(title="docs: AutoDoc Agent Generated Documentation", body="This PR adds auto-generated documentation including README.md and API reference docs.", head=branch_name, base=default_branch)
                return {"status": "success", "message": f"Successfully committed documentation to branch '{branch_name}' and created a Pull Request!"}
            except Exception:
                return {"status": "success", "message": f"Successfully committed documentation to branch '{branch_name}'."}
                
        except Exception as e:
            logger.error(f"Failed to push to GitHub: {e}", exc_info=True)
            raise HTTPException(status_code=500, detail=f"GitHub push failed: {str(e)}")
            
    # 2. Handle GitLab Push
    elif provider == "gitlab" and config.gitlab_token:
        try:
            import httpx
            import urllib.parse
            from app.agents.node import _parse_repo_url
            _, owner, repo_name = _parse_repo_url(request.repo_url)
            
            project_path = urllib.parse.quote_plus(f"{owner}/{repo_name}")
            headers = {"PRIVATE-TOKEN": config.gitlab_token}
            branch_name = "documentation"
            
            r_project = httpx.get(f"https://gitlab.com/api/v4/projects/{project_path}", headers=headers)
            if r_project.status_code != 200:
                raise Exception("Failed to fetch GitLab project details.")
            default_branch = r_project.json().get("default_branch", "main")
            
            r_branch = httpx.get(f"https://gitlab.com/api/v4/projects/{project_path}/repository/branches/{branch_name}", headers=headers)
            if r_branch.status_code != 200:
                r_create_branch = httpx.post(f"https://gitlab.com/api/v4/projects/{project_path}/repository/branches", 
                    headers=headers,
                    json={"branch": branch_name, "ref": default_branch}
                )
                if r_create_branch.status_code != 201:
                    raise Exception(f"Failed to create branch: {r_create_branch.text}")
            
            readme_exists = httpx.get(f"https://gitlab.com/api/v4/projects/{project_path}/repository/files/README.md/raw?ref={branch_name}", headers=headers).status_code == 200
            api_exists = httpx.get(f"https://gitlab.com/api/v4/projects/{project_path}/repository/files/docs%2FAPI_REFERENCE.md/raw?ref={branch_name}", headers=headers).status_code == 200
            
            commit_payload = {
                "branch": branch_name,
                "commit_message": "docs: add auto-generated documentation [skip ci]",
                "actions": [
                    {
                        "action": "update" if readme_exists else "create",
                        "file_path": "README.md",
                        "content": request.readme_content
                    },
                    {
                        "action": "update" if api_exists else "create",
                        "file_path": "docs/API_REFERENCE.md",
                        "content": request.api_docs_content
                    }
                ]
            }
            
            r_commit = httpx.post(f"https://gitlab.com/api/v4/projects/{project_path}/repository/commits",
                headers=headers,
                json=commit_payload
            )
            
            if r_commit.status_code != 201:
                raise Exception(f"GitLab commit failed: {r_commit.text}")
                
            mr_payload = {
                "source_branch": branch_name,
                "target_branch": default_branch,
                "title": "docs: AutoDoc Agent Generated Documentation"
            }
            httpx.post(f"https://gitlab.com/api/v4/projects/{project_path}/merge_requests",
                headers=headers,
                json=mr_payload
            )
            
            return {"status": "success", "message": f"Successfully committed documentation to GitLab branch '{branch_name}' and created a Merge Request!"}
            
        except Exception as e:
            logger.error(f"Failed to push to GitLab: {e}", exc_info=True)
            raise HTTPException(status_code=500, detail=f"GitLab push failed: {str(e)}")
            
    # 3. Handle Mock / Demo push
    else:
        import asyncio
        await asyncio.sleep(1.0)
        return {
            "status": "success", 
            "message": f"Demo Mode Success! Simulated git commit on branch 'documentation' and pushed to remote origin."
        }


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
        files    = job.get("files"),
    )