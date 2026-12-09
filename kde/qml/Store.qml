pragma Singleton

import QtQuick
import DeskHatch
import "js/Limits.js" as Limits

// The saved connections, as the window shows them. It never writes connections.json: every edit is
// `omaremote-session store <op>` (JSON on stdin), what is shown is `read resolved`. As ui/Store.qml:
//   Store.run(op, args, done)  queued, one at a time
//   -> ok: reload once the queue is empty, then done(answer) (the new row is there to select)
//   -> not ok / no answer: failed(text), and a reload shows what is really on disk.
// A reload the file watch asks for while edits are queued waits: its answer would be older.
QtObject {
    id: root

    // Resolved connections (defaults, group and credential set applied), sorted by group then name.
    property var connections: []
    // The connections as they are on disk (own values only), for what an editor must put back.
    property var stored: []
    property var trash: []
    property var quick: []
    // A new connection per group ("" for none) as the editor starts it (see blankIn).
    property var blanks: ({})
    property var credentials: []
    property var ui: ({})
    property var groups: []
    // Group name -> {credential, settings}: what makes a group "configured".
    property var groupSettings: ({})
    property bool loaded: false
    // connections.json did not read as ours: the backend writes nothing until it reads again.
    property bool broken: false

    // An edit failed: the text to show.
    signal failed(string text)
    // An edit that travels to the other systems went through: Sync follows it with a round.
    signal edited()
    // Ops whose result is synced (not purge, quick, credential sets, ui, set-not-this-computer).
    readonly property var syncedOps: ["upsert", "duplicate", "trash", "restore", "touch", "touch-groups",
        "toggle-favourite", "set-group", "create-group", "rename-group",
        "delete-group", "move-to-group", "save-quick"]

    property string configDir: ""
    property var queue: []
    property bool running: false
    property var waiting: []
    // Counts the edits that finished: a read that started before one is older than the file.
    property int epoch: 0
    readonly property bool busy: running || queue.length > 0

    function get(id) {
        for (let i = 0; i < connections.length; i++)
            if (connections[i].id === id)
                return connections[i]
        for (let j = 0; j < quick.length; j++)
            if (quick[j].id === id)
                return quick[j]
        return null
    }

    // A trashed connection (resolved, with trashedAt in ms and trashedFrom).
    function trashedGet(id) {
        for (let i = 0; i < trash.length; i++)
            if (trash[i].id === id)
                return trash[i]
        return null
    }

    // Whatever the window can select: a saved, quick or trashed connection.
    function entry(id) {
        return get(id) || trashedGet(id)
    }

    // Favourites first, then by name: the list's order, and the docked list's.
    function byName(a, b) {
        if (!!a.favourite !== !!b.favourite)
            return a.favourite ? -1 : 1
        return String(a.name || a.host || "").localeCompare(String(b.name || b.host || ""))
    }

    function storedGet(id) {
        for (let i = 0; i < stored.length; i++)
            if (stored[i].id === id)
                return stored[i]
        return null
    }

    // A group's credential set and settings ("" and {} for none).
    function group(name) {
        const g = groupSettings[name || ""]
        return { credential: g && g.credential ? g.credential : "", settings: g && g.settings ? g.settings : {} }
    }

    // A group of that name, other than `except`, whatever its case.
    function groupExists(name, except) {
        const want = name.trim().toLowerCase()
        return groups.some(function (g) { return g !== except && g.toLowerCase() === want })
    }

    function membersOf(name) {
        return connections.filter(function (c) { return c.group === name }).length
    }

    // Connections and groups that use a set, directly or through their group.
    function credentialUsers(id) {
        const out = { connections: 0, groups: 0 }
        for (let i = 0; i < connections.length; i++)
            if (connections[i].secretKind === "credential" && connections[i].secretId === id)
                out.connections++
        for (const name in groupSettings)
            if (groupSettings[name].credential === id)
                out.groups++
        return out
    }

    // Why a group of that name cannot be made (the backend reads no file with more): "" if it can,
    // or if it is there already.
    function groupFull(name) {
        if (name === "" || groups.indexOf(name) >= 0 || groupSettings[name] || groups.length < Limits.count.groups)
            return ""
        return qsTr("DeskHatch holds at most %1 groups").arg(Limits.count.groups)
    }

    function credentialsFull() {
        return credentials.length < Limits.count.credentials ? ""
            : qsTr("DeskHatch holds at most %1 credential sets").arg(Limits.count.credentials)
    }

    // Why c (a connection as an editor holds it) does not fit any more: "" if it fits.
    function full(c) {
        const isNew = !c.id || !storedGet(c.id)
        if (isNew && stored.length >= Limits.count.connections)
            return qsTr("DeskHatch holds at most %1 connections").arg(Limits.count.connections)
        return groupFull(c.group || "") || (c.credential === "new" ? credentialsFull() : "")
    }

    // The credential a connection uses after moving into a group (or "" for none), to preview it
    // in the editor: the same rule as credential_after_move in the backend, which applies it to a
    // real move.
    function credentialAfterMove(c, name) {
        const mode = c.credential || "custom"
        if (c.protocol === "ssh" || c.protocol === "gliff")
            return mode
        const groupSet = group(name).credential
        if (groupSet && mode === "custom" && !c.username)
            return "inherit"
        if (!groupSet && mode === "inherit")
            return "custom"
        return mode
    }

    function credentialLabel(cred) {
        if (!cred)
            return ""
        return cred.domain ? cred.domain + "\\" + cred.username : (cred.username || qsTr("(no user name)"))
    }

    function credential(id) {
        for (let i = 0; i < credentials.length; i++)
            if (credentials[i].id === id)
                return credentials[i]
        return null
    }

    // A new connection in a group (or none) starts from the group's settings: the backend's `blank`.
    function blankIn(groupName) {
        const name = groupName || ""
        const c = JSON.parse(JSON.stringify(blanks[name] || blanks[""] || {}))
        c.id = ""
        c.group = name
        return c
    }

    // done(answer) once it went through and the window shows it; failed(text) when it did not
    // (the `failed` signal says so too).
    function run(op, args, done, failedCb) {
        root.queue = root.queue.concat([{ op: op, args: args || {}, done: done || null, failedCb: failedCb || null }])
        next()
    }

    function next() {
        if (root.running || root.queue.length === 0)
            return
        const job = root.queue[0]
        root.queue = root.queue.slice(1)
        root.running = true
        Backend.call(["store", job.op], job.args, function (answer, text, code) {
            if (!answer || typeof answer !== "object")
                answer = { ok: false, error: "no answer from omaremote-session store" + (code < 0 ? " (stopped)" : "") }
            root.running = false
            root.epoch++
            if (answer.ok === true && code === 0) {
                if (root.syncedOps.indexOf(job.op) >= 0)
                    root.edited()
                if (job.done)
                    root.waiting = root.waiting.concat([function () { job.done(answer) }])
            } else {
                console.warn("store " + job.op + " failed: " + answer.error)
                const why = answer.error || "the change was not saved"
                root.failed(why)
                if (job.failedCb)
                    job.failedCb(why)
            }
            if (root.queue.length > 0)
                Qt.callLater(root.next)
            else
                root.read()
        })
    }

    // Deleting a group keeps its connections (in no group); done(count) with how many left it.
    function deleteGroup(name, done) {
        run("delete-group", { name: name }, function (answer) { if (done) done(answer.count || 0) })
    }

    // Deleting a credential set: the connections that used it ask when connecting, and its
    // password leaves the keyring.
    function deleteCredential(id, done) {
        run("remove-credential", { id: id }, function () {
            Secrets.clear("credential", id)
            if (done)
                done()
        })
    }

    // Plain toggles show at once; the reload confirms them.
    function toggleFavourite(id) {
        root.connections = connections.map(function (c) {
            if (c.id !== id)
                return c
            const copy = Object.assign({}, c)
            copy.favourite = !copy.favourite
            return copy
        })
        run("toggle-favourite", { id: id })
    }

    // Like toggleFavourite: shown at once, the reload confirms it.
    function setUi(key, value) {
        const copy = Object.assign({}, ui)
        copy[key] = value
        root.ui = copy
        run("set-ui", { key: key, value: value })
    }

    function parse(answer) {
        if (!answer || typeof answer !== "object" || (!answer.error && (!answer.data || typeof answer.data !== "object"))) {
            console.warn("connections.json not read: no answer from omaremote-session read")
            root.broken = true
            root.loaded = true
            retry.restart()
            return
        }
        if (answer.error) {
            console.warn("connections.json not read, leaving it untouched: " + answer.error)
            root.broken = true
            root.loaded = true
            if (!answer.broken)
                retry.restart()
            return
        }
        const rows = function (list) { return Array.isArray(list) ? list.filter(function (c) { return c && c.id }) : [] }
        const list = rows(answer.connections)
        list.sort(function (a, b) {
            return String(a.group || "").localeCompare(String(b.group || "")) || String(a.name || "").localeCompare(String(b.name || ""))
        })
        const seen = {}
        const names = []
        const add = function (g) {
            if (g && !seen[g]) {
                seen[g] = true
                names.push(g)
            }
        }
        list.forEach(function (c) { add(c.group) })
        for (const g in (answer.data.groups || {}))
            add(g)
        root.connections = list
        root.stored = rows(answer.data.connections)
        root.trash = rows(answer.trash)
        root.quick = rows(answer.quick)
        root.blanks = answer.blank || {}
        root.credentials = rows(answer.data.credentials)
        root.ui = answer.data.ui || {}
        root.groupSettings = answer.data.groups || {}
        root.groups = names.sort(function (a, b) { return a.localeCompare(b) })
        root.broken = false
        root.loaded = true
    }

    property bool reading: false
    property bool again: false
    property int startedAt: 0

    function read() {
        if (root.busy)
            return // the reload after the last edit reads it
        if (root.reading) {
            root.again = true
            return
        }
        root.reading = true
        root.startedAt = root.epoch
        Backend.call(["read", "resolved"], undefined, function (answer) {
            root.reading = false
            // Changed while it read, or an edit finished since: what it read may be older than the file.
            if (root.again || root.epoch !== root.startedAt || root.busy) {
                root.again = false
                if (!root.busy)
                    root.read()
                return
            }
            root.parse(answer)
            const calls = root.waiting
            root.waiting = []
            for (let i = 0; i < calls.length; i++)
                calls[i]()
        })
    }

    property Timer retry: Timer {
        interval: 3000
        onTriggered: root.read()
    }

    property FileWatch watchConnections: FileWatch { onChanged: root.read() }
    // When each connection was last up: the backend merges it into `read resolved`.
    property FileWatch watchLast: FileWatch { onChanged: root.read() }

    Component.onCompleted: {
        Backend.call(["paths"], undefined, function (answer) {
            if (answer && answer.connections) {
                root.configDir = answer.connections.replace(/\/[^\/]*$/, "")
                root.watchConnections.path = answer.connections
                root.watchLast.path = root.configDir + "/last-connected.json"
            }
            root.read()
        })
    }
}
