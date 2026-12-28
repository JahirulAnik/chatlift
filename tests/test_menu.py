import pytest

from chatlift.menu import run_menu

from fake_server import FakeLibreChat, make_chat


@pytest.fixture
def server():
    fake = FakeLibreChat()
    yield fake
    fake.close()


@pytest.fixture
def play(monkeypatch, tmp_path, server):
    """Answer the questions of the menu one after the other."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("getpass.getpass", lambda text: "right" if "password" in text else "r1")
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)

    def play(*answers):
        waiting = iter(answers)
        monkeypatch.setattr("builtins.input", lambda text="": next(waiting))
        code = run_menu()
        assert list(waiting) == []
        return code, opened

    return play


def test_save_read_and_put_back(server, play, tmp_path):
    server.add(make_chat(1), make_chat(2))
    assert play("1", server.url, "1", "me@example.com", "2", "", "4") == (
        0,
        [next(tmp_path.glob("*.html")).as_uri()],
    )
    server.chats.clear()
    play("3", "1", server.url, "", "me@example.com", "n", "4")
    assert server.imported == []
    play("3", "", server.url, "2", "y", "4")
    assert len(server.imported) == 2


def test_an_error_goes_back_to_the_menu(server, play, capsys):
    code, _ = play("9", "2", "", "2", "no.zip", "1", "http://127.0.0.1:1", "", "me@example.com", "4")
    assert code == 0
    out = capsys.readouterr().out
    assert "Please type 1, 2, 3 or 4" in out
    assert "cannot find the file no.zip" in out
    assert "No answer from http://127.0.0.1:1" in out


def test_a_dragged_file_with_quotes(server, play, tmp_path):
    server.add(make_chat(1))
    play("1", server.url, "", "me@example.com", "4")
    folder = tmp_path / "my files"
    folder.mkdir()
    file = next(tmp_path.glob("*.zip")).rename(folder / "old chats.zip")
    _, opened = play("2", f'"{file}"', "4")
    assert opened == [file.with_suffix(".html").as_uri()]
