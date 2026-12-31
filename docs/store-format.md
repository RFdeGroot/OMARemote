# Store and sync file formats

What OMARemote keeps on disk, and what other systems read from a sync folder or an export. Any build
of OMARemote, or any other front end on the same backend, must read and write these the same way, so
two systems stay in step through one sync folder. `bin/omaremote-session` is the reference: where this
document and the code differ, the code wins, and this document gets fixed.

Sizes and counts are bounded everywhere: see [limits.md](limits.md) (`LIMITS`, `STORE_MAX_*`,
`SYNC_MAX_*`).

## connections.json (this system's store)

`$XDG_CONFIG_HOME/omaremote/connections.json` (else `~/.config/omaremote/`), mode 0600, folder 0700.
Read through `omaremote-session read connections` (bounded; never read whole by a front end).

```json
{
  "version": 3,
  "ui": {},
  "credentials": [],
  "groups": {},
  "connections": [],
  "trash": [],
  "deleted": {},
  "deletedGroups": {},
  "quick": []
}
```

| Key | What |
| --- | --- |
| `version` | 3. Older files are read as they are (missing keys are empty). |
| `ui` | Window and app preferences, an object of objects: `pinned`, `sync` (`folder`, `system`, `watch`, ...), and others. Keys a build does not know are kept as they are. |
| `credentials` | Shared credential sets: `[{id, username, domain, savePassword}]`. Passwords are never here: they live in the keyring (Secret Service), under the set's id. |
| `groups` | `{name: {credential: set id or "", settings: {key: value}, modified: ms}}`. `settings` holds only keys of `SETTING_KEYS`. |
| `connections` | The saved connections (below), each holding only what differs from what it inherits. |
| `trash` | Deleted connections, kept 30 days: `[{connection, deleted: ms, from: "local" or a system name}]`. |
| `deleted` | `{connection id: ms}`: when each connection was deleted; how a deletion reaches other systems. |
| `deletedGroups` | `{group name: ms}`: the same for groups (deleted, or renamed away). |
| `quick` | Quick connections (a host typed and connected to straight away): this system's only, never synced or exported, the newest kept. |

### A connection

```json
{ "id": "c-1a2b3c", "name": "Office DC", "protocol": "rdp", "host": "dc01.acme.lan", "port": 3389,
  "group": "Office", "credential": "custom", "modified": 1765000000000 }
```

- `id`: a string, unique in this store. `aliases`: the ids other systems know the same server by
  (sync matches a server by protocol, host and port, see `connection_key`).
- `protocol`: `rdp`, `vnc`, `ssh` or `gliff`. `port` empty or missing: the protocol's own
  (`DEFAULT_PORTS`).
- `modified`: ms of the last edit of what syncs. Per connection and per group the newest change wins.
- Every other key and its default: `DEFAULTS` in bin/omaremote-session. A value's type must match its
  default's (`odd_types`); `scale` is `"auto"` or a number.
- Keys a build does not know are kept, saved and synced unchanged. A front end must never drop them.

**Resolving** (what a session uses): `DEFAULTS`, then the group's `settings` (only `SETTING_KEYS`),
then the connection's own keys. The credential: `credential` is `custom` (the connection's own
`username`/`domain`/`savePassword`, password under the connection's id), `inherit` (the group's set)
or a set's id. `resolve` in bin/omaremote-session is the only implementation: a front end asks for
resolved connections (`read resolved`, [backend-contract.md](backend-contract.md)) and does not resolve
anything itself.

**Saving** (normalising): a connection keeps only keys that differ from what it inherits from its
group; with a credential set it keeps no `username`, `domain` or `savePassword`; the resolved-only keys
`credentialSource`, `secretKind` and `secretId` are never saved.

### Local keys

Never exported or synced, and an incoming file can never set them: `LOCAL_KEYS` (connections) and
`GROUP_LOCAL_SETTINGS` (group settings) in bin/omaremote-session. They hold who signs in and how
(user names, domains, credential sets, keys, extra arguments) and the security switches
(`ignoreCert`, `security`, `unlockAfter`, `clipboardPasswords`, `clipboardFiles`): a file from another system must never
be able to turn off a server check or send this system's credentials somewhere new.

## Sync folder and export files

A sync folder holds one file per system: `<system>.omaremote.json`, written whole and renamed into
place (`write_json_atomic`). `<system>` is `ui.sync.system`, else the host name, cut to
`[A-Za-z0-9._-]` (`system_name`). A manual export has the same shape.

```json
{
  "format": "omaremote-sync",
  "version": 1,
  "system": "laptop",
  "written": 1765000000000,
  "connections": [],
  "groups": {},
  "deleted": {},
  "deletedGroups": {}
}
```

| Key | What |
| --- | --- |
| `format` | `omaremote-sync` (a sync folder file) or `omaremote-export` (a file exported by hand). Anything else is not read. |
| `version` | 1. A file with a higher version is not read ("written by a newer OMARemote"). |
| `system` | The writer's system name. |
| `written` | ms. |
| `connections` | The store's connections without their local keys (`portable_connection`). |
| `groups` | `{name: {settings, modified}}`, settings without the group-local ones (`portable_group`). |
| `deleted`, `deletedGroups` | As in the store. Always empty in an export: importing never deletes. |

### Merging (`merge`)

- A connection is matched by id or alias, else by protocol + host + port; it keeps its own id and gains
  the other's as an alias.
- Per connection and group, the newer `modified` wins; the winner's local keys stay this system's own.
- A change dated more than a day ahead is not taken in (`SYNC_SKEW_MS`).
- A deletion newer than the connection moves it to the trash (`from`: the system). Many deletions
  from one system at once wait for the user (then allowed through `OMAREMOTE_ALLOW_DELETIONS`, see backend-contract.md).
- A changed address (`ADDRESS_KEYS`: host, port, gateway, kdc) on a connection that signs in here with
  a saved password or a credential set waits for the user (then `OMAREMOTE_ALLOW_ADDRESS`). So does a change that
  switches on sharing (`SHARING_KEYS`: home folder, microphone, clipboard).
- Files over the size and count limits are refused whole.

### Rules for any build

- Keep unknown keys in connections, groups' settings and `ui`. A key one build adds must survive a
  round trip through another.
- Settings that only make sense on one desktop go under their own keys (in `ui`, or a clearly named
  connection key) and are never removed by another build.
- Raise `version` only for a change older builds would misread; a build refuses a version it does not
  know rather than guessing.
- Passwords never go into any of these files.

## Known gaps

- (Closed in 0.12.0: the window used to write connections.json itself with a fixed list of top-level
  keys, dropping any other. Every writer is the backend now, and it keeps them.)
