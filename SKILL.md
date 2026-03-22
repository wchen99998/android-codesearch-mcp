# Android Code Search — Direct API Skill

Search and browse the **Android Open Source Project (AOSP)** source code hosted on [cs.android.com](https://cs.android.com) by calling the public APIs directly. No MCP server, local checkout, or authentication required.

## Available Projects

| Project ID | Name | Default Repository | Default Branch |
|---|---|---|---|
| `android` | Android (AOSP) | `platform/superproject` | `master` |
| `androidx` | AndroidX / Jetpack | `platform/frameworks/support` | `androidx-main` |
| `android-studio` | Android Studio | `platform/tools/adt/idea` | `mirror-goog-studio-main` |
| `android-llvm` | Android LLVM | `toolchain/llvm-project` | `main` |

## API Overview

Two backend hosts are used. All endpoints are public — no authentication is needed. An API key embedded in the cs.android.com frontend is used:

```
API_KEY = AIzaSyD1ZDuAdU_IZqa3Wscr053WydRT7FoJdmQ
```

| Capability | Host | Transport |
|---|---|---|
| Code search | `grimoireoss-pa.clients6.google.com` | Multipart batch POST |
| Symbol suggest | `grimoireoss-pa.clients6.google.com` | Multipart batch POST |
| File content | `grimoireoss-pa.clients6.google.com` | gRPC-web POST |
| Directory listing | `android.googlesource.com` | Gitiles JSON GET |

---

## 1. Search Code

Full-text and regex search across AOSP repositories. Supports operators: `file:`, `function:`, `class:`, `package:` (can be combined).

### Request

The search API uses a multipart/mixed batch envelope. Replace `QUERY`, `PROJECT`, `REPO`, `BRANCH`, `PAGE_SIZE`, `CONTEXT_LINES`, and `PAGE_TOKEN` as needed.

```bash
curl -s -X POST \
  'https://grimoireoss-pa.clients6.google.com/batch?$ct=multipart/mixed;%20boundary=batch_boundary' \
  -H 'Content-Type: text/plain; charset=UTF-8' \
  -H 'Origin: https://cs.android.com' \
  -H 'Referer: https://cs.android.com/' \
  --data-binary '--batch_boundary
Content-Type: application/http
Content-Transfer-Encoding: binary
Content-ID: <batch_boundary+gapiRequest@googleapis.com>

POST /v1/contents/search?alt=json&key=AIzaSyD1ZDuAdU_IZqa3Wscr053WydRT7FoJdmQ
Content-Type: application/json

{"queryString":"QUERY","searchOptions":{"enableDiagnostics":false,"exhaustive":false,"isDedupResultsEnabled":false,"numberOfContextLines":CONTEXT_LINES,"pageSize":PAGE_SIZE,"pageToken":"PAGE_TOKEN","pathPrefix":"","repositoryScope":{"ossProject":"PROJECT","repositoryName":"REPO"},"retrieveMultibranchResults":true,"savedQuery":"","scoringModel":"","showPersonalizedResults":false,"suppressGitLegacyResults":false},"snippetOptions":{"minSnippetLinesPerFile":10,"minSnippetLinesPerPage":60,"numberOfContextLines":CONTEXT_LINES}}
--batch_boundary--'
```

**Defaults:** `PROJECT` = `android`, `REPO` = `""` (all repos), `BRANCH` = `master`, `PAGE_SIZE` = `20` (max 50), `CONTEXT_LINES` = `2`, `PAGE_TOKEN` = `""`.

When restricting to a specific repository, add `"refSpec":"BRANCH"` inside `repositoryScope`. When searching all repos, omit `refSpec` and `repositoryName` (or leave them as empty strings).

### Response

The response is multipart/mixed. Extract the JSON object from the body. Key fields:

```json
{
  "totalResults": "142",
  "nextPageToken": "...",
  "searchResults": [
    {
      "fileSearchResult": {
        "fileSpec": {
          "path": "core/java/android/app/Activity.java",
          "sourceRoot": {
            "repositoryKey": {
              "ossProject": "android",
              "repositoryName": "platform/frameworks/base"
            },
            "refSpec": "master"
          }
        },
        "snippets": [
          {
            "snippetLines": [
              { "lineNumber": "123", "lineText": "    public class Activity extends ..." }
            ]
          }
        ]
      }
    }
  ]
}
```

Use `nextPageToken` as the `PAGE_TOKEN` in a subsequent request to paginate.

A direct link to any result can be constructed as:
```
https://cs.android.com/{ossProject}/{repositoryName}/+/{refSpec}:{path}
```

---

## 2. Suggest Symbols

Autocomplete for class names, method names, and file paths. Useful for discovering exact symbol names before searching.

### Request

```bash
curl -s -X POST \
  'https://grimoireoss-pa.clients6.google.com/batch?$ct=multipart/mixed;%20boundary=batch_boundary' \
  -H 'Content-Type: text/plain; charset=UTF-8' \
  -H 'Origin: https://cs.android.com' \
  -H 'Referer: https://cs.android.com/' \
  --data-binary '--batch_boundary
Content-Type: application/http
Content-Transfer-Encoding: binary
Content-ID: <batch_boundary+gapiRequest@googleapis.com>

POST /v1/contents/suggest?alt=json&key=AIzaSyD1ZDuAdU_IZqa3Wscr053WydRT7FoJdmQ
Content-Type: application/json

{"queryString":"QUERY","suggestOptions":{"enableDiagnostics":false,"maxSuggestions":MAX_RESULTS,"pathPrefix":"","repositoryScope":{},"retrieveMultibranchResults":true,"savedQuery":"","showPersonalizedResults":false,"suppressGitLegacyResults":false}}
--batch_boundary--'
```

**Defaults:** `MAX_RESULTS` = `10`.

### Response

Extract the JSON from the multipart body:

```json
{
  "suggestions": [
    {
      "title": "ActivityThread",
      "fileSpec": {
        "path": "core/java/android/app/ActivityThread.java",
        "sourceRoot": {
          "repositoryKey": {
            "ossProject": "android",
            "repositoryName": "platform/frameworks/base"
          },
          "refSpec": "master"
        }
      },
      "lineNumber": "42",
      "match": { "lineNumber": "42", "lineText": "public final class ActivityThread extends ..." },
      "symbol": { "type": "CLASS" }
    }
  ]
}
```

---

## 3. Get File Content

Retrieve the full source of a single file. Uses a gRPC-web endpoint (not the batch envelope).

### Request

Replace `PROJECT`, `REPO`, `BRANCH`, and `FILE_PATH` accordingly.

```bash
curl -s -X POST \
  'https://grimoireoss-pa.clients6.google.com/$rpc/devtools.grimoire.FileService/GetContentsStreaming?$httpHeaders=X-Goog-Api-Key%3AAIzaSyD1ZDuAdU_IZqa3Wscr053WydRT7FoJdmQ%0D%0AX-Goog-Api-Client%3Agrpc-web%2F1.0.0%20grimoire%2F1.0.0%0D%0AX-Server-Timeout%3A60%0D%0AContent-Type%3Aapplication%2Fjson%2Bprotobuf%0D%0AX-User-Agent%3Agrpc-web-javascript%2F0.1' \
  -H 'Content-Type: application/x-www-form-urlencoded;charset=UTF-8' \
  -H 'Origin: https://cs.android.com' \
  -H 'Referer: https://cs.android.com/' \
  --data-raw '[[[[null,"REPO",null,null,"PROJECT"],null,"BRANCH","BRANCH"],"FILE_PATH"],1,null,1,null,null,null,null,1]'
```

**Defaults:** `PROJECT` = `android`, `REPO` = `platform/superproject`, `BRANCH` = `master`.

**Example** — fetch `core/java/android/app/Activity.java` from `platform/frameworks/base`:

```bash
curl -s -X POST \
  'https://grimoireoss-pa.clients6.google.com/$rpc/devtools.grimoire.FileService/GetContentsStreaming?$httpHeaders=X-Goog-Api-Key%3AAIzaSyD1ZDuAdU_IZqa3Wscr053WydRT7FoJdmQ%0D%0AX-Goog-Api-Client%3Agrpc-web%2F1.0.0%20grimoire%2F1.0.0%0D%0AX-Server-Timeout%3A60%0D%0AContent-Type%3Aapplication%2Fjson%2Bprotobuf%0D%0AX-User-Agent%3Agrpc-web-javascript%2F0.1' \
  -H 'Content-Type: application/x-www-form-urlencoded;charset=UTF-8' \
  -H 'Origin: https://cs.android.com' \
  -H 'Referer: https://cs.android.com/' \
  --data-raw '[[[[null,"platform/frameworks/base",null,null,"android"],null,"master","master"],"core/java/android/app/Activity.java"],1,null,1,null,null,null,null,1]'
```

### Response

The response is a deeply nested JSON array (gRPC-web protobuf-style). To find the source code:
- Walk the nested arrays looking for the first long string (>50 chars) that contains newlines and does **not** start with `<div` or `http` — that is the raw source content.
- The MIME type is the first string starting with `text/`.
- The file size is a short numeric string (fewer than 10 digits).

---

## 4. Browse Directory

List files and subdirectories at a path in an AOSP repository. Uses the **Gitiles JSON API** on `android.googlesource.com`.

### Request

```bash
curl -s 'https://android.googlesource.com/REPO/+/refs/heads/BRANCH/PATH/?format=JSON' \
  -H 'Referer: https://cs.android.com'
```

**Defaults:** `REPO` = `platform/superproject`, `BRANCH` = `master`, `PATH` = `` (empty = root).

**Example** — list `core/java/android/app` inside `platform/frameworks/base`:

```bash
curl -s 'https://android.googlesource.com/platform/frameworks/base/+/refs/heads/master/core/java/android/app/?format=JSON' \
  -H 'Referer: https://cs.android.com'
```

### Response

The response has an XSSI prefix `)]}'\n` that must be stripped before parsing. After stripping:

```json
{
  "entries": [
    { "name": "Activity.java", "type": "blob", "id": "..." },
    { "name": "admin",         "type": "tree", "id": "..." },
    { "name": "some-submodule","type": "commit","id": "..." }
  ]
}
```

Entry type mapping:
| Gitiles `type` | Meaning |
|---|---|
| `tree` | Directory |
| `blob` | File |
| `commit` | Submodule |

**Important — submodules:** The AOSP superproject (`platform/superproject`) contains many submodules (e.g. `frameworks/base`). These appear as `commit` entries. To browse *inside* a submodule, you must use its repository name directly:

```bash
# This lists the superproject root — frameworks/base shows as a submodule
curl -s 'https://android.googlesource.com/platform/superproject/+/refs/heads/master/frameworks/?format=JSON' \
  -H 'Referer: https://cs.android.com'

# To browse inside frameworks/base, use its repo:
curl -s 'https://android.googlesource.com/platform/frameworks/base/+/refs/heads/master/?format=JSON' \
  -H 'Referer: https://cs.android.com'
```

---

## Tips

- **Combine search operators** for precise queries: `class:Activity file:Activity.java package:android.app`
- **Use suggest first** when unsure of the exact class/method name, then search or fetch the file.
- **Pagination:** If `nextPageToken` is present in a search response, pass it as `PAGE_TOKEN` to get the next page.
- **Large files:** The file content endpoint returns the entire file. For very large files, consider searching for the relevant section first.
- **Parsing batch responses:** The multipart response body contains HTTP sub-responses. The JSON payload is embedded inside — extract the first `{...}` JSON object from the response text.
