# MyDepartment Drive API

List, upload and delete the Drive folders and files of any MyDepartment user,
named by user id or by username (the email they sign in with). Meant for
server-to-server integrations that need to read, fill or clean up a user's
Drive without that user being signed in.

- [How it works](#how-it-works)
- [Authentication](#authentication)
- [Endpoints](#endpoints)
  - [List folders](#list-folders)
  - [List files](#list-files)
  - [Upload a file](#upload-a-file)
  - [Delete a file](#delete-a-file)
- [Folder paths](#folder-paths)
- [Ingestion status](#ingestion-status)
- [A file's life: upload to delete](#a-files-life-upload-to-delete)
- [Errors](#errors)
- [Python client example](#python-client-example)
- [Configuration](#configuration)
- [Implementation](#implementation)

## How it works

The Drive lives in the Department backend's MySQL database and file storage,
which this API has no connection to. Every call is therefore relayed to a set of
API-key routes added to the Department backend for this purpose, the same way
`/api/chatbot/list` relays `/assistants/catalog`:

```
client ──X-API-Key──▶ /api/drive/...                     (this API, port 8566)
                         │  DEPARTMENT_API_KEY
                         ▼
                      /api/storage-manager/service/...   (Department backend)
                         │
                         ▼
                      MySQL folders/documents, file storage, Weaviate ingest and removal
```

**A user's items are the ones they own** (`owner_id`), both private and shared
with the organization: sharing changes an item's visibility, not its owner.
Listings cover every organization the user belongs to unless `organization_id`
narrows them. Folders and files owned by other people, even when shared with the
user, are not included.

**Uploads run as the user.** The backend builds the same storage controller the
Drive UI uses, for that user in that organization, so the file is stored,
ingested into Weaviate, counted in folder sizes and recorded in the activity log
exactly as if the user had uploaded it in the browser. The user becomes its
owner.

**Deletes run as the user too**, through the same controller as a delete in
the UI and under the same rules: the file is removed from Weaviate, the
database and storage, and folder sizes and the activity log are updated. A
delete must name the user by id and the organization, so it can only ever
reach one file of one user.

## Authentication

Send `CHATBOT_INVOKE_API_KEY` (the same key as `/api/chatbot`) as either header:

```
X-API-Key: <key>
Authorization: Bearer <key>
```

Base URL: `https://mydepartment-api.mydepartment.ai` (or `http://localhost:8566`
on the server).

`/api/drive` is not in the IP allowlist's public prefixes, so when
`ALLOWED_IPS` is set it also applies to these routes. With `ALLOWED_IPS` empty,
as in production today, the API key is the only protection, so treat it as a
credential with access to every user's Drive.

## Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/drive/users/{user}/folders` | Every folder the user owns, flat |
| GET | `/api/drive/users/{user}/documents` | Files the user owns, optionally in one folder |
| POST | `/api/drive/users/{user}/documents` | Upload a file into the user's Drive (multipart) |
| DELETE | `/api/drive/users/{user_id}/documents/{document_id}?organization=...` | Delete one of the user's files by id |
| DELETE | `/api/drive/users/{user_id}/documents?organization=...&path=...` | Delete one of the user's files by its full path |

Deletes take the user id only. Elsewhere `{user}` is a user id (UUID) or a username (sign-in email), e.g.
`missions-admin@diplomacy.edu` or `33aa81cd-4975-4985-a035-4579913c37c1`.
Every response names the user both ways in `user_id` and `username`.

### List folders

```
GET /api/drive/users/{user}/folders
```

| Query parameter | Required | Description |
|-----------------|----------|-------------|
| `organization_id` | no | Only folders in this organization |
| `visibility` | no | `private` or `shared` |

The list is flat and sorted by name; `parent_id` rebuilds the tree (`null` for a
folder at the root of the Drive).

```bash
curl -H "X-API-Key: $CHATBOT_INVOKE_API_KEY" \
  "https://mydepartment-api.mydepartment.ai/api/drive/users/missions-admin@diplomacy.edu/folders"
```

```json
{
  "user_id": "33aa81cd-4975-4985-a035-4579913c37c1",
  "username": "missions-admin@diplomacy.edu",
  "count": 268,
  "folders": [
    {
      "id": "11451faf-c541-43da-be2c-d8ff800f15b4",
      "name": "10th meeting",
      "parent_id": "66b24a05-0033-44ee-973c-d30ebf4b6f8b",
      "organization_id": "3a3d809f-57d8-4a99-91a8-5de2639e218f",
      "visibility": "private",
      "size": 256314,
      "created_on": "2026-12-12T09:45:08",
      "modified_on": "2026-12-12T09:45:16"
    }
  ]
}
```

`size` is in bytes. To list a folder's subfolders, keep the folders whose
`parent_id` is that folder's id:

```bash
curl -s -H "X-API-Key: $CHATBOT_INVOKE_API_KEY" \
  "https://mydepartment-api.mydepartment.ai/api/drive/users/missions-admin@diplomacy.edu/folders" \
  | jq '.folders[] | select(.parent_id == "1e99ee07-8146-4d6e-8fb6-40b364cfc3b5")'
```

### List files

```
GET /api/drive/users/{user}/documents
```

| Query parameter | Required | Description |
|-----------------|----------|-------------|
| `folder_id` | no | Only files directly in this folder; `root` for files outside any folder |
| `folder` | no | Same, by folder name or [path](#folder-paths) |
| `organization_id` | no | Only files in this organization |
| `visibility` | no | `private` or `shared` |

Send `folder_id` or `folder`, not both (400). Without either, every file the
user owns is returned. Only files directly in the folder are listed, not those
in its subfolders.

```bash
# by folder id
curl -H "X-API-Key: $CHATBOT_INVOKE_API_KEY" \
  "https://mydepartment-api.mydepartment.ai/api/drive/users/missions-admin@diplomacy.edu/documents?folder_id=1e99ee07-8146-4d6e-8fb6-40b364cfc3b5"

# by folder name or path (-G with --data-urlencode encodes spaces and "/")
curl -G -H "X-API-Key: $CHATBOT_INVOKE_API_KEY" \
  "https://mydepartment-api.mydepartment.ai/api/drive/users/missions-admin@diplomacy.edu/documents" \
  --data-urlencode "folder=Congo"
```

```json
{
  "user_id": "33aa81cd-4975-4985-a035-4579913c37c1",
  "username": "missions-admin@diplomacy.edu",
  "count": 17,
  "documents": [
    {
      "id": "68c3dfae-084b-4f24-ac73-d83a94d3bb86",
      "name": "congo-decret-2009-477.pdf",
      "folder_id": "1e99ee07-8146-4d6e-8fb6-40b364cfc3b5",
      "organization_id": "3a3d809f-57d8-4a99-91a8-5de2639e218f",
      "visibility": "private",
      "type": "application/pdf",
      "size": 378461,
      "description": null,
      "weaviate_status": 1,
      "created_on": "2026-11-03T16:03:21",
      "modified_on": "2026-11-03T16:13:36"
    }
  ]
}
```

`size` is in bytes; `weaviate_status` is described under
[Ingestion status](#ingestion-status).

A folder name is not unique. When `folder` matches more than one folder the call
answers **409** with every candidate's full path, ready to send back:

```json
{
  "errors": [{
    "message": "Folder name is ambiguous; use its path or folder_id",
    "candidates": [
      {"id": "11451faf-c541-43da-be2c-d8ff800f15b4",
       "path": "Events/UN Global Mechanism on cybersecurity dedicated thematic groups (DTGs) 2026/2026-12-11/10th meeting"},
      {"id": "fddc8feb-0738-480c-836c-a997bd652041",
       "path": "Events/Seventh Review Conference of the Convention on Certain Conventional Weapons/2026-11-20/10th Meeting"}
    ]
  }]
}
```

### Upload a file

```
POST /api/drive/users/{user}/documents
Content-Type: multipart/form-data
```

| Form field | Required | Default | Description |
|------------|----------|---------|-------------|
| `file` | yes | | The file, up to 200 MB (`DRIVE_UPLOAD_MAX_MB`) |
| `path` | no | `""` (Drive root) | [Folder path](#folder-paths), e.g. `Events/EuroDIG 2026` |
| `create_folders` | no | `false` | `true` creates the folders of `path` that do not exist yet |
| `organization_id` | no | the organization the user last worked in | Organization to upload into; the user must be a member |
| `visibility` | no | `private` | `private` or `shared` |

A path that does not exist answers **404** naming what exists and what is
missing, unless `create_folders` is `true`. It is off by default so a typo does
not quietly create new folders. Folders created this way get the upload's
`visibility`, and inherit `shared` from a shared parent, as in the UI. A file
uploaded into a shared folder becomes shared too.

```bash
curl -H "X-API-Key: $CHATBOT_INVOKE_API_KEY" \
  -F "file=@report.pdf" \
  -F "path=Events/EuroDIG 2026" \
  -F "create_folders=true" \
  "https://mydepartment-api.mydepartment.ai/api/drive/users/missions-admin@diplomacy.edu/documents"
```

```json
{
  "user_id": "33aa81cd-4975-4985-a035-4579913c37c1",
  "username": "missions-admin@diplomacy.edu",
  "organization_id": "3a3d809f-57d8-4a99-91a8-5de2639e218f",
  "path": "Events/EuroDIG 2026",
  "created_folders": [],
  "document": {
    "id": "43694479-a8f3-4789-ad9a-57555400b5c2",
    "name": "report.pdf",
    "folder_id": "712e7a61-aa39-48bb-b2a3-fb932b245da3",
    "organization_id": "3a3d809f-57d8-4a99-91a8-5de2639e218f",
    "visibility": "private",
    "type": "application/pdf",
    "size": 482113,
    "description": null,
    "weaviate_status": 0,
    "created_on": "2026-12-17T12:10:20",
    "modified_on": "2026-12-17T12:10:20"
  }
}
```

- `path` is the folder the file landed in, spelled as the folders are stored
  (the request may differ in case and spacing). Empty for the Drive root.
- `created_folders` lists the folders this upload created, top-down, each with
  `id`, `name`, `parent_id`, `organization_id` and `visibility`.
- `document.weaviate_status` is always `0` here; the file is ingested in the
  background (see below).

A path that does not exist, without `create_folders=true`:

```json
{"errors": [{"message": "Folder not found; send create_folders=true to create it",
             "existing": "Events", "missing": "EuroDIG 2026"}]}
```

### Delete a file

```
DELETE /api/drive/users/{user_id}/documents/{document_id}?organization=...
DELETE /api/drive/users/{user_id}/documents?organization=...&path=Events/EuroDIG 2026/report.pdf
```

A delete names the file unambiguously: the user by **id only** (a username
answers 400, so a mistyped email can never reach another account), the
**organization** always, and the file by id or by its full path.

| Query parameter | Required | Description |
|-----------------|----------|-------------|
| `organization` | yes | The file's organization, by id or by name (case-insensitive, among the user's own organizations) |
| `path` | yes, without `document_id` | The file's full path: its [folder path](#folder-paths) from the Drive root followed by its name, e.g. `Events/EuroDIG 2026/report.pdf`; just the name for a file at the root |

A file in a different organization than the one sent answers **404**, even with
the right `document_id`. An organization the user does not belong to answers
**404** too; a name shared by several of the user's organizations answers
**409** with their ids.

The delete follows exactly the Drive UI's rules, enforced in the same
controller: only files the user owns can be deleted, and only when every folder
above the file is the user's own too. A file in another user's shared folder,
or in a subfolder of one, answers **403** even though the user owns it.

```bash
# by id
curl -G -X DELETE -H "X-API-Key: $CHATBOT_INVOKE_API_KEY" \
  "https://mydepartment-api.mydepartment.ai/api/drive/users/33aa81cd-4975-4985-a035-4579913c37c1/documents/43694479-a8f3-4789-ad9a-57555400b5c2" \
  --data-urlencode "organization=3a3d809f-57d8-4a99-91a8-5de2639e218f"

# by path, organization by name
curl -G -X DELETE -H "X-API-Key: $CHATBOT_INVOKE_API_KEY" \
  "https://mydepartment-api.mydepartment.ai/api/drive/users/33aa81cd-4975-4985-a035-4579913c37c1/documents" \
  --data-urlencode "organization=Missions" \
  --data-urlencode "path=Events/EuroDIG 2026/report.pdf"
```

```json
{
  "user_id": "33aa81cd-4975-4985-a035-4579913c37c1",
  "username": "missions-admin@diplomacy.edu",
  "organization_id": "3a3d809f-57d8-4a99-91a8-5de2639e218f",
  "organization_name": "Missions",
  "path": "Events/EuroDIG 2026/report.pdf",
  "rag_deleted": true,
  "document": {
    "id": "43694479-a8f3-4789-ad9a-57555400b5c2",
    "name": "report.pdf",
    "...": "the file as it was before the delete"
  }
}
```

- `rag_deleted` is `true` when the file was removed from Weaviate, `null` when
  it was never ingested (`weaviate_status` -1), and `false` when removing it
  from Weaviate failed. The file is deleted anyway, as in the UI, but its
  chunks may still turn up in chatbot answers; report it so they can be removed.
- A file still being ingested (`weaviate_status` 0) answers **400**
  `"Document is still being processed"`, as in the UI; retry once the status
  leaves 0.
- `path` is always the full path from the Drive root: a bare `report.pdf` is
  the file at the root, never a `report.pdf` in some folder, so a short path
  cannot reach into a folder by accident.
- Only the named user's own files are searched; another user's file with the
  same name or path is never a candidate. One call deletes at most one file.
- A path that still matches several files in the organization (names
  differing only in case) answers **409** with every candidate's `id` and
  `path`, and deletes nothing; send `document_id`.
- Content shared with other files is kept for them. Weaviate objects are keyed
  by the content hash, so when another document (any user's) has the same
  bytes, its index is kept and only this file's organization access is
  dropped; a stored file another document still points at stays on disk.
- `path` in the response is where the file was, spelled as stored, and
  `document` is the file as it was just before the delete.

The same file can be deleted only once; a second call answers **404**
`"Document not found"`.

## Folder paths

Used by `folder` when listing files, by `path` when uploading, and, followed by
the file name, by `path` when deleting.

- Folder names from the root of the user's Drive to the folder, separated by
  `/`, like the breadcrumb in the UI without "Drive": `Events/EuroDIG 2026`.
- Case-insensitive; spaces around `/` and leading or trailing `/` are ignored,
  so `events / eurodig 2026/` is the same path.
- A folder whose name itself contains `/` is written as it is:
  `Events/CSTD / 2026 - 2027 Inter-sessional Panel`.
- Paths go through the user's own folders only.
- For `folder`, an exact folder name is tried first, then a path; a bare name
  that is unique is enough (`folder=Congo`).
- For `path` on upload, only full paths from the root are accepted, and the
  folder is looked up in the target organization only.
- For `path` on delete, the same full path from the root ends with the file
  name, and is looked up in the sent `organization` only. A file the user owns
  inside another user's folder is found, then refused with 403.

Query strings must be URL-encoded (`/` as `%2F`, space as `+` or `%20`);
`curl -G --data-urlencode` and `requests` with `params=` do it for you:

```
/documents?folder=Events%2FEuroDIG+2026
```

## Ingestion status

`weaviate_status` on a file:

| Value | Meaning |
|-------|---------|
| `0` | Queued for ingestion |
| `2` | Searchable; the AI summary is still running |
| `1` | Done |
| `3` | Searchable, but the AI summary is incomplete |
| `-1` | Ingestion failed |

After an upload, list the file's folder until the status leaves `0` (searchable)
or reaches `1`, `3` or `-1` (settled). A small text file settles within seconds.

A file can be deleted at any status except `0`: while it is queued the delete
answers 400, since the ingestion still running would write it back into
Weaviate.

## A file's life: upload to delete

A run against production on 2026-12-18, entirely through this API, as
`missions-admin@diplomacy.edu` (`33aa81cd-…`) in the organization `Missions`,
with a 245-byte text file uploaded to the Drive root:

| Time | Step | Seen through |
|------|------|--------------|
| 15:36:34 | `POST …/documents` answers 200, `weaviate_status` 0; file stored under `documents/<organization_id>/<user_id>/`, activity `uploaded` | API response, backend log |
| 15:36:35 | File submitted to the ingestion service (chunker) | backend log |
| 15:36:47 | `weaviate_status` 2: searchable | listing, backend log |
| 15:36:49 | `weaviate_status` 1: done, activity `ingest_ready`; Weaviate holds 1 paragraph and 2 sentences with the file's text, access group `missions` | listing, Weaviate |
| 15:37:49 | `DELETE …/documents?organization=missions&path=<file name>` answers 200, `rag_deleted: true`, `organization_name: "Missions"`; activity `deleted` | API response |
| right after | Root listing empty; no database row, no file on disk, 0 paragraphs and 0 sentences in Weaviate (ingestion service reported `objects_deleted=4`) | listing, MySQL, disk, Weaviate |

Before the real delete, the same call with `organization=Diplo Team` (not one
of the user's) and with `path=Events/<file name>` (wrong folder) both answered
404 and deleted nothing.

To repeat it, upload a small file to the root of a test user, wait with
[`wait_until_settled`](#python-client-example), delete it by path, and check
that the root listing no longer has it.

## Errors

Errors use this API's usual body, `{"errors": [...]}`.

| Status | When |
|--------|------|
| 400 | Invalid `user`, `folder_id`, `document_id` or `organization_id`; both `folder` and `folder_id`; empty file or delete `path`; delete with a username instead of a user id, or a blank `organization`; delete of a file still being ingested |
| 401 | Missing API key |
| 403 | Wrong API key; upload into, or delete from, an organization the user is not a member of; delete of a file under another user's folder |
| 404 | Unknown user (`"User not found"`), folder (`"Folder not found"`), file to delete (`"Document not found"`, also when it is in another organization), delete `organization` not among the user's, or upload path (object with `existing` and `missing`) |
| 409 | `folder` matches several folders, a delete `path` several files, or a delete `organization` name several of the user's organizations (object with `candidates`) |
| 413 | File larger than `DRIVE_UPLOAD_MAX_MB` |
| 422 | Invalid parameter, e.g. `visibility` other than `private`/`shared`, no `file`, or a delete without `path` or `organization` |
| 502 | The Department backend failed, refused `DEPARTMENT_API_KEY`, or lacks the Drive service routes |
| 503 | The Department backend is unreachable or shedding load; retry later |

## Python client example

```python
import time

import requests

BASE = "https://mydepartment-api.mydepartment.ai"
HEADERS = {"X-API-Key": "<CHATBOT_INVOKE_API_KEY>"}
USER = "missions-admin@diplomacy.edu"  # or the user's UUID
USER_ID = "33aa81cd-4975-4985-a035-4579913c37c1"  # deletes take the id only
ORGANIZATION = "Missions"  # or its id


def list_folders(user):
    r = requests.get(f"{BASE}/api/drive/users/{user}/folders", headers=HEADERS, timeout=60)
    r.raise_for_status()
    return r.json()["folders"]


def list_files(user, folder=None, folder_id=None):
    params = {}
    if folder:
        params["folder"] = folder        # name or path
    if folder_id:
        params["folder_id"] = folder_id  # id, or "root"
    r = requests.get(
        f"{BASE}/api/drive/users/{user}/documents", headers=HEADERS, params=params, timeout=60
    )
    if r.status_code == 409:
        paths = [c["path"] for c in r.json()["errors"][0]["candidates"]]
        raise ValueError(f"Ambiguous folder name, use one of: {paths}")
    r.raise_for_status()
    return r.json()["documents"]


def upload(user, file_path, path="", create_folders=False, visibility="private"):
    with open(file_path, "rb") as f:
        r = requests.post(
            f"{BASE}/api/drive/users/{user}/documents",
            headers=HEADERS,
            files={"file": f},
            data={
                "path": path,
                "create_folders": "true" if create_folders else "false",
                "visibility": visibility,
            },
            timeout=300,
        )
    if r.status_code == 404 and isinstance(r.json()["errors"][0], dict):
        err = r.json()["errors"][0]
        raise FileNotFoundError(f"Missing folders {err['missing']!r} under {err['existing']!r}")
    r.raise_for_status()
    return r.json()


def wait_until_settled(user, document, timeout=300):
    deadline = time.time() + timeout
    while time.time() < deadline:
        files = list_files(user, folder_id=document["folder_id"] or "root")
        status = next(d["weaviate_status"] for d in files if d["id"] == document["id"])
        if status in (1, 3, -1):
            return status
        time.sleep(5)
    raise TimeoutError("The file is still being ingested")


def delete(user_id, organization, path=None, document_id=None):
    """Delete one file by its full path or by id; returns the deleted file."""
    url = f"{BASE}/api/drive/users/{user_id}/documents"
    params = {"organization": organization}
    if document_id:
        url += f"/{document_id}"
    else:
        params["path"] = path            # e.g. "Events/EuroDIG 2026/report.pdf"
    r = requests.delete(url, headers=HEADERS, params=params, timeout=120)
    if r.status_code == 409:
        candidates = r.json()["errors"][0]["candidates"]
        raise ValueError(f"Ambiguous, delete one of these by id: {candidates}")
    r.raise_for_status()
    result = r.json()
    if result["rag_deleted"] is False:
        print("warning: removed from the Drive but not from Weaviate:", result["path"])
    return result


result = upload(USER, "report.pdf", path="Events/EuroDIG 2026", create_folders=True)
print("uploaded to", result["path"], "created", [f["name"] for f in result["created_folders"]])
print("status", wait_until_settled(USER, result["document"]))
print([d["name"] for d in list_files(USER, folder="Events/EuroDIG 2026")])

deleted = delete(USER_ID, ORGANIZATION, path="Events/EuroDIG 2026/report.pdf")
print("deleted", deleted["path"], "from", deleted["organization_name"],
      "rag_deleted", deleted["rag_deleted"])
```

## Configuration

Set in the root `.env` of this API:

| Variable | Default | Description |
|----------|---------|-------------|
| `CHATBOT_INVOKE_API_KEY` | empty | Key callers present; shared with `/api/chatbot` |
| `DEPARTMENT_API_BASE_URL` | `https://api.mydepartment.ai` | Department backend |
| `DEPARTMENT_API_KEY` | empty | Backend service key; must equal the backend's `DIPLO_SSO_API_KEY` |
| `DEPARTMENT_API_KEY_HEADER` | `diplo-sso-api-key` | Header the backend reads that key from |
| `DRIVE_SERVICE_API_PATH` | `/api/storage-manager/service` | Backend prefix of the Drive service routes |
| `DRIVE_UPLOAD_MAX_MB` | `200` | Upload cap; matches nginx `client_max_body_size` in front of the backend |

## Implementation

### This API (`mydepartment-api`)

| File | Role |
|------|------|
| `app/api/routes/drive_route.py` | `/api/drive` routes, input checks, upload size cap, user id and organization required for deletes |
| `app/services/drive_service.py` | HTTP client for the backend service routes, error mapping |
| `app/schemas/drive_schema.py` | Response models |
| `app/api/routes/api.py` | Mounts the router at `/drive` |
| `app/core/config.py` | `DRIVE_SERVICE_API_PATH`, `DRIVE_UPLOAD_MAX_MB` |

### Department backend (`department-ai-production`)

`Backend/app/modules/storage_manager/routes/service_router.py`, mounted at
`/api/storage-manager/service` and guarded by `validate_api_key`
(`DIPLO_SSO_API_KEY` in the `diplo-sso-api-key` header):

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/storage-manager/service/users/{user}/folders` | Folders the user owns |
| GET | `/api/storage-manager/service/users/{user}/documents` | Files the user owns (`folder_id`, `folder`, `organization_id`, `visibility`) |
| POST | `/api/storage-manager/service/users/{user}/documents` | Upload as the user (`file`, `path`, `create_folders`, `organization_id`, `visibility`) |
| DELETE | `/api/storage-manager/service/users/{user_id}/documents/{document_id}` | Delete as the user, by id (`organization`) |
| DELETE | `/api/storage-manager/service/users/{user_id}/documents` | Delete as the user, by full `path` (`organization`) |

The delete also changed two shared backend files:

| File | Change |
|------|--------|
| `Backend/app/modules/storage_manager/services/folder_service.py` | `verify_folders_above_owned`: refuses (403) unless the document's folder and every folder above it are the user's |
| `Backend/app/modules/storage_manager/storage_manager_controller.py` | `delete_document` calls that check right after the document ownership check, and returns `rag_deleted` next to `message` |

Notes for maintainers:

- The upload loads the user for the target organization, pins that organization
  on the detached user object (as `impersonation.apply` does, so it is never
  committed to the user's row), and calls `StorageManagerController.create_folder`
  and `upload_document` with services built for that user. Storage path,
  ingestion, folder sizes and activity log therefore match a UI upload.
- Deletes pin the file's own organization the same way and call
  `StorageManagerController.delete_document`, which now also returns
  `rag_deleted`. Every delete rule (owner, folders above, ingestion status)
  lives in the controller, shared with the UI; the route only finds the file
  and turns the controller's 4xx `HTTPException`s into JSON refusals.
- The folders-above check applies to the Drive UI as well: a user can no
  longer delete their own file from inside a folder another user owns (shared
  or not), where before only the file's owner was checked. On 2026-12-18 this
  covered 448 files directly in another user's folder and 105 in the user's
  own subfolder of one. Deleting a whole folder in the UI is unchanged.
- The route looks the user up by id only and resolves `organization` among the
  user's own organizations (`user_organization_roles`), by id or by
  case-insensitive name; the file must be in that organization.
- The routes answer their own 400/403/404/409 as JSON. The backend's global
  handler renders every `HTTPException` 404 as bare `404 Not Found` text, which
  the gateway could not tell apart from a missing route, and logs other refusals
  as errors with a traceback. The gateway relies on this: a JSON 404 comes from
  these routes, a text 404 means the routes are not deployed.

### Deployment

The backend serves the routes after a restart (`supervisorctl restart
department_ai_new_prod`); this API after a rebuild
(`docker compose up -d --build --no-deps api`). Deploy the backend first: until
it has the routes, this API answers 502 "Drive service route not found on the
backend".

To check a deploy without touching any file, send deletes that cannot match:

```bash
# backend has the delete routes: JSON 404 {"detail":"User not found"}
curl -X DELETE -H "diplo-sso-api-key: $DEPARTMENT_API_KEY" \
  "https://api.mydepartment.ai/api/storage-manager/service/users/00000000-0000-4000-8000-000000000000/documents/00000000-0000-4000-8000-000000000001?organization=x"

# this API has them: 400 "Name the user by id (UUID) to delete"
curl -X DELETE -H "X-API-Key: $CHATBOT_INVOKE_API_KEY" \
  "http://localhost:8566/api/drive/users/missions-admin@diplomacy.edu/documents/00000000-0000-4000-8000-000000000001?organization=x"
```
