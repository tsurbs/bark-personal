"""Google Workspace tools (Gmail, Calendar, Drive, Docs, Sheets)."""

from __future__ import annotations

import asyncio
import base64
import io
import json
from email.mime.text import MIMEText

from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseUpload
from pydantic_ai import RunContext

from bark.agent.deps import AgentDeps
from bark.google_auth import load_credentials
from bark.tools.errors import (
    ErrorCategory,
    classify_exception,
    format_tool_error_for_agent,
    tool_error,
)

_DRIVE_EXPORT_MIMES = {
    "application/vnd.google-apps.document": "text/plain",
    "application/vnd.google-apps.spreadsheet": "text/csv",
    "application/vnd.google-apps.presentation": "text/plain",
}

_GOOGLE_NOT_CONFIGURED = tool_error(
    ErrorCategory.BACKEND,
    "Google Workspace is not configured (GOOGLE_CREDENTIALS missing).",
    "Tell the user to set up the Google integration; do not retry.",
)


def _google_failed(action: str, exc: Exception) -> str:
    return format_tool_error_for_agent(classify_exception(exc, tool_name=f"Google {action}"))


def _service(settings, api: str, version: str):
    creds = load_credentials(settings)
    if creds is None:
        return None
    return build(api, version, credentials=creds, cache_discovery=False)


async def _require_approval(ctx: RunContext[AgentDeps], description: str) -> bool:
    manager = ctx.deps.approval_manager
    chat_id = ctx.deps.chat_id
    if manager is None or chat_id is None:
        return False
    return await manager.request_approval(chat_id, description)


def _header_map(payload: dict) -> dict[str, str]:
    return {h["name"]: h["value"] for h in payload.get("headers", [])}


def _decode_gmail_body(payload: dict) -> str:
    body = payload.get("body", {})
    if body.get("data"):
        return base64.urlsafe_b64decode(body["data"]).decode("utf-8", errors="replace")
    texts: list[str] = []
    for part in payload.get("parts", []):
        mime = part.get("mimeType", "")
        if mime == "text/plain":
            data = part.get("body", {}).get("data")
            if data:
                texts.append(base64.urlsafe_b64decode(data).decode("utf-8", errors="replace"))
        elif part.get("parts"):
            nested = _decode_gmail_body(part)
            if nested:
                texts.append(nested)
    return "\n".join(texts)


def _extract_doc_text(doc: dict) -> str:
    parts: list[str] = []
    for element in doc.get("body", {}).get("content", []):
        para = element.get("paragraph")
        if not para:
            continue
        for el in para.get("elements", []):
            text_run = el.get("textRun")
            if text_run:
                parts.append(text_run.get("content", ""))
    return "".join(parts)


def _doc_end_index(doc: dict) -> int:
    content = doc.get("body", {}).get("content", [])
    if not content:
        return 1
    return content[-1].get("endIndex", 1) - 1


def _doc_batch_update(service, document_id: str, requests: list[dict]) -> dict:
    return (
        service.documents()
        .batchUpdate(documentId=document_id, body={"requests": requests})
        .execute()
    )


# --- Gmail ---


async def read_gmail_messages(
    ctx: RunContext[AgentDeps],
    query: str = "",
    max_results: int = 5,
) -> str:
    """Read recent Gmail messages matching a query (metadata + message IDs)."""
    service = _service(ctx.deps.settings, "gmail", "v1")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED

    def _read():
        result = (
            service.users()
            .messages()
            .list(userId="me", q=query, maxResults=max_results)
            .execute()
        )
        messages = result.get("messages", [])
        lines = []
        for item in messages:
            msg = (
                service.users()
                .messages()
                .get(userId="me", id=item["id"], format="metadata")
                .execute()
            )
            headers = _header_map(msg.get("payload", {}))
            lines.append(
                f"- ID: {item['id']} | From: {headers.get('From', '?')} "
                f"| Subject: {headers.get('Subject', '?')}"
            )
        return lines

    try:
        lines = await asyncio.to_thread(_read)
        return "\n".join(lines) if lines else "No messages found."
    except Exception as exc:
        return _google_failed("Gmail read", exc)


async def read_gmail_message(ctx: RunContext[AgentDeps], message_id: str) -> str:
    """Read a single Gmail message with full body text."""
    service = _service(ctx.deps.settings, "gmail", "v1")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED

    def _read():
        msg = (
            service.users()
            .messages()
            .get(userId="me", id=message_id, format="full")
            .execute()
        )
        headers = _header_map(msg.get("payload", {}))
        body = _decode_gmail_body(msg.get("payload", {}))
        return (
            f"ID: {message_id}\n"
            f"From: {headers.get('From', '?')}\n"
            f"To: {headers.get('To', '?')}\n"
            f"Subject: {headers.get('Subject', '?')}\n"
            f"Date: {headers.get('Date', '?')}\n\n"
            f"{body}"
        )

    try:
        return (await asyncio.to_thread(_read))[:12000]
    except Exception as exc:
        return _google_failed("Gmail read", exc)


async def draft_gmail(ctx: RunContext[AgentDeps], to: str, subject: str, body: str) -> str:
    """Create a Gmail draft."""
    service = _service(ctx.deps.settings, "gmail", "v1")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED

    def _draft():
        message = MIMEText(body)
        message["to"] = to
        message["subject"] = subject
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
        draft = (
            service.users()
            .drafts()
            .create(userId="me", body={"message": {"raw": raw}})
            .execute()
        )
        return draft["id"]

    try:
        draft_id = await asyncio.to_thread(_draft)
        return f"Draft created (ID: {draft_id})."
    except Exception as exc:
        return f"Draft failed: {exc}"


def _build_reply_raw(service, message_id: str, body: str) -> str:
    original = (
        service.users()
        .messages()
        .get(
            userId="me",
            id=message_id,
            format="metadata",
            metadataHeaders=["Subject", "From", "Message-ID", "References"],
        )
        .execute()
    )
    headers = _header_map(original.get("payload", {}))
    subject = headers.get("Subject", "")
    if not subject.lower().startswith("re:"):
        subject = f"Re: {subject}"
    message = MIMEText(body)
    message["to"] = headers.get("From", "")
    message["subject"] = subject
    message_id_header = headers.get("Message-ID")
    if message_id_header:
        message["In-Reply-To"] = message_id_header
        refs = headers.get("References", "")
        message["References"] = f"{refs} {message_id_header}".strip()
    raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
    return raw, original.get("threadId")


async def draft_gmail_reply(ctx: RunContext[AgentDeps], message_id: str, body: str) -> str:
    """Create a reply draft to an existing Gmail message."""
    service = _service(ctx.deps.settings, "gmail", "v1")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED

    def _draft():
        raw, thread_id = _build_reply_raw(service, message_id, body)
        draft = (
            service.users()
            .drafts()
            .create(userId="me", body={"message": {"raw": raw, "threadId": thread_id}})
            .execute()
        )
        return draft["id"]

    try:
        draft_id = await asyncio.to_thread(_draft)
        return f"Reply draft created (ID: {draft_id})."
    except Exception as exc:
        return f"Reply draft failed: {exc}"


async def send_gmail(ctx: RunContext[AgentDeps], to: str, subject: str, body: str) -> str:
    """Send an email via Gmail. Requires approval."""
    approved = await _require_approval(ctx, f"Send email to <b>{to}</b>\nSubject: {subject}")
    if not approved:
        return "Email send denied."

    service = _service(ctx.deps.settings, "gmail", "v1")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED

    def _send():
        message = MIMEText(body)
        message["to"] = to
        message["subject"] = subject
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
        sent = service.users().messages().send(userId="me", body={"raw": raw}).execute()
        return sent["id"]

    try:
        msg_id = await asyncio.to_thread(_send)
        return f"Email sent (ID: {msg_id})."
    except Exception as exc:
        return f"Send failed: {exc}"


async def send_gmail_reply(ctx: RunContext[AgentDeps], message_id: str, body: str) -> str:
    """Send a reply to an existing Gmail message. Requires approval."""
    service = _service(ctx.deps.settings, "gmail", "v1")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED

    def _preview():
        original = (
            service.users()
            .messages()
            .get(userId="me", id=message_id, format="metadata")
            .execute()
        )
        headers = _header_map(original.get("payload", {}))
        return headers.get("From", "?"), headers.get("Subject", "?")

    try:
        to, subject = await asyncio.to_thread(_preview)
    except Exception as exc:
        return f"Reply failed: {exc}"

    approved = await _require_approval(
        ctx,
        f"Reply to <b>{to}</b>\nSubject: Re: {subject}",
    )
    if not approved:
        return "Reply send denied."

    def _send():
        raw, thread_id = _build_reply_raw(service, message_id, body)
        sent = (
            service.users()
            .messages()
            .send(userId="me", body={"raw": raw, "threadId": thread_id})
            .execute()
        )
        return sent["id"]

    try:
        msg_id = await asyncio.to_thread(_send)
        return f"Reply sent (ID: {msg_id})."
    except Exception as exc:
        return f"Reply send failed: {exc}"


async def modify_gmail_labels(
    ctx: RunContext[AgentDeps],
    message_id: str,
    add_labels: list[str] | None = None,
    remove_labels: list[str] | None = None,
) -> str:
    """Add or remove Gmail labels on a message (e.g. ARCHIVE, UNREAD, STARRED)."""
    service = _service(ctx.deps.settings, "gmail", "v1")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED
    if not add_labels and not remove_labels:
        return "Provide add_labels and/or remove_labels."

    body: dict[str, list[str]] = {}
    if add_labels:
        body["addLabelIds"] = add_labels
    if remove_labels:
        body["removeLabelIds"] = remove_labels

    def _modify():
        service.users().messages().modify(userId="me", id=message_id, body=body).execute()

    try:
        await asyncio.to_thread(_modify)
        return f"Updated labels on message {message_id}."
    except Exception as exc:
        return f"Label update failed: {exc}"


async def trash_gmail_message(ctx: RunContext[AgentDeps], message_id: str) -> str:
    """Move a Gmail message to trash. Requires approval."""
    approved = await _require_approval(ctx, f"Trash Gmail message <b>{message_id}</b>")
    if not approved:
        return "Trash denied."

    service = _service(ctx.deps.settings, "gmail", "v1")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED

    def _trash():
        service.users().messages().trash(userId="me", id=message_id).execute()

    try:
        await asyncio.to_thread(_trash)
        return f"Message {message_id} moved to trash."
    except Exception as exc:
        return f"Trash failed: {exc}"


# --- Calendar ---


async def create_calendar_event(
    ctx: RunContext[AgentDeps],
    summary: str,
    start_time: str,
    end_time: str,
    description: str = "",
) -> str:
    """Create a Google Calendar event (ISO 8601 datetimes)."""
    service = _service(ctx.deps.settings, "calendar", "v3")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED

    event = {
        "summary": summary,
        "description": description,
        "start": {"dateTime": start_time, "timeZone": "UTC"},
        "end": {"dateTime": end_time, "timeZone": "UTC"},
    }

    def _create():
        created = service.events().insert(calendarId="primary", body=event).execute()
        return created.get("htmlLink", created["id"]), created["id"]

    try:
        link, event_id = await asyncio.to_thread(_create)
        return f"Event created: {link} (ID: {event_id})"
    except Exception as exc:
        return f"Calendar event failed: {exc}"


async def list_calendar_events(
    ctx: RunContext[AgentDeps],
    time_min: str,
    time_max: str,
    max_results: int = 10,
) -> str:
    """List Google Calendar events in a time range (ISO 8601 datetimes)."""
    service = _service(ctx.deps.settings, "calendar", "v3")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED

    def _list():
        result = (
            service.events()
            .list(
                calendarId="primary",
                timeMin=time_min,
                timeMax=time_max,
                maxResults=max_results,
                singleEvents=True,
                orderBy="startTime",
            )
            .execute()
        )
        return result.get("items", [])

    try:
        events = await asyncio.to_thread(_list)
        if not events:
            return "No events in that range."
        lines = []
        for event in events:
            start = event.get("start", {})
            when = start.get("dateTime") or start.get("date", "?")
            lines.append(
                f"- ID: {event['id']} | {when} | {event.get('summary', '(no title)')}"
            )
        return "\n".join(lines)
    except Exception as exc:
        return _google_failed("Calendar list", exc)


async def get_calendar_event(ctx: RunContext[AgentDeps], event_id: str) -> str:
    """Get details for a single Google Calendar event."""
    service = _service(ctx.deps.settings, "calendar", "v3")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED

    def _get():
        return service.events().get(calendarId="primary", eventId=event_id).execute()

    try:
        event = await asyncio.to_thread(_get)
        start = event.get("start", {})
        end = event.get("end", {})
        return json.dumps(
            {
                "id": event.get("id"),
                "summary": event.get("summary"),
                "description": event.get("description"),
                "location": event.get("location"),
                "start": start.get("dateTime") or start.get("date"),
                "end": end.get("dateTime") or end.get("date"),
                "htmlLink": event.get("htmlLink"),
                "attendees": [a.get("email") for a in event.get("attendees", [])],
            },
            indent=2,
        )[:8000]
    except Exception as exc:
        return f"Calendar get failed: {exc}"


async def update_calendar_event(
    ctx: RunContext[AgentDeps],
    event_id: str,
    summary: str | None = None,
    description: str | None = None,
    start_time: str | None = None,
    end_time: str | None = None,
    location: str | None = None,
) -> str:
    """Update fields on an existing Google Calendar event."""
    service = _service(ctx.deps.settings, "calendar", "v3")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED

    def _update():
        event = service.events().get(calendarId="primary", eventId=event_id).execute()
        if summary is not None:
            event["summary"] = summary
        if description is not None:
            event["description"] = description
        if location is not None:
            event["location"] = location
        if start_time is not None:
            event["start"] = {"dateTime": start_time, "timeZone": "UTC"}
        if end_time is not None:
            event["end"] = {"dateTime": end_time, "timeZone": "UTC"}
        updated = (
            service.events()
            .update(calendarId="primary", eventId=event_id, body=event)
            .execute()
        )
        return updated.get("htmlLink", event_id)

    try:
        link = await asyncio.to_thread(_update)
        return f"Event updated: {link}"
    except Exception as exc:
        return f"Calendar update failed: {exc}"


async def delete_calendar_event(ctx: RunContext[AgentDeps], event_id: str) -> str:
    """Delete a Google Calendar event. Requires approval."""
    approved = await _require_approval(ctx, f"Delete calendar event <b>{event_id}</b>")
    if not approved:
        return "Event deletion denied."

    service = _service(ctx.deps.settings, "calendar", "v3")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED

    def _delete():
        service.events().delete(calendarId="primary", eventId=event_id).execute()

    try:
        await asyncio.to_thread(_delete)
        return f"Deleted event {event_id}."
    except Exception as exc:
        return f"Calendar delete failed: {exc}"


async def find_calendar_freebusy(
    ctx: RunContext[AgentDeps],
    time_min: str,
    time_max: str,
) -> str:
    """Find free/busy slots on the primary calendar."""
    service = _service(ctx.deps.settings, "calendar", "v3")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED

    body = {
        "timeMin": time_min,
        "timeMax": time_max,
        "items": [{"id": "primary"}],
    }

    def _query():
        return service.freebusy().query(body=body).execute()

    try:
        result = await asyncio.to_thread(_query)
        return json.dumps(result, indent=2)[:8000]
    except Exception as exc:
        return f"Free/busy query failed: {exc}"


# --- Drive ---


async def search_drive_files(ctx: RunContext[AgentDeps], query: str) -> str:
    """Search Google Drive files."""
    service = _service(ctx.deps.settings, "drive", "v3")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED

    def _search():
        result = (
            service.files()
            .list(q=query, pageSize=10, fields="files(id, name, mimeType, webViewLink)")
            .execute()
        )
        return result.get("files", [])

    try:
        files = await asyncio.to_thread(_search)
        if not files:
            return "No files found."
        return "\n".join(
            f"- ID: {f['id']} | {f['name']} ({f['mimeType']}) {f.get('webViewLink', '')}"
            for f in files
        )
    except Exception as exc:
        return f"Drive search failed: {exc}"


async def read_drive_file(ctx: RunContext[AgentDeps], file_id: str) -> str:
    """Read a Drive file as text (exports Google Docs/Sheets/Slides)."""
    service = _service(ctx.deps.settings, "drive", "v3")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED

    def _read():
        meta = service.files().get(fileId=file_id, fields="mimeType,name").execute()
        mime = meta.get("mimeType", "")
        if mime in _DRIVE_EXPORT_MIMES:
            data = (
                service.files()
                .export(fileId=file_id, mimeType=_DRIVE_EXPORT_MIMES[mime])
                .execute()
            )
            if isinstance(data, bytes):
                return data.decode("utf-8", errors="replace")
            return str(data)
        data = service.files().get_media(fileId=file_id).execute()
        if isinstance(data, bytes):
            return data.decode("utf-8", errors="replace")
        return str(data)

    try:
        content = await asyncio.to_thread(_read)
        return content[:12000]
    except Exception as exc:
        return f"Drive read failed: {exc}"


async def create_drive_folder(
    ctx: RunContext[AgentDeps],
    name: str,
    parent_folder_id: str | None = None,
) -> str:
    """Create a Google Drive folder."""
    service = _service(ctx.deps.settings, "drive", "v3")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED

    metadata: dict = {"name": name, "mimeType": "application/vnd.google-apps.folder"}
    if parent_folder_id:
        metadata["parents"] = [parent_folder_id]

    def _create():
        created = service.files().create(body=metadata, fields="id,webViewLink").execute()
        return created["id"], created.get("webViewLink", "")

    try:
        folder_id, link = await asyncio.to_thread(_create)
        return f"Created folder '{name}' (ID: {folder_id}) {link}".strip()
    except Exception as exc:
        return f"Folder creation failed: {exc}"


async def upload_drive_file(
    ctx: RunContext[AgentDeps],
    name: str,
    content: str,
    mime_type: str = "text/plain",
    parent_folder_id: str | None = None,
) -> str:
    """Upload a text file to Google Drive."""
    service = _service(ctx.deps.settings, "drive", "v3")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED

    metadata: dict = {"name": name}
    if parent_folder_id:
        metadata["parents"] = [parent_folder_id]
    media = MediaIoBaseUpload(io.BytesIO(content.encode("utf-8")), mimetype=mime_type)

    def _upload():
        created = (
            service.files()
            .create(body=metadata, media_body=media, fields="id,webViewLink")
            .execute()
        )
        return created["id"], created.get("webViewLink", "")

    try:
        file_id, link = await asyncio.to_thread(_upload)
        return f"Uploaded '{name}' (ID: {file_id}) {link}".strip()
    except Exception as exc:
        return f"Upload failed: {exc}"


async def rename_drive_file(ctx: RunContext[AgentDeps], file_id: str, new_name: str) -> str:
    """Rename a Google Drive file or folder."""
    service = _service(ctx.deps.settings, "drive", "v3")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED

    def _rename():
        updated = (
            service.files()
            .update(fileId=file_id, body={"name": new_name}, fields="id,name")
            .execute()
        )
        return updated["name"]

    try:
        name = await asyncio.to_thread(_rename)
        return f"Renamed to '{name}'."
    except Exception as exc:
        return f"Rename failed: {exc}"


async def move_drive_file(
    ctx: RunContext[AgentDeps],
    file_id: str,
    new_parent_folder_id: str,
) -> str:
    """Move a Drive file or folder to a different parent folder."""
    service = _service(ctx.deps.settings, "drive", "v3")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED

    def _move():
        current = service.files().get(fileId=file_id, fields="parents").execute()
        previous_parents = ",".join(current.get("parents", []))
        service.files().update(
            fileId=file_id,
            addParents=new_parent_folder_id,
            removeParents=previous_parents,
            fields="id,parents",
        ).execute()

    try:
        await asyncio.to_thread(_move)
        return f"Moved file {file_id} to folder {new_parent_folder_id}."
    except Exception as exc:
        return f"Move failed: {exc}"


async def share_drive_file(
    ctx: RunContext[AgentDeps],
    file_id: str,
    email: str,
    role: str = "reader",
) -> str:
    """Share a Drive file with an email address. Requires approval."""
    approved = await _require_approval(
        ctx,
        f"Share Drive file <b>{file_id}</b> with <b>{email}</b> as {role}",
    )
    if not approved:
        return "Share denied."

    service = _service(ctx.deps.settings, "drive", "v3")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED

    body = {"type": "user", "role": role, "emailAddress": email}

    def _share():
        service.permissions().create(fileId=file_id, body=body, fields="id").execute()

    try:
        await asyncio.to_thread(_share)
        return f"Shared file {file_id} with {email} ({role})."
    except Exception as exc:
        return f"Share failed: {exc}"


async def delete_drive_file(ctx: RunContext[AgentDeps], file_id: str) -> str:
    """Permanently delete a Drive file. Requires approval."""
    approved = await _require_approval(ctx, f"Delete Drive file <b>{file_id}</b>")
    if not approved:
        return "Delete denied."

    service = _service(ctx.deps.settings, "drive", "v3")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED

    def _delete():
        service.files().delete(fileId=file_id).execute()

    try:
        await asyncio.to_thread(_delete)
        return f"Deleted file {file_id}."
    except Exception as exc:
        return f"Delete failed: {exc}"


# --- Docs ---


async def read_google_doc(ctx: RunContext[AgentDeps], document_id: str) -> str:
    """Read a Google Doc as plain text."""
    service = _service(ctx.deps.settings, "docs", "v1")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED

    def _read():
        doc = service.documents().get(documentId=document_id).execute()
        return _extract_doc_text(doc)

    try:
        return (await asyncio.to_thread(_read))[:12000]
    except Exception as exc:
        return f"Doc read failed: {exc}"


async def create_google_doc(
    ctx: RunContext[AgentDeps],
    title: str,
    content: str = "",
) -> str:
    """Create a Google Doc, optionally with initial text."""
    service = _service(ctx.deps.settings, "docs", "v1")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED

    def _create():
        doc = service.documents().create(body={"title": title}).execute()
        doc_id = doc["documentId"]
        if content:
            end_index = _doc_end_index(doc)
            _doc_batch_update(
                service,
                doc_id,
                [{"insertText": {"location": {"index": end_index}, "text": content}}],
            )
        return doc_id

    try:
        doc_id = await asyncio.to_thread(_create)
        if content:
            return f"Created doc '{title}' with content (ID: {doc_id})."
        return f"Created doc '{title}' (ID: {doc_id})."
    except Exception as exc:
        return f"Doc creation failed: {exc}"


async def create_google_doc_with_content(
    ctx: RunContext[AgentDeps],
    title: str,
    content: str,
) -> str:
    """Deprecated: use create_google_doc with the content parameter."""
    return await create_google_doc(ctx, title, content=content)


async def append_google_doc(ctx: RunContext[AgentDeps], document_id: str, text: str) -> str:
    """Append text to the end of a Google Doc."""
    service = _service(ctx.deps.settings, "docs", "v1")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED

    def _append():
        doc = service.documents().get(documentId=document_id).execute()
        end_index = _doc_end_index(doc)
        _doc_batch_update(
            service,
            document_id,
            [{"insertText": {"location": {"index": end_index}, "text": text}}],
        )

    try:
        await asyncio.to_thread(_append)
        return f"Appended text to doc {document_id}."
    except Exception as exc:
        return f"Doc append failed: {exc}"


async def insert_text_into_google_doc(
    ctx: RunContext[AgentDeps],
    document_id: str,
    index: int,
    text: str,
) -> str:
    """Insert text at a specific index in a Google Doc (1-based body index)."""
    service = _service(ctx.deps.settings, "docs", "v1")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED

    def _insert():
        _doc_batch_update(
            service,
            document_id,
            [{"insertText": {"location": {"index": index}, "text": text}}],
        )

    try:
        await asyncio.to_thread(_insert)
        return f"Inserted text at index {index} in doc {document_id}."
    except Exception as exc:
        return f"Doc insert failed: {exc}"


async def replace_text_in_google_doc(
    ctx: RunContext[AgentDeps],
    document_id: str,
    find: str,
    replace: str,
    match_case: bool = True,
) -> str:
    """Find and replace all occurrences of text in a Google Doc."""
    service = _service(ctx.deps.settings, "docs", "v1")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED

    def _replace():
        result = _doc_batch_update(
            service,
            document_id,
            [
                {
                    "replaceAllText": {
                        "containsText": {"text": find, "matchCase": match_case},
                        "replaceText": replace,
                    }
                }
            ],
        )
        return result

    try:
        await asyncio.to_thread(_replace)
        return f"Replaced '{find}' in doc {document_id}."
    except Exception as exc:
        return f"Doc replace failed: {exc}"


async def delete_text_in_google_doc(
    ctx: RunContext[AgentDeps],
    document_id: str,
    start_index: int,
    end_index: int,
) -> str:
    """Delete a range of content from a Google Doc (start inclusive, end exclusive)."""
    service = _service(ctx.deps.settings, "docs", "v1")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED

    def _delete():
        _doc_batch_update(
            service,
            document_id,
            [
                {
                    "deleteContentRange": {
                        "range": {
                            "startIndex": start_index,
                            "endIndex": end_index,
                        }
                    }
                }
            ],
        )

    try:
        await asyncio.to_thread(_delete)
        return f"Deleted content {start_index}-{end_index} in doc {document_id}."
    except Exception as exc:
        return f"Doc delete failed: {exc}"


async def rename_google_doc(ctx: RunContext[AgentDeps], document_id: str, title: str) -> str:
    """Rename a Google Doc (updates the Drive file title)."""
    service = _service(ctx.deps.settings, "drive", "v3")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED

    def _rename():
        service.files().update(fileId=document_id, body={"name": title}).execute()

    try:
        await asyncio.to_thread(_rename)
        return f"Renamed doc {document_id} to '{title}'."
    except Exception as exc:
        return f"Doc rename failed: {exc}"


# --- Sheets ---


async def read_google_sheet(
    ctx: RunContext[AgentDeps],
    spreadsheet_id: str,
    range_name: str = "A1:Z50",
) -> str:
    """Read values from a Google Sheet range."""
    service = _service(ctx.deps.settings, "sheets", "v4")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED

    def _read():
        result = (
            service.spreadsheets()
            .values()
            .get(spreadsheetId=spreadsheet_id, range=range_name)
            .execute()
        )
        return result.get("values", [])

    try:
        values = await asyncio.to_thread(_read)
        return json.dumps(values, indent=2)[:8000]
    except Exception as exc:
        return f"Sheet read failed: {exc}"


async def get_google_sheet_info(ctx: RunContext[AgentDeps], spreadsheet_id: str) -> str:
    """Get spreadsheet metadata including sheet names and dimensions."""
    service = _service(ctx.deps.settings, "sheets", "v4")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED

    def _info():
        meta = service.spreadsheets().get(spreadsheetId=spreadsheet_id).execute()
        sheets = []
        for sheet in meta.get("sheets", []):
            props = sheet.get("properties", {})
            grid = props.get("gridProperties", {})
            sheets.append(
                {
                    "sheetId": props.get("sheetId"),
                    "title": props.get("title"),
                    "rowCount": grid.get("rowCount"),
                    "columnCount": grid.get("columnCount"),
                }
            )
        return {"title": meta.get("properties", {}).get("title"), "sheets": sheets}

    try:
        return json.dumps(await asyncio.to_thread(_info), indent=2)[:8000]
    except Exception as exc:
        return f"Sheet info failed: {exc}"


async def create_google_sheet(ctx: RunContext[AgentDeps], title: str) -> str:
    """Create a new Google Spreadsheet."""
    service = _service(ctx.deps.settings, "sheets", "v4")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED

    def _create():
        created = service.spreadsheets().create(body={"properties": {"title": title}}).execute()
        return created["spreadsheetId"], created.get("spreadsheetUrl", "")

    try:
        sheet_id, url = await asyncio.to_thread(_create)
        return f"Created spreadsheet '{title}' (ID: {sheet_id}) {url}".strip()
    except Exception as exc:
        return f"Sheet creation failed: {exc}"


async def update_google_sheet(
    ctx: RunContext[AgentDeps],
    spreadsheet_id: str,
    range_name: str,
    values: list[list[str]],
) -> str:
    """Update values in a Google Sheet range."""
    service = _service(ctx.deps.settings, "sheets", "v4")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED

    body = {"values": values}

    def _update():
        service.spreadsheets().values().update(
            spreadsheetId=spreadsheet_id,
            range=range_name,
            valueInputOption="USER_ENTERED",
            body=body,
        ).execute()

    try:
        await asyncio.to_thread(_update)
        return f"Updated {range_name} in spreadsheet {spreadsheet_id}."
    except Exception as exc:
        return f"Sheet update failed: {exc}"


async def append_google_sheet_rows(
    ctx: RunContext[AgentDeps],
    spreadsheet_id: str,
    range_name: str,
    values: list[list[str]],
) -> str:
    """Append rows to a Google Sheet."""
    service = _service(ctx.deps.settings, "sheets", "v4")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED

    body = {"values": values}

    def _append():
        service.spreadsheets().values().append(
            spreadsheetId=spreadsheet_id,
            range=range_name,
            valueInputOption="USER_ENTERED",
            insertDataOption="INSERT_ROWS",
            body=body,
        ).execute()

    try:
        await asyncio.to_thread(_append)
        return f"Appended {len(values)} row(s) to {range_name}."
    except Exception as exc:
        return f"Sheet append failed: {exc}"


async def clear_google_sheet_range(
    ctx: RunContext[AgentDeps],
    spreadsheet_id: str,
    range_name: str,
) -> str:
    """Clear all values in a Google Sheet range."""
    service = _service(ctx.deps.settings, "sheets", "v4")
    if service is None:
        return _GOOGLE_NOT_CONFIGURED

    def _clear():
        service.spreadsheets().values().clear(
            spreadsheetId=spreadsheet_id,
            range=range_name,
            body={},
        ).execute()

    try:
        await asyncio.to_thread(_clear)
        return f"Cleared {range_name} in spreadsheet {spreadsheet_id}."
    except Exception as exc:
        return f"Sheet clear failed: {exc}"


# --- Consolidated tools ---


async def gmail_compose(
    ctx: RunContext[AgentDeps],
    mode: str,
    body: str,
    to: str = "",
    subject: str = "",
    reply_to_message_id: str = "",
) -> str:
    """Compose Gmail: mode is 'draft' or 'send'.

    For new mail set to/subject/body. For replies set reply_to_message_id.
    """
    mode = mode.strip().lower()
    if mode not in {"draft", "send"}:
        return "mode must be 'draft' or 'send'."
    if reply_to_message_id:
        if mode == "draft":
            return await draft_gmail_reply(ctx, reply_to_message_id, body)
        return await send_gmail_reply(ctx, reply_to_message_id, body)
    if not to.strip():
        return "Provide to (recipient email) for a new message."
    if mode == "draft":
        return await draft_gmail(ctx, to, subject, body)
    return await send_gmail(ctx, to, subject, body)


async def gmail_manage(
    ctx: RunContext[AgentDeps],
    action: str,
    message_id: str,
    add_labels: list[str] | None = None,
    remove_labels: list[str] | None = None,
) -> str:
    """Manage Gmail messages: action is 'label' or 'trash'."""
    action = action.strip().lower()
    if action == "label":
        return await modify_gmail_labels(ctx, message_id, add_labels, remove_labels)
    if action == "trash":
        return await trash_gmail_message(ctx, message_id)
    return "action must be 'label' or 'trash'."


async def google_calendar(
    ctx: RunContext[AgentDeps],
    action: str,
    event_id: str = "",
    summary: str = "",
    start_time: str = "",
    end_time: str = "",
    description: str = "",
    location: str = "",
) -> str:
    """Mutate Google Calendar events: action is 'create', 'update', or 'delete'."""
    action = action.strip().lower()
    if action == "create":
        if not summary or not start_time or not end_time:
            return "create requires summary, start_time, and end_time."
        return await create_calendar_event(ctx, summary, start_time, end_time, description)
    if action == "update":
        if not event_id:
            return "update requires event_id."
        return await update_calendar_event(
            ctx,
            event_id,
            summary=summary or None,
            description=description or None,
            start_time=start_time or None,
            end_time=end_time or None,
            location=location or None,
        )
    if action == "delete":
        if not event_id:
            return "delete requires event_id."
        return await delete_calendar_event(ctx, event_id)
    return "action must be 'create', 'update', or 'delete'."


async def google_drive(
    ctx: RunContext[AgentDeps],
    action: str,
    file_id: str = "",
    name: str = "",
    content: str = "",
    mime_type: str = "text/plain",
    parent_folder_id: str = "",
    new_parent_folder_id: str = "",
    email: str = "",
    role: str = "reader",
) -> str:
    """Mutate Google Drive files: mkdir, upload, rename, move, share, or delete."""
    action = action.strip().lower()
    parent = parent_folder_id or None
    if action == "mkdir":
        if not name:
            return "mkdir requires name."
        return await create_drive_folder(ctx, name, parent)
    if action == "upload":
        if not name:
            return "upload requires name."
        return await upload_drive_file(ctx, name, content, mime_type, parent)
    if action == "rename":
        if not file_id or not name:
            return "rename requires file_id and name."
        return await rename_drive_file(ctx, file_id, name)
    if action == "move":
        if not file_id or not new_parent_folder_id:
            return "move requires file_id and new_parent_folder_id."
        return await move_drive_file(ctx, file_id, new_parent_folder_id)
    if action == "share":
        if not file_id or not email:
            return "share requires file_id and email."
        return await share_drive_file(ctx, file_id, email, role)
    if action == "delete":
        if not file_id:
            return "delete requires file_id."
        return await delete_drive_file(ctx, file_id)
    return "action must be mkdir, upload, rename, move, share, or delete."


async def edit_google_doc(
    ctx: RunContext[AgentDeps],
    action: str,
    document_id: str,
    text: str = "",
    index: int = 0,
    find: str = "",
    replace: str = "",
    match_case: bool = True,
    start_index: int = 0,
    end_index: int = 0,
    title: str = "",
) -> str:
    """Edit Google Docs: append, insert, replace, delete, or rename."""
    action = action.strip().lower()
    if action == "append":
        return await append_google_doc(ctx, document_id, text)
    if action == "insert":
        if not index:
            return "insert requires index."
        return await insert_text_into_google_doc(ctx, document_id, index, text)
    if action == "replace":
        if not find:
            return "replace requires find."
        return await replace_text_in_google_doc(ctx, document_id, find, replace, match_case)
    if action == "delete":
        if not start_index or not end_index:
            return "delete requires start_index and end_index."
        return await delete_text_in_google_doc(ctx, document_id, start_index, end_index)
    if action == "rename":
        if not title:
            return "rename requires title."
        return await rename_google_doc(ctx, document_id, title)
    return "action must be append, insert, replace, delete, or rename."


async def google_sheet(
    ctx: RunContext[AgentDeps],
    action: str,
    spreadsheet_id: str = "",
    title: str = "",
    range_name: str = "A1:Z50",
    values: list[list[str]] | None = None,
) -> str:
    """Mutate Google Sheets: create, update, append, or clear."""
    action = action.strip().lower()
    rows = values or []
    if action == "create":
        if not title:
            return "create requires title."
        return await create_google_sheet(ctx, title)
    if action == "update":
        if not spreadsheet_id or not rows:
            return "update requires spreadsheet_id, range_name, and values."
        return await update_google_sheet(ctx, spreadsheet_id, range_name, rows)
    if action == "append":
        if not spreadsheet_id or not rows:
            return "append requires spreadsheet_id, range_name, and values."
        return await append_google_sheet_rows(ctx, spreadsheet_id, range_name, rows)
    if action == "clear":
        if not spreadsheet_id:
            return "clear requires spreadsheet_id and range_name."
        return await clear_google_sheet_range(ctx, spreadsheet_id, range_name)
    return "action must be create, update, append, or clear."
