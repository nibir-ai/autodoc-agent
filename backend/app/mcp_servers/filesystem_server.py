#!/usr/bin/env python3
"""
Filesystem MCP Server — exposes local file read/write tools via MCP.
Used by the AutoDoc pipeline to persist generated documentation.

Run standalone:
    python -m app.mcp_servers.filesystem_server

Claude Desktop config:
{
  "mcpServers": {
    "filesystem": {
      "command": "python",
      "args": ["-m", "app.mcp_servers.filesystem_server"],
      "cwd": "/path/to/autodoc-agent/backend"
    }
  }
}
"""
import asyncio
import json
import logging
import os

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import CallToolResult, TextContent, Tool

logger = logging.getLogger(__name__)

OUTPUT_BASE = os.getenv("OUTPUT_DIR", "output")

server = Server("autodoc-filesystem")


@server.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="write_doc_file",
            description="Write a documentation file (README, API docs, etc.) to the output directory.",
            inputSchema={
                "type": "object",
                "properties": {
                    "repo_name": {"type": "string", "description": "Repository name (used as subfolder)"},
                    "filename":  {"type": "string", "description": "Filename e.g. README.md"},
                    "content":   {"type": "string", "description": "File content to write"},
                },
                "required": ["repo_name", "filename", "content"],
            },
        ),
        Tool(
            name="read_file",
            description="Read the content of an existing file in the output directory.",
            inputSchema={
                "type": "object",
                "properties": {
                    "repo_name": {"type": "string"},
                    "filename":  {"type": "string"},
                },
                "required": ["repo_name", "filename"],
            },
        ),
        Tool(
            name="list_output_files",
            description="List all generated documentation files for a repository.",
            inputSchema={
                "type": "object",
                "properties": {
                    "repo_name": {"type": "string"},
                },
                "required": ["repo_name"],
            },
        ),
    ]


@server.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:

    if name == "write_doc_file":
        repo_dir = os.path.join(OUTPUT_BASE, arguments["repo_name"].replace("/", "_"))
        os.makedirs(repo_dir, exist_ok=True)
        filepath = os.path.join(repo_dir, arguments["filename"])

        with open(filepath, "w", encoding="utf-8") as f:
            f.write(arguments["content"])

        return [TextContent(type="text", text=json.dumps({
            "success": True,
            "path": filepath,
            "bytes_written": len(arguments["content"].encode("utf-8")),
        }))]

    elif name == "read_file":
        filepath = os.path.join(
            OUTPUT_BASE,
            arguments["repo_name"].replace("/", "_"),
            arguments["filename"],
        )
        if not os.path.exists(filepath):
            return [TextContent(type="text", text=json.dumps({"error": "File not found", "path": filepath}))]

        with open(filepath, "r", encoding="utf-8") as f:
            content = f.read()

        return [TextContent(type="text", text=content)]

    elif name == "list_output_files":
        repo_dir = os.path.join(OUTPUT_BASE, arguments["repo_name"].replace("/", "_"))
        if not os.path.exists(repo_dir):
            return [TextContent(type="text", text=json.dumps({"files": []}))]

        files = os.listdir(repo_dir)
        return [TextContent(type="text", text=json.dumps({"files": files, "dir": repo_dir}))]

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