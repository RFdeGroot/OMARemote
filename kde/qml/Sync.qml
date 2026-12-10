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

    // What the user allowed, until the next round takes it (one round: it is gone at its start, and
    // what a round sends is cleared when that round ends, however it ends): system names, and
    // connection ids or group:<name>. A round that is put off (busy, paused) keeps it for the later one.
    property var pendingAllow: []
    property var pendingAllowAddress: []
    // What the running round was given.
    property var allow: []
    property var allowAddress: []

    // The user's answer to a question: a round that carries it, soon as it can start.
    function syncAllowing(deletionsFrom, addressFor) {
        root.pendingAllow = root.pendingAllow.concat(deletionsFrom || [])
        root.pendingAllowAddress = root.pendingAllowAddress.concat(addressFor || [])
        syncNow()
    }

    function syncNow() {
        if (!enabled || !Store.loaded || Store.broken)
            return
        if (root.busy || paused || Store.busy) {
            again.restart()
            return
        }
        root.allow = root.pendingAllow
        root.allowAddress = root.pendingAllowAddress
        root.pendingAllow = []
        root.pendingAllowAddress = []
        root.busy = true
        // Names go in the environment, as JSON lists, never on the command line.
        Backend.call(["sync"], undefined, root.finished,
                     { OMAREMOTE_ALLOW_DELETIONS: JSON.stringify(root.allow),
                       OMAREMOTE_ALLOW_ADDRESS: JSON.stringify(root.allowAddress) })
    }

    function finished(result, text, code) {
        root.busy = false
        root.allow = []
        root.allowAddress = []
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
            syncAllowing([], ids)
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
            syncAllowing([p.system], [])
        } else {
            // Newer than the deletion: they sync back to the other system.
            Store.run("touch", { ids: p.ids }, function () {
                root.notice(qsTr("Kept %1 connections; they go back to %2").arg(p.ids.length).arg(p.system), false)
            })
        }
    }

    // A question closed without an answer: the next round asks again. Each its own, so closing one
    // leaves the other waiting.
    function dismissDeletion() {
        root.pending = null
    }
    function dismissAddress() {
        root.pendingAddress = []
    }

    // ---------------------------------------------------------------- the desktop's file chooser

    // The file chooser could not open: Settings then shows a path field for export and import.
    property bool noChooser: false
    property bool choosing: false
    readonly property string lastPath: Store.ui.exportPath || "~/omaremote-connections.json"

    // Through xdg-desktop-portal, whichever chooser the desktop set. mode: save, import or 1remote
    // (bin/omaremote-session pick); done(path, paths) when a file was chosen.
    function browse(mode, title, name, done) {
        if (choosing)
            return
        choosing = true
        const args = ["pick", mode, "--title", title, "--current", lastPath].concat(name ? ["--name", name] : [])
        Backend.call(args, undefined, function (answer) {
            root.choosing = false
            if (!answer || answer.error) {
                root.noChooser = true
                root.notice(qsTr("No file chooser available: type the path in the field"), true)
                return
            }
            if (answer.path)
                done(answer.path, answer.paths || [answer.path])
        }, undefined, { deadline: 0 }) // the chooser stays open as long as the user takes
    }

    // ---------------------------------------------------------------- by hand

    // What happened last, for Settings (this system's own, in Store.ui): lastExport {file, connections, at},
    // lastImport {what, added, updated, at}; at in seconds.
    function remember(key, value) {
        value.at = Math.floor(Date.now() / 1000)
        Store.setUi(key, value)
    }

    property bool transferring: false

    // Export… : the chooser, or the typed path when there is no chooser.
    function exportVia(typed) {
        if (noChooser && typed.trim() !== "")
            exportTo(typed.trim())
        else
            browse("save", qsTr("Export OMARemote connections"), "omaremote-connections.json", path => root.exportTo(path))
    }

    function exportTo(path) {
        if (!path.trim() || transferring)
            return
        Store.setUi("exportPath", path)
        transferring = true
        Backend.call(["export", path.trim()], undefined, function (answer) {
            root.transferring = false
            if (!answer || answer.error || answer.file === undefined) {
                root.notice(qsTr("Export failed: check the path"), true)
                return
            }
            root.remember("lastExport", { file: answer.file, connections: answer.connections })
            root.notice(qsTr("Exported %1 connections to %2").arg(answer.connections).arg(answer.file), false)
        })
    }

    // Import… : OMARemote's own export (or a sync folder's file) merges in; anything else
    // (.rdp files) goes through the preview like Remmina does.
    function importVia(typed) {
        if (noChooser && typed.trim() !== "")
            importChosen([typed.trim()])
        else
            browse("import", qsTr("Import connections"), "", (path, paths) => root.importChosen(paths))
    }

    function importChosen(paths) {
        const foreign = paths.filter(p => !/\.json$/i.test(p))
        // A foreign file's path (an .rdp, a 1Remote .db) is not kept: it would go on the command line
        // as `--current`. Its folder is enough for the chooser to open there.
        Store.setUi("exportPath", foreign.length > 0 ? (paths[0].replace(/\/[^\/]*$/, "") || "/") : paths[0])
        if (foreign.length > 0) {
            scanForeign(foreign, foreign.length === 1 ? foreign[0].replace(/^.*\//, "") : qsTr("%1 files").arg(foreign.length))
            if (foreign.length < paths.length)
                notice(qsTr("OMARemote's own files import on their own: pick them separately"), true)
            return
        }
        importFrom(paths[0])
    }

    function importFrom(path) {
        if (!path.trim() || transferring)
            return
        const what = path.trim().replace(/^.*\//, "")
        transferring = true
        Backend.call(["import", path.trim()], undefined, function (answer) {
            root.transferring = false
            if (!answer || answer.error || !answer.report) {
                root.notice(answer && answer.error ? qsTr("Import failed: %1").arg(answer.error)
                                                   : qsTr("Import failed: not an OMARemote export"), true)
                return
            }
            root.imported(answer)
            root.remember("lastImport", { what: what, added: answer.report.added.length, updated: answer.report.updated.length })
            const said = root.summary(answer.report)
            root.notice(said ? qsTr("Imported: %1").arg(said) : qsTr("Import: nothing new"), false)
        })
    }

    // After an import: the merge is in connections.json already, so reload; ids that are gone for good
    // take their keyring passwords; the new connections are edits here, and reach the sync folder too.
    function imported(answer) {
        Store.read()
        const gone = answer.purged || []
        for (let i = 0; i < gone.length; i++)
            root.clearPasswords(gone[i])
        if (enabled)
            again.restart()
    }

    // ---------------------------------------------------------------- other clients

    // .rdp files, Remmina and ~/.ssh/config: a scan first (bin/omaremote-session import-scan), shown
    // as a list to pick from; the ones picked are then added. Only ever adds: what is here already
    // stays as it is, so importing again changes nothing.
    // {title, sources, entries: [{ref, status, reason, protocol, name, host, port, group, username,
    // notes, gateway}], errors}, or null.
    property var importPreview: null
    // What there is to find here (import-sources): Remmina's folders and whether ~/.ssh/config exists.
    property var remminaFolders: []
    property bool sshConfigFound: false

    function scanForeign(sources, title) {
        if (transferring)
            return
        transferring = true
        // File names are often server names: in the environment, never on the command line.
        Backend.call(["import-scan"], undefined, function (r) {
            root.transferring = false
            if (!r || r.error || !Array.isArray(r.entries)) {
                root.notice(qsTr("Import failed: %1").arg(r && r.error ? r.error : qsTr("no answer")), true)
                return
            }
            const errors = r.errors || []
            if (r.entries.length === 0) {
                root.notice(errors.length ? qsTr("Import: %1").arg(errors[0]) : qsTr("Import: no connections found"), true)
                return
            }
            root.importPreview = { title: title, sources: sources, entries: r.entries, errors: errors }
        }, { OMAREMOTE_IMPORT_SOURCES: JSON.stringify(sources) })
    }
    // 1Remote lives on Windows: no folder to find, so the chooser shows .db files only.
    function import1Remote() {
        browse("1remote", qsTr("Import from 1Remote (*.db)"), "", (path, paths) => root.scanForeign(paths, path.replace(/^.*\//, "")))
    }
    function importRemmina() { scanForeign(["remmina"], "Remmina") }
    function importSshConfig() { scanForeign(["ssh-config"], "~/.ssh/config") }

    function applyForeign(refs) {
        const p = importPreview
        root.importPreview = null
        if (!p || refs.length === 0 || transferring)
            return
        transferring = true
        Backend.call(["import-foreign"], undefined, function (answer) {
            root.transferring = false
            if (!answer || answer.error || !answer.report) {
                root.notice(qsTr("Import failed: %1").arg(answer && answer.error ? answer.error : qsTr("no answer")), true)
                return
            }
            root.imported(answer)
            const n = answer.report.added.length
            root.remember("lastImport", { what: p.title, added: n, updated: 0 })
            root.notice(n ? qsTr("Imported: %1 added").arg(n) : qsTr("Import: nothing new"), false)
        }, { OMAREMOTE_IMPORT_SOURCES: JSON.stringify(p.sources), OMAREMOTE_IMPORT_PICK: JSON.stringify(refs) })
    }

    function probeSources() {
        Backend.call(["import-sources"], undefined, function (r) {
            root.remminaFolders = r && r.remmina ? r.remmina : []
            root.sshConfigFound = !!(r && r.sshConfig)
        })
    }

    // ---------------------------------------------------------------- when to sync

    // After an edit here, and again whenever a round was skipped or outdated.
    property Timer again: Timer { interval: 3000; onTriggered: root.syncNow() }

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
    onFolderChanged: {
        root.pendingAllow = []
        root.pendingAllowAddress = []
        if (enabled) again.restart()
    }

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
        probeSources()
        start()
    }
}
