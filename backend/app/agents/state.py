from typing import TypedDict, Annotated, Optional
from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages


class CodeFile(TypedDict):
    path: str
    content: str
    language: str


class ParsedFile(TypedDict):
    path: str
    language: str
    functions: list[dict]   # {name, args, docstring, lineno, source}
    classes: list[dict]     # {name, methods, docstring, lineno}
    imports: list[str]
    module_docstring: Optional[str]


class DocumentedFile(TypedDict):
    path: str
    language: str
    original_content: str
    documented_content: str
    functions_documented: int
    classes_documented: int


class AgentState(TypedDict):
    # ── Input ────────────────────────────────────────────
    repo_url: str
    language: str
    include_docstrings: bool
    include_readme: bool
    include_api_docs: bool
    max_files: int

    # ── Fetched ──────────────────────────────────────────
    repo_name: str
    raw_files: list[CodeFile]

    # ── Parsed ───────────────────────────────────────────
    parsed_files: list[ParsedFile]

    # ── Generated ────────────────────────────────────────
    documented_files: list[DocumentedFile]
    readme_content: str
    api_docs_content: str

    # ── Status ───────────────────────────────────────────
    status: str
    progress: int
    error: Optional[str]

    # ── LLM context ──────────────────────────────────────
    messages: Annotated[list[BaseMessage], add_messages]