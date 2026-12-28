import zipfile

import pytest

from chatlift import backup
from chatlift.cli import main
from chatlift.client import Client, LibreChatError

from fake_server import FakeLibreChat, make_chat


@pytest.fixture
def server():
    fake = FakeLibreChat()
    yield fake
    fake.close()


@pytest.fixture
def waits():
    return []


@pytest.fixture
def client(server, waits):
    return sign_in(server, waits)


def sign_in(server, waits=None, code=""):
    made = Client(server.url, timeout=5, sleep=(waits if waits is not None else []).append)
    made.login("me@example.com", "right", lambda: code)
    return made


def quiet(text):
    pass


def ids(chats):
    return [chat["conversationId"] for chat in chats]


def test_export_and_import_bring_back_everything(server, client, tmp_path):
    server.add(*(make_chat(n, archived=n % 5 == 0) for n in range(230)))
    file = tmp_path / "all.zip"
    saved = backup.export_chats(client, file, quiet)
    assert (saved.saved, saved.failed) == (230, [])

    server.chats.clear()
    result = backup.import_chats(client, file, quiet)
    assert (result.added, result.skipped, result.failed) == (230, 0, [])
    assert set(ids(server.imported)) == {f"chat-{n}" for n in range(230)}
    seven = next(chat for chat in server.imported if chat["conversationId"] == "chat-7")
    assert seven["title"] == "Title 7 🎉"
    assert seven["messages"] == make_chat(7)["messages"]
    assert seven["options"]["model"] == "gpt-4o"
    assert server.actions[-1] == "dismiss"


def test_importing_twice_adds_nothing(server, client, tmp_path):
    server.add(make_chat(1), make_chat(2))
    backup.export_chats(client, tmp_path / "a.zip", quiet)
    server.chats["chat-1"]["lastSeenAt"] = "2026-01-01T00:00:00.000Z"
    backup.export_chats(client, tmp_path / "b.zip", quiet)
    server.chats.clear()
    backup.import_chats(client, tmp_path / "a.zip", quiet)
    result = backup.import_chats(client, tmp_path / "b.zip", quiet)
    assert (result.added, result.skipped) == (0, 2)


def test_chats_that_are_still_there_are_left_alone(server, client, tmp_path):
    server.add(make_chat(1), make_chat(2, archived=True), make_chat(3))
    backup.export_chats(client, tmp_path / "a.zip", quiet)
    del server.chats["chat-3"]
    result = backup.import_chats(client, tmp_path / "a.zip", quiet)
    assert (result.added, result.skipped) == (1, 2)
    assert ids(server.imported) == ["chat-3"]


def test_copies_adds_them_anyway(server, client, tmp_path):
    server.add(make_chat(1))
    backup.export_chats(client, tmp_path / "a.zip", quiet)
    assert backup.import_chats(client, tmp_path / "a.zip", quiet, copies=True).added == 1


@pytest.mark.parametrize("has_jobs", [True, False])
def test_a_bad_chat_does_not_stop_the_others(server, client, tmp_path, has_jobs):
    server.has_jobs = has_jobs
    server.add(*(make_chat(n) for n in range(10)))
    backup.export_chats(client, tmp_path / "a.zip", quiet)
    server.chats.clear()
    server.bad = {"chat-0", "chat-4", "chat-9"}
    result = backup.import_chats(client, tmp_path / "a.zip", quiet)
    assert result.added == 7
    assert [line.split(" 🎉")[0] for line in result.failed] == ["Title 0", "Title 4", "Title 9"]
    assert len(server.imported) == 7


def test_stops_when_the_server_refuses_everything(server, client, tmp_path):
    server.add(*(make_chat(n) for n in range(10)))
    backup.export_chats(client, tmp_path / "a.zip", quiet)
    server.chats.clear()
    server.bad = {f"chat-{n}" for n in range(10)}
    with pytest.raises(LibreChatError, match="3 chats in a row"):
        backup.import_chats(client, tmp_path / "a.zip", quiet)
    assert server.uploads == 3


def test_large_backups_are_sent_in_parts(server, client, tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "MAX_CHATS", 4)
    server.add(*(make_chat(n) for n in range(10)))
    backup.export_chats(client, tmp_path / "a.zip", quiet)
    server.chats.clear()
    assert backup.import_chats(client, tmp_path / "a.zip", quiet).added == 10
    assert server.uploads == 3


def test_ctrl_c_cancels_the_import_on_the_server(server, client, tmp_path):
    server.add(make_chat(1))
    backup.export_chats(client, tmp_path / "a.zip", quiet)
    server.chats.clear()

    def stop(seconds):
        raise KeyboardInterrupt

    client.sleep = stop
    with pytest.raises(KeyboardInterrupt):
        backup.import_chats(client, tmp_path / "a.zip", quiet)
    assert server.actions[-1] == "cancel"


def test_a_busy_server_is_explained(server, client, tmp_path):
    server.add(make_chat(1))
    backup.export_chats(client, tmp_path / "a.zip", quiet)
    server.chats.clear()
    server.job = {"id": "other", "state": "importing"}
    server.step = lambda: None
    with pytest.raises(LibreChatError, match="busy"):
        backup.import_chats(client, tmp_path / "a.zip", quiet)


def test_a_chat_that_cannot_be_read_is_reported(server, client, tmp_path):
    server.add(make_chat(1), make_chat(2))
    server.broken["/api/messages/chat-1"] = [(500, {})]
    result = backup.export_chats(client, tmp_path / "a.zip", quiet)
    assert result.saved == 1
    assert result.failed[0].startswith("Title 1")


def test_a_failed_export_keeps_the_old_file(server, client, tmp_path):
    file = tmp_path / "a.zip"
    file.write_text("old backup")
    server.add(make_chat(1))
    server.close()
    with pytest.raises(LibreChatError):
        backup.export_chats(client, file, quiet)
    assert file.read_text() == "old backup"
    assert list(tmp_path.iterdir()) == [file]


def test_a_new_login_is_fetched_when_the_old_one_runs_out(server, client, tmp_path):
    server.add(make_chat(1))
    server.token = "token-2"
    assert backup.export_chats(client, tmp_path / "a.zip", quiet).saved == 1


def test_waits_as_long_as_the_server_asks(server, client, waits):
    server.broken["/api/convos"] = [(429, {"Retry-After": "30"}), (429, {})]
    assert list(client.chats()) == []
    assert waits == [31, 60]


def test_short_server_problems_are_tried_again(server, client, waits):
    server.broken["/api/convos"] = [(502, {}), (503, {})]
    assert list(client.chats()) == []
    assert waits == [2, 4]


@pytest.mark.parametrize("code", ["123456", "abcd1234"])
def test_two_factor_login(server, code):
    server.two_factor = True
    assert list(sign_in(server, code=code).chats()) == []


@pytest.mark.parametrize("value", ["r1", " refreshToken=r1; ", '"r1"'])
def test_login_of_the_browser(server, value):
    made = Client(server.url)
    made.login_with_cookie(value)
    assert list(made.chats()) == []


@pytest.mark.parametrize("value", ["", "wrong", "r1; other=2", "r1\r\nX: y"])
def test_a_wrong_browser_login_is_explained(server, value):
    with pytest.raises(LibreChatError, match="refreshToken value"):
        Client(server.url).login_with_cookie(value)


def test_the_login_never_follows_a_redirect(server):
    server.broken["/api/auth/login"] = [(302, {"Location": "https://other.example/"})]
    with pytest.raises(LibreChatError, match="https://other.example/"):
        sign_in(server)


@pytest.mark.parametrize("content", [b"no zip", b""])
def test_a_damaged_file_changes_nothing(server, client, tmp_path, content):
    file = tmp_path / "bad.zip"
    file.write_bytes(content)
    with pytest.raises(LibreChatError, match="damaged"):
        backup.import_chats(client, file, quiet)
    assert server.uploads == 0


def test_a_strange_zip_is_refused(tmp_path):
    file = tmp_path / "photos.zip"
    with zipfile.ZipFile(file, "w") as made:
        made.writestr("cat.jpg", "x")
    with pytest.raises(LibreChatError, match="not a chat backup"):
        list(backup.read_chats(file))


def test_command_line(server, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("LIBRECHAT_PASSWORD", "right")
    server.add(make_chat(1))
    file = str(tmp_path / "a.zip")
    login = ["--url", server.url + "/", "--email", "me@example.com"]
    assert main(["export", file, *login]) == 0
    assert main(["export", file, *login]) == 1
    assert "already exists" in capsys.readouterr().err
    assert main(["export", file, "--force", *login]) == 0
    assert main(["check", file]) == 0
    assert "1 chats and 1 messages" in capsys.readouterr().out
    assert main(["import", file, *login]) == 0
    assert "0 chats added, 1 skipped" in capsys.readouterr().out
    monkeypatch.setenv("LIBRECHAT_PASSWORD", "wrong")
    assert main(["export", str(tmp_path / "b.zip"), *login]) == 1
    assert "Incorrect password" in capsys.readouterr().err
    assert not (tmp_path / "b.zip").exists()


def test_command_line_with_browser_login(server, tmp_path, monkeypatch):
    server.add(make_chat(1))
    monkeypatch.setattr("getpass.getpass", lambda text: "r1")
    login = ["--url", server.url, "--browser-login"]
    assert main(["export", str(tmp_path / "a.zip"), *login]) == 0
    monkeypatch.setenv("LIBRECHAT_REFRESH_TOKEN", "r1")
    assert main(["export", str(tmp_path / "b.zip"), "--url", server.url]) == 0


def test_the_password_is_not_in_the_file(server, client, tmp_path):
    server.add(make_chat(1))
    backup.export_chats(client, tmp_path / "a.zip", quiet)
    with zipfile.ZipFile(tmp_path / "a.zip") as file:
        everything = "".join(file.read(name).decode() for name in file.namelist())
    assert "right" not in everything and "token-1" not in everything
    assert "user-1" not in everything
