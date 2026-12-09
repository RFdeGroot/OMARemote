pragma Singleton

import QtQuick
import DeskHatch

// Keeping systems in step through a folder something else syncs (Nextcloud, Syncthing, ...): the folder
// half of ui/Sync.qml in the Omarchy front end, and the same settings (Store.ui.sync, one file for both).
// bin/omaremote-session does the merging and writes the result into connections.json itself (under the
// store's lock, with every other edit); this prints the report and reloads. Who signs in (user names,
// credential sets, passwords, extra arguments) never leaves this system.
QtObject {
    id: root

    // Store.ui.sync: {folder, system, interval (minutes, 0 off), watch}.
    readonly property var settings: Store.ui.sync || ({})
    readonly property string folder: (settings.folder || "").trim()
    readonly property int interval: settings.interval !== undefined ? settings.interval : 5
    readonly property bool enabled: folder !== ""
    // "Sync when a file arrives": look at the folder every 30 s (off unless switched on).
    readonly property bool watch: settings.watch === true
    // This system's name as the backend would pick it; the file in the folder is <system>.omaremote.json.
    property string systemName: ""
    readonly property string ownFile: (settings.system || systemName) + ".omaremote.json"

    property bool busy: false
    // Set while an editor is open: a merge never lands under someone's typing.
    property bool paused: false
    // ms since the epoch of the last round that ran, 0 for none yet.
    property double lastSync: 0
    property var lastReport: null
    property string lastError: ""
    // A file that would trash many connections at once: {system, ids, names}, until the user says.
    property var pending: null
    // Synced changes to where connections that sign in here point (host, port, gateway, KDC):
    // [{system, id, name, from, to}], held back until the user accepts or keeps their own.
    property var pendingAddress: []

    // text, isError: what the window says once (a summary, or why a round failed).
    signal notice(string text, bool isError)

    function set(key, value) {
        const next = Object.assign({}, settings)
        if (value === "" || value === undefined)
            delete next[key]
        else
            next[key] = value
        Store.setUi("sync", next)
    }

    function summary(report) {
        const parts = []
        if (report.added.length) parts.push(qsTr("%1 added").arg(report.added.length))
        if (report.updated.length) parts.push(qsTr("%1 updated").arg(report.updated.length))
        if (report.restored.length) parts.push(qsTr("%1 restored").arg(report.restored.length))
        if (report.trashed.length) parts.push(qsTr("%1 moved to Recently Deleted").arg(report.trashed.length))
        return parts.join(", ")
    }

    // ---------------------------------------------------------------- one round

    // What the user allowed for the next round: system names, and connection ids or group:<name>.
    property var allow: []
    property var allowAddress: []

    function syncNow(allowDeletionsFrom, allowAddressFor) {
        if (!enabled || !Store.loaded || Store.broken)
            return
        if (root.busy || paused || Store.busy) {
            again.restart()
            return
        }
        root.allow = allowDeletionsFrom || []
        root.allowAddress = allowAddressFor || root.allowAddress
        root.busy = true
        // Names go in the environment, as JSON lists, never on the command line.
        Backend.call(["sync"], undefined, root.finished,
                     { OMAREMOTE_ALLOW_DELETIONS: JSON.stringify(root.allow),
                       OMAREMOTE_ALLOW_ADDRESS: JSON.stringify(root.allowAddress) })
    }

    function finished(result, text, code) {
        root.busy = false
        if (!result || typeof result !== "object") {
            root.lastError = code < 0 ? qsTr("Sync took too long and was stopped") : qsTr("Sync gave no answer")
            root.notice(root.lastError, true)
            return
        }
        if (result.error) {
            root.lastError = String(result.error)
            root.notice(qsTr("Sync: %1").arg(root.lastError), true)
            return
        }
        root.lastError = ""
        root.allow = []
        root.allowAddress = []
        root.systemName = result.system || root.systemName
        Store.read() // the merge is in connections.json already
        const gone = result.purged || []
        for (let i = 0; i < gone.length; i++)
            root.clearPasswords(gone[i])
        const report = result.report || {}
        for (const key of ["added", "updated", "restored", "trashed", "errors", "pendingDeletions"])
            if (!Array.isArray(report[key]))
                report[key] = []
        root.lastReport = report
        root.lastSync = Date.now()
        if (report.pendingDeletions.length > 0)
            root.pending = report.pendingDeletions[0]
        if (Array.isArray(report.pendingAddress) && report.pendingAddress.length > 0)
            root.pendingAddress = report.pendingAddress
        const said = root.summary(report)
        if (said)
            root.notice(qsTr("Synced: %1").arg(said), false)
        if (report.errors.length > 0)
            root.notice(qsTr("Sync: %1").arg(report.errors[0]), true)
    }

    // A connection that is gone for good takes its keyring passwords along.
    function clearPasswords(id) {
        Secrets.clear("connection", id)
        Secrets.clear("gateway", id)
    }

    // The user's answer to changed addresses: accept them, or keep what is here (stamped newer, so
    // it goes back to the other systems).
    function confirmAddress(accept) {
        const p = pendingAddress
        root.pendingAddress = []
        if (p.length === 0)
            return
        const ids = p.map(x => x.id)
        if (accept) {
            syncNow(root.allow, ids)
        } else {
            Store.run("touch", { ids: ids.filter(i => i.indexOf("group:") !== 0) })
            Store.run("touch-groups", { names: ids.filter(i => i.indexOf("group:") === 0).map(i => i.slice(6)) },
                      function () { root.notice(qsTr("Kept the addresses here; they go back to %1").arg(p[0].system), false) })
        }
    }

    // The user's answer to a mass deletion.
    function confirmPending(trashThem) {
        const p = pending
        root.pending = null
        if (!p)
            return
        if (trashThem) {
            syncNow([p.system])
        } else {
            // Newer than the deletion: they sync back to the other system.
            Store.run("touch", { ids: p.ids }, function () {
                root.notice(qsTr("Kept %1 connections; they go back to %2").arg(p.ids.length).arg(p.system), false)
            })
        }
    }

    // The question was closed without an answer: the next round asks again.
    function dismiss() {
        root.pending = null
        root.pendingAddress = []
    }

    // ---------------------------------------------------------------- when to sync

    // After an edit here, and again whenever a round was skipped or outdated.
    property Timer again: Timer { interval: 3000; onTriggered: root.syncNow(root.allow, root.allowAddress) }

    property Timer every: Timer {
        interval: Math.max(1, root.interval) * 60000
        repeat: true
        running: root.enabled && root.interval > 0
        onTriggered: root.syncNow()
    }

    property Connections edits: Connections {
        target: Store
        function onEdited() { if (root.enabled) root.again.restart() }
        function onLoadedChanged() { root.start() }
        // The first read failed (or the file was unreadable for a while) and now reads: what start()
        // does at load was skipped, so it is done now.
        function onBrokenChanged() { if (!Store.broken) root.start() }
    }
    onPausedChanged: if (!paused && enabled) again.restart()

    property bool started: false

    function start() {
        if (!Store.loaded || Store.broken || started)
            return
        started = true
        // The trash empties itself after 30 days, sync or not.
        Store.run("purge-old", {}, function (answer) {
            const old = answer.purged || []
            for (let i = 0; i < old.length; i++)
                root.clearPasswords(old[i])
        })
        if (enabled)
            syncNow()
    }

    // A new or changed folder syncs straight away.
    onFolderChanged: if (enabled) again.restart()

    // Another system's file arriving (Nextcloud delivering it) syncs within seconds, not at the next
    // interval; the interval stays as the fallback. Our own file's writes are not news. The folder
    // is polled, not watched: a Flatpak sees it through the document portal, where inotify is blind.
    property FolderPoll poll: FolderPoll {
        folder: root.folder
        ignore: root.ownFile
        interval: 30000
        active: root.enabled && root.watch && Store.loaded
        onChanged: root.arrived.restart()
    }
    // A burst of writes (a client syncing several files) becomes one round.
    property Timer arrived: Timer { interval: 2000; onTriggered: root.syncNow() }

    Component.onCompleted: {
        Backend.call(["system-name"], undefined, function (answer, text) {
            root.systemName = String(text || "").trim()
        })
        start()
    }
}
