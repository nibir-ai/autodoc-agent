"""
LangGraph agent nodes — each node is one step in the pipeline.
"""
import logging
import re
import httpx
import base64
from typing import Optional

from langchain_core.messages import HumanMessage, AIMessage

from app.agents.state import AgentState, CodeFile, ParsedFile, DocumentedFile
from app.parsers.python_parser import parse_python
from app.parsers.js_parser import parse_javascript
from app.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

SUPPORTED_EXTENSIONS = {
    ".py":   "python",
    ".js":   "javascript",
    ".ts":   "typescript",
    ".tsx":  "typescript",
    ".jsx":  "javascript",
}

MAX_FILE_SIZE = 50_000  # chars — skip very large files


# ── Helper: build LLM ─────────────────────────────────────────────────────────

def _get_llm():
    if settings.llm_provider == "ollama":
        from langchain_ollama import ChatOllama
        return ChatOllama(
            model=settings.ollama_model,
            base_url=settings.ollama_base_url,
            temperature=0.1,
        )
    else:
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(
            model=settings.openai_model,
            api_key=settings.openai_api_key,
            temperature=0.1,
        )


# ── Helper: GitHub API ────────────────────────────────────────────────────────

def _parse_repo_url(url: str) -> tuple[str, str]:
    """Extract owner and repo name from GitHub URL."""
    url = url.rstrip("/").replace(".git", "")
    parts = url.replace("https://github.com/", "").replace("http://github.com/", "")
    parts = parts.split("/")
    if len(parts) < 2:
        raise ValueError(f"Invalid GitHub URL: {url}")
    return parts[0], parts[1]


async def _fetch_github_tree(owner: str, repo: str, token: str = "") -> list[dict]:
    """Fetch the full file tree of a GitHub repo."""
    headers = {"Accept": "application/vnd.github.v3+json"}
    if token:
        headers["Authorization"] = f"token {token}"

    async with httpx.AsyncClient(timeout=30.0) as client:
        # Try main branch first, then master
        for branch in ["main", "master"]:
            url = f"https://api.github.com/repos/{owner}/{repo}/git/trees/{branch}?recursive=1"
            r = await client.get(url, headers=headers)
            if r.status_code == 200:
                return r.json().get("tree", [])

    return []


async def _fetch_file_content(owner: str, repo: str, path: str, token: str = "") -> Optional[str]:
    """Fetch the content of a single file from GitHub."""
    headers = {"Accept": "application/vnd.github.v3+json"}
    if token:
        headers["Authorization"] = f"token {token}"

    url = f"https://api.github.com/repos/{owner}/{repo}/contents/{path}"

    async with httpx.AsyncClient(timeout=15.0) as client:
        r = await client.get(url, headers=headers)
        if r.status_code != 200:
            return None

        data = r.json()
        if data.get("encoding") == "base64":
            return base64.b64decode(data["content"]).decode("utf-8", errors="replace")
        return data.get("content", "")


# ── Node 1: Fetch repository ──────────────────────────────────────────────────

async def fetch_repository(state: AgentState) -> dict:
    """Fetch code files from GitHub repository."""
    logger.info(f"[fetch] Fetching {state['repo_url']}")

    try:
        owner, repo_name = _parse_repo_url(state["repo_url"])
        tree = await _fetch_github_tree(owner, repo_name, settings.github_token)

        if not tree:
            return {
                "status": "error",
                "error": f"Could not fetch repository tree. Check the URL and try again.",
                "progress": 0,
            }

        # Filter to supported code files
        code_files = [
            item for item in tree
            if item.get("type") == "blob"
            and any(item["path"].endswith(ext) for ext in SUPPORTED_EXTENSIONS)
            and not any(
                skip in item["path"]
                for skip in ["node_modules/", ".git/", "dist/", "build/", "__pycache__/", "venv/"]
            )
        ]

        # Respect max_files limit
        code_files = code_files[: state.get("max_files", 30)]

        if not code_files:
            return {
                "status": "error",
                "error": "No supported code files found (Python/JS/TS).",
                "progress": 0,
            }

        logger.info(f"[fetch] Found {len(code_files)} code files")

        # Fetch file contents
        raw_files: list[CodeFile] = []
        for item in code_files:
            content = await _fetch_file_content(owner, repo_name, item["path"], settings.github_token)
            if content and len(content) <= MAX_FILE_SIZE:
                ext = "." + item["path"].rsplit(".", 1)[-1]
                raw_files.append({
                    "path":     item["path"],
                    "content":  content,
                    "language": SUPPORTED_EXTENSIONS.get(ext, "unknown"),
                })

        logger.info(f"[fetch] Successfully fetched {len(raw_files)} files")

        return {
            "repo_name":  repo_name,
            "raw_files":  raw_files,
            "status":     "parsing",
            "progress":   20,
            "error":      None,
            "messages":   [HumanMessage(content=f"Fetched {len(raw_files)} files from {repo_name}")],
        }

    except Exception as e:
        logger.error(f"[fetch] Error: {e}")
        return {"status": "error", "error": str(e), "progress": 0}


# ── Node 2: Parse code structure ──────────────────────────────────────────────

async def parse_code_structure(state: AgentState) -> dict:
    """Parse code files using AST/regex to extract structure."""
    logger.info(f"[parse] Parsing {len(state.get('raw_files', []))} files")

    parsed_files: list[ParsedFile] = []

    for f in state.get("raw_files", []):
        if f["language"] == "python":
            structure = parse_python(f["content"])
        elif f["language"] in ("javascript", "typescript"):
            structure = parse_javascript(f["content"])
        else:
            structure = {"functions": [], "classes": [], "imports": [], "module_docstring": None}

        parsed_files.append({
            "path":             f["path"],
            "language":         f["language"],
            "functions":        structure.get("functions", []),
            "classes":          structure.get("classes", []),
            "imports":          structure.get("imports", []),
            "module_docstring": structure.get("module_docstring"),
        })

    total_funcs   = sum(len(p["functions"]) for p in parsed_files)
    total_classes = sum(len(p["classes"]) for p in parsed_files)

    logger.info(f"[parse] Found {total_funcs} functions, {total_classes} classes")

    return {
        "parsed_files": parsed_files,
        "status":       "generating_docstrings",
        "progress":     40,
        "messages":     [AIMessage(content=f"Parsed {len(parsed_files)} files: {total_funcs} functions, {total_classes} classes")],
    }


# ── Node 3: Generate docstrings ───────────────────────────────────────────────

async def generate_docstrings(state: AgentState) -> dict:
    """Use LLM to generate docstrings for undocumented functions/classes."""

    if not state.get("include_docstrings", True):
        return {"documented_files": [], "status": "writing_readme", "progress": 60}

    logger.info("[docstrings] Generating docstrings...")
    llm = _get_llm()
    documented_files: list[DocumentedFile] = []

    for pf in state.get("parsed_files", []):
        # Find items that need docstrings
        undoc_funcs = [
            f for f in pf["functions"]
            if not f.get("docstring") and f["name"] not in ("__init__", "__str__", "__repr__")
        ]
        undoc_classes = [
            c for c in pf["classes"]
            if not c.get("docstring")
        ]

        if not undoc_funcs and not undoc_classes:
            # Already documented — keep as is
            raw = next((r for r in state["raw_files"] if r["path"] == pf["path"]), None)
            documented_files.append({
                "path":                 pf["path"],
                "language":             pf["language"],
                "original_content":     raw["content"] if raw else "",
                "documented_content":   raw["content"] if raw else "",
                "functions_documented": 0,
                "classes_documented":   0,
            })
            continue

        # Build prompt
        items_desc = []
        for fn in undoc_funcs[:5]:  # limit to 5 per file to avoid token overflow
            args_str = ", ".join(fn["args"])
            items_desc.append(
                f"Function: {fn['name']}({args_str})\n"
                f"Source:\n```\n{fn['source'][:400]}\n```"
            )
        for cls in undoc_classes[:3]:
            items_desc.append(
                f"Class: {cls['name']}\n"
                f"Methods: {[m['name'] for m in cls.get('methods', [])]}\n"
                f"Source:\n```\n{cls['source'][:400]}\n```"
            )

        prompt = (
            f"You are a documentation expert. Generate concise, accurate docstrings "
            f"for the following {pf['language']} code items.\n\n"
            + "\n\n---\n\n".join(items_desc)
            + "\n\nFor each item, write a docstring in the standard format for "
            f"{pf['language']} (Google style for Python, JSDoc for JS/TS). "
            "Be concise but complete. Include parameters and return types if clear from context."
        )

        try:
            response = await llm.ainvoke(prompt)
            doc_content = response.content if hasattr(response, "content") else str(response)
        except Exception as e:
            logger.warning(f"[docstrings] LLM error for {pf['path']}: {e}")
            doc_content = ""

        raw = next((r for r in state["raw_files"] if r["path"] == pf["path"]), None)
        documented_files.append({
            "path":                 pf["path"],
            "language":             pf["language"],
            "original_content":     raw["content"] if raw else "",
            "documented_content":   raw["content"] if raw else "",  # TODO: inject docstrings
            "functions_documented": len(undoc_funcs),
            "classes_documented":   len(undoc_classes),
            "_docstring_text":      doc_content,  # store for README generation
        })

    total_funcs_doc   = sum(f["functions_documented"] for f in documented_files)
    total_classes_doc = sum(f["classes_documented"] for f in documented_files)

    logger.info(f"[docstrings] Documented {total_funcs_doc} functions, {total_classes_doc} classes")

    return {
        "documented_files": documented_files,
        "status":           "writing_readme",
        "progress":         60,
        "messages":         [AIMessage(content=f"Generated docstrings for {total_funcs_doc} functions, {total_classes_doc} classes")],
    }


# ── Node 4: Write README ──────────────────────────────────────────────────────

async def write_readme(state: AgentState) -> dict:
    """Use LLM to generate a comprehensive README.md."""

    if not state.get("include_readme", True):
        return {"readme_content": "", "status": "generating_api_docs", "progress": 75}

    logger.info("[readme] Generating README...")
    llm = _get_llm()

    # Build project summary from parsed structure
    parsed = state.get("parsed_files", [])
    all_functions = []
    all_classes   = []
    all_imports   = []

    for pf in parsed:
        all_functions.extend([f["name"] for f in pf["functions"]])
        all_classes.extend([c["name"] for c in pf["classes"]])
        all_imports.extend(pf.get("imports", []))

    # Detect key dependencies from imports
    unique_imports = list(set(all_imports))[:20]
    file_list = [pf["path"] for pf in parsed[:15]]

    prompt = (
        f"You are a technical writer. Generate a comprehensive README.md for this repository.\n\n"
        f"Repository: {state.get('repo_name', 'Unknown')}\n"
        f"URL: {state['repo_url']}\n"
        f"Files: {', '.join(file_list)}\n"
        f"Key classes: {', '.join(all_classes[:10])}\n"
        f"Key functions: {', '.join(all_functions[:15])}\n"
        f"Dependencies detected: {', '.join(unique_imports[:10])}\n\n"
        "Write a README.md with these sections:\n"
        "1. Project title and one-line description\n"
        "2. Features (bullet list)\n"
        "3. Installation (pip install or npm install based on detected language)\n"
        "4. Usage (code example)\n"
        "5. Project structure (tree format)\n"
        "6. Key components description\n\n"
        "Use proper Markdown. Be concise but informative."
    )

    try:
        response = await llm.ainvoke(prompt)
        readme = response.content if hasattr(response, "content") else str(response)
    except Exception as e:
        logger.error(f"[readme] LLM error: {e}")
        readme = f"# {state.get('repo_name', 'Project')}\n\nAuto-generated documentation.\n"

    logger.info("[readme] README generated")

    return {
        "readme_content": readme,
        "status":         "generating_api_docs",
        "progress":       75,
        "messages":       [AIMessage(content="README.md generated")],
    }


# ── Node 5: Generate API docs ─────────────────────────────────────────────────

async def generate_api_docs(state: AgentState) -> dict:
    """Use LLM to generate API reference documentation."""

    if not state.get("include_api_docs", True):
        return {"api_docs_content": "", "status": "compiling", "progress": 90}

    logger.info("[api_docs] Generating API docs...")
    llm = _get_llm()

    parsed = state.get("parsed_files", [])

    # Build a concise API surface
    api_items = []
    for pf in parsed:
        for fn in pf["functions"][:5]:
            args_str = ", ".join(fn["args"])
            ret = fn.get("returns", "")
            api_items.append(
                f"### `{fn['name']}({args_str})`{' → ' + ret if ret else ''}\n"
                f"File: `{pf['path']}`\n"
                f"{'*' + fn['docstring'] + '*' if fn.get('docstring') else ''}"
            )
        for cls in pf["classes"][:3]:
            methods_str = ", ".join(m["name"] for m in cls.get("methods", [])[:5])
            api_items.append(
                f"### `class {cls['name']}`\n"
                f"File: `{pf['path']}`\n"
                f"Methods: `{methods_str}`\n"
                f"{'*' + cls['docstring'] + '*' if cls.get('docstring') else ''}"
            )

    if not api_items:
        return {
            "api_docs_content": "# API Reference\n\nNo public API detected.\n",
            "status":           "compiling",
            "progress":         90,
        }

    prompt = (
        f"Generate a clean API Reference document in Markdown for {state.get('repo_name', 'this project')}.\n\n"
        "Format each item with:\n"
        "- Function/class signature\n"
        "- Description\n"
        "- Parameters table (if applicable)\n"
        "- Return value\n"
        "- Example usage (brief)\n\n"
        "Items to document:\n\n"
        + "\n\n".join(api_items[:20])
    )

    try:
        response = await llm.ainvoke(prompt)
        api_docs = response.content if hasattr(response, "content") else str(response)
    except Exception as e:
        logger.error(f"[api_docs] LLM error: {e}")
        api_docs = "# API Reference\n\n" + "\n\n".join(api_items)

    logger.info("[api_docs] API docs generated")

    return {
        "api_docs_content": api_docs,
        "status":           "compiling",
        "progress":         90,
        "messages":         [AIMessage(content="API documentation generated")],
    }


# ── Node 6: Compile output ────────────────────────────────────────────────────

async def compile_output(state: AgentState) -> dict:
    """Assemble final output and save to disk."""
    import os

    output_dir = os.path.join(
        settings.output_dir,
        state.get("repo_name", "output").replace("/", "_"),
    )
    os.makedirs(output_dir, exist_ok=True)

    # Save README
    if state.get("readme_content"):
        with open(os.path.join(output_dir, "README.md"), "w", encoding="utf-8") as f:
            f.write(state["readme_content"])

    # Save API docs
    if state.get("api_docs_content"):
        with open(os.path.join(output_dir, "API_REFERENCE.md"), "w", encoding="utf-8") as f:
            f.write(state["api_docs_content"])

    # Save documented files summary
    summary_lines = [f"# Documentation Summary — {state.get('repo_name', '')}\n"]
    for df in state.get("documented_files", []):
        summary_lines.append(
            f"- `{df['path']}` — "
            f"{df['functions_documented']} functions, {df['classes_documented']} classes documented"
        )

    with open(os.path.join(output_dir, "SUMMARY.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(summary_lines))

    logger.info(f"[compile] Output saved to {output_dir}")

    return {
        "status":   "done",
        "progress": 100,
        "messages": [AIMessage(content=f"Documentation complete. Saved to {output_dir}")],
    }


# ── Error handler ─────────────────────────────────────────────────────────────

async def handle_error(state: AgentState) -> dict:
    """Graceful error handling node."""
    error = state.get("error", "Unknown error")
    logger.error(f"[error] Pipeline failed: {error}")
    return {
        "status":   "error",
        "progress": 0,
        "messages": [AIMessage(content=f"Pipeline failed: {error}")],
    }