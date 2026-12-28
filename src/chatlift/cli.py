from __future__ import annotations

import argparse
import getpass
import os
import sys
import urllib.parse
import webbrowser
from datetime import datetime
from pathlib import Path

from . import __version__
from .backup import export_chats, import_chats, read_chats
from .client import Client, LibreChatError
from .page import write_page

DEFAULT_URL = "http://localhost:3080"


def _say(text: str) -> None:
    print(text, flush=True)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="chatlift",
        description="Save all your LibreChat chats to one file, and put them back.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)

    server = argparse.ArgumentParser(add_help=False)
    server.add_argument(
        "--url",
        default=os.environ.get("LIBRECHAT_URL", DEFAULT_URL),
        help=f"address of LibreChat (default: LIBRECHAT_URL or {DEFAULT_URL})",
    )
    server.add_argument(
        "--email",
        default=os.environ.get("LIBRECHAT_EMAIL"),
        help="your LibreChat email (default: LIBRECHAT_EMAIL, or the tool asks)",
    )
    server.add_argument(
        "--browser-login",
        action="store_true",
        help="use the login of your browser, if you sign in with Google, GitHub or similar",
    )

    export = commands.add_parser("export", parents=[server], help="save all chats to one file")
    export.add_argument("file", nargs="?", type=Path, help="default: chatlift-backup-DATE.zip")
    export.add_argument("--force", action="store_true", help="replace the file if it exists")

    load = commands.add_parser("import", parents=[server], help="put the chats back")
    load.add_argument("file", type=Path)
    load.add_argument(
        "--copies", action="store_true", help="also add chats that are still on the server"
    )

    check = commands.add_parser("check", help="check a backup file and list its chats")
    check.add_argument("file", type=Path)

    read = commands.add_parser("read", help="make a web page from a backup file, to read the chats")
    read.add_argument("file", type=Path, help="the backup file")
    read.add_argument("page", nargs="?", type=Path, help="default: the same name with .html")
    read.add_argument("--force", action="store_true", help="replace the page if it exists")
    read.add_argument("--open", action="store_true", help="open the page in your browser")
    return parser


COOKIE_HELP = """To use the login of your browser:
  1. Open LibreChat in Chrome or Edge and sign in.
  2. Press F12 and open "Application". In Firefox it is "Storage".
  3. Open "Cookies" and click the address of LibreChat.
  4. Copy the value of "refreshToken".
This value works like a password. Do not give it to other people."""


def connect(url: str, email: str | None = None, browser_login: bool = False) -> Client:
    client = Client(url, say=_say)
    parts = urllib.parse.urlsplit(client.url)
    if parts.scheme == "http" and parts.hostname not in ("localhost", "127.0.0.1", "::1"):
        _say("Warning: this address starts with http, so your login is sent without encryption.")
    cookie = os.environ.get("LIBRECHAT_REFRESH_TOKEN")
    if browser_login or cookie:
        if not cookie:
            _say(COOKIE_HELP)
            cookie = getpass.getpass("refreshToken (you will not see it when you paste it): ")
        client.login_with_cookie(cookie)
        return client
    email = email or input("LibreChat email: ")
    password = os.environ.get("LIBRECHAT_PASSWORD") or getpass.getpass(
        "LibreChat password (you will not see it when you type): "
    )
    client.login(email, password, lambda: input("Two-factor code: "))
    return client


def _can_write(target: Path, force: bool) -> None:
    if target.is_dir() or not target.absolute().parent.is_dir():
        raise LibreChatError(f"I cannot write to {target}. Please give a file in an existing folder.")
    if target.exists() and not force:
        raise LibreChatError(f"{target} already exists. Use another name, or --force to replace it.")


def _must_exist(file: Path) -> None:
    if not file.is_file():
        raise LibreChatError(f"I cannot find the file {file}.")


def _export(args: argparse.Namespace) -> int:
    target = args.file or Path(f"chatlift-backup-{datetime.now():%Y-%m-%d-%H%M%S}.zip")
    _can_write(target, args.force)
    result = export_chats(connect(args.url, args.email, args.browser_login), target, _say)
    _say(f"Done. {result.saved} chats are in {target}")
    return _failures(result.failed, "were not saved")


def _import(args: argparse.Namespace) -> int:
    _must_exist(args.file)
    result = import_chats(connect(args.url, args.email, args.browser_login), args.file, _say, copies=args.copies)
    _say(f"Done. {result.added} chats added, {result.skipped} skipped because they are there already.")
    return _failures(result.failed, "were not added")


def _check(args: argparse.Namespace) -> int:
    _must_exist(args.file)
    chats = messages = 0
    for _, chat in read_chats(args.file):
        chats += 1
        messages += len(chat["messages"])
        _say(f"{len(chat['messages']):>5} messages  {chat.get('title') or 'Untitled'}")
    _say(f"The file is good. It has {chats} chats and {messages} messages.")
    return 0


def _read(args: argparse.Namespace) -> int:
    _must_exist(args.file)
    target = args.page or args.file.with_suffix(".html")
    if target.absolute() == args.file.absolute():
        raise LibreChatError("The page needs another name than the backup file.")
    _can_write(target, args.force)
    count = write_page(args.file, target)
    _say(f"Done. {count} chats are in {target}")
    if args.open:
        webbrowser.open(target.absolute().as_uri())
    return 0


def _failures(failed: list[str], what: str) -> int:
    if not failed:
        return 0
    print(f"{len(failed)} chats {what}:", file=sys.stderr)
    for line in failed:
        print(f"  {line}", file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    # A chat title can hold signs that an old Windows terminal cannot show.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    if not (sys.argv[1:] if argv is None else argv) and sys.stdin and sys.stdin.isatty():
        from .menu import run_menu

        return run_menu()
    args = _parser().parse_args(argv)
    try:
        return {"export": _export, "import": _import, "check": _check, "read": _read}[args.command](args)
    except (LibreChatError, OSError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nStopped.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
