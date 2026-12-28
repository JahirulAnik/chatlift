import json
import re
import zipfile

import pytest

from chatlift.cli import main
from chatlift.page import write_page

from fake_server import make_chat

BAD = '</script><img src=x onerror="alert(1)"><!-- <script>'


@pytest.fixture
def saved(tmp_path):
    file = tmp_path / "a.zip"
    chats = [make_chat(1), {**make_chat(2), "title": BAD}]
    chats[1]["messages"] = [{"messageId": "m", "text": BAD + " \ud83c lonely"}]
    with zipfile.ZipFile(file, "w") as made:
        for number, chat in enumerate(chats, 1):
            made.writestr(f"conversations-{number}.json", json.dumps(chat))
    return file


def test_every_chat_is_in_the_page(saved, tmp_path):
    assert write_page(saved, tmp_path / "a.html") == 2
    page = (tmp_path / "a.html").read_text("utf-8")
    blocks = re.findall(r"<script type=\"application/json\"[^>]*>(.*)</script>", page)
    assert [json.loads(block)["conversationId"] for block in blocks] == ["chat-1", "chat-2"]
    assert "<!--CHATS-->" not in page


def test_text_in_a_chat_cannot_become_part_of_the_page(saved, tmp_path):
    write_page(saved, tmp_path / "a.html")
    page = (tmp_path / "a.html").read_text("utf-8")
    assert "<img" not in page
    assert page.count("</script>") == 3  # two chats and the script of the page


def test_read_command(saved, monkeypatch, capsys):
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    assert main(["read", str(saved), "--open"]) == 0
    assert opened == [saved.with_suffix(".html").as_uri()]
    assert main(["read", str(saved)]) == 1
    assert "already exists" in capsys.readouterr().err
    assert main(["read", str(saved), str(saved), "--force"]) == 1
    assert zipfile.is_zipfile(saved)
