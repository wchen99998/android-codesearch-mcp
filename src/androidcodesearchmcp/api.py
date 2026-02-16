"""
Android Code Search API client (async).
Communicates with the backend powering cs.android.com.
Primary endpoint: https://grimoireoss-pa.clients6.google.com
Directory browsing: https://android.googlesource.com (Gitiles JSON API)
"""

from __future__ import annotations

import json
import random
import re
import string
from dataclasses import dataclass, field
from typing import Any

import httpx

API_BASE = "https://grimoireoss-pa.clients6.google.com"
# Public API key embedded in the cs.android.com frontend
API_KEY = "AIzaSyD1ZDuAdU_IZqa3Wscr053WydRT7FoJdmQ"

ORIGIN = "https://cs.android.com"
REFERER = "https://cs.android.com/"


# ---------------------------------------------------------------------------
# Data types
# ---------------------------------------------------------------------------


@dataclass
class RepositoryScope:
    oss_project: str = ""
    repository_name: str = ""
    ref_spec: str = ""


@dataclass
class SnippetLine:
    line_number: int
    line_text: str


@dataclass
class Snippet:
    lines: list[SnippetLine]


@dataclass
class FileSpec:
    oss_project: str
    repository_name: str
    ref_spec: str
    path: str


@dataclass
class SearchResult:
    file_spec: FileSpec
    snippets: list[Snippet] = field(default_factory=list)


@dataclass
class SearchResponse:
    results: list[SearchResult]
    next_page_token: str = ""
    total_results: int = 0


@dataclass
class Suggestion:
    title: str
    file_spec: FileSpec
    line_number: int
    line_text: str = ""
    symbol_type: str = ""


@dataclass
class FileContent:
    content: str
    mime_type: str = "text/plain"
    size: int = 0


@dataclass
class DirectoryEntry:
    name: str
    entry_type: str  # "file" | "dir" | "submodule"
    path: str


# ---------------------------------------------------------------------------
# Low-level transport helpers
# ---------------------------------------------------------------------------


def _rand_id(length: int = 12) -> str:
    return "".join(random.choices(string.ascii_lowercase + string.digits, k=length))


async def _batch_request(
    client: httpx.AsyncClient, endpoint: str, body: dict[str, Any]
) -> Any:
    """
    Wraps a JSON POST inside a multipart/mixed batch envelope that matches
    what the cs.android.com frontend sends.
    """
    boundary = "batch" + _rand_id()
    session_id = _rand_id()
    action_id = _rand_id()

    inner = (
        f"POST {endpoint}?alt=json&key={API_KEY}\r\n"
        f"sessionid: {session_id}\r\n"
        f"actionid: {action_id}\r\n"
        "X-JavaScript-User-Agent: google-api-javascript-client/1.1.0\r\n"
        "X-Requested-With: XMLHttpRequest\r\n"
        "Content-Type: application/json\r\n"
        "X-Goog-Encode-Response-If-Executable: base64\r\n"
        "\r\n"
        + json.dumps(body)
    )

    multipart = (
        f"--{boundary}\r\n"
        "Content-Type: application/http\r\n"
        "Content-Transfer-Encoding: binary\r\n"
        f"Content-ID: <{boundary}+gapiRequest@googleapis.com>\r\n"
        "\r\n"
        + inner
        + f"\r\n--{boundary}--"
    )

    resp = await client.post(
        f"{API_BASE}/batch",
        params={"$ct": f"multipart/mixed; boundary={boundary}"},
        content=multipart.encode(),
        headers={
            "Content-Type": "text/plain; charset=UTF-8",
            "Origin": ORIGIN,
            "Referer": REFERER,
        },
    )
    resp.raise_for_status()

    # The response is also multipart; extract the first JSON object inside it.
    text = resp.text
    match = re.search(r"\{[\s\S]*\}", text)
    if not match:
        raise ValueError(f"Could not parse batch response: {text[:500]}")
    return json.loads(match.group(0))


async def _grpc_request(
    client: httpx.AsyncClient, service: str, method: str, body: Any
) -> Any:
    """Calls a gRPC-web endpoint on the grimoire backend."""
    headers_param = "\r\n".join([
        f"X-Goog-Api-Key:{API_KEY}",
        "X-Goog-Api-Client:grpc-web/1.0.0 grimoire/1.0.0",
        "X-Server-Timeout:60",
        "Content-Type:application/json+protobuf",
        "X-User-Agent:grpc-web-javascript/0.1",
    ])

    url = f"{API_BASE}/$rpc/{service}/{method}"
    resp = await client.post(
        url,
        params={"$httpHeaders": headers_param},
        content=json.dumps(body).encode(),
        headers={
            "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
            "Origin": ORIGIN,
            "Referer": REFERER,
        },
    )
    resp.raise_for_status()
    return resp.json()


# ---------------------------------------------------------------------------
# Public API functions
# ---------------------------------------------------------------------------


async def search_code(
    client: httpx.AsyncClient,
    query: str,
    *,
    page_size: int = 20,
    page_token: str = "",
    context_lines: int = 2,
    scope: RepositoryScope | None = None,
) -> SearchResponse:
    """Search for code across Android repositories."""
    if scope is None:
        scope = RepositoryScope()

    repo_scope: dict[str, Any] = {}
    if scope.oss_project:
        repo_scope["ossProject"] = scope.oss_project
    if scope.repository_name:
        repo_scope["repositoryName"] = scope.repository_name
    if scope.ref_spec:
        repo_scope["refSpec"] = scope.ref_spec

    body: dict[str, Any] = {
        "queryString": query,
        "searchOptions": {
            "enableDiagnostics": False,
            "exhaustive": False,
            "isDedupResultsEnabled": False,
            "numberOfContextLines": context_lines,
            "pageSize": page_size,
            "pageToken": page_token,
            "pathPrefix": "",
            "repositoryScope": repo_scope,
            "retrieveMultibranchResults": True,
            "savedQuery": "",
            "scoringModel": "",
            "showPersonalizedResults": False,
            "suppressGitLegacyResults": False,
        },
        "snippetOptions": {
            "minSnippetLinesPerFile": 10,
            "minSnippetLinesPerPage": 60,
            "numberOfContextLines": context_lines,
        },
    }

    raw = await _batch_request(client, "/v1/contents/search", body)
    return _parse_search_response(raw)


async def suggest_symbols(
    client: httpx.AsyncClient,
    query: str,
    max_suggestions: int = 10,
) -> list[Suggestion]:
    """Return autocomplete suggestions for a partial query."""
    body: dict[str, Any] = {
        "queryString": query,
        "suggestOptions": {
            "enableDiagnostics": False,
            "maxSuggestions": max_suggestions,
            "pathPrefix": "",
            "repositoryScope": {},
            "retrieveMultibranchResults": True,
            "savedQuery": "",
            "showPersonalizedResults": False,
            "suppressGitLegacyResults": False,
        },
    }

    raw = await _batch_request(client, "/v1/contents/suggest", body)
    return _parse_suggestions(raw)


async def get_file_content(
    client: httpx.AsyncClient,
    oss_project: str,
    repository_name: str,
    branch: str,
    file_path: str,
) -> FileContent:
    """Retrieve the full content of a source file."""
    body = [
        [
            [
                [None, repository_name, None, None, oss_project],
                None,
                branch,
                branch,
            ],
            file_path,
        ],
        1,    # include content
        None,
        1,    # include metadata
        None,
        None,
        None,
        None,
        1,    # include rendered HTML
    ]

    raw = await _grpc_request(
        client,
        "devtools.grimoire.FileService",
        "GetContentsStreaming",
        body,
    )
    return _parse_file_content(raw)


async def browse_directory(
    client: httpx.AsyncClient,
    path: str = "",
    branch: str = "master",
    repository: str = "platform/superproject",
) -> list[DirectoryEntry]:
    """
    List entries in a directory using the public Gitiles JSON API.
    Defaults to the AOSP superproject root; pass a specific `repository`
    (e.g. 'platform/frameworks/base') to browse inside submodule repos.
    """
    path = path.strip("/")
    ref_path = f"refs/heads/{branch}"
    # Gitiles requires a trailing slash to list a directory tree
    suffix = f"/{path}/" if path else "/"
    url = f"https://android.googlesource.com/{repository}/+/{ref_path}{suffix}"

    resp = await client.get(url, params={"format": "JSON"}, headers={"Referer": ORIGIN})
    resp.raise_for_status()

    # Gitiles prefixes the JSON response with ")]}'\\n" to prevent XSSI.
    text = resp.text
    if text.startswith(")]}'"):
        text = text[4:].lstrip("\n")

    data = json.loads(text)
    entries: list[DirectoryEntry] = []

    for entry in data.get("entries", []):
        name: str = entry.get("name", "")
        obj_type: str = entry.get("type", "")

        if obj_type == "commit":
            entry_type = "submodule"
        elif obj_type == "tree":
            entry_type = "dir"
        else:
            entry_type = "file"

        full_path = f"{path}/{name}".strip("/")
        entries.append(DirectoryEntry(name=name, entry_type=entry_type, path=full_path))

    return sorted(entries, key=lambda e: (e.entry_type != "dir", e.name.lower()))


def list_projects() -> list[dict[str, str]]:
    return [
        {
            "id": "android",
            "name": "Android",
            "description": "Android Open Source Project (AOSP) — platform superproject",
            "default_repo": "platform/superproject",
            "default_branch": "master",
        },
        {
            "id": "androidx",
            "name": "AndroidX",
            "description": "AndroidX / Jetpack support libraries",
            "default_repo": "platform/frameworks/support",
            "default_branch": "androidx-main",
        },
        {
            "id": "android-studio",
            "name": "Android Studio",
            "description": "Android Studio IDE and related tools",
            "default_repo": "platform/tools/adt/idea",
            "default_branch": "mirror-goog-studio-main",
        },
        {
            "id": "android-llvm",
            "name": "Android LLVM",
            "description": "Android branch of the LLVM compiler toolchain",
            "default_repo": "toolchain/llvm-project",
            "default_branch": "main",
        },
    ]


# ---------------------------------------------------------------------------
# Response parsers
# ---------------------------------------------------------------------------


def _parse_search_response(raw: Any) -> SearchResponse:
    results: list[SearchResult] = []

    if not isinstance(raw, dict):
        return SearchResponse(results=results)

    next_page_token: str = raw.get("nextPageToken", "")
    total_results: int = int(raw.get("totalResults", 0) or 0)

    for item in raw.get("searchResults", []):
        fsr = item.get("fileSearchResult")
        if not fsr:
            continue

        fs_raw = fsr.get("fileSpec", {})
        source_root = fs_raw.get("sourceRoot", {})
        repo_key = source_root.get("repositoryKey", {})

        file_spec = FileSpec(
            oss_project=repo_key.get("ossProject", ""),
            repository_name=repo_key.get("repositoryName", ""),
            ref_spec=source_root.get("refSpec", ""),
            path=fs_raw.get("path", ""),
        )

        snippets: list[Snippet] = []
        for snip_raw in fsr.get("snippets", []):
            lines = [
                SnippetLine(
                    line_number=int(ln.get("lineNumber", 0)),
                    line_text=ln.get("lineText", ""),
                )
                for ln in snip_raw.get("snippetLines", [])
            ]
            snippets.append(Snippet(lines=lines))

        results.append(SearchResult(file_spec=file_spec, snippets=snippets))

    return SearchResponse(
        results=results,
        next_page_token=next_page_token,
        total_results=total_results,
    )


def _parse_suggestions(raw: Any) -> list[Suggestion]:
    suggestions: list[Suggestion] = []
    if not isinstance(raw, dict):
        return suggestions

    for item in raw.get("suggestions", []):
        fs_raw = item.get("fileSpec", {})
        source_root = fs_raw.get("sourceRoot", {})
        repo_key = source_root.get("repositoryKey", {})

        file_spec = FileSpec(
            oss_project=repo_key.get("ossProject", ""),
            repository_name=repo_key.get("repositoryName", ""),
            ref_spec=source_root.get("refSpec", ""),
            path=fs_raw.get("path", ""),
        )

        match_info = item.get("match", {}) or {}
        symbol = item.get("symbol", {}) or {}

        suggestions.append(Suggestion(
            title=item.get("title", ""),
            file_spec=file_spec,
            line_number=int(
                item.get("lineNumber", None)
                or match_info.get("lineNumber", 0)
                or 0
            ),
            line_text=match_info.get("lineText", ""),
            symbol_type=symbol.get("type", "") if isinstance(symbol, dict) else "",
        ))

    return suggestions


def _parse_file_content(raw: Any) -> FileContent:
    """
    The gRPC-web response is a nested array.  Walk it to find the source
    text (a long string containing newlines that is not HTML).
    """

    def find_content(obj: Any) -> str:
        if isinstance(obj, str):
            if (
                "\n" in obj
                and len(obj) > 50
                and not obj.startswith("<div")
                and not obj.startswith("http")
            ):
                return obj
        if isinstance(obj, list):
            for item in obj:
                found = find_content(item)
                if found:
                    return found
        return ""

    def find_mime(obj: Any) -> str:
        if isinstance(obj, str) and obj.startswith("text/"):
            return obj
        if isinstance(obj, list):
            for item in obj:
                found = find_mime(item)
                if found:
                    return found
        return ""

    def find_size(obj: Any) -> int:
        if isinstance(obj, str) and re.fullmatch(r"\d+", obj) and len(obj) < 10:
            return int(obj)
        if isinstance(obj, list):
            for item in obj:
                found = find_size(item)
                if found:
                    return found
        return 0

    return FileContent(
        content=find_content(raw),
        mime_type=find_mime(raw) or "text/plain",
        size=find_size(raw),
    )
