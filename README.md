# chatlift

Save **all** your [LibreChat](https://github.com/LibreChat-AI/LibreChat) chats to one file, and put them back.

LibreChat can export one chat at a time. Many people asked for a way to export all of them
([issue #3768](https://github.com/LibreChat-AI/LibreChat/issues/3768)). This small tool does that.

- It saves every chat, also the archived ones, with all branches and tool results.
- It puts the chats back on the same server or on a new one.
- It needs only your normal login. You do not need access to the database.
- It has no dependencies. It needs Python 3.10 or newer.

## Install

```
pip install git+https://github.com/JahirulAnik/chatlift
```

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
- You need an email and password login. A login with only Google, GitHub or similar does not work yet.

Tested with LibreChat v0.9.0-rc1.

This is an independent project. It is not made by the LibreChat team.

## License

MIT
