"""A tiny LibreChat for the tests. Its answers copy those of LibreChat v0.9.0-rc1."""

import io
import json
import re
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit


def make_chat(number, archived=False):
    chat_id = f"chat-{number}"
    return {
        "conversationId": chat_id,
        "title": f"Title {number} 🎉",
        "endpoint": "openAI",
        "model": "gpt-4o",
        "user": "user-1",
        "isArchived": archived,
        "createdAt": "2025-01-01T12:00:00.000Z",
        "lastSeenAt": "2025-01-02T12:00:00.000Z",
        "messages": [{"messageId": f"m-{number}", "conversationId": chat_id, "text": f"Hi {number}"}],
    }


class FakeLibreChat:
    def __init__(self):
        self.chats = {}
        self.imported = []
        self.token = "token-1"
        self.two_factor = False
        self.has_jobs = True
        self.job = None
        self.actions = []
        self.uploads = 0
        self.bad = set()  # ids of chats that cannot be saved
        self.broken = {}  # path: list of (status, headers), one for each request
        self.seen_headers = []

        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def do_GET(self):
                server.handle(self, None)

            def do_POST(self):
                server.handle(self, self.rfile.read(int(self.headers["Content-Length"])))

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.http.server_port}"
        threading.Thread(target=self.http.serve_forever, args=(0.02,), daemon=True).start()

    def close(self):
        self.http.shutdown()
        self.http.server_close()

    def add(self, *chats):
        self.chats.update({chat["conversationId"]: chat for chat in chats})

    def handle(self, request, body):
        self.seen_headers.append(dict(request.headers))
        parts = urlsplit(request.path)
        headers = {}
        if self.broken.get(parts.path):
            status, headers = self.broken[parts.path].pop(0)
            answer = {"message": "broken for the test"}
        else:
            status, answer = self.answer(request, parts, body, headers)
        raw = json.dumps(answer).encode()
        request.send_response(status)
        request.send_header("Content-Type", "application/json; charset=utf-8")
        request.send_header("Content-Length", str(len(raw)))
        for name, value in headers.items():
            request.send_header(name, value)
        request.end_headers()
        request.wfile.write(raw)

    def answer(self, request, parts, body, headers):
        path = parts.path
        if path == "/api/auth/login":
            if json.loads(body)["password"] != "right":
                return 404, {"message": "Incorrect password."}
            headers["Set-Cookie"] = "refreshToken=r1; Path=/; HttpOnly; Secure; SameSite=Strict"
            if self.two_factor:
                return 200, {"twoFAPending": True, "tempToken": "temp"}
            return 200, {"token": self.token, "user": {}}
        if path == "/api/auth/2fa/verify-temp":
            sent = json.loads(body)
            if sent.get("token") == "123456" or sent.get("backupCode") == "abcd1234":
                return 200, {"token": self.token}
            return 401, {"message": "Invalid 2FA code or backup code"}
        if path == "/api/auth/refresh":
            if "refreshToken=r1" not in request.headers.get("Cookie", ""):
                return 401, {"message": "no"}
            return 200, {"token": self.token}
        if request.headers.get("Authorization") != f"Bearer {self.token}":
            return 401, {"message": "Unauthorized"}

        if path == "/api/convos":
            query = parse_qs(parts.query)
            archived = query["isArchived"] == ["true"]
            found = [c for c in self.chats.values() if c["isArchived"] == archived]
            start, limit = int(query.get("cursor", ["0"])[0]), int(query["limit"][0])
            following = str(start + limit) if start + limit < len(found) else None
            page = [{"conversationId": c["conversationId"], "title": c["title"]} for c in found]
            return 200, {"conversations": page[start : start + limit], "nextCursor": following}
        if path == "/api/convos/import/jobs":
            if not self.has_jobs:
                return 404, {"message": "Endpoint not found"}
            if request.command == "POST":
                return self.start_job(body)
            self.step()
            return 200, {"job": self.job}
        if path.startswith("/api/convos/import/jobs/"):
            action = json.loads(body)["action"]
            self.actions.append(action)
            if action == "confirm":
                self.job["state"] = "importing"
            if action == "cancel":
                self.job["state"] = "cancelled"
            return 200, {"job": self.job}
        if path == "/api/convos/import":
            self.uploads += 1
            chat = json.loads(_file(body))
            if chat["conversationId"] in self.bad:
                return 500, {"message": "Error"}
            self.imported.append(chat)
            return 201, {"message": "Conversation(s) imported successfully"}
        if match := re.fullmatch("/api/(convos|messages)/([^/]+)", path):
            chat = self.chats.get(match[2])
            if not chat:
                return 404, {"message": "Conversation not found"}
            if match[1] == "messages":
                return 200, chat["messages"]
            return 200, {k: v for k, v in chat.items() if k != "messages"}
        return 404, {"message": "Endpoint not found"}

    def start_job(self, body):
        self.uploads += 1
        if self.job and self.job["state"] in ("ready", "importing"):
            return 409, {"error": "busy"}
        with zipfile.ZipFile(io.BytesIO(_file(body))) as file:
            names = sorted(file.namelist(), key=lambda name: int(re.search(r"\d+", name)[0]))
            self.waiting = [json.loads(file.read(name)) for name in names]
        self.job = {
            "id": f"job-{self.uploads}",
            "state": "ready",
            "total": len(self.waiting),
            "imported": 0,
            "skipped": 0,
        }
        return 202, self.job

    def step(self):
        if not self.job or self.job["state"] != "importing":
            return
        for chat in self.waiting:
            if chat["conversationId"] in self.bad:
                self.job.update(state="failed", error="failed")
                return
            if chat in self.imported:
                self.job["skipped"] += 1
            else:
                self.imported.append(chat)
                self.job["imported"] += 1
        self.job["state"] = "completed"


def _file(body):
    mark = body.split(b"\r\n", 1)[0]
    return body.split(b"\r\n\r\n", 1)[1].rsplit(b"\r\n" + mark + b"--", 1)[0]
