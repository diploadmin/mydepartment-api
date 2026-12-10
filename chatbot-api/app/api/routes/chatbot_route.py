"""Call a MyDepartment chatbot by its uid or by its public share link.

Two identifiers, one behaviour: the uid can sit in the path or, together with
the share link, in the body. Every route runs the chatbot exactly as the
public embed does, so answers match what the shareable link produces.
"""

import uuid
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse

from app.api.auth.chatbot_auth import verify_chatbot_api_key
from app.core.config import CHATBOT_DOCUMENT_MAX_MB
from app.schemas.chatbot_schema import (
    ChatbotDocumentListResponse,
    ChatbotDocumentUploadResponse,
    ChatbotInfoResponse,
    ChatbotInvokeRequest,
    ChatbotInvokeResponse,
    ChatbotListResponse,
    ChatbotMessageRequest,
)
from app.services.chatbot_service import (
    ChatbotNotFound,
    ChatbotService,
    ChatbotUpstreamError,
    resolve_chatbot_uid,
)

router = APIRouter(dependencies=[Depends(verify_chatbot_api_key)])

_NOT_FOUND = "Chatbot not found, or it is not shared publicly"

# Streamed answers must reach the client token by token, so opt out of the
# buffering nginx applies to proxied responses by default.
_STREAM_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


def _uid(chatbot_uid: Optional[str], public_link: Optional[str] = None) -> str:
    try:
        return resolve_chatbot_uid(chatbot_uid, public_link)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


async def _answer(
    service: ChatbotService, chatbot_uid: str, data: ChatbotMessageRequest
) -> ChatbotInvokeResponse:
    try:
        result = await service.invoke(
            chatbot_uid, data.message, data.thread_id, data.model, data.prompt
        )
    except ChatbotNotFound as exc:
        raise HTTPException(status_code=404, detail=_NOT_FOUND) from exc
    except ChatbotUpstreamError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return ChatbotInvokeResponse(**result)


async def _stream(
    service: ChatbotService, chatbot_uid: str, data: ChatbotMessageRequest
) -> StreamingResponse:
    # Resolving the chatbot and thread up front turns setup failures into real
    # HTTP errors; once the stream starts, the status code is already sent.
    try:
        await service.get_chatbot(chatbot_uid)
        thread_id = data.thread_id or await service.create_thread(chatbot_uid)
    except ChatbotNotFound as exc:
        raise HTTPException(status_code=404, detail=_NOT_FOUND) from exc
    except ChatbotUpstreamError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    return StreamingResponse(
        service.stream(chatbot_uid, thread_id, data.message, data.model, data.prompt),
        media_type="text/event-stream",
        headers={**_STREAM_HEADERS, "X-Thread-Id": thread_id},
    )


def _id(value: str, name: str) -> str:
    """A thread or document id, checked before it becomes part of a backend URL."""
    try:
        return str(uuid.UUID(value))
    except (ValueError, TypeError, AttributeError) as exc:
        raise HTTPException(status_code=400, detail=f"Invalid {name}") from exc


def _client_ip(request: Request) -> Optional[str]:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.headers.get("x-real-ip") or (
        request.client.host if request.client else None
    )


# Declared before /{chatbot_uid} so these literal paths win the match.
@router.get("/list", summary="Every chatbot, with its organization and owner")
async def list_chatbots(
    service: ChatbotService = Depends(ChatbotService),
) -> ChatbotListResponse:
    try:
        chatbots = await service.list_chatbots()
    except ChatbotUpstreamError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return ChatbotListResponse(count=len(chatbots), chatbots=chatbots)


@router.post("/invoke", summary="Ask a chatbot identified in the body")
async def invoke_chatbot(
    data: ChatbotInvokeRequest,
    service: ChatbotService = Depends(ChatbotService),
) -> ChatbotInvokeResponse:
    return await _answer(service, _uid(data.chatbot_uid, data.public_link), data)


@router.post("/stream", summary="Stream a chatbot identified in the body")
async def stream_chatbot(
    data: ChatbotInvokeRequest,
    service: ChatbotService = Depends(ChatbotService),
) -> StreamingResponse:
    return await _stream(service, _uid(data.chatbot_uid, data.public_link), data)


@router.get("/{chatbot_uid}", summary="Details of a publicly shared chatbot")
async def get_chatbot(
    chatbot_uid: str,
    service: ChatbotService = Depends(ChatbotService),
) -> ChatbotInfoResponse:
    resolved = _uid(chatbot_uid)
    try:
        chatbot = await service.get_chatbot(resolved)
    except ChatbotNotFound as exc:
        raise HTTPException(status_code=404, detail=_NOT_FOUND) from exc
    except ChatbotUpstreamError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    return ChatbotInfoResponse(
        chatbot_uid=resolved,
        name=chatbot.get("name"),
        description=chatbot.get("description"),
        model=service.default_model(chatbot),
    )


@router.post("/{chatbot_uid}", summary="Ask a chatbot by uid")
async def ask_chatbot(
    chatbot_uid: str,
    data: ChatbotMessageRequest,
    service: ChatbotService = Depends(ChatbotService),
) -> ChatbotInvokeResponse:
    return await _answer(service, _uid(chatbot_uid), data)


@router.post("/{chatbot_uid}/stream", summary="Stream a chatbot answer by uid")
async def stream_chatbot_by_uid(
    chatbot_uid: str,
    data: ChatbotMessageRequest,
    service: ChatbotService = Depends(ChatbotService),
) -> StreamingResponse:
    return await _stream(service, _uid(chatbot_uid), data)


@router.post(
    "/{chatbot_uid}/documents",
    summary="Attach a document to a conversation",
)
async def upload_document(
    chatbot_uid: str,
    request: Request,
    file: UploadFile = File(...),
    thread_id: Optional[str] = Form(None),
    service: ChatbotService = Depends(ChatbotService),
) -> ChatbotDocumentUploadResponse:
    """Upload a PDF, DOCX, DOC, HTML, TXT or MD file for one conversation.

    Omit ``thread_id`` to start a new conversation. Send the returned
    ``thread_id`` with the next message and the chatbot reads the document
    as part of it. The chatbot must allow documents in the conversation.
    """
    resolved = _uid(chatbot_uid)
    if thread_id:
        thread_id = _id(thread_id, "thread_id")
    max_bytes = CHATBOT_DOCUMENT_MAX_MB * 1024 * 1024
    content = await file.read(max_bytes + 1)
    if len(content) > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"The file is larger than {CHATBOT_DOCUMENT_MAX_MB} MB.",
        )
    if not content:
        raise HTTPException(status_code=400, detail="The file is empty.")

    try:
        await service.get_chatbot(resolved)
        thread = thread_id or await service.create_thread(resolved)
        document = await service.upload_document(
            thread,
            file.filename or "document",
            content,
            file.content_type,
            _client_ip(request),
        )
    except ChatbotNotFound as exc:
        raise HTTPException(status_code=404, detail=_NOT_FOUND) from exc
    except ChatbotUpstreamError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    return ChatbotDocumentUploadResponse(
        chatbot_uid=resolved, thread_id=thread, document=document
    )


@router.get(
    "/{chatbot_uid}/documents",
    summary="Documents attached to a conversation",
)
async def list_documents(
    chatbot_uid: str,
    thread_id: str,
    service: ChatbotService = Depends(ChatbotService),
) -> ChatbotDocumentListResponse:
    _uid(chatbot_uid)
    thread_id = _id(thread_id, "thread_id")
    try:
        documents = await service.list_documents(thread_id)
    except ChatbotUpstreamError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return ChatbotDocumentListResponse(thread_id=thread_id, documents=documents)


@router.delete(
    "/{chatbot_uid}/documents/{document_id}",
    summary="Remove a document from a conversation",
)
async def delete_document(
    chatbot_uid: str,
    document_id: str,
    thread_id: str,
    service: ChatbotService = Depends(ChatbotService),
) -> dict:
    _uid(chatbot_uid)
    thread_id = _id(thread_id, "thread_id")
    document_id = _id(document_id, "document_id")
    try:
        await service.delete_document(thread_id, document_id)
    except ChatbotUpstreamError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return {"deleted": True}
