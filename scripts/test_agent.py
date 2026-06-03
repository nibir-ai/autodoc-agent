"""
Quick test — run the full AutoDoc pipeline against a real repo.
Usage:
    cd E:\\autodoc-agent
    venv\\Scripts\\activate
    python scripts/test_agent.py
"""
import sys
import os
import asyncio

current_dir = os.path.dirname(os.path.abspath(__file__))
parent_dir = os.path.abspath(os.path.join(current_dir, ".."))
parent_backend_dir = os.path.abspath(os.path.join(current_dir, "..", "backend"))

if os.path.isdir(os.path.join(parent_dir, "app")):
    sys.path.insert(0, parent_dir)
elif os.path.isdir(os.path.join(parent_backend_dir, "app")):
    sys.path.insert(0, parent_backend_dir)


from app.agents.graph import build_graph
from app.agents.state import AgentState


async def main():
    # Test against a small public Python repo
    TEST_REPO = "https://github.com/nibir-ai/arxiv-research-assistant"

    print("\n" + "═" * 60)
    print("  AUTODOC AGENT — TEST RUN")
    print("═" * 60)
    print(f"\n  Repo: {TEST_REPO}")
    print("  Building graph...")

    graph = build_graph()

    initial_state: AgentState = {
        "repo_url":           TEST_REPO,
        "language":           "auto",
        "include_docstrings": True,
        "include_readme":     True,
        "include_api_docs":   True,
        "max_files":          10,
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

    print("\n  Running pipeline...\n")

    async for event in graph.astream(initial_state):
        for node_name, state in event.items():
            status   = state.get("status", "")
            progress = state.get("progress", 0)
            print(f"  [{progress:3d}%]  {node_name:<15}  {status}")

    # Get final state
    final = await graph.ainvoke(initial_state)

    print("\n" + "═" * 60)
    print("  RESULTS")
    print("═" * 60)

    if final.get("status") == "error":
        print(f"\n  ❌ Error: {final.get('error')}")
        return

    print(f"\n  ✅ Status          : {final.get('status')}")
    print(f"  📁 Repo            : {final.get('repo_name')}")
    print(f"  📄 Files fetched   : {len(final.get('raw_files', []))}")
    print(f"  🔍 Files parsed    : {len(final.get('parsed_files', []))}")
    print(f"  ✍  Files documented: {len(final.get('documented_files', []))}")
    print(f"  📝 README          : {'✅' if final.get('readme_content') else '❌'} ({len(final.get('readme_content', ''))} chars)")
    print(f"  📚 API docs        : {'✅' if final.get('api_docs_content') else '❌'} ({len(final.get('api_docs_content', ''))} chars)")

    if final.get("readme_content"):
        print("\n  README preview:")
        print("  " + "\n  ".join(final["readme_content"].split("\n")[:8]))

    print("\n  Output saved to ./output/\n")


if __name__ == "__main__":
    asyncio.run(main())