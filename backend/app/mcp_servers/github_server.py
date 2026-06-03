#!/usr/bin/env python3
"""
GitHub MCP Server — exposes GitHub repository tools via MCP protocol.
Can be connected to Claude Desktop or any MCP client.

Run standalone:
    python -m app.mcp_servers.github_server

Claude Desktop config (claude_desktop_config.json):
{
  "mcpServers": {
    "github": {
      "command": "python",
      "args": ["-m", "app.mcp_servers.github_server"],
      "cwd": "/path/to/autodoc-agent/backend"
    }
  }
}
"""
import asyncio
import base64
import json
import logging
import os

import httpx
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import (
    CallToolResult,
    TextContent,
    Tool,
)

logger = logging.getLogger(__name__)

GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "")
SUPPORTED_EXTENSIONS = [".py", ".js", ".ts", ".tsx", ".jsx", ".md"]

server = Server("autodoc-github")


@server.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="fetch_repo_files",
            description=(
                "Fetch all code files from a public GitHub repository. "
                "Returns file paths and contents for Python, JavaScript, and TypeScript files."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "repo_url": {
                        "type": "string",
                        "description": "Full GitHub repository URL (e.g. https://github.com/owner/repo)",
                    },
                    "extensions": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "File extensions to include. Defaults to [.py, .js, .ts]",
                    },
                    "max_files": {
                        "type": "integer",
                        "description": "Maximum number of files to fetch. Default: 20",
                        "default": 20,
                    },
                },
                "required": ["repo_url"],
            },
        ),
        Tool(
            name="get_file_content",
            description="Get the raw content of a single file from a GitHub repository.",
            inputSchema={
                "type": "object",
                "properties": {
                    "repo_url": {"type": "string"},
                    "file_path": {
                        "type": "string",
                        "description": "Path to the file within the repository",
                    },
                },
                "required": ["repo_url", "file_path"],
            },
        ),
        Tool(
            name="get_repo_structure",
            description="Get the file tree structure of a GitHub repository.",
            inputSchema={
                "type": "object",
                "properties": {
                    "repo_url": {"type": "string"},
                },
                "required": ["repo_url"],
            },
        ),
    ]


def _parse_repo_url(url: str) -> tuple[str, str]:
    url = url.rstrip("/").replace(".git", "")
    parts = url.replace("https://github.com/", "").replace("http://github.com/", "").split("/")
    if len(parts) < 2:
        raise ValueError(f"Invalid GitHub URL: {url}")
    return parts[0], parts[1]


async def _github_get(path: str) -> dict:
    headers = {"Accept": "application/vnd.github.v3+json"}
    if GITHUB_TOKEN:
        headers["Authorization"] = f"token {GITHUB_TOKEN}"
    async with httpx.AsyncClient(timeout=20.0) as client:
        r = await client.get(f"https://api.github.com{path}", headers=headers)
        r.raise_for_status()
        return r.json()


@server.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:

    if name == "fetch_repo_files":
        owner, repo = _parse_repo_url(arguments["repo_url"])
        extensions  = arguments.get("extensions", SUPPORTED_EXTENSIONS)
        max_files   = arguments.get("max_files", 20)

        files = []
        for branch in ["main", "master"]:
            try:
                tree_data = await _github_get(
                    f"/repos/{owner}/{repo}/git/trees/{branch}?recursive=1"
                )
                code_files = [
                    item for item in tree_data.get("tree", [])
                    if item.get("type") == "blob"
                    and any(item["path"].endswith(ext) for ext in extensions)
                    and "node_modules" not in item["path"]
                    and "__pycache__" not in item["path"]
                ][:max_files]

                for item in code_files:
                    content_data = await _github_get(
                        f"/repos/{owner}/{repo}/contents/{item['path']}"
                    )
                    if content_data.get("encoding") == "base64":
                        content = base64.b64decode(content_data["content"]).decode(
                            "utf-8", errors="replace"
                        )
                        files.append({"path": item["path"], "content": content})

                break
            except Exception as e:
                logger.warning(f"Branch {branch} failed: {e}")
                continue

        return [TextContent(type="text", text=json.dumps({"files": files, "count": len(files)}))]

    elif name == "get_file_content":
        owner, repo = _parse_repo_url(arguments["repo_url"])
        content_data = await _github_get(
            f"/repos/{owner}/{repo}/contents/{arguments['file_path']}"
        )
        if content_data.get("encoding") == "base64":
            content = base64.b64decode(content_data["content"]).decode("utf-8", errors="replace")
        else:
            content = content_data.get("content", "")
        return [TextContent(type="text", text=content)]

    elif name == "get_repo_structure":
        owner, repo = _parse_repo_url(arguments["repo_url"])
        for branch in ["main", "master"]:
            try:
                tree_data = await _github_get(
                    f"/repos/{owner}/{repo}/git/trees/{branch}?recursive=1"
                )
                paths = [
                    item["path"]
                    for item in tree_data.get("tree", [])
                    if item.get("type") == "blob"
                ]
                return [TextContent(type="text", text=json.dumps({"structure": paths}))]
            except Exception:
                continue
        return [TextContent(type="text", text=json.dumps({"structure": [], "error": "Could not fetch tree"}))]

    raise ValueError(f"Unknown tool: {name}")


async def run_server():
    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            server.create_initialization_options(),
        )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run_server())