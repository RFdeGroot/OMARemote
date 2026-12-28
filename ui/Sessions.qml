pragma Singleton

import QtQuick
import Quickshell
import Quickshell.Io
import OMARemote
import "js/Format.js" as Format

// Running and recent sessions. Each one is supervised by bin/omaremote-session outside this
// process; this side asks it to launch and stop, and re-reads the list whenever it says something changed.
Singleton {
    id: root

    readonly property string bin: Quickshell.env("OMAREMOTE_BIN") || (Quickshell.shellDir + "/../../bin/omaremote-session")

    property var sessions: []
    // The session whose view holds Hyprland's shortcuts right now (a Gliff tab with the focus), or
    // "": the bottom bars say how to give them back.
    property string capturedSession: ""
    // Each Gliff session's stream, a line a second from its view (frames, bandwidth, decoding).
    property var stats: ({})
    function setStats(id, text) {
        var next = Object.assign({}, stats)
        next[id] = text
        stats = next
    }
    property string changesPath: ""
    // "connection:<id>" or "credential:<id>" -> true when the keyring holds that password.
    property var secrets: ({})
    // Keys in ~/.ssh for the SSH key picker: [{path, name, kind: file|agent, type, comment}].
    property var sshKeys: []

    function refreshSshKeys() {
        if (!sshKeyLister.running)
            sshKeyLister.running = true
    }

    Process {
        id: sshKeyLister
        command: [root.bin, "ssh-keys"]
        stdout: StdioCollector { id: sshKeysOut; waitForEnd: true }
        onExited: {
            try {
                root.sshKeys = JSON.parse(sshKeysOut.text)
            } catch (e) {
                root.sshKeys = []
            }
        }
    }

    // Whether a resolved connection's password is stored: true, false, or undefined (not asked yet).
    function passwordStored(c) {
        return c && c.secretId ? secrets[c.secretKind + ":" + c.secretId] : false
    }

    readonly property int activeCount: sessions.filter(isActive).length

    function isActive(s) {
        return s.state === "connecting" || s.state === "connected"
    }

    function forConnection(id) {
        return sessions.filter(function (s) { return s.connection === id })
    }

    function activeFor(id) {
        return sessions.filter(function (s) { return s.connection === id && isActive(s) })
    }

    // The newest session of a connection decides the dot beside it: connecting, connected or failed.
    function stateFor(id) {
        var list = forConnection(id)
        if (list.length === 0)
            return ""
        for (var i = 0; i < list.length; i++)
            if (isActive(list[i]))
                return list[i].state
        return list[0].state === "failed" ? "failed" : ""
    }

    function refresh() {
        if (lister.running)
            lister.again = true
        else
            lister.running = true
    }

    // Starts a session drawn in a tab; width and height are the tab's size in device pixels. sid
    // (newId): the id it gets, for a caller that must know it before the session is listed.
    function launchInTab(id, width, height, scale, sid) {
        Quickshell.execDetached([bin, "launch", id, "--tab", width + "x" + height + "@" + scale]
                                .concat(sid ? ["--session", sid] : []))
    }

    // A session id as the backend makes them (LAUNCH_ID_RE there).
    function newId() {
        return Qt.formatDateTime(new Date(), "yyyyMMdd-HHmmss-")
            + Math.floor(Math.random() * 0x1000000).toString(16).padStart(6, "0")
    }

    // Raise the session's window; Hyprland switches to its workspace.
    function focus(s) {
        var pid = s && s.view === "window" && s.tab ? s.viewer : (s ? s.pid : 0)
        if (pid)
            Quickshell.execDetached([bin, "focus", "pid", String(pid)])
    }

    function stop(sid) {
        Quickshell.execDetached([bin, "stop", sid])
    }

    // One launched a moment ago, perhaps not listed or not running yet: stopped once it is.
    function stopLaunched(sid) {
        Quickshell.execDetached([bin, "stop", sid, "--wait"])
    }

    function forget(sid) {
        Quickshell.execDetached([bin, "forget", sid])
    }

    function forgetFinished(id) {
        var list = forConnection(id)
        for (var i = 0; i < list.length; i++)
            if (!isActive(list[i]))
                forget(list[i].id)
    }

    // Body shows the log in its own viewer.
    signal logRequested(var session)
    function openLog(s) {
        if (s && s.log)
            logRequested(s)
    }

    // kind is "connection", "credential" or "gateway" (a connection's gateway password, by connection id).
    function setSecret(kind, id, password) {
        writer.queue = writer.queue.concat([{ kind: kind, id: id, password: password }])
        writer.next()
    }

    function clearSecret(kind, id) {
        var next = Object.assign({}, secrets)
        delete next[kind + ":" + id]
        secrets = next
        Quickshell.execDetached([bin, "secret", "clear", kind, id])
    }

    function checkSecret(kind, id) {
        if (!id)
            return
        checker.queue = checker.queue.concat([{ kind: kind, id: id }])
        checker.next()
    }

    function markSecret(kind, id, has) {
        var next = Object.assign({}, secrets)
        next[kind + ":" + id] = has
        secrets = next
    }

    // What "Auto" scale resolves to right now; the backend asks again at every launch.
    property int monitorScale: 100
    Process {
        command: [root.bin, "monitor-scale"]
        running: true
        stdout: StdioCollector {
            waitForEnd: true
            onStreamFinished: root.monitorScale = parseInt(text) || 100
        }
    }

    // Gliff connections that reach this very computer (omaremote-session self, from local facts
    // only): greyed in the list and never connected, as Gliff to itself only echoes itself. A
    // synced connection to this laptop is one; on the other computers it is an ordinary one.
    property var selfIds: []
    function isSelf(id) { return selfIds.indexOf(id) >= 0 }
    function refreshSelf() { if (!selfCheck.running) selfCheck.running = true }
    Process {
        id: selfCheck
        command: [root.bin, "self"]
        running: true
        stdout: StdioCollector {
            waitForEnd: true
            onStreamFinished: {
                try {
                    var ids = JSON.parse(text)
                    root.selfIds = Array.isArray(ids) ? ids : []
                } catch (e) {
                    root.selfIds = []
                }
            }
        }
    }

    // ---------------------------------------------------------------- files over SFTP
    // An SSH connection's files, mounted by GVFS and opened in the default file manager
    // (browse in bin/omaremote-session). mountedFiles: the connection ids mounted now.
    property var mountedFiles: []
    signal filesNotice(string text, bool isError)
    // GVFS's folder layer is down (a known Omarchy issue after suspend): the UI asks before restarting it.
    signal filesNeedGvfs(string id)

    function isMounted(id) { return mountedFiles.indexOf(id) >= 0 }

    // An SSH session's progress (OSC 9;4) for its tab in the tab bar: by session id,
    // {state, percent} while there is a report (its SessionView's view says).
    property var progress: ({})
    function setProgress(sessionId, state, percent) {
        var next = Object.assign({}, progress)
        if (state)
            next[sessionId] = { state: state, percent: percent }
        else
            delete next[sessionId]
        progress = next
    }

    // An SSH session's bell (Ghostty's bell-features), while its tab rings: by session id,
    // {title: bool} (title: 🔔 before its name; ringing at all colours an unselected tab, as
    // Ghostty marks a tab that needs attention). Its SessionView sets and clears it.
    property var ringing: ({})
    function setRinging(sessionId, features) {
        var next = Object.assign({}, ringing)
        if (features)
            next[sessionId] = { title: features.indexOf("title") >= 0 }
        else
            delete next[sessionId]
        ringing = next
    }
    function bellTitle(sessionId, name) {
        return ringing[sessionId] && ringing[sessionId].title ? "🔔 " + name : name
    }
    // Ghostty's system and audio bells: the desktop's bell sound (libcanberra's, when there),
    // the configured file (PipeWire's pw-play). At most one of each every 300 ms.
    property real bellSoundAt: 0
    function bellSound(features, audio, volume) {
        if (Date.now() - bellSoundAt < 300)
            return
        bellSoundAt = Date.now()
        if (features.indexOf("audio") >= 0 && audio.charAt(0) === "/" && !bellAudio.running) {
            bellAudio.command = ["pw-play", "--volume=" + Math.max(0, Math.min(1, volume)), "--", audio]
            bellAudio.running = true
        }
        if (features.indexOf("system") >= 0 && !bellSystem.running)
            bellSystem.running = true
    }
    Process { id: bellAudio }
    Process { id: bellSystem; command: ["canberra-gtk-play", "-i", "bell", "-d", "OMARemote"] }

    // An SSH session's desktop notifications (OSC 9, OSC 777), Ghostty's: at most one a second,
    // the same text not again within 5 s; one sent while its tab is in front goes after 3 s; a
    // click brings the tab (or its window) forward (notificationClicked, to whoever shows it);
    // the tab coming to the front takes back what it sent. The text is the remote side's: the
    // Notifier sends it over D-Bus, never on a command line.
    signal notificationClicked(string sessionId)
    property var notified: null // {at, text}: the last one shown (Format.notifyAllowed)
    function desktopNotify(sessionId, name, title, body, inFront) {
        var now = Date.now()
        if (!Format.notifyAllowed(notified, title, body, now))
            return
        notified = { at: now, text: String(title) + "\n" + String(body) }
        notifier.notify(sessionId, title || name || "OMARemote", body, inFront ? 3000 : -1)
    }
    function withdrawNotifications(sessionId) { notifier.close(sessionId) }
    Notifier {
        id: notifier
        onActivated: function (key) { root.notificationClicked(key) }
    }

    // Where each SSH session's shell says it is (its view's workingDirectory: OSC 7), by session
    // id: {connection, dir, at}. Browse files opens there; without one, the remote home.
    property var cwds: ({})
    function setCwd(sessionId, connectionId, dir) {
        var next = Object.assign({}, cwds)
        if (dir)
            next[sessionId] = { connection: connectionId, dir: dir, at: Date.now() }
        else
            delete next[sessionId]
        cwds = next
    }
    // The connection's session whose shell moved last.
    function cwdFor(id) {
        var best = null
        for (var k in cwds)
            if (cwds[k].connection === id && (!best || cwds[k].at > best.at))
                best = cwds[k]
        return best ? best.dir : ""
    }

    // dir: where to open (an SSH tab's own shell); left out, the connection's newest (cwdFor).
    function browse(id, dir) {
        if (filesRunner.running)
            return
        if (dir === undefined)
            dir = cwdFor(id)
        filesRunner.connId = id
        // Off the command line, which other accounts can read.
        filesRunner.environment = dir ? { OMAREMOTE_BROWSE_DIR: dir } : { OMAREMOTE_BROWSE_DIR: null }
        filesRunner.command = [bin, "browse", id]
        filesRunner.running = true
    }
    function unmountFiles(id) {
        if (filesRunner.running)
            return
        filesRunner.connId = id
        filesRunner.command = [bin, "unmount", id]
        filesRunner.running = true
    }
    function restartGvfs(id) {
        if (filesRunner.running)
            return
        filesRunner.connId = id
        filesRunner.command = [bin, "restart-gvfs"]
        filesRunner.running = true
    }
    function refreshMounts() {
        if (!mountsProbe.running)
            mountsProbe.running = true
    }

    Process {
        id: filesRunner
        property string connId: ""
        stdout: StdioCollector { id: filesOut; waitForEnd: true }
        onExited: {
            var r = {}
            try { r = JSON.parse(filesOut.text) } catch (e) { r = { error: "no answer" } }
            var verb = filesRunner.command[1]
            if (r.error)
                root.filesNotice("Files: " + r.error, true)
            else if (r.state === "needs-fuse")
                root.filesNeedGvfs(filesRunner.connId)
            else if (r.state === "terminal")
                root.filesNotice("Signing in to the files in a terminal", false)
            else if (r.state === "opened")
                root.filesNotice("Opened the files in your file manager", false)
            else if (verb === "unmount")
                root.filesNotice("Files unmounted", false)
            else if (verb === "restart-gvfs" && r.ok)
                Qt.callLater(function () { root.browse(filesRunner.connId) })
            root.refreshMounts()
        }
    }
    Process {
        id: mountsProbe
        command: [root.bin, "mounts"]
        running: true
        stdout: StdioCollector {
            waitForEnd: true
            onStreamFinished: { try { root.mountedFiles = JSON.parse(text) || [] } catch (e) {} }
        }
    }
    // A file manager can unmount too (eject): look again now and then.
    Timer { interval: 15000; repeat: true; running: true; onTriggered: root.refreshMounts() }

    // The key Hyprland closes a window with (Omarchy's super+w, or what the user bound instead), for
    // the hints; Hyprland does the closing itself, so the key always works whatever it is.
    property string closeKey: "super+w"
    Process {
        command: [root.bin, "close-key"]
        running: true
        stdout: StdioCollector {
            waitForEnd: true
            onStreamFinished: root.closeKey = text.trim() || "super+w"
        }
    }

    // Where the backend keeps session state; the list is (re)read whenever its changes file moves.
    Process {
        command: [root.bin, "paths"]
        running: true
        stdout: StdioCollector {
            waitForEnd: true
            onStreamFinished: {
                try {
                    root.changesPath = JSON.parse(text).changes
                } catch (e) {
                    console.warn("omaremote-session paths failed: " + e)
                }
                root.refresh()
            }
        }
    }

    Process {
        id: lister
        property bool again: false
        command: [root.bin, "list"]
        stdout: StdioCollector {
            waitForEnd: true
            onStreamFinished: {
                try {
                    root.sessions = JSON.parse(text)
                } catch (e) {
                    console.warn("omaremote-session list failed: " + e)
                }
            }
        }
        onExited: {
            if (again) {
                again = false
                running = true
            }
        }
    }

    // Only watched: the change is what counts, never what it holds (read whole otherwise).
    FileView {
        path: root.changesPath
        preload: false
        blockAllReads: true
        watchChanges: root.changesPath !== ""
        printErrors: false
        onFileChanged: root.refresh()
    }

    // A supervisor killed outright writes nothing; a slow poll while something runs catches it.
    Timer {
        interval: 3000
        repeat: true
        running: root.activeCount > 0
        onTriggered: root.refresh()
    }

    // Keyring writes and lookups go one at a time, queued, so quick edits never drop one.
    Process {
        id: writer
        property var queue: []
        property var current: null
        function next() {
            if (running || queue.length === 0)
                return
            current = queue[0]
            queue = queue.slice(1)
            command = [root.bin, "secret", "set", current.kind, current.id]
            stdinEnabled = true
            running = true
        }
        onStarted: {
            write(current.password)
            current.password = ""
            stdinEnabled = false
        }
        onExited: function (code) {
            root.markSecret(current.kind, current.id, code === 0)
            Qt.callLater(next)
        }
    }

    Process {
        id: checker
        property var queue: []
        property var current: null
        function next() {
            if (running || queue.length === 0)
                return
            current = queue[0]
            queue = queue.slice(1)
            command = [root.bin, "secret", "has", current.kind, current.id]
            running = true
        }
        onExited: function (code) {
            root.markSecret(current.kind, current.id, code === 0)
            Qt.callLater(next)
        }
    }
}
