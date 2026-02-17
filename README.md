# Android Code Search MCP Server

An [MCP (Model Context Protocol)](https://modelcontextprotocol.io) server that lets AI assistants search and browse the **Android Open Source Project (AOSP)** source code remotely — no local checkout required.

It connects to the same backends that power [cs.android.com](https://cs.android.com/android/platform/superproject) and exposes five tools over the MCP stdio transport.

## Architecture

```
┌──────────────┐  stdio   ┌──────────────────────┐  HTTPS  ┌─────────────────────────────────┐
│  MCP Client  │ ◄──────► │  androidcodesearchmcp│ ──────► │ grimoireoss-pa.clients6.google  │
│  (Claude,    │  JSON-RPC│  (this server)        │         │   /batch  (search, suggest)     │
│   VSCode…)   │          │                       │ ──────► │   /$rpc/… (file content, gRPC)  │
└──────────────┘          │  Python / httpx       │         └─────────────────────────────────┘
                          │                       │  HTTPS  ┌─────────────────────────────────┐
                          │                       │ ──────► │ android.googlesource.com        │
                          └──────────────────────┘         │   Gitiles JSON API (dir browse) │
                                                           └─────────────────────────────────┘
```

### Backend APIs

| Capability | Endpoint | Protocol |
|---|---|---|
| Code search | `grimoireoss-pa.clients6.google.com/batch` → `/v1/contents/search` | Multipart-wrapped JSON POST |
| Symbol suggest | Same `/batch` → `/v1/contents/suggest` | Multipart-wrapped JSON POST |
| File content | `grimoireoss-pa.clients6.google.com/$rpc/devtools.grimoire.FileService/GetContentsStreaming` | gRPC-web (JSON+protobuf) |
| Directory listing | `android.googlesource.com/{repo}/+/refs/heads/{branch}/{path}/` | Gitiles JSON (`?format=JSON`) |

All endpoints are public and require no authentication. The server uses the same API key that is embedded in the cs.android.com frontend.

---

## Tools

### 1. `search_android_code`

Full-text and regex search across all AOSP repositories.

**Parameters:**

| Name | Type | Required | Default | Description |
|---|---|---|---|---|
| `query` | string | **yes** | — | Search query (see operators below) |
| `project` | enum | no | `"android"` | One of: `android`, `androidx`, `android-studio`, `android-llvm` |
| `repository` | string | no | — | Restrict to a specific repo, e.g. `platform/frameworks/base` |
| `branch` | string | no | `"master"` | Branch or ref to search |
| `page_size` | integer | no | `20` | Results per page (max 50) |
| `page_token` | string | no | `""` | Pagination token from a previous response |
| `context_lines` | integer | no | `2` | Lines of source context around each match |

**Search operators:**

| Operator | Example | What it does |
|---|---|---|
| *(none)* | `ActivityThread` | Plain keyword / regex search |
| `file:` | `file:ActivityManager.java` | Restrict matches to a filename |
| `class:` | `class:Activity` | Match class definitions |
| `function:` | `function:dispatchTouchEvent` | Match function/method names |
| `package:` | `package:android.app` | Match package declarations |

Operators can be combined: `class:Activity file:Activity.java`

**Returns:** A list of matching files, each with code snippets showing the matched lines with surrounding context, plus a direct cs.android.com URL. If more results exist, a `page_token` is included for pagination.

**How it works internally:**
1. Builds a JSON body with `queryString`, `searchOptions` (page size, context lines, repository scope), and `snippetOptions`
2. Wraps it in a multipart/mixed batch envelope (mimicking the cs.android.com frontend)
3. POSTs to `grimoireoss-pa.clients6.google.com/batch` → `/v1/contents/search`
4. Parses the multipart response, extracting the inner JSON containing `searchResults[]` with file specs and snippets

---

### 2. `get_file_content`

Retrieves the full source code of a single file.

**Parameters:**

| Name | Type | Required | Default | Description |
|---|---|---|---|---|
| `path` | string | **yes** | — | File path within the repository (e.g. `core/java/android/app/Activity.java`) |
| `project` | enum | no | `"android"` | Project ID |
| `repository` | string | no | `"platform/superproject"` | Repository name |
| `branch` | string | no | `"master"` | Branch or ref |

**Returns:** File metadata (size, MIME type) followed by the full source wrapped in a syntax-highlighted code block.

**How it works internally:**
1. Builds a positional JSON array (protobuf-style) containing the repository key, branch, and file path
2. POSTs to the gRPC-web endpoint `/$rpc/devtools.grimoire.FileService/GetContentsStreaming`
3. The response is a deeply nested JSON array; the parser walks it recursively to find:
   - The source content (first long string containing newlines)
   - The MIME type (string starting with `text/`)
   - The file size (short numeric string)

---

### 3. `suggest_symbols`

Autocomplete for class names, method names, and file paths. Useful for discovering the exact name or location of a symbol before searching or fetching.

**Parameters:**

| Name | Type | Required | Default | Description |
|---|---|---|---|---|
| `query` | string | **yes** | — | Partial name to complete (e.g. `ActivityThr`) |
| `max_results` | integer | no | `10` | Maximum suggestions to return |

**Returns:** A list of suggestions, each with:
- Symbol title and type (class, method, etc.)
- File path and line number where the symbol is defined
- The matching source line

**How it works internally:**
1. Sends the partial query to `/v1/contents/suggest` via the batch envelope
2. Parses `suggestions[]` from the response, extracting file specs, line numbers, and match text

---

### 4. `browse_directory`

Lists files and subdirectories at a given path. Uses the **Gitiles JSON API** on `android.googlesource.com` (separate from the Grimoire search backend).

**Parameters:**

| Name | Type | Required | Default | Description |
|---|---|---|---|---|
| `path` | string | no | `""` (root) | Directory path to list |
| `branch` | string | no | `"master"` | Branch name |
| `repository` | string | no | `"platform/superproject"` | Repository to browse |

**Returns:** A sorted list of entries (directories first, then files, alphabetically). Each entry shows its name, type icon, and full path. Submodules are marked with a link icon.

**Important:** The AOSP superproject contains many **submodules** (e.g. `frameworks/base`). These appear as type `submodule` in directory listings. To browse *inside* a submodule, you must specify its repository explicitly:

```
# Lists the superproject root — frameworks/base shows as a submodule link
browse_directory(path="frameworks")

# To browse inside frameworks/base, specify the repo:
browse_directory(repository="platform/frameworks/base", path="core/java/android/app")
```

**How it works internally:**
1. Constructs a Gitiles URL: `https://android.googlesource.com/{repo}/+/refs/heads/{branch}/{path}/`
2. Appends `?format=JSON` to request JSON instead of HTML
3. Strips the `)]}'` XSSI prefix from the response
4. Parses entries, classifying each as `dir` (tree), `file` (blob), or `submodule` (commit)

---

### 5. `list_projects`

Returns the list of available Android source projects that can be searched.

**Parameters:** None.

**Returns:**

| Project ID | Name | Default Repository | Default Branch |
|---|---|---|---|
| `android` | Android (AOSP) | `platform/superproject` | `master` |
| `androidx` | AndroidX / Jetpack | `platform/frameworks/support` | `androidx-main` |
| `android-studio` | Android Studio | `platform/tools/adt/idea` | `mirror-goog-studio-main` |
| `android-llvm` | Android LLVM | `toolchain/llvm-project` | `main` |

---

## Installation

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```bash
# Clone and install
cd androidcodesearchmcp
uv sync
```

## Running

```bash
# Via the installed entry point
.venv/Scripts/androidcodesearchmcp.exe      # Windows
.venv/bin/androidcodesearchmcp              # Linux/macOS

# Or via uv
uv run androidcodesearchmcp

# Or as a Python module
uv run python -m androidcodesearchmcp
```

The server communicates over **stdio** (stdin/stdout JSON-RPC), so it will appear to hang — this is normal. It's waiting for an MCP client to connect.

## MCP Client Configuration

### Claude Code (VS Code extension / CLI)

Add to `~/.claude.json`:

**Linux / macOS:**

```json
{
  "mcpServers": {
    "androidcodesearch": {
      "type": "stdio",
      "command": "/absolute/path/to/.venv/bin/androidcodesearchmcp",
      "args": []
    }
  }
}
```

**Windows:**

```json
{
  "mcpServers": {
    "androidcodesearch": {
      "type": "stdio",
      "command": "C:\\absolute\\path\\to\\.venv\\Scripts\\androidcodesearchmcp.exe",
      "args": []
    }
  }
}
```

Or add to `.mcp.json` in the project root for project-scoped access.

### Claude Desktop

Add to `claude_desktop_config.json`:

- **macOS:** `~/Library/Application Support/Claude/claude_desktop_config.json`
- **Linux:** `~/.config/Claude/claude_desktop_config.json`
- **Windows:** `%APPDATA%\Claude\claude_desktop_config.json`

**Linux / macOS:**

```json
{
  "mcpServers": {
    "androidcodesearch": {
      "command": "/absolute/path/to/.venv/bin/androidcodesearchmcp",
      "args": []
    }
  }
}
```

**Windows:**

```json
{
  "mcpServers": {
    "androidcodesearch": {
      "command": "C:\\absolute\\path\\to\\.venv\\Scripts\\androidcodesearchmcp.exe",
      "args": []
    }
  }
}
```

## Project Structure

```
androidcodesearchmcp/
├── pyproject.toml                          # Project metadata, dependencies, entry point
├── .mcp.json                               # Project-scoped MCP config
├── src/androidcodesearchmcp/
│   ├── __init__.py
│   ├── __main__.py                         # python -m support
│   ├── api.py                              # Async API client (httpx)
│   │   ├── _batch_request()                #   Multipart batch transport (search, suggest)
│   │   ├── _grpc_request()                 #   gRPC-web transport (file content)
│   │   ├── search_code()                   #   → /v1/contents/search
│   │   ├── suggest_symbols()               #   → /v1/contents/suggest
│   │   ├── get_file_content()              #   → /$rpc/.../GetContentsStreaming
│   │   ├── browse_directory()              #   → Gitiles JSON API
│   │   └── list_projects()                 #   Static project list
│   └── server.py                           # MCP server (tool definitions + handlers)
│       ├── _lifespan()                     #   Creates shared httpx.AsyncClient
│       ├── list_tools()                    #   Registers 5 tools with schemas
│       ├── call_tool()                     #   Dispatches tool calls → api.py
│       └── main()                          #   Entry point (asyncio + stdio transport)
└── uv.lock                                 # Locked dependencies
```
