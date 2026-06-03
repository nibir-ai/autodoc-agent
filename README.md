# AutoDoc Agent

> Multi-agent codebase documentation generator — reads any GitHub repo and writes full documentation.

Point it at any public Python or JavaScript/TypeScript repository. It autonomously generates README, API reference docs, and inline docstrings using a LangGraph multi-agent pipeline backed by local Ollama (or OpenAI).

## Architecture
GitHub Repo URL
→ [Agent 1] Fetch Repository     — GitHub API, raw file contents
→ [Agent 2] Parse Code Structure  — AST (Python) / Regex (JS/TS)
→ [Agent 3] Generate Docstrings   — LLM writes inline docs
→ [Agent 4] Write README          — LLM synthesizes project overview
→ [Agent 5] Generate API Docs     — LLM writes API reference
→ [Agent 6] Compile Output        — saves to /output

## MCP Servers

Two custom MCP servers expose the same functionality to external tools (Claude Desktop, etc.):

- **`github_server`** — `fetch_repo_files`, `get_file_content`, `get_repo_structure`
- **`filesystem_server`** — `write_doc_file`, `read_file`, `list_output_files`

## Stack

- **LangGraph** — agent orchestration
- **Ollama / OpenAI** — LLM generation
- **MCP** — Model Context Protocol servers
- **FastAPI** — REST API
- **Python AST** — Python code parsing

## Setup

```bash
python -m venv venv && venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
```

## Run

```bash
# API server
cd backend && uvicorn app.main:app --reload --port 8000

# Test the pipeline directly
python scripts/test_agent.py

# MCP servers (standalone)
python -m app.mcp_servers.github_server
python -m app.mcp_servers.filesystem_server
```

## API

- `POST /api/v1/generate/` — start doc generation for a repo
- `GET  /api/v1/generate/{job_id}` — poll job status + result
- `GET  /health` — health check

## Status

🚧 In active development