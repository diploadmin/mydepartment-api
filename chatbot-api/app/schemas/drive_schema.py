"""Response models for the user Drive listings (/api/drive)."""

from typing import List, Optional

from pydantic import BaseModel


class DriveFolder(BaseModel):
    id: str
    name: str
    # None for a folder at the root of the Drive.
    parent_id: Optional[str] = None
    organization_id: Optional[str] = None
    visibility: Optional[str] = None
    size: Optional[int] = None
    created_on: Optional[str] = None
    modified_on: Optional[str] = None


class DriveDocument(BaseModel):
    id: str
    name: str
    # None for a file outside any folder.
    folder_id: Optional[str] = None
    organization_id: Optional[str] = None
    visibility: Optional[str] = None
    type: Optional[str] = None
    size: Optional[int] = None
    description: Optional[str] = None
    # 0 queued, 2 searchable while the AI summary runs, 1 done, 3 searchable but
    # the summary is incomplete, -1 failed.
    weaviate_status: Optional[int] = None
    created_on: Optional[str] = None
    modified_on: Optional[str] = None


class DriveFolderListResponse(BaseModel):
    user_id: str
    # The user's sign-in email, whichever of the two the request named.
    username: Optional[str] = None
    count: int
    folders: List[DriveFolder] = []


class DriveDocumentListResponse(BaseModel):
    user_id: str
    username: Optional[str] = None
    count: int
    documents: List[DriveDocument] = []


class DriveUploadResponse(BaseModel):
    user_id: str
    username: Optional[str] = None
    organization_id: str
    # Folder the file landed in, as stored names; empty for the Drive root.
    path: str = ""
    # Folders of the path created by this upload (create_folders=true).
    created_folders: List[DriveFolder] = []
    # weaviate_status starts at 0; list the folder to follow it to 1.
    document: DriveDocument


class DriveDeleteResponse(BaseModel):
    user_id: str
    username: Optional[str] = None
    organization_id: Optional[str] = None
    organization_name: Optional[str] = None
    # Where the file was, as stored names: 'Events/EuroDIG 2026/report.pdf'.
    path: str
    # False when removing it from Weaviate failed and its chunks may still be
    # searchable; None when it was never ingested.
    rag_deleted: Optional[bool] = None
    # The file as it was just before the delete.
    document: DriveDocument
