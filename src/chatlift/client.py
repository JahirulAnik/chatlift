"""A small client for the LibreChat web API. It uses only the standard library."""

from __future__ import annotations

import http.client
import json
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
from typing import Any, Callable, Iterator

from . import __version__

PAGE_SIZE = 100
READ_TRIES = 4
DEFAULT_LIMIT_WAIT = 60


class LibreChatError(Exception):
    """A problem that the user should read about."""


class ApiError(LibreChatError):
    """The server answered with an error."""

    def __init__(self, status: int, message: str):
        super().__init__(f"{message} (HTTP {status})")
        self.status = status


class NoAnswer(LibreChatError):
    """The server did not answer, so we cannot know if it did the work."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Following a redirect could send the login to a different server."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


class Client:
    def __init__(
        self,
        url: str,
        *,
        timeout: float = 120,
        say: Callable[[str], None] = lambda text: None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        parts = urllib.parse.urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise LibreChatError(f"This is not a web address: {url!r}. Example: http://localhost:3080")
        self.url = url.rstrip("/")
        self.timeout = timeout
        self.say = say
        self.sleep = sleep
        self._opener = urllib.request.build_opener(_NoRedirect)
        self._token: str | None = None
        self._cookies: dict[str, str] = {}

    # Signing in

    def login(self, email: str, password: str, ask_code: Callable[[], str]) -> None:
        answer = self._send("POST", "/api/auth/login", {"email": email, "password": password})
        if isinstance(answer, dict) and answer.get("twoFASetupRequired"):
            raise LibreChatError(
                "This server wants you to set up two-factor login. Do that in the browser first."
            )
        if isinstance(answer, dict) and answer.get("twoFAPending"):
            code = ask_code().strip()
            # The app's own codes have 6 digits. Everything else is a backup code.
            field = "token" if code.isdigit() and len(code) == 6 else "backupCode"
            answer = self._send(
                "POST",
                "/api/auth/2fa/verify-temp",
                {"tempToken": answer.get("tempToken"), field: code},
            )
        self._token = answer.get("token") if isinstance(answer, dict) else None
        if not self._token:
            raise LibreChatError("The server did not accept the login. Is this a LibreChat address?")

    def login_with_cookie(self, cookie: str) -> None:
        """Use the login of a browser, for people who sign in with Google, GitHub and so on."""
        cookie = cookie.strip().strip("\"'").removeprefix("refreshToken=").rstrip(";")
        if not cookie.isascii() or any(c.isspace() or c in ";," for c in cookie) or not cookie:
            raise LibreChatError("This is not a refreshToken value. Please copy only the value.")
        self._cookies["refreshToken"] = cookie
        if not self._renew():
            raise LibreChatError(
                "The server did not accept the refreshToken value. "
                "Sign in to LibreChat in the browser again, and copy the new value."
            )

    def _renew(self) -> bool:
        """LibreChat logins run out after some minutes. Ask for a new one."""
        if not self._cookies.get("refreshToken"):
            return False
        try:
            answer = self._send("POST", "/api/auth/refresh", {}, auth=False)
        except ApiError:
            return False
        if not isinstance(answer, dict) or not answer.get("token"):
            return False
        self._token = answer["token"]
        return True

    # Reading chats

    def chats(self) -> Iterator[dict[str, Any]]:
        """All chats of this user, also the archived ones. Each chat comes once."""
        seen: set[str] = set()
        for archived in ("false", "true"):
            cursor: str | None = None
            while True:
                # Sorted by creation date, because that never changes. Sorted by last
                # activity, a chat that is used during the backup could be missed.
                query = {
                    "isArchived": archived,
                    "limit": str(PAGE_SIZE),
                    "sortBy": "createdAt",
                    "sortDirection": "desc",
                }
                if cursor:
                    query["cursor"] = cursor
                page = self.get("/api/convos?" + urllib.parse.urlencode(query))
                if not isinstance(page, dict) or not isinstance(page.get("conversations"), list):
                    raise LibreChatError("The server sent a list of chats that I cannot read.")
                for chat in page["conversations"]:
                    if chat["conversationId"] not in seen:
                        seen.add(chat["conversationId"])
                        yield chat
                following = page.get("nextCursor")
                if not following:
                    break
                if following == cursor:
                    raise LibreChatError("The server sent the same page of chats twice.")
                cursor = following

    def chat(self, chat_id: str) -> dict[str, Any]:
        answer = self.get(f"/api/convos/{urllib.parse.quote(chat_id, safe='')}")
        if not isinstance(answer, dict):
            raise LibreChatError("The server sent a chat that I cannot read.")
        return answer

    def messages(self, chat_id: str) -> list[dict[str, Any]]:
        answer = self.get(f"/api/messages/{urllib.parse.quote(chat_id, safe='')}")
        if not isinstance(answer, list):
            raise LibreChatError("The server sent messages that I cannot read.")
        return answer

    # Sending

    def get(self, path: str) -> Any:
        """Reading again does no harm, so short network problems are tried again."""
        for turn in range(1, READ_TRIES + 1):
            try:
                return self._send("GET", path)
            except NoAnswer:
                if turn == READ_TRIES:
                    raise
            except ApiError as error:
                if turn == READ_TRIES or error.status not in (502, 503, 504):
                    raise
            self.sleep(2**turn)
        raise AssertionError("unreachable")

    def post(self, path: str, body: Any) -> Any:
        return self._send("POST", path, body)

    def upload(self, path: str, file: Path, content_type: str) -> Any:
        """Send one file. The file is streamed, so it can be larger than the memory."""
        mark = uuid.uuid4().hex
        head = (
            f"--{mark}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="chats{file.suffix}"\r\n'
            f"Content-Type: {content_type}\r\n\r\n"
        ).encode()
        tail = f"\r\n--{mark}--\r\n".encode()
        headers = {
            "Content-Type": f"multipart/form-data; boundary={mark}",
            "Content-Length": str(len(head) + file.stat().st_size + len(tail)),
        }

        def body() -> Iterator[bytes]:
            yield head
            with file.open("rb") as stream:
                while block := stream.read(1 << 16):
                    yield block
            yield tail

        return self._send("POST", path, body, headers=headers)

    def _send(
        self,
        method: str,
        path: str,
        body: Any = None,
        *,
        headers: dict[str, str] | None = None,
        auth: bool = True,
    ) -> Any:
        renewed = False
        while True:
            sent = {"Accept": "application/json", "User-Agent": f"chatlift/{__version__}"}
            sent.update(headers or {})
            if auth and self._token:
                sent["Authorization"] = f"Bearer {self._token}"
            if self._cookies:
                sent["Cookie"] = "; ".join(f"{k}={v}" for k, v in self._cookies.items())
            data = body
            if callable(body):
                data = body()
            elif body is not None:
                data = json.dumps(body).encode()
                sent["Content-Type"] = "application/json"
            request = urllib.request.Request(self.url + path, data=data, headers=sent, method=method)
            try:
                with self._opener.open(request, timeout=self.timeout) as response:
                    self._keep_cookies(response.headers)
                    return _parse(response.read(), response.headers)
            except urllib.error.HTTPError as error:
                with error:
                    text = _error_text(error)
                    status, answer_headers = error.code, error.headers
                if status in (301, 302, 303, 307, 308):
                    target = answer_headers.get("Location", "another address")
                    raise LibreChatError(
                        f"The server sends us to {target}. Please use that address with --url."
                    ) from None
                if status == 401 and auth and self._token and not renewed:
                    renewed = True
                    if self._renew():
                        continue
                    raise LibreChatError("The login ran out. Please start the command again.") from None
                # A 429 is refused before the work starts, so it is safe to send it again.
                if status == 429 and self._token:
                    wait = _limit_wait(answer_headers)
                    self.say(f"The server asks us to wait. Going on in {_nice_time(wait)}.")
                    self.sleep(wait)
                    continue
                raise ApiError(status, text) from None
            except (OSError, http.client.HTTPException) as error:
                reason = getattr(error, "reason", None) or error
                raise NoAnswer(f"No answer from {self.url}: {reason}") from None

    def _keep_cookies(self, headers: Any) -> None:
        for line in headers.get_all("Set-Cookie") or []:
            try:
                jar = SimpleCookie(line)
            except CookieError:
                continue
            for name, item in jar.items():
                if item.value:
                    self._cookies[name] = item.coded_value
                else:
                    self._cookies.pop(name, None)


def _parse(raw: bytes, headers: Any) -> Any:
    if "json" not in (headers.get("Content-Type") or ""):
        return raw.decode("utf-8", "replace")
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        raise LibreChatError("The server sent an answer that I cannot read.") from None


def _error_text(error: urllib.error.HTTPError) -> str:
    try:
        raw = error.read()
        value = json.loads(raw)
    except (OSError, ValueError, http.client.HTTPException):
        return error.reason or "The server answered with an error"
    if isinstance(value, dict):
        for key in ("message", "error"):
            if isinstance(value.get(key), str) and value[key]:
                return value[key]
    return error.reason or "The server answered with an error"


def _limit_wait(headers: Any) -> float:
    for name in ("Retry-After", "RateLimit-Reset"):
        try:
            seconds = float(headers.get(name))
        except (TypeError, ValueError):
            continue
        if 0 <= seconds <= 24 * 3600:
            return seconds + 1
    return DEFAULT_LIMIT_WAIT


def _nice_time(seconds: float) -> str:
    return f"{round(seconds)} seconds" if seconds < 120 else f"{round(seconds / 60)} minutes"
