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
| `read resolved` | `{exists, data, connections, trash, quick, blank}`: what `read connections` answers (`data`), plus the connections, the trash entries (`trashedAt`, `trashedFrom`) and the quick connections (`quick: true`) resolved: defaults, the group's settings, the own values, the port, `lastConnected` merged with last-connected.json, and where the password lives (`credentialSource`, `secretKind`, `secretId`); and `blank`: `{group name: connection}` ("" for none), a new connection as the editor starts it in that group (id empty, the group's settings and credential set applied). A front end has no copy of the defaults or of the resolving: this is the only place. A separate answer, so `read connections` (the bar plugin's) stays as it is. Same bounds and errors as `read connections`. Every read of the store also makes connections.json 0600 and its folder 0700 when they are looser (an ordinary file of this user's, never through a link). The file is read up to 6 MiB (`STORE_FILE_MAX`; one entry at most 64 KiB), so the answer, `data` included (the window uses it for the stored connections, credentials, groups, ui and trash), is always within the `read` answer limit (64 MiB). That is bounded where the input is accepted: every write (an op, sync, import) is checked for the size `read resolved` would then answer, and refused over `RESOLVED_MAX` (48 MiB, "the connections would be too large to show", because a group's settings are repeated in every member's row); a sync or import round leaves out the connections and groups that would go over it and reports it. A file made by hand over the limit reads as an error. Answers are UTF-8 (not ASCII-escaped), counted in bytes, with U+2028, U+2029 and U+0085 escaped; read them as UTF-8. |
| `read favourites` / `read last-connected` / `read log <session>` | Bounded reads of the other files. |
| `store <op>` | One edit of connections.json (below); the only way a front end changes it. The arguments are one JSON object on stdin (at most 1 MiB; never on the command line), the answer one line: `{"ok": true, ...}` (exit 0) or `{"ok": false, "error": "..."}` (exit 1). |
| `launch <id> [--tab WxH@scale] [--session <new id>]` | Starts a session (by id only: a name would be on the command line); `--tab`: drawn by the front end's view (below). `--session`: the id the session gets, so that the front end can stop it before it is listed: `YYYYMMDD-HHMMSS-` and six lowercase hex digits, refused (exit 2) when a session has it already. Runs as the session's supervisor. Optional environment for an SSH session: `OMAREMOTE_TERMINAL_FONT="Family:size"` sets the terminal's font (default: fontconfig's `monospace`, at the default terminal's size). The family must be printable text without a colon or control characters, at most 128 characters; the size a number from 4 to 72 (at most two decimals). Anything else, or unset, changes nothing. `OMAREMOTE_TERMINAL_THEME=<absolute path>` gives the terminal's colours: a foot.ini-format palette (keys foreground, background, selection-foreground/-background, cursor, regular0-7, bright0-7; an optional colors.toml beside it gives the search accent and the light/dark mode); a regular file, not a symlink, at most 64 KiB; rewriting the file changes open SSH tabs' colours. Anything else, or unset, keeps Omarchy's theme. |
| `list` | The running and recent sessions (below). |
| `stop <session> [--wait]` / `forget <session>` | Disconnect (`--wait`: also one just launched: waits up to 15 s for its record, up to 60 s for its client to run; plain `stop` exits 1 for those); drop a finished one from the list. |
| `view <session> tab\|window [pid]` | Where a session is shown now. |
| `args <id>` | The FreeRDP arguments, password redacted (for the log view). |
| `secret set\|clear\|has [credential\|gateway] <id>` | Keyring passwords; `set` reads stdin. |
| `export <path>` / `import <path>` | A manual export; import merges the file into connections.json itself (under the store lock, from the file as it is then) and prints `{report}`. |
| `sync` | One sync round. It writes the merge into connections.json itself, under the store lock: the folder is touched first, with no lock held (the other systems' files read, this system's own file refreshed), then, inside the lock, the file is read again and the merge written back, only when it changed something (every key the merge does not touch stays; a file that does not read, or a merge that would not read back, is never written and the answer is `{"error"}`, exit 1). Answer `{report, purged, system, folder}`: the front end shows `report`, clears the keyring passwords of `purged` and reloads. `pendingDeletions` / `pendingAddress` wait for the user; then run `sync` again with what the user allowed in the environment, as JSON lists: `OMAREMOTE_ALLOW_DELETIONS` (a list of `{"system": <name>, "ids": [<ids>]}`, copied from the `pendingDeletions` entry the user saw) and `OMAREMOTE_ALLOW_ADDRESS` (a list of `{"id": <connection id or "group:<name>">, "key": <the `key` of that `pendingAddress` entry>}`). An allowance names what the user saw: the merge trashes only the ids listed for that system (any other deletion of the round is pending again), and takes an address change only while the incoming change has the same `key` (a canonical hash of protocol, host, effective port, gateway, KDC and every sharing switch; a deleted group has a key of its own); if the peer's file moved on while the round waited, it is pending again. `to` is display text only: it hides default ports, so never match on it. A plain system name or id, and anything malformed (not JSON, not a list, wrong entry types), allows nothing and the round still runs. An allowance belongs to one round: send it with that round only, and drop one the user has since answered with Keep or that is older than about a minute. There are no allowance flags: never put these names on a command line. |
| `system-name` | This system's name in the sync folder. |
| `watch-folder <dir>` | Long-running: a line per `*.omaremote.json` that arrives or changes. |
| `import-sources` / `import-scan` / `import-foreign` | Import from other clients (Remmina, ~/.ssh/config, …); sources through `OMAREMOTE_IMPORT_SOURCES`. `import-foreign` writes the new connections itself, as `import` does, and prints `{report}`. |
| `pick folder\|open\|save\|key\|import\|1remote [--title T] [--name N]` | The desktop's file chooser through the portal; `{path}`, `""` when cancelled. The folder or file to start in goes in the environment, `OMAREMOTE_PICK_CURRENT`: never on the command line (`--current PATH` still works, for a path that is not private). |
| `ssh-keys` / `ssh-config` | Keys in ~/.ssh and the agent; write ~/.ssh/omaremote.conf. |
| `self` | Ids of Gliff connections that reach this computer. |

### Store edits: `store <op>`

Every op takes an exclusive lock (`connections.json.lock` beside the file, in the 0700 config folder), reads
the file as `read` does, applies the edit, and writes it whole and renamed into place (0600). A file that
does not read (not JSON, over `STORE_MAX_*`, not an ordinary file, `version` above 3) is never written: the
answer is `ok: false` and, as with `read`, a copy is kept in `connections.json.broken`. Every key the op does not
know stays, at every level, top-level ones too. Two writers (a window, a second front end) lose nothing. An
edit that would take the file over a `STORE_MAX_*` count, or 6 MiB (STORE_FILE_MAX), or make one connection, group or credential set larger than 64 KiB with all its keys, is refused. Ids are made by the backend
(`c-…`, `q-…`, `k-…`) and returned. Arguments not named below, wrong types, text over `LIMITS`, and ids that
are not `ID_RE` are refused. `sync`, `import` and `import-foreign` write through the same lock and the
same checks (`store_transaction`).

**What a front end does with an answer.** `ok: true`: the edit is on disk; reload (`read resolved`) and
show it. `ok: false`: nothing was written (every check comes before the write, and what is written is read
back through the reader's checks first), so the front end says so with the error text, the way it shows any
store error (the Omarchy window: the notice bar, "Not saved: …"), keeps what the user was doing (an open
editor stays open) and reloads. A save that makes several edits in a row (a credential set, then the connection; a rename, then the group's settings) can fail part-way: the front end updates its editor from the reload (the set that was made is the one it holds, the group has its new name) so a retry does not repeat the first step, ignores a second Save while one is on its way, and only closes or selects when the user is still in that editor. No answer, or an exit that says nothing (the process died, was killed, the
answer was cut): it is not known whether the write happened; the front end treats it as a failure and
the reload shows which. One edit at a time per front end, in the order asked for (a second one reads the
file the first one left); the lock makes two front ends safe too. Only plain toggles (a favourite, a `ui`
value) are worth showing before the answer; the reload confirms or corrects them. ui/Store.qml (`run`) is
the reference.

| Op | Arguments | Answer (besides `ok`) |
| --- | --- | --- |
| `upsert` | `{connection}`: a full connection as the editor holds it (`id` empty: a new one) | `id` |
| `duplicate` | `{id}` | `id` of the copy |
| `trash` | `{ids, from?}` (`from`: `local` or a system) | `dropped`: ids pushed out of a full trash (clear their keyring passwords) |
| `restore` | `{id}` | |
| `purge` | `{id}`: out of the trash for good | |
| `purge-old` | `{}`: the trash entries past 30 days | `purged`: their ids (clear their keyring passwords) |
| `touch` | `{ids}`: stamped now ("keep them" against a deletion elsewhere) | |
| `touch-groups` | `{names}` | |
| `toggle-favourite` | `{id}` | |
| `set-not-this-computer` | `{id, on}` | |
| `upsert-credential` | `{credential: {id?, username?, domain?, savePassword?}}` | `id` |
| `remove-credential` | `{id}` | |
| `set-group` | `{name, credential?, settings?, applyToMembers?}` | |
| `create-group` | `{name}` | |
| `rename-group` | `{from, to}` | |
| `delete-group` | `{name}` | `count`: connections that left it |
| `move-to-group` | `{ids, name}` (`""`: no group) | `moved`: ids that moved; `only`: `{name, host, credential}` as they are now, when exactly one moved (what the window says about it) |
| `quick-connect` | `{spec: {protocol, host, port, username?, domain?, credential?, sshKey?}}` | `id` |
| `save-quick` | `{id, connection?}`: the quick connection kept as an ordinary one | `id` of the new connection |
| `forget-quick` | `{id}` | |
| `set-ui` | `{key, value}`: one entry of `ui` (at most 200 entries, a value of 64 KiB as JSON and 8 levels deep) | |

What is written must read: the new file goes through the reader's checks (`read connections`: nesting
64, shape, counts) before it replaces the old one, else `ok: false` and nothing is written (values nest two
or three levels deeper in the file than in the arguments). NaN, Infinity and numbers beyond a float are
refused on stdin. `scale` (a connection's, a group's setting) is `"auto"` or 100 to 500. A `version` that is
not a whole number is refused like a newer one. A `connections.json` that is a link to a file that is not
there is not written (a link to a file that is, is written through). Arguments must arrive and end within
10 s. Waiting for the lock is bounded (10 s) with backoff. A write killed midway leaves a
`.connections.json.*.tmp`, swept (older than a minute) by the next edit. Error texts are cut at 300
characters and the ids an answer lists (`dropped`, `purged`) are only well-formed ids, so an answer always
fits `ANSWER_LIMITS["store"]`. A failed fsync of the folder after the rename still answers `ok` (the data is
in place). `read resolved` leaves out an entry it cannot resolve; a file it cannot read at all answers
`{"error", "broken": true}` as `read connections` does.

A target that is not there (`duplicate`, `restore`, `save-quick` of an id that does not exist, a
`rename-group` of a group that is not there) answers `ok: false`. An op that changes nothing answers `ok`
and does not write: `create-group` of one that is there, `touch` and `touch-groups` that name nothing
here, `toggle-favourite` of an id that is not there, `set-not-this-computer` already so, `set-ui` with the
value it has, `forget-quick` and `purge` of what is not there, `move-to-group` of connections already
there, `purge-old` with nothing old.

Settled behaviour (0.12.0): `duplicate` drops the original's `aliases` and names a copy of a connection
without a name "<host> (copy)" ("Connection (copy)" without a host either); `rename-group` refuses a group
that is not there (one that only its connections name counts as there) and a name another group has
already, whatever its case; `quick-connect` compares ports as numbers (a hand-edited `"3389"` is 3389).
Kept: `move-to-group` sets a connection's credential as dragging it does, `remove-credential` does not
stamp `modified`, `purge-old` also prunes the tombstones older than 30 days, and credential sets keep
their order (a set saved under an id that is there twice replaces both, at the later one's place).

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
| ui/Store.qml | Done (0.12.0): it holds no copy of the defaults, the settings lists or the resolving, and writes nothing. Edits are `store <op>` (queued, one at a time), the view is `read resolved`. What stays is reading: lookups in what was read (`group`, `credential`, `groups`, `membersOf`, `credentialUsers`, `notThisComputer`), the limits check before an edit (`full`, `groupFull`) and `credentialAfterMove`, the editor's preview of the rule `store_credential_after_move` applies (tests/test_store.py checks they agree). | The backend is the only writer of connections.json. |
| ui/Sync.qml | When to sync (timers, the folder watch, retry), the confirmations of a round. | Most stays: it is small and only calls `sync`. The confirmation flow is written down here so a second front end does the same. |
| ui/Sessions.qml | Calls `list`/`stop`/`secret`; bell, notifications, the shell's directory. | Stays per front end (notifications and sound are the desktop's); nothing of the store. |
| ui/js/*.js | Formatting, contrast, limits: plain JavaScript, no Quickshell. | Shared as they are by any QML front end. |

A backend call costs about 65 ms (Python start-up), fine for an edit, too slow for anything per
keystroke or per frame.
