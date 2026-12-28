"""Simple questions instead of commands. This starts when there are no arguments."""

from __future__ import annotations

import os
import webbrowser
from datetime import datetime
from pathlib import Path

from . import cli
from .backup import export_chats, import_chats
from .client import Client, LibreChatError
from .page import write_page

MENU = """
What do you want to do?
  1  Save all my chats to a file
  2  Read the chats of a saved file
  3  Put the chats of a saved file back into LibreChat
  4  Stop"""


class Menu:
    def __init__(self) -> None:
        self.folder = Path.cwd()
        self.url = os.environ.get("LIBRECHAT_URL", cli.DEFAULT_URL)

    def run(self) -> int:
        print("chatlift: save your LibreChat chats, and put them back")
        print(f"Your files are in {self.folder}")
        actions = {"1": self.save, "2": self.read, "3": self.restore}
        while True:
            print(MENU)
            try:
                answer = input("Type a number and press Enter: ").strip()
                if answer == "4":
                    return 0
                if answer not in actions:
                    print("Please type 1, 2, 3 or 4.")
                    continue
                print()
                actions[answer]()
            except (LibreChatError, OSError) as error:
                print(f"\nThat did not work: {error}")
            except (KeyboardInterrupt, EOFError):
                print("\nStopped.")
                return 130

    def connect(self) -> Client:
        url = input(f"Address of LibreChat (Enter for {self.url}): ").strip() or self.url
        if "://" not in url:
            # People often type only "localhost:3080" or "chat.example.com".
            here = url.split(":")[0].split("/")[0] in ("localhost", "127.0.0.1")
            url = ("http://" if here else "https://") + url
        print("How do you sign in to LibreChat?")
        print("  1  With email and password")
        print("  2  With Google, GitHub or another button")
        browser = input("Type 1 or 2 (Enter for 1): ").strip() == "2"
        client = cli.connect(url, os.environ.get("LIBRECHAT_EMAIL"), browser)
        self.url = url
        return client

    def choose_file(self) -> Path | None:
        found = sorted(
            self.folder.glob("chatlift-backup-*.zip"), key=lambda file: file.stat().st_mtime, reverse=True
        )[:9]
        if found:
            print("Saved files, the newest first:")
            for number, file in enumerate(found, 1):
                print(f"  {number}  {file.name}")
            text = "Type a number, or the path of another file (Enter for 1): "
        else:
            print("I found no saved file in this folder.")
            text = "Path of the file (you can drag the file into this window): "
        answer = input(text).strip().strip("\"'")
        if not answer:
            return found[0] if found else None
        if answer.isdigit() and 1 <= int(answer) <= len(found):
            return found[int(answer) - 1]
        file = Path(answer)
        if not file.is_file():
            raise LibreChatError(f"I cannot find the file {answer}.")
        return file

    def save(self) -> None:
        target = self.folder / f"chatlift-backup-{datetime.now():%Y-%m-%d-%H%M%S}.zip"
        result = export_chats(self.connect(), target, print)
        print(f"\nDone. {result.saved} chats are in this file:\n{target}")
        print("The file is not encrypted. Keep it in a safe place.")
        self.failures(result.failed, "were not saved")

    def read(self) -> None:
        file = self.choose_file()
        if not file:
            return
        page = file.with_suffix(".html")
        if page.exists():
            answer = input(f"{page.name} exists already. Make it new? (y/n): ")
            if answer.strip().lower() not in ("y", "yes"):
                webbrowser.open(page.absolute().as_uri())
                return
        count = write_page(file, page)
        print(f"\nDone. I open the page with your {count} chats in the browser:\n{page}")
        webbrowser.open(page.absolute().as_uri())

    def restore(self) -> None:
        file = self.choose_file()
        if not file:
            return
        client = self.connect()
        answer = input(f"Put the chats of {file.name} into {client.url}? (y/n): ")
        if answer.strip().lower() not in ("y", "yes"):
            print("Nothing was changed.")
            return
        result = import_chats(client, file, print)
        print(f"\nDone. {result.added} chats added, {result.skipped} were there already.")
        self.failures(result.failed, "were not added")

    @staticmethod
    def failures(failed: list[str], what: str) -> None:
        if failed:
            print(f"{len(failed)} chats {what}:")
            for line in failed:
                print(f"  {line}")


def run_menu() -> int:
    return Menu().run()
