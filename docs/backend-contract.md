# Backend contract: what a front end may rely on

OMARemote is three layers. The **session programs** (native/: rdp, vnc, ssh, gliff, with
common/link) speak to a server and draw into shared memory. The **backend** (bin/omaremote-session)
keeps the store, syncs, imports, starts and watches sessions, and holds every bound. The **front
end** (ui/, Quickshell on Omarchy) shows all of it. This document is the line between the backend and
a front end: what a front end calls, what it gets back, and what it must never do itself. File
formats: [store-format.md](store-format.md). The bar plugin's own contract:
[plugin-interface.md](plugin-interface.md).

## Rules for a front end

- **Never read OMARemote's files whole.** Ask the backend (`read`), which bounds size, depth and
  counts. Only watching a file for changes is fine.
- **Nothing private on a command line.** No connection name, host, user, realm or error text on any
  argv: other accounts can read /proc/<pid>/cmdline. Pass ids; private data goes on stdin or in the
  environment (as `secret set`, `OMAREMOTE_IMPORT_SOURCES`, `OMAREMOTE_ALLOW_DELETIONS` do).
  tests/test_session.py `NothingPrivateInArgv` guards it.
- **Answers are bounded.** A front end reads what a command prints up to its limit (`ANSWER_LIMITS`,
  `run_bounded`) and treats anything else as no answer.
- **Text fields are bounded** the same on both sides ([limits.md](limits.md), js/Limits.js =
  `LIMITS`).
- **Passwords only through `secret`** (the keyring, Secret Service). Never in a file, never on argv.
- **Unknown keys are kept** in everything the front end saves back (store-format.md).

## Commands

`omaremote-session <command>`; JSON out unless noted, exit code 0 on success. The usage text at the
top of bin/omaremote-session lists every argument.

### Shared: any front end

| Command | What |
| --- | --- |
| `paths` | `{runtime, changes, connections}`: where the front end watches. |
| `read connections` | `{exists, data}` or `{error, broken, copied}`: the store as saved, bounded. |
| `read favourites` / `read last-connected` / `read log <session>` | Bounded reads of the other files. |
| `launch <id> [--tab WxH@scale]` | Starts a session (by id only: a name would be on the command line); `--tab`: drawn by the front end's view (below). Runs as the session's supervisor. |
| `list` | The running and recent sessions (below). |
| `stop <session>` / `forget <session>` | Disconnect; drop a finished one from the list. |
| `view <session> tab\|window [pid]` | Where a session is shown now. |
| `args <id>` | The FreeRDP arguments, password redacted (for the log view). |
| `secret set\|clear\|has [credential\|gateway] <id>` | Keyring passwords; `set` reads stdin. |
| `export <path>` / `import <path>` | A manual export; import prints the merge report. |
| `sync` | One sync round: `{data, report, purged, system, folder}`. The front end applies `data` and shows `report`. `pendingDeletions` / `pendingAddress` wait for the user; then run `sync` again with what the user allowed in the environment, as JSON lists: `OMAREMOTE_ALLOW_DELETIONS` (system names) and `OMAREMOTE_ALLOW_ADDRESS` (connection ids, `group:<name>`). The `--allow-*` flags exist for tests only: never put these names on a command line. |
| `system-name` | This system's name in the sync folder. |
| `watch-folder <dir>` | Long-running: a line per `*.omaremote.json` that arrives or changes. |
| `import-sources` / `import-scan` / `import-foreign` | Import from other clients (Remmina, ~/.ssh/config, …); sources through `OMAREMOTE_IMPORT_SOURCES`. |
| `pick folder\|open\|save\|key\|import\|1remote` | The desktop's file chooser through the portal; `{path}`, `""` when cancelled. |
| `ssh-keys` / `ssh-config` | Keys in ~/.ssh and the agent; write ~/.ssh/omaremote.conf. |
| `self` | Ids of Gliff connections that reach this computer. |

### Desktop-specific (Omarchy and Hyprland today)

A front end for another desktop leaves these out or brings its own way to do the same.

| Command | What | Elsewhere |
| --- | --- | --- |
| `monitor-scale`, `focus`, `float`, `center`, `summon`, `place`, `fullscreen`, `terminal-tag`, `terminal-glass` | Window placement through hyprctl. | The desktop's own window handling. |
| `toggle`, `hide`, `open-window`, `hotkeys`, `hypr-hotkeys`, `close-key` | Hotkey windows and shortcuts (hyprland.lua). | The desktop's global shortcuts (e.g. the GlobalShortcuts portal). |
| `browse`, `unmount`, `mounts`, `restart-gvfs` | An SSH connection's files through GVFS. | The desktop's own file manager. |
| `update-check`, `plugin-check` | Arch package updates, the Omarchy bar plugin. | The way that build is installed and updated. |

## Sessions

The runtime folder (`paths.runtime`, `$XDG_RUNTIME_DIR/omaremote`, 0700) holds a record per session in
`sessions/`, its log, and the session program's socket. `paths.changes` is rewritten in place on every
change: watch it, then run `list`.

A `list` entry: `id`, `connection`, `name`, `host`, `protocol`, `state` (`connecting`, …, `failed`),
`stage` (text for the user), `auth` (a prompt waiting), `started`/`ended` (s), `pid`, `exitCode`,
`error`, `log`, `tab`, `socket`, `view` (`tab` or `window`), `viewer`, `hotkey`.

## The view

A session in a tab is drawn by the `RdpView` QML type (native/plugin, `import OMARemote`): it connects
to the session's socket (common/link: commands in, frames in shared memory or as dmabufs) for every
protocol, and handles input, the clipboard, prompts (`answerCredentials`, `answerCertificate`), the
terminal's search and the like. Any Qt Quick front end uses it as it is. A non-Qt front end would need
its own view on the link protocol (common/link.hpp).

## Moving down: logic in the Omarchy front end today

Shared logic belongs in the backend (or the plugin), so every front end gets the same behaviour from
one implementation. What the Omarchy front end still does itself:

| Where | What | Target |
| --- | --- | --- |
| ui/Store.qml | Every edit of the store: resolve, normalize, upsert, duplicate, trash/restore/purge, groups (create, rename, delete, move), credential sets, favourites, quick connections; and the write itself (FileView). `DEFAULTS`, `SETTING_KEYS` and `LOCAL_KEYS` are copied there. | Backend store commands (JSON on stdin); the backend is the only writer of connections.json. |
| ui/Sync.qml | When to sync (timers, the folder watch, retry), the confirmations of a round. | Most stays: it is small and only calls `sync`. The confirmation flow is written down here so a second front end does the same. |
| ui/Sessions.qml | Calls `list`/`stop`/`secret`; bell, notifications, the shell's directory. | Stays per front end (notifications and sound are the desktop's); nothing of the store. |
| ui/js/*.js | Formatting, contrast, limits: plain JavaScript, no Quickshell. | Shared as they are by any QML front end. |

A backend call costs about 65 ms (Python start-up), fine for an edit, too slow for anything per
keystroke or per frame.
