"""
LangGraph workflow — the multi-agent documentation pipeline.
"""
import logging
from langgraph.graph import StateGraph, START, END

from app.agents.state import AgentState
from app.agents.nodes import (
    fetch_repository,
    parse_code_structure,
    generate_docstrings,
    write_readme,
    generate_api_docs,
    compile_output,
    handle_error,
)

logger = logging.getLogger(__name__)


def _route_after_fetch(state: AgentState) -> str:
    """After fetch: go to parse or handle error."""
    if state.get("status") == "error":
        return "error"
    return "parse"


def _route_after_parse(state: AgentState) -> str:
    """After parse: go to docstrings or handle error."""
    if state.get("status") == "error":
        return "error"
    return "docstrings"


def build_graph() -> StateGraph:
    """
    Build and compile the AutoDoc multi-agent workflow.

    Pipeline:
        fetch_repository
            → parse_code_structure
            → generate_docstrings
            → write_readme
            → generate_api_docs
            → compile_output
    """
    workflow = StateGraph(AgentState)

    # ── Add nodes ──────────────────────────────────────────
    workflow.add_node("fetch",      fetch_repository)
    workflow.add_node("parse",      parse_code_structure)
    workflow.add_node("docstrings", generate_docstrings)
    workflow.add_node("readme",     write_readme)
    workflow.add_node("api_docs",   generate_api_docs)
    workflow.add_node("compile",    compile_output)
    workflow.add_node("error",      handle_error)

    # ── Define flow ────────────────────────────────────────
    workflow.add_edge(START, "fetch")

    workflow.add_conditional_edges(
        "fetch",
        _route_after_fetch,
        {"parse": "parse", "error": "error"},
    )

    workflow.add_conditional_edges(
        "parse",
        _route_after_parse,
        {"docstrings": "docstrings", "error": "error"},
    )

    workflow.add_edge("docstrings", "readme")
    workflow.add_edge("readme",     "api_docs")
    workflow.add_edge("api_docs",   "compile")
    workflow.add_edge("compile",    END)
    workflow.add_edge("error",      END)

    compiled = workflow.compile()
    logger.info("AutoDoc graph compiled successfully.")
    return compiled


# ── Singleton ──────────────────────────────────────────────────────────────────
_graph = None

def get_graph():
    global _graph
    if _graph is None:
        _graph = build_graph()
    return _graph