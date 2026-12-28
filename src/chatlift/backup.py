"""Write chats to a backup file, and send a backup file to a server.

A backup is a zip file. Each chat is one file in it, named conversations-1.json,
conversations-2.json and so on, in LibreChat's own export format. LibreChat reads
such a zip file by itself, so a backup is useful even without this tool.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

from . import __version__
from .client import ApiError, Client, LibreChatError, NoAnswer

INFO_NAME = "backup-info.json"
CHAT_NAME = re.compile(r"conversations-(\d+)\.json")

# LibreChat's own limits for one upload are 20,000 files, 4 GB unpacked and 250 MB packed.
MAX_CHATS = 15_000
MAX_UNPACKED = 3 * 1024**3
MAX_PACKED = 200 * 1024**2

# These belong to one server or one user, so they make no sense on another server.
NOT_OPTIONS = {
    "_id",
    "__v",
    "_meiliIndex",
    "conversationId",
    "messages",
    "title",
    "user",
    "tenantId",
    "expiredAt",
    # LibreChat drops these on every import. They change often, and then LibreChat would
    # not notice that it has the chat already.
    "subagentThread",
    "pinned",
    "lastResponseAt",
    "lastResponseMessageId",
    "lastResponseIsManual",
    "isMarkedUnread",
    "lastSeenAt",
}

Say = Callable[[str], None]


@dataclass
class ExportResult:
    saved: int = 0
    failed: list[str] = field(default_factory=list)


@dataclass
class ImportResult:
    added: int = 0
    skipped: int = 0
    failed: list[str] = field(default_factory=list)


def export_chats(client: Client, target: Path, say: Say) -> ExportResult:
    """Save every chat. The target file appears only when everything is written."""
    result = ExportResult()
    say("Looking for chats ...")
    chats = list(client.chats())
    say(f"Found {len(chats)} chats.")

    handle, name = tempfile.mkstemp(prefix=target.name + ".", suffix=".part", dir=target.parent)
    part = Path(name)
    try:
        with os.fdopen(handle, "wb") as raw, zipfile.ZipFile(raw, "w", zipfile.ZIP_DEFLATED) as file:
            for number, listed in enumerate(chats, 1):
                chat_id = listed["conversationId"]
                title = listed.get("title") or "Untitled"
                try:
                    entry = _entry(client.chat(chat_id), client.messages(chat_id))
                except ApiError as error:
                    result.failed.append(f"{title}: {error}")
                    continue
                result.saved += 1
                file.writestr(f"conversations-{result.saved}.json", _dump(entry))
                if number % 25 == 0 or number == len(chats):
                    say(f"Saved {result.saved} of {len(chats)} chats.")
            info = {
                "tool": "chatlift",
                "version": __version__,
                "createdAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "chats": result.saved,
                "failed": result.failed,
            }
            file.writestr(INFO_NAME, _dump(info))
        if sum(1 for _ in read_chats(part)) != result.saved:
            raise LibreChatError("The backup file is not complete.")
        os.replace(part, target)
    finally:
        part.unlink(missing_ok=True)
    return result


def _entry(chat: dict[str, Any], messages: list[dict[str, Any]]) -> dict[str, Any]:
    # There is no export date in here on purpose. LibreChat compares the content to find
    # chats that it imported before, and a date would make every backup look new.
    return {
        "conversationId": chat["conversationId"],
        "endpoint": chat.get("endpoint"),
        "title": chat.get("title"),
        "branches": True,
        "recursive": False,
        "options": {k: v for k, v in chat.items() if k not in NOT_OPTIONS},
        "messages": messages,
    }


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def read_chats(path: Path) -> Iterator[tuple[bytes, dict[str, Any]]]:
    """Every chat in a backup file, as the stored bytes and as data. Checks each one."""
    try:
        with zipfile.ZipFile(path) as file:
            names = [(int(m[1]), name) for name in file.namelist() if (m := CHAT_NAME.fullmatch(name))]
            if not names and INFO_NAME not in file.namelist():
                raise LibreChatError(f"{path} is a zip file, but not a chat backup.")
            for _, name in sorted(names):
                raw = file.read(name)
                chat = json.loads(raw)
                if (
                    not isinstance(chat, dict)
                    or not isinstance(chat.get("conversationId"), str)
                    or not isinstance(chat.get("messages"), list)
                ):
                    raise LibreChatError(f"{path} is damaged: I cannot read {name}.")
                yield raw, chat
    except (zipfile.BadZipFile, ValueError, EOFError) as error:
        raise LibreChatError(f"{path} is damaged or not a backup file: {error}") from None


def import_chats(
    client: Client, source: Path, say: Say, *, copies: bool = False
) -> ImportResult:
    """Send the chats of a backup file to the server."""
    result = ImportResult()
    total = sum(1 for _ in read_chats(source))  # Find a damaged file before changing anything.
    say(f"The backup has {total} chats.")

    there: set[str] = set()
    if not copies:
        there = {chat["conversationId"] for chat in client.chats()}

    def wanted() -> Iterator[tuple[bytes, dict[str, Any]]]:
        for raw, chat in read_chats(source):
            if chat["conversationId"] in there:
                result.skipped += 1
            else:
                yield raw, chat

    with tempfile.TemporaryDirectory(prefix="chatlift-") as folder:
        if _has_jobs(client):
            for part in _parts(wanted(), Path(folder)):
                _send_part(client, part, say, result)
                part.unlink()
        else:
            _send_single(client, wanted(), Path(folder), say, result)
    return result


def _has_jobs(client: Client) -> bool:
    """New LibreChat versions take many chats in one upload. Older ones do not."""
    try:
        answer = client.get("/api/convos/import/jobs")
    except ApiError as error:
        if error.status in (400, 404):
            return False
        raise
    return isinstance(answer, dict) and "job" in answer


def _parts(chats: Iterator[tuple[bytes, dict[str, Any]]], folder: Path) -> Iterator[Path]:
    """Pack the chats into as few uploads as the limits of LibreChat allow."""
    number = 0
    waiting = next(chats, None)
    while waiting:
        number += 1
        path = folder / f"part-{number}.zip"
        count = unpacked = 0
        with path.open("wb") as raw, zipfile.ZipFile(raw, "w", zipfile.ZIP_DEFLATED) as file:
            while waiting:
                content = waiting[0]
                full = (
                    count >= MAX_CHATS
                    or unpacked + len(content) > MAX_UNPACKED
                    or raw.tell() + len(content) > MAX_PACKED
                )
                if count and full:
                    break
                count += 1
                unpacked += len(content)
                file.writestr(f"conversations-{count}.json", content)
                waiting = next(chats, None)
        yield path


JOB_ERRORS = {
    "limit": "it is larger than this server allows",
    "invalid": "the server cannot read it",
    "blocked": "a content filter on the server blocked it",
    "expired": "the import took too long and the server stopped it",
    "failed": "the server could not save it",
}
MAX_BAD_IN_A_ROW = 3


def _send_part(client: Client, part: Path, say: Say, result: ImportResult) -> None:
    """Send one zip file. A bad chat stops a LibreChat import, so go on after that chat."""
    titles = [chat.get("title") or "Untitled" for _, chat in read_chats(part)]
    start = bad_in_a_row = 0
    say(f"Sending {len(titles)} chats ...")
    while start < len(titles):
        upload = _rest(part, start) if start else part
        job, done = _run_job(client, upload, say)
        result.added += job["imported"]
        result.skipped += job["skipped"]
        if job["state"] == "completed":
            return
        reason = JOB_ERRORS.get(job.get("error") or "", "the import was stopped")
        if job["state"] == "cancelled" or job.get("error") == "expired":
            raise LibreChatError(
                f"The import is not complete: {reason}. {result.added} chats were added. "
                "You can start again, and no chat comes twice."
            )
        start += done
        if done:
            # Try the chat after the good ones again. Maybe it was only a short problem.
            bad_in_a_row = 0
            continue
        result.failed.append(f"{titles[start]}: {reason}")
        start += 1
        bad_in_a_row += 1
        if bad_in_a_row == MAX_BAD_IN_A_ROW and start < len(titles):
            raise LibreChatError(
                f"The server refused {MAX_BAD_IN_A_ROW} chats in a row, so I stopped. "
                f"The last reason: {reason}. {result.added} chats were added."
            )


def _rest(part: Path, start: int) -> Path:
    path = part.with_suffix(".rest.zip")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as file:
        for number, (raw, _) in enumerate(read_chats(part)):
            if number >= start:
                file.writestr(f"conversations-{number - start + 1}.json", raw)
    return path


def _run_job(client: Client, upload: Path, say: Say) -> tuple[dict[str, Any], int]:
    """Run one import on the server. Returns its last state, and how many chats were good."""
    try:
        job = client.upload("/api/convos/import/jobs", upload, "application/zip")
    except ApiError as error:
        if error.status == 409:
            raise LibreChatError(
                "The server is busy with another import. Please wait for it and try again."
            ) from None
        if error.status == 413:
            raise LibreChatError("This server does not allow such a large upload.") from None
        raise
    job_id = job["id"]
    path = f"/api/convos/import/jobs/{job_id}"
    confirmed = False
    shown = 0
    try:
        while job["state"] not in ("completed", "failed", "cancelled"):
            if job["state"] == "ready" and not confirmed:
                client.post(path, {"action": "confirm"})
                confirmed = True
            client.sleep(1)
            job = client.get("/api/convos/import/jobs")["job"]
            if not job or job["id"] != job_id:
                raise LibreChatError("The server lost the import. Start again, no chat comes twice.")
            done = job["imported"] + job["skipped"]
            if done >= shown + 25:
                shown = done
                say(f"The server finished {done} of {job['total']} chats.")
    except BaseException:
        # Without this, the server says "busy" until the open import runs out.
        try:
            client.post(path, {"action": "cancel"})
        except LibreChatError:
            pass
        raise
    try:
        client.post(path, {"action": "dismiss"})
    except LibreChatError:
        pass  # Only cleans up a message in the web page.
    # Before we confirm, "total" counts the chats that the server could read.
    return job, job["imported"] + job["skipped"] if confirmed else job["total"]


def _send_single(
    client: Client,
    chats: Iterator[tuple[bytes, dict[str, Any]]],
    folder: Path,
    say: Say,
    result: ImportResult,
) -> None:
    """One upload for each chat. The server does not notice repeated chats here."""
    path = folder / "chat.json"
    for raw, chat in chats:
        title = chat.get("title") or "Untitled"
        path.write_bytes(raw)
        try:
            client.upload("/api/convos/import", path, "application/json")
        except ApiError as error:
            result.failed.append(f"{title}: {error}")
            continue
        except NoAnswer as error:
            raise LibreChatError(
                f"{error}. {result.added} chats were added. "
                f"Please look in LibreChat if {title!r} is there too."
            ) from None
        result.added += 1
        if result.added % 25 == 0:
            say(f"Added {result.added} chats.")
