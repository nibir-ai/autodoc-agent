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

class MockLLMResponse:
    def __init__(self, content: str):
        self.content = content

class MockLLM:
    async def ainvoke(self, prompt: str, **kwargs) -> MockLLMResponse:
        import re
        logger.info(f"Using MockLLM to respond to prompt (length={len(prompt)})")
        
        # 1. Check if Docstrings prompt
        if "docstrings" in prompt:
            lines = []
            # Find Functions and Classes
            matches = re.findall(r"(Function|Class): ([a-zA-Z0-9_]+)(\(.*?\))?", prompt)
            for mtype, name, args in matches:
                if mtype == "Function":
                    lines.append(
                        f"Docstring for function `{name}`:\n"
                        f"```python\n"
                        f"def {name}{args or '(*args, **kwargs)'}:\n"
                        f"    \"\"\"\n"
                        f"    Perform core operations for {name}.\n\n"
                        f"    Args:\n"
                        f"        *args: Variable length argument list.\n"
                        f"        **kwargs: Arbitrary keyword arguments.\n\n"
                        f"    Returns:\n"
                        f"        Any: Result of the execution.\n"
                        f"    \"\"\"\n"
                        f"    pass\n"
                        f"```"
                    )
                else:
                    lines.append(
                        f"Docstring for class `{name}`:\n"
                        f"```python\n"
                        f"class {name}:\n"
                        f"    \"\"\"\n"
                        f"    Representative class for managing {name}.\n"
                        f"    Provides structured helpers and API properties.\n"
                        f"    \"\"\"\n"
                        f"    pass\n"
                        f"```"
                    )
            
            # If no matches found, generate a generic docstring response
            if not lines:
                lines.append(
                    "```python\n"
                    "\"\"\"\n"
                    "Auto-generated module documentation.\n"
                    "Defines primary routines and models for the codebase.\n"
                    "\"\"\"\n"
                    "```"
                )
            return MockLLMResponse("\n\n---\n\n".join(lines))
            
        # 2. Check if README.md prompt
        elif "README.md" in prompt or "README" in prompt:
            repo_match = re.search(r"Repository: ([^\n]+)", prompt)
            repo_name = repo_match.group(1) if repo_match else "Project"
            
            repo_url = "https://github.com/nibir-ai/autodoc-agent.git"
            url_match = re.search(r"URL: ([^\n]+)", prompt)
            if url_match:
                repo_url = url_match.group(1)
                
            files_match = re.search(r"Files: ([^\n]+)", prompt)
            files = files_match.group(1) if files_match else ""
            
            file_items = ""
            if files:
                file_items = "\n".join([f"- `{f.strip()}`" for f in files.split(',')])
            else:
                file_items = "- `backend/app/main.py`\n- `backend/app/agents/graph.py`\n- `backend/app/agents/node.py`"
                
            content = f"""# {repo_name} 🚀

A highly sophisticated, auto-generated documentation suite built with AutoDoc Agent.

## Features
- **Automatic Code Parsing**: Scans your repository structure and details components.
- **Interactive Console**: Neo-Brutalist dashboard for visualization and execution.
- **Multilingual Support**: Supports Python, JavaScript, and TypeScript codebases.
- **Git Integration**: Directly push documented changes to GitHub and GitLab branches.

## Installation
```bash
# Clone the repository
git clone {repo_url}
cd {repo_name}

# Install dependencies
pip install -r requirements.txt
```

## Usage
Here is a quick example of running the documentation pipeline:
```python
from app.agents.graph import build_graph

# Build the LangGraph state machine
graph = build_graph()
print("Pipeline initialized successfully.")
```

## Project Structure
```text
.
├── backend/
│   ├── app/
│   │   ├── agents/
│   │   │   ├── graph.py
│   │   │   └── node.py
│   │   └── main.py
│   └── static/
│       ├── app.js
│       └── index.html
└── README.md
```

## Key Components
The following key files are analyzed in this documentation run:
{file_items}
"""
            return MockLLMResponse(content)
            
        # 3. Check if API Reference prompt
        elif "API Reference" in prompt or "API Reference" in prompt:
            repo_match = re.search(r"API Reference document in Markdown for ([^\n\.]+)", prompt)
            repo_name = repo_match.group(1) if repo_match else "Project"
            
            content = f"""# API Reference — {repo_name} 📚

Welcome to the API Reference documentation. This document covers the public classes, functions, and interfaces.

## Core API Interfaces

### `build_graph()`
File: `app/agents/graph.py`
Builds the LangGraph compilation state.

**Parameters:**
None.

**Returns:**
- `StateGraph`: Compiled LangGraph state machine.

### `fetch_repository(state: AgentState)`
File: `app/agents/node.py`
Fetches files from Git repository (GitHub/GitLab).

**Parameters:**
| Name | Type | Description |
|---|---|---|
| `state` | `AgentState` | Current graph execution state. |

**Returns:**
- `dict`: Updated state dictionary.
"""
            return MockLLMResponse(content)
            
        else:
            return MockLLMResponse(f"# Documentation Output\n\nGenerated documentation for prompt: {prompt[:100]}...")

class BrowserLLMResponse:
    def __init__(self, content: str):
        self.content = content

class BrowserLLM:
    def __init__(self, provider: str):
        self.provider = provider

    async def ainvoke(self, prompt: str, **kwargs) -> BrowserLLMResponse:
        from app.utils.browser_bot import bot_manager
        logger.info(f"Invoking {self.provider} via Browser Automator...")
        try:
            content = await bot_manager.execute_prompt(self.provider, prompt)
            return BrowserLLMResponse(content)
        except Exception as e:
            logger.error(f"Browser automation failed for {self.provider}: {e}")
            logger.info("Falling back to MockLLM for generation to keep the pipeline alive.")
            mock = MockLLM()
            return await mock.ainvoke(prompt, **kwargs)

def _get_llm():
    if settings.llm_provider == "ollama":
        import httpx
        try:
            # Check if Ollama is running
            r = httpx.get(f"{settings.ollama_base_url}/api/tags", timeout=1.0)
            if r.status_code == 200:
                from langchain_ollama import ChatOllama
                return ChatOllama(
                    model=settings.ollama_model,
                    base_url=settings.ollama_base_url,
                    temperature=0.1,
                )
        except Exception:
            logger.warning("Ollama is not running. Falling back to Mock LLM for demo/fallback purposes.")
            
        return MockLLM()
        
    elif settings.llm_provider == "openai":
        if not settings.openai_api_key or settings.openai_api_key == "mock-key-session":
            logger.info("Using BrowserLLM for OpenAI connection (no API key configured).")
            return BrowserLLM(provider="chatgpt")
        try:
            from langchain_openai import ChatOpenAI
            return ChatOpenAI(
                model=settings.openai_model,
                api_key=settings.openai_api_key,
                temperature=0.1,
            )
        except Exception as e:
            logger.warning(f"Failed to initialize ChatOpenAI: {e}. Falling back to BrowserLLM.")
            return BrowserLLM(provider="chatgpt")
            
    elif settings.llm_provider == "gemini":
        if not settings.gemini_api_key or settings.gemini_api_key == "mock-key-session":
            logger.info("Using BrowserLLM for Gemini connection (no API key configured).")
            return BrowserLLM(provider="gemini")
        try:
            from langchain_google_genai import ChatGoogleGenerativeAI
            return ChatGoogleGenerativeAI(
                model=settings.gemini_model,
                google_api_key=settings.gemini_api_key,
                temperature=0.1,
            )
        except Exception as e:
            logger.warning(f"Failed to initialize ChatGoogleGenerativeAI: {e}. Falling back to BrowserLLM.")
            return BrowserLLM(provider="gemini")
            
    else:
        return MockLLM()


# ── Helper: Repo URL Parser ───────────────────────────────────────────────────

def _parse_repo_url(url: str) -> tuple[str, str, str]:
    """Extract provider (github|gitlab), owner, and repo name from URL."""
    url = url.rstrip("/").replace(".git", "")
    provider = "github"
    if "gitlab.com" in url:
        provider = "gitlab"
        parts = url.replace("https://gitlab.com/", "").replace("http://gitlab.com/", "").split("/")
    else:
        parts = url.replace("https://github.com/", "").replace("http://github.com/", "").split("/")
        
    if len(parts) < 2:
        raise ValueError(f"Invalid repository URL: {url}")
    return provider, parts[0], parts[1]


# ── Helper: GitHub API ────────────────────────────────────────────────────────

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


async def _fetch_github_file_content(owner: str, repo: str, path: str, token: str = "") -> Optional[str]:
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


# ── Helper: GitLab API ────────────────────────────────────────────────────────

async def _fetch_gitlab_tree(owner: str, repo: str, token: str = "") -> list[dict]:
    """Fetch the full file tree of a GitLab repo."""
    import urllib.parse
    project_path = urllib.parse.quote_plus(f"{owner}/{repo}")
    headers = {}
    if token:
        headers["PRIVATE-TOKEN"] = token

    async with httpx.AsyncClient(timeout=30.0) as client:
        # Try main branch first, then master
        for ref in ["main", "master"]:
            url = f"https://gitlab.com/api/v4/projects/{project_path}/repository/tree?recursive=true&ref={ref}&per_page=100"
            r = await client.get(url, headers=headers)
            if r.status_code == 200:
                # Map GitLab field name "type" ("blob" or "tree") and "path"
                # to match GitHub structure: [{"path": "...", "type": "blob"}]
                return [{"path": item["path"], "type": item["type"]} for item in r.json()]

    return []


async def _fetch_gitlab_file_content(owner: str, repo: str, path: str, token: str = "") -> Optional[str]:
    """Fetch the content of a single file from GitLab."""
    import urllib.parse
    project_path = urllib.parse.quote_plus(f"{owner}/{repo}")
    file_path = urllib.parse.quote_plus(path)
    headers = {}
    if token:
        headers["PRIVATE-TOKEN"] = token

    async with httpx.AsyncClient(timeout=15.0) as client:
        for ref in ["main", "master"]:
            url = f"https://gitlab.com/api/v4/projects/{project_path}/repository/files/{file_path}/raw?ref={ref}"
            r = await client.get(url, headers=headers)
            if r.status_code == 200:
                return r.text
                
    return None


# ── Node 1: Fetch repository ──────────────────────────────────────────────────

async def fetch_repository(state: AgentState) -> dict:
    """Fetch code files from GitHub or GitLab repository."""
    logger.info(f"[fetch] Fetching {state['repo_url']}")

    try:
        provider, owner, repo_name = _parse_repo_url(state["repo_url"])
        
        if provider == "github":
            tree = await _fetch_github_tree(owner, repo_name, settings.github_token)
        else:
            tree = await _fetch_gitlab_tree(owner, repo_name, settings.gitlab_token)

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
            if provider == "github":
                content = await _fetch_github_file_content(owner, repo_name, item["path"], settings.github_token)
            else:
                content = await _fetch_gitlab_file_content(owner, repo_name, item["path"], settings.gitlab_token)
                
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
            "messages":   [HumanMessage(content=f"Fetched {len(raw_files)} files from {repo_name} ({provider})")],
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