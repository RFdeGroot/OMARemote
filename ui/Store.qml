pragma Singleton

import QtQuick
import Quickshell
import Quickshell.Io
import "js/Limits.js" as Limits

// The saved connections, as this window shows them. It never writes connections.json: every edit
// is `omaremote-session store <op>` (JSON on stdin; the backend locks the file, applies the edit
// and writes it atomically), and what it shows comes from `omaremote-session read resolved`
// (connections with the defaults, their group and the credential set already applied).
//
// An edit, from click to screen:
//   Store.run(op, args, done)   queued; one runs at a time, in the order they were asked for
//   -> the answer {ok, ...}     ok: the edit is on disk. Not ok: nothing was written (the backend
//                               checks before it writes, and what is written reads back first);
//                               `failed(text)` says so, the window reloads, `done` is not called.
//                               No answer at all (the process died, was killed after 30 s, or
//                               printed nothing): it may or may not have written; the same, the
//                               reload shows which.
//   -> read resolved            once the queue is empty, not after every edit: the screen follows
//   -> done(answer)             called after that reload, so the new row is there to select.
// Only plain toggles (favourite, setUi) are shown at once (and confirmed by the reload). While
// edits are queued or running, a read the file watch asks for waits (its answer would be older
// than the edit): the reload after the last edit covers it.
// When each connection was last up (last-connected.json) is stamped by the supervisor; the backend
// merges it into what `read resolved` answers, so a change to that file only asks for a reload.
Singleton {
    id: root

    readonly property string configDir: (Quickshell.env("XDG_CONFIG_HOME") || (Quickshell.env("HOME") + "/.config")) + "/omaremote"
    readonly property string path: configDir + "/connections.json"
    // As Sessions.bin (Store is read before Sessions, and on its own in tests).
    readonly property string bin: Quickshell.env("OMAREMOTE_BIN") || (Quickshell.shellDir + "/../../bin/omaremote-session")

    // As saved: each connection holds only what differs from what it inherits.
    property var stored: []
    // Every connection as it will be used: defaults, then its group, then its own values.
    property var connections: []
    // Shared credential sets: [{id, username, domain, savePassword}]; passwords live in the keyring.
    property var credentials: []
    // Per group: {credential: set id or "", settings: {key: value}}.
    property var groupSettings: ({})
    // Window preferences: {pinned: the connections list docked beside session tabs, sync: {...}}.
    property var ui: ({})
    // Deleted connections, kept 30 days: [{connection, deleted: ms, from: "local" or a system}].
    property var trash: []
    // The trash as list rows: resolved like the rest, plus when (ms) and where it was deleted.
    property var trashedConnections: []
    // Quick connections: a host typed in the search field and connected to straight away. This
    // system's only (never synced or exported, not in the list), the newest ten, until saved.
    property var quickConnections: []
    // A new connection per group ("" for none) as the editor starts it (see blankIn).
    property var blanks: ({})
    property bool loaded: false
    // connections.json did not read as ours (a hand edit gone wrong, half a file): the backend
    // writes nothing until it reads again, or an edit would replace it with an empty list. A copy
    // is kept beside it as connections.json.broken.
    property bool broken: false
    // Whether connections.json.broken holds a copy of the file that was refused.
    property bool copied: false

    // An edit failed: the text to show (as Body shows any other).
    signal failed(string text)
    // An edit of what syncs went through (a sync round follows it).
    signal edited()
    // Ops whose result travels to the other systems: what Sync follows with a round (not
    // set-not-this-computer, this system's only, nor purge, quick, credential sets and ui).
    readonly property var syncedOps: ["upsert", "duplicate", "trash", "restore", "touch", "touch-groups",
        "toggle-favourite", "set-group", "create-group", "rename-group",
        "delete-group", "move-to-group", "save-quick"]

    readonly property var groups: {
        var seen = {}
        var out = []
        function add(g) {
            if (g && !seen[g]) {
                seen[g] = true
                out.push(g)
            }
        }
        for (var i = 0; i < stored.length; i++)
            add(stored[i].group)
        for (var name in groupSettings)
            add(name)
        return out.sort(function (a, b) { return a.localeCompare(b) })
    }

    function trashedGet(id) {
        for (var i = 0; i < trashedConnections.length; i++)
            if (trashedConnections[i].id === id)
                return trashedConnections[i]
        return null
    }

    function group(name) {
        var g = groupSettings[name || ""]
        return { credential: g && g.credential ? g.credential : "", settings: g && g.settings ? g.settings : {} }
    }

    function credential(id) {
        for (var i = 0; i < credentials.length; i++)
            if (credentials[i].id === id)
                return credentials[i]
        return null
    }

    function credentialLabel(cred) {
        if (!cred)
            return ""
        return cred.domain ? cred.domain + "\\" + cred.username : (cred.username || "(no user name)")
    }

    // A new connection in a group (or none) starts from the group's settings and credentials: the
    // backend's `blank` answer of `read resolved`. A group it does not know yet starts like none.
    function blankIn(groupName) {
        var name = groupName || ""
        var c = JSON.parse(JSON.stringify(blanks[name] || blanks[""] || {}))
        c.id = ""
        c.group = name
        return c
    }

    function get(id) {
        for (var i = 0; i < connections.length; i++)
            if (connections[i].id === id)
                return connections[i]
        for (var j = 0; j < quickConnections.length; j++)
            if (quickConnections[j].id === id)
                return quickConnections[j]
        return null
    }

    function storedGet(id) {
        for (var i = 0; i < stored.length; i++)
            if (stored[i].id === id)
                return stored[i]
        return null
    }

    // Why c (a connection as the editor holds it, saved or new) does not fit any more: more
    // connections, groups or credential sets than Limits.count (what the backend reads). "" if it fits.
    function full(c) {
        var isNew = !c.id || !storedGet(c.id)
        if (isNew && stored.length >= Limits.count.connections)
            return "OMARemote holds at most " + Limits.count.connections + " connections"
        return groupFull(c.group || "") || (c.credential === "new" ? credentialsFull() : "")
    }

    // Why a group of that name cannot be made any more ("" if it can, or is there).
    function groupFull(name) {
        if (name === "" || groups.indexOf(name) >= 0 || groupSettings[name] || groups.length < Limits.count.groups)
            return ""
        return "OMARemote holds at most " + Limits.count.groups + " groups"
    }

    function credentialsFull() {
        return credentials.length < Limits.count.credentials ? ""
            : "OMARemote holds at most " + Limits.count.credentials + " credential sets"
    }

    // "It is another computer": a Gliff connection taken for this one (Sessions.selfIds) is not,
    // e.g. a clone with the same ssh host keys. Counts while the connection still goes to the host
    // it was said for (host_port in the backend).
    function hostPort(c) {
        return String(c.host || "").trim().replace(/^\[|\]$/g, "").toLowerCase() + ":" + (parseInt(c.port) || 22)
    }
    function notThisComputer(c) {
        return !!c && typeof c.notThisComputer === "string" && c.notThisComputer !== "" && c.notThisComputer === hostPort(c)
    }

    // Connections and groups that use a set, directly or through their group.
    function credentialUsers(id) {
        var out = { connections: 0, groups: 0 }
        for (var i = 0; i < connections.length; i++)
            if (connections[i].secretKind === "credential" && connections[i].secretId === id)
                out.connections++
        for (var name in groupSettings)
            if (groupSettings[name].credential === id)
                out.groups++
        return out
    }

    // The credentials a connection uses after moving into a group (or "" for none), to preview it
    // in the editor: a desktop without its own user name follows the group's set; one that followed
    // the old group's set asks when connecting if the new group has none. SSH signs in with keys,
    // never with a set. The same rule as credential_after_move in the backend, which applies it to
    // a real move (tests/test_store.py checks they agree).
    function credentialAfterMove(c, name) {
        var mode = c.credential || "custom"
        if (c.protocol === "ssh" || c.protocol === "gliff")
            return mode
        var groupSet = group(name).credential
        if (groupSet && mode === "custom" && !c.username)
            return "inherit"
        if (!groupSet && mode === "inherit")
            return "custom"
        return mode
    }

    // A group of that name, other than `except`, whatever its case.
    function groupExists(name, except) {
        var want = name.trim().toLowerCase()
        return groups.some(function (g) { return g !== except && g.toLowerCase() === want })
    }

    function membersOf(name) {
        return stored.filter(function (c) { return c.group === name }).length
    }

    // ---------------------------------------------------------------- edits

    property var queue: []
    property var current: null
    // The callbacks of edits that went through, waiting for the reload that shows them.
    property var waiting: []
    // Counts the edits that finished: a read that started before one is older than the file.
    property int epoch: 0
    readonly property bool busy: current !== null || queue.length > 0

    // One edit: `omaremote-session store <op>` with args as JSON on stdin (never on the command
    // line: names). done(answer) after it went through and the window shows it (answer.id for the
    // ops that create one); failed(answer) if it did not (the `failed` signal said so already).
    function run(op, args, done, failed) {
        root.queue = root.queue.concat([{ op: op, args: args || {}, done: done || null, failed: failed || null }])
        next()
    }

    function next() {
        if (editor.running || root.queue.length === 0)
            return
        root.current = root.queue[0]
        root.queue = root.queue.slice(1)
        editor.command = [root.bin, "store", root.current.op]
        editor.stdinEnabled = true
        editor.running = true
    }

    // Plain toggles show at once; the reload after the edit confirms them (or puts them back).
    function toggleFavourite(id) {
        var flip = function (c) {
            if (c.id !== id)
                return c
            var copy = Object.assign({}, c)
            copy.favourite = !copy.favourite
            return copy
        }
        root.stored = stored.map(flip)
        root.connections = connections.map(flip)
        run("toggle-favourite", { id: id })
    }

    function setUi(key, value) {
        var copy = Object.assign({}, ui)
        copy[key] = value
        root.ui = copy
        run("set-ui", { key: key, value: value })
    }

    Process {
        id: editor
        stdout: StdioCollector { id: editOut; waitForEnd: true }
        onStarted: {
            write(JSON.stringify(root.current.args))
            stdinEnabled = false
        }
        onExited: function (exitCode) {
            var job = root.current
            var answer = null
            try {
                answer = JSON.parse(editOut.text)
            } catch (e) {
            }
            if (!answer || typeof answer !== "object")
                answer = { ok: false, error: "no answer from omaremote-session store" + (deadline.hit ? ": stopped after 30 s" : "") }
            root.current = null
            root.epoch++
            if (answer.ok === true && exitCode === 0) {
                if (root.syncedOps.indexOf(job.op) >= 0)
                    root.edited()
                if (job.done)
                    root.waiting = root.waiting.concat([function () { job.done(answer) }])
            } else {
                console.warn("store " + job.op + " failed: " + answer.error)
                root.failed(answer.error || "the change was not saved")
                if (job.failed)
                    job.failed(answer)
            }
            if (root.queue.length > 0)
                Qt.callLater(root.next)
            else
                root.read()
        }
    }

    // omaremote-session bounds everything it waits for (10 s each); this is for a process that is
    // stuck anyway.
    Timer {
        id: deadline
        property bool hit: false
        interval: 30000
        running: editor.running
        onRunningChanged: if (running) hit = false
        onTriggered: {
            hit = true
            editor.running = false
        }
    }

    // ---------------------------------------------------------------- reading

    // What `omaremote-session read resolved` answered: {exists, data, connections, trash, quick,
    // blank}; data is the file as stored, read bounded there (an ordinary file, 6 MiB, 64 KiB an entry, nesting, the
    // counts in Limits.count), never whole here.
    function parse(text) {
        var answer = null
        try {
            answer = JSON.parse(text)
        } catch (e) {
        }
        if (!answer || typeof answer !== "object" || (!answer.error && (!answer.data || typeof answer.data !== "object")))
            answer = { error: "no answer from omaremote-session read", broken: false }
        if (answer.error) {
            console.warn("connections.json not read, leaving it untouched: " + answer.error)
            // Read and refused: kept as it is (a change brings the next read), a copy beside it
            // (`read` writes it from what it read). Unreadable, or no answer (omaremote-session
            // mid-upgrade): tried again a few times.
            root.copied = answer.copied === true
            if (!answer.broken && retry.step < retry.delays.length) {
                retry.interval = retry.delays[retry.step++] * 1000
                retry.restart()
            }
            root.broken = true
            root.loaded = true
            return
        }
        retry.step = 0
        root.copied = false
        try {
            var data = answer.data
            // The backend refuses more already; never laid out here either.
            var counts = { connections: data.connections, credentials: data.credentials, trash: data.trash }
            for (var key in counts)
                if (counts[key] && !(Array.isArray(counts[key]) && counts[key].length <= Limits.count[key]))
                    throw new Error(key + ": not a list of at most " + Limits.count[key])
            var rows = function (list) { return Array.isArray(list) ? list.filter(function (c) { return c && c.id }) : [] }
            root.stored = rows(data.connections)
            root.credentials = rows(data.credentials)
            root.groupSettings = data.groups || {}
            root.ui = data.ui || {}
            root.trash = (data.trash || []).filter(function (t) { return t && t.connection && t.connection.id })
            root.connections = rows(answer.connections)
            root.trashedConnections = rows(answer.trash)
            root.quickConnections = rows(answer.quick)
            root.blanks = answer.blank || {}
            root.broken = false
        } catch (e) {
            // What the backend took but this window cannot: kept as it is, never written over.
            console.warn("connections.json is not what this window reads, leaving it untouched: " + e)
            root.broken = true
        }
        root.loaded = true
    }

    Timer {
        id: retry
        readonly property var delays: [1, 2, 5, 10]
        property int step: 0
        onTriggered: root.read()
    }

    // The file is read through `omaremote-session read resolved`, which reads it bounded (an
    // ordinary file only, a size and count limit): a FileView reads a file whole, whatever its size.
    // The FileViews only watch.
    function read() {
        if (root.busy)
            return // the reload after the last edit reads it
        if (reader.running)
            reader.again = true
        else {
            reader.startedAt = root.epoch
            reader.running = true
        }
    }

    Process {
        id: reader
        command: [root.bin, "read", "resolved"]
        property bool again: false
        property int startedAt: 0
        stdout: StdioCollector { id: readOut; waitForEnd: true }
        onExited: {
            // Changed again while it read, or an edit finished since: what it read may be older than
            // the file. Once more (after the edits, if some are running).
            if (again || root.epoch !== startedAt || root.busy) {
                again = false
                if (!root.busy) {
                    startedAt = root.epoch
                    running = true
                }
                return
            }
            root.parse(readOut.text)
            // The window shows the file now: what waited for the edits to show can go on.
            var calls = root.waiting
            root.waiting = []
            for (var i = 0; i < calls.length; i++)
                calls[i]()
        }
    }

    Component.onCompleted: read()

    FileView {
        path: root.configDir + "/last-connected.json"
        preload: false
        watchChanges: true
        printErrors: false
        onFileChanged: root.read()
    }

    FileView {
        path: root.path
        preload: false
        watchChanges: true
        printErrors: false
        onFileChanged: root.read()
    }
}
