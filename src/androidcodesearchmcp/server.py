"""
MCP server — Android Code Search
Exposes AOSP search and file browsing via cs.android.com / Gitiles APIs.
"""

from __future__ import annotations

import textwrap
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
import mcp.types as types
from mcp.server import Server
from mcp.server.stdio import stdio_server

from .api import (
    RepositoryScope,
    browse_directory,
    get_file_content,
    list_projects,
    search_code,
    suggest_symbols,
)


# ---------------------------------------------------------------------------
# Lifespan — creates a shared async httpx client for the server's lifetime
# ---------------------------------------------------------------------------


@asynccontextmanager
async def _lifespan(server: Server) -> AsyncIterator[dict]:  # type: ignore[type-arg]
    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        yield {"client": client}


# ---------------------------------------------------------------------------
# Server
# ---------------------------------------------------------------------------

app = Server("androidcodesearchmcp", lifespan=_lifespan)


# ---------------------------------------------------------------------------
# Tool definitions
# ---------------------------------------------------------------------------


@app.list_tools()
async def list_tools() -> list[types.Tool]:
    return [
        types.Tool(
            name="search_android_code",
            description=textwrap.dedent("""\
                Search for code across the Android Open Source Project (AOSP) and
                related repositories hosted on cs.android.com.

                Supports search operators:
                  file:ActivityManager.java  — restrict by filename
                  function:dispatchTouchEvent — match function names
                  class:Activity             — match class names
                  package:android.app        — match package names

                Results include file paths and matching source lines with context.
            """),
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": (
                            "Search query. Supports regex and operators: "
                            "file:, function:, class:, package:"
                        ),
                    },
                    "project": {
                        "type": "string",
                        "enum": ["android", "androidx", "android-studio", "android-llvm"],
                        "description": "Project to search (default: android)",
                        "default": "android",
                    },
                    "repository": {
                        "type": "string",
                        "description": (
                            "Restrict to a specific repository, "
                            "e.g. 'platform/frameworks/base'"
                        ),
                    },
                    "branch": {
                        "type": "string",
                        "description": "Branch/ref to search (default: master)",
                        "default": "master",
                    },
                    "page_size": {
                        "type": "integer",
                        "description": "Results to return (default: 20, max: 50)",
                        "default": 20,
                    },
                    "page_token": {
                        "type": "string",
                        "description": "Pagination token from a previous response",
                        "default": "",
                    },
                    "context_lines": {
                        "type": "integer",
                        "description": "Source lines of context around each match (default: 2)",
                        "default": 2,
                    },
                },
                "required": ["query"],
            },
        ),
        types.Tool(
            name="get_file_content",
            description=textwrap.dedent("""\
                Retrieve the full source of a file from AOSP or a related project.

                Example:
                  project:    android
                  repository: platform/frameworks/base
                  branch:     master
                  path:       core/java/android/app/Activity.java
            """),
            inputSchema={
                "type": "object",
                "properties": {
                    "project": {
                        "type": "string",
                        "enum": ["android", "androidx", "android-studio", "android-llvm"],
                        "description": "Project ID (default: android)",
                        "default": "android",
                    },
                    "repository": {
                        "type": "string",
                        "description": "Repository name, e.g. 'platform/frameworks/base'",
                        "default": "platform/superproject",
                    },
                    "branch": {
                        "type": "string",
                        "description": "Branch or ref (default: master)",
                        "default": "master",
                    },
                    "path": {
                        "type": "string",
                        "description": (
                            "File path within the repository, "
                            "e.g. 'core/java/android/app/Activity.java'"
                        ),
                    },
                },
                "required": ["path"],
            },
        ),
        types.Tool(
            name="suggest_symbols",
            description=textwrap.dedent("""\
                Autocomplete / symbol suggestions for a partial query.
                Useful for discovering class names, method names, or file paths.
            """),
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Partial class, method, or file name to complete",
                    },
                    "max_results": {
                        "type": "integer",
                        "description": "Maximum number of suggestions (default: 10)",
                        "default": 10,
                    },
                },
                "required": ["query"],
            },
        ),
        types.Tool(
            name="browse_directory",
            description=textwrap.dedent("""\
                List files and subdirectories at a path inside an AOSP repository.
                Uses the public Gitiles JSON API on android.googlesource.com.

                The default repository is the superproject (platform/superproject).
                To browse inside a submodule, specify its repository, e.g.:
                  repository: platform/frameworks/base
                  path:       core/java/android/app

                Leave 'path' empty to list the repository root.
                Entries are sorted: directories first, then files, alphabetically.
            """),
            inputSchema={
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": (
                            "Directory path within the repository. "
                            "Leave empty for root."
                        ),
                        "default": "",
                    },
                    "branch": {
                        "type": "string",
                        "description": "Branch (default: master)",
                        "default": "master",
                    },
                    "repository": {
                        "type": "string",
                        "description": (
                            "Repository to browse (default: platform/superproject). "
                            "Use a specific repo to browse inside submodules, "
                            "e.g. 'platform/frameworks/base'."
                        ),
                        "default": "platform/superproject",
                    },
                },
            },
        ),
        types.Tool(
            name="list_projects",
            description="List all Android source projects available for search.",
            inputSchema={"type": "object", "properties": {}},
        ),
    ]


# ---------------------------------------------------------------------------
# Tool handlers
# ---------------------------------------------------------------------------


@app.call_tool()
async def call_tool(
    name: str, arguments: dict
) -> list[types.TextContent | types.ImageContent | types.EmbeddedResource]:

    client: httpx.AsyncClient = app.request_context.lifespan_context["client"]

    # ---- list_projects -------------------------------------------------- #
    if name == "list_projects":
        projects = list_projects()
        lines = ["Available Android source projects:\n"]
        for p in projects:
            lines += [
                f"**{p['name']}** (`{p['id']}`)",
                f"  {p['description']}",
                f"  Default repo:   `{p['default_repo']}`",
                f"  Default branch: `{p['default_branch']}`",
                "",
            ]
        return [types.TextContent(type="text", text="\n".join(lines))]

    # ---- search_android_code -------------------------------------------- #
    if name == "search_android_code":
        query: str = arguments["query"]
        project: str = arguments.get("project", "android")
        repository: str = arguments.get("repository", "")
        branch: str = arguments.get("branch", "master")
        page_size: int = min(int(arguments.get("page_size", 20)), 50)
        page_token: str = arguments.get("page_token", "")
        context_lines: int = int(arguments.get("context_lines", 2))

        scope = RepositoryScope(
            oss_project=project,
            repository_name=repository,
            ref_spec=branch if repository else "",
        )

        resp = await search_code(
            client,
            query,
            page_size=page_size,
            page_token=page_token,
            context_lines=context_lines,
            scope=scope,
        )

        if not resp.results:
            return [types.TextContent(type="text", text="No results found.")]

        lines = [
            f"Search results for `{query}`  "
            f"({resp.total_results} total match(es), showing {len(resp.results)})\n"
        ]

        for i, result in enumerate(resp.results, 1):
            fs = result.file_spec
            cs_url = (
                f"https://cs.android.com/{fs.oss_project}/{fs.repository_name}"
                f"/+/{fs.ref_spec}:{fs.path}"
            )
            lines += [
                f"### {i}. `{fs.path}`",
                f"Repo: `{fs.repository_name}`  Branch: `{fs.ref_spec}`",
                f"URL: {cs_url}\n",
            ]

            for snippet in result.snippets:
                for ln in snippet.lines:
                    lines.append(f"    {ln.line_number:>6}: {ln.line_text}")
                lines.append("")

        if resp.next_page_token:
            lines.append(f"\n*Next page token: `{resp.next_page_token}`*")

        return [types.TextContent(type="text", text="\n".join(lines))]

    # ---- get_file_content ----------------------------------------------- #
    if name == "get_file_content":
        project: str = arguments.get("project", "android")
        repository: str = arguments.get("repository", "platform/superproject")
        branch: str = arguments.get("branch", "master")
        path: str = arguments["path"]

        fc = await get_file_content(client, project, repository, branch, path)

        if not fc.content:
            return [types.TextContent(
                type="text",
                text=f"Could not retrieve content for `{path}`.",
            )]

        ext = path.rsplit(".", 1)[-1] if "." in path else ""
        lang_map = {
            "java": "java", "kt": "kotlin", "cpp": "cpp", "c": "c",
            "h": "c", "py": "python", "sh": "bash", "bp": "text",
            "mk": "makefile", "xml": "xml", "json": "json", "go": "go",
            "rs": "rust", "ts": "typescript", "js": "javascript",
        }
        lang = lang_map.get(ext, "")

        header = (
            f"**File:** `{path}`\n"
            f"**Repo:** `{repository}`  **Branch:** `{branch}`\n"
            f"**Size:** {fc.size} bytes  **MIME:** `{fc.mime_type}`\n\n"
        )
        return [types.TextContent(
            type="text",
            text=header + f"```{lang}\n{fc.content}\n```",
        )]

    # ---- suggest_symbols ------------------------------------------------- #
    if name == "suggest_symbols":
        query: str = arguments["query"]
        max_results: int = int(arguments.get("max_results", 10))

        suggestions = await suggest_symbols(client, query, max_suggestions=max_results)

        if not suggestions:
            return [types.TextContent(type="text", text="No suggestions found.")]

        lines = [f"Suggestions for `{query}`:\n"]
        for s in suggestions:
            sym = f" [{s.symbol_type}]" if s.symbol_type else ""
            lines += [
                f"- **{s.title}**{sym}",
                f"  `{s.file_spec.path}` (line {s.line_number})",
            ]
            if s.line_text:
                lines.append(f"  `{s.line_text.strip()}`")
            lines.append("")
        return [types.TextContent(type="text", text="\n".join(lines))]

    # ---- browse_directory ----------------------------------------------- #
    if name == "browse_directory":
        path: str = arguments.get("path", "")
        branch: str = arguments.get("branch", "master")
        repository: str = arguments.get("repository", "platform/superproject")

        entries = await browse_directory(client, path=path, branch=branch, repository=repository)

        if not entries:
            return [types.TextContent(
                type="text",
                text=f"No entries found at `{path or '/'}`.",
            )]

        lines = [f"Contents of `{repository}/{path or ''}` on branch `{branch}`:\n"]
        for e in entries:
            icon = "📁" if e.entry_type == "dir" else ("🔗" if e.entry_type == "submodule" else "📄")
            lines.append(f"  {icon} `{e.name}`  →  `{e.path}`")
        return [types.TextContent(type="text", text="\n".join(lines))]

    return [types.TextContent(type="text", text=f"Unknown tool: {name}")]


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main() -> None:
    import asyncio

    async def _run() -> None:
        async with stdio_server() as (read_stream, write_stream):
            await app.run(
                read_stream,
                write_stream,
                app.create_initialization_options(),
            )

    asyncio.run(_run())


if __name__ == "__main__":
    main()
