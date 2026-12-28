# chatlift

Save **all** your [LibreChat](https://github.com/LibreChat-AI/LibreChat) chats to one file, and put them back.

LibreChat can export one chat at a time. Many people asked for a way to export all of them
([issue #3768](https://github.com/LibreChat-AI/LibreChat/issues/3768)). This small tool does that.

- It saves every chat, also the archived ones, with all branches and tool results.
- It puts the chats back on the same server or on a new one.
- It needs only your normal login, also with Google or GitHub. You do not need access to the database.
- It can make a web page from the backup, so you can read your chats without LibreChat.
- It has no dependencies. It needs Python 3.10 or newer.

## Easy start on Windows

1. Install [Python](https://www.python.org/downloads/) if you do not have it.
2. Download [chatlift.bat](https://github.com/JahirulAnik/chatlift/releases/latest/download/chatlift.bat).
3. Double-click it and answer the questions.

Windows may warn you, because the file comes from the internet. You can open the file with Notepad and
read it first. Your backups are in the folder `chatlift` in your user folder.

## Install (all systems)

```
pip install chatlift
```

Type `chatlift` alone to get a simple menu. Or use the commands below.

## Save your chats

```
chatlift export --url http://localhost:3080
```

The tool asks for your email and password. Then it makes a file such as
`chatlift-backup-2026-12-28-101500.zip`.

**This file holds all your chats and is not encrypted. Keep it in a safe place.**

## Put them back

```
chatlift import chatlift-backup-2026-12-28-101500.zip --url http://localhost:3080
```

Chats that are still on the server are skipped. If one chat is broken, the tool tells you its name
and goes on with the others.

New LibreChat versions can also read the file without this tool: choose it in the import part of the
LibreChat settings.

## Read your chats without LibreChat

```
chatlift read chatlift-backup-2026-12-28-101500.zip --open
```

This makes one web page with all chats. You can search in them, and it works without internet.
The page is not encrypted either.

![The web page with a list of chats, a search field and one open chat](https://raw.githubusercontent.com/JahirulAnik/chatlift/main/docs/read.png)

## Sign in with Google, GitHub or similar

Chatlift cannot open the Google or GitHub login. But it can use the login of your browser:

```
chatlift export --url http://localhost:3080 --browser-login
```

It tells you where to find one value in the browser, called `refreshToken`. You copy it and paste it.
**This value works like a password, so do not give it to other people.**

## Look into a backup

```
chatlift check chatlift-backup-2026-12-28-101500.zip
```

This checks the file and lists the chats in it.

## Run it by itself

Set these variables, and the tool asks nothing (except for a two-factor code, if you use one):

| Variable | What it is |
| --- | --- |
| `LIBRECHAT_URL` | the address of LibreChat |
| `LIBRECHAT_EMAIL` | your email |
| `LIBRECHAT_PASSWORD` | your password |
| `LIBRECHAT_REFRESH_TOKEN` | the `refreshToken` value, instead of email and password |

The exit code is 0 only when every chat was saved or added.

## Good to know

- **Uploaded files and pictures are not in the backup.** A chat keeps only the link to them.
- LibreChat does not keep pins when it imports, so pinned chats come back without the pin.
- An empty chat comes back with the date of the import.
- If you restore to a *second* server again and again, a chat that got new messages since the last
  time is added as a new chat next to the old one.
- If the new server does not have the same model or agent, LibreChat picks another one for the chat.
- Old LibreChat versions take only one chat per upload, and by default 50 uploads in 15 minutes. The
  tool waits when the server asks for it. There, start an import again only after looking at what is
  already on the server.
- `--browser-login` does not work on servers that use OpenID with `OPENID_REUSE_TOKENS`.

Tested with LibreChat v0.9.0-rc1.

This is an independent project. It is not made by the LibreChat team.

## License

MIT
