"""List and upload the Drive folders and files of a MyDepartment user.

The user is named by id or by username (the email they sign in with). A
user's items are the ones they own, private or shared with the organization,
across every organization they belong to unless ``organization_id`` narrows it.
"""

import uuid
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Path, Query, UploadFile

from app.api.auth.chatbot_auth import verify_chatbot_api_key
from app.core.config import DRIVE_UPLOAD_MAX_MB
from app.schemas.drive_schema import (
    DriveDocumentListResponse,
    DriveFolderListResponse,
    DriveUploadResponse,
)
from app.services.drive_service import DriveService, DriveUpstreamError

router = APIRouter(dependencies=[Depends(verify_chatbot_api_key)])

_VISIBILITY = "^(private|shared)$"

_USER = Path(..., description="User id (UUID) or username (sign-in email)")


def _id(value: Optional[str], name: str) -> Optional[str]:
    """An id checked before it becomes part of a backend URL."""
    if value is None:
        return None
    try:
        return str(uuid.UUID(value))
    except (ValueError, TypeError, AttributeError) as exc:
        raise HTTPException(status_code=400, detail=f"Invalid {name}") from exc


def _user(value: str) -> str:
    """A user id in canonical form, or the username as given."""
    try:
        return str(uuid.UUID(value))
    except ValueError:
        username = value.strip()
        if not username:
            raise HTTPException(status_code=400, detail="Invalid user")
        return username


@router.get("/users/{user}/folders", summary="Folders a user owns")
async def list_user_folders(
    user: str = _USER,
    organization_id: Optional[str] = Query(None),
    visibility: Optional[str] = Query(None, pattern=_VISIBILITY),
    service: DriveService = Depends(DriveService),
) -> DriveFolderListResponse:
    """Flat list of every folder; ``parent_id`` rebuilds the tree."""
    try:
        result = await service.list_folders(
            _user(user), _id(organization_id, "organization_id"), visibility
        )
    except DriveUpstreamError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return DriveFolderListResponse(**result)


@router.get("/users/{user}/documents", summary="Files a user owns")
async def list_user_documents(
    user: str = _USER,
    organization_id: Optional[str] = Query(None),
    visibility: Optional[str] = Query(None, pattern=_VISIBILITY),
    folder_id: Optional[str] = Query(
        None, description="Only files directly in this folder; 'root' for files outside any folder"
    ),
    folder: Optional[str] = Query(
        None,
        description=(
            "Like folder_id, by folder name or by path such as 'Events/EuroDIG 2026'. "
            "An ambiguous name answers 409 with the matching folders' paths."
        ),
    ),
    service: DriveService = Depends(DriveService),
) -> DriveDocumentListResponse:
    if folder_id and folder:
        raise HTTPException(status_code=400, detail="Send folder_id or folder, not both")
    if folder_id != "root":
        folder_id = _id(folder_id, "folder_id")
    try:
        result = await service.list_documents(
            _user(user),
            _id(organization_id, "organization_id"),
            visibility,
            folder_id,
            (folder or "").strip() or None,
        )
    except DriveUpstreamError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return DriveDocumentListResponse(**result)


@router.post("/users/{user}/documents", summary="Upload a file into a user's Drive")
async def upload_user_document(
    user: str = _USER,
    file: UploadFile = File(...),
    path: str = Form(
        "", description="Folder path such as 'Events/EuroDIG 2026'; empty for the Drive root"
    ),
    organization_id: Optional[str] = Form(
        None, description="Defaults to the organization the user last worked in"
    ),
    visibility: str = Form("private", pattern=_VISIBILITY),
    create_folders: bool = Form(
        False, description="Create the folders of the path that do not exist yet"
    ),
    service: DriveService = Depends(DriveService),
) -> DriveUploadResponse:
    """Store the file as if the user had uploaded it in the Drive UI.

    The file is ingested in the background: ``document.weaviate_status`` is 0
    in the response, 2 once the file is searchable, and 1 when the AI summary
    is done too (3 if the summary is incomplete, -1 on failure).
    A path that does not exist answers 404 naming the missing part, unless
    ``create_folders`` is true.
    """
    max_bytes = DRIVE_UPLOAD_MAX_MB * 1024 * 1024
    content = await file.read(max_bytes + 1)
    if len(content) > max_bytes:
        raise HTTPException(
            status_code=413, detail=f"The file is larger than {DRIVE_UPLOAD_MAX_MB} MB."
        )
    if not content:
        raise HTTPException(status_code=400, detail="The file is empty.")

    try:
        result = await service.upload_document(
            _user(user),
            file.filename or "document",
            content,
            file.content_type,
            path=path.strip(),
            organization_id=_id(organization_id, "organization_id"),
            visibility=visibility,
            create_folders=create_folders,
        )
    except DriveUpstreamError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return DriveUploadResponse(**result)
