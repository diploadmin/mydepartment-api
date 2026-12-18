"""List, upload and delete a MyDepartment user's Drive files by user id or username.

The Drive lives in the Department backend's database and storage, which this
service has no connection to, so every call is relayed to that backend's
API-key service routes, the same way the chatbot catalog is.
"""

from typing import Any, Dict, Optional
from urllib.parse import quote

import httpx

from app.core.config import (
    DEPARTMENT_API_BASE_URL,
    DEPARTMENT_API_KEY,
    DEPARTMENT_API_KEY_HEADER,
    DRIVE_SERVICE_API_PATH,
)
from app.core.logging import logger


class DriveUpstreamError(Exception):
    """The Department backend refused or failed the request."""

    def __init__(self, detail: Any, status_code: int = 502):
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


class DriveService:
    """Thin client for the Department backend's Drive service routes."""

    def __init__(self) -> None:
        base = (DEPARTMENT_API_BASE_URL or "").rstrip("/")
        path = "/" + (DRIVE_SERVICE_API_PATH or "").strip("/")
        self.base_url = f"{base}{path}"

    async def _request(self, method: str, path: str, **kwargs: Any) -> Dict[str, Any]:
        headers = (
            {DEPARTMENT_API_KEY_HEADER: DEPARTMENT_API_KEY}
            if DEPARTMENT_API_KEY
            else {}
        )
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=10.0)) as client:
                response = await client.request(
                    method, f"{self.base_url}{path}", headers=headers, **kwargs
                )
        except httpx.HTTPError as exc:
            logger.error(f"[drive] {method} {path} failed: {exc}")
            raise DriveUpstreamError("Drive service unreachable", 503) from exc

        status = response.status_code
        if status < 400:
            return response.json()

        try:
            detail = (response.json() or {}).get("detail")
        except (ValueError, AttributeError):
            detail = None
        if status == 401:
            raise DriveUpstreamError(
                "Drive service refused the service key; check DEPARTMENT_API_KEY", 502
            )
        if status == 404 and not detail:
            # The backend renders every unrouted 404 as bare text; the Drive
            # routes' own 404s (unknown user or folder) carry a JSON detail.
            raise DriveUpstreamError("Drive service route not found on the backend", 502)
        if status in (400, 403, 404, 409, 422, 503):
            # Meant for the caller as they are: bad input, not a member of the
            # organization, unknown user/folder, ambiguous folder name, or the
            # backend shedding load.
            raise DriveUpstreamError(detail or f"Drive request returned {status}", status)
        logger.error(f"[drive] {method} {path} returned {status}: {detail}")
        raise DriveUpstreamError(f"Drive request returned {status}", 502)

    @staticmethod
    def _user_path(user: str) -> str:
        # A username is free text; it must stay a single path segment.
        return f"/users/{quote(user, safe='@')}"

    @staticmethod
    def _present(params: Dict[str, Optional[str]]) -> Dict[str, str]:
        return {k: v for k, v in params.items() if v}

    async def list_folders(
        self,
        user: str,
        organization_id: Optional[str] = None,
        visibility: Optional[str] = None,
    ) -> Dict[str, Any]:
        """``user`` is a user id or a username (sign-in email)."""
        return await self._request(
            "GET",
            f"{self._user_path(user)}/folders",
            params=self._present(
                {"organization_id": organization_id, "visibility": visibility}
            ),
        )

    async def list_documents(
        self,
        user: str,
        organization_id: Optional[str] = None,
        visibility: Optional[str] = None,
        folder_id: Optional[str] = None,
        folder: Optional[str] = None,
    ) -> Dict[str, Any]:
        """``user`` is a user id or a username (sign-in email); ``folder`` is a
        folder name or path, resolved by the backend."""
        return await self._request(
            "GET",
            f"{self._user_path(user)}/documents",
            params=self._present(
                {
                    "organization_id": organization_id,
                    "visibility": visibility,
                    "folder_id": folder_id,
                    "folder": folder,
                }
            ),
        )

    async def upload_document(
        self,
        user: str,
        file_name: str,
        content: bytes,
        content_type: Optional[str],
        path: str = "",
        organization_id: Optional[str] = None,
        visibility: str = "private",
        create_folders: bool = False,
    ) -> Dict[str, Any]:
        """Store a file in the user's Drive at ``path``; the backend ingests it."""
        return await self._request(
            "POST",
            f"{self._user_path(user)}/documents",
            files={"file": (file_name, content, content_type or "application/octet-stream")},
            data=self._present(
                {
                    "path": path,
                    "organization_id": organization_id,
                    "visibility": visibility,
                    "create_folders": "true" if create_folders else "false",
                }
            ),
        )

    async def delete_document(
        self,
        user_id: str,
        organization: str,
        document_id: Optional[str] = None,
        path: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Delete a file by id, or by full path resolved by the backend.

        ``organization`` is the file's organization by id or name.
        """
        if document_id:
            return await self._request(
                "DELETE",
                f"{self._user_path(user_id)}/documents/{document_id}",
                params={"organization": organization},
            )
        return await self._request(
            "DELETE",
            f"{self._user_path(user_id)}/documents",
            params={"path": path, "organization": organization},
        )
