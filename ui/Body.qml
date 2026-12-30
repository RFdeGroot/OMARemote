import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import qs.Commons
import "js/Format.js" as Format
import "js/Limits.js" as Limits
import "js/Splits.js" as Splits

// The whole window: header with search, sidebar, connection list, and the detail or editor pane.
// Keyboard first: every action has a key, listed in the status bar.
FocusScope {
    id: root
    property var host: null
    // The window (boot/shell.qml) shows from then on: the theme is in.
    readonly property bool showable: Theme.loaded

    property string filter: "all"
    property string query: ""
    property string selectedId: ""
    property bool editing: false
    // The group whose settings are open, and the credential set being edited ("new" for a new one).
    property string editingGroup: ""
    // editingGroup while making a new group (no group name can be a line break).
    readonly property string newGroup: "\n"
    // Connections dropped on "New group" (or sent there with m): they move in once it is saved.
    property var pendingGroupMove: []
    // The connection being dragged onto a group, if any.
    property string draggingId: ""
    readonly property var dragging: { Store.stored; return draggingId ? Store.get(draggingId) : null }
    property string editingCredential: ""
    readonly property bool busy: editing || editingGroup !== "" || editingCredential !== ""
    property string notice: ""
    property bool noticeIsError: false
    property bool deleteArmed: false
    property var logSession: null

    // Tabs: "home" is the connections view. openTabs holds every session shown here, one view each;
    // currentTab is the session with the keyboard: a tab's, or in a split the active pane's.
    property string currentTab: "home"
    property var openTabs: []
    // The tabs with two panes or more (SSH): {tree (js/Splits.js), active (the pane last used),
    // zoomed}. A session in no tree is a tab by itself. Not stored: after a restart, separate tabs.
    property var splits: []
    // Launched into a tab and not yet in the session list, in the order asked for: {connection,
    // known (the sessions there were then), at (ms), beside and dir (a split), replace (an ended pane
    // reconnecting), cancelled}.
    property var pendingTabs: []
    // Connection id -> a reconnect under way (stepReplacing).
    property var replacing: ({})
    property int viewsMade: 0 // session views created, for tests
    // Connection ids launched for an own window, waiting for their session like pendingTabs.
    property var pendingWindows: []
    // The connections list docked beside session tabs; the desktop resizes to the room left.
    readonly property bool pinned: !!Store.ui.pinned
    readonly property int dockWidth: pinned ? 211 : 0

    readonly property var tabSessions: {
        var byId = {}
        for (var i = 0; i < Sessions.sessions.length; i++)
            byId[Sessions.sessions[i].id] = Sessions.sessions[i]
        return root.openTabs.map(function (id) { return byId[id] }).filter(function (s) { return !!s })
    }

    function splitOf(id) {
        for (var i = 0; i < splits.length; i++)
            if (Splits.leaves(splits[i].tree).indexOf(id) >= 0)
                return splits[i]
        return null
    }
    // The sessions in the tab of this one.
    function panesOf(id) {
        var s = splitOf(id)
        return s ? Splits.leaves(s.tree) : [id]
    }
    // The tab holding id gets this layout; one pane (or none) left is no split.
    function setSplit(id, next) {
        var out = splits.filter(function (x) { return Splits.leaves(x.tree).indexOf(id) < 0 })
        var at = splits.indexOf(splitOf(id))
        if (next && Splits.leaves(next.tree).length > 1)
            out.splice(at < 0 ? out.length : at, 0, next)
        splits = out
    }
    // [{ids, active}] in the tab bar's order: a tab stands where its first session does.
    readonly property var tabGroups: {
        var seen = {}
        var out = []
        for (var i = 0; i < openTabs.length; i++) {
            var id = openTabs[i]
            if (seen[id])
                continue
            var s = splitOf(id)
            var ids = panesOf(id).filter(function (t) { return openTabs.indexOf(t) >= 0 })
            for (var j = 0; j < ids.length; j++)
                seen[ids[j]] = true
            out.push({ ids: ids, active: s && ids.indexOf(s.active) >= 0 ? s.active : id })
        }
        return out
    }
    function groupIndex(id) {
        for (var i = 0; i < tabGroups.length; i++)
            if (tabGroups[i].ids.indexOf(id) >= 0)
                return i
        return -1
    }
    readonly property bool currentInSplit: currentTab !== "home" && splitOf(currentTab) !== null
    // The dividers to draw between the panes shown (none while one is zoomed).
    readonly property var currentDividers: {
        var s = currentTab === "home" ? null : splitOf(currentTab)
        return s && !s.zoomed ? Splits.dividers(s.tree, 0, 0, sessionArea.width, sessionArea.height, 1) : []
    }

    focus: true

    readonly property bool inTrash: filter === "trash"

    // A search that reads as an address (Format.quickSpec): connect to it without saving it first.
    readonly property var quickSpec: {
        if (root.inTrash || !root.query)
            return null
        return Format.quickSpec(root.query, root.listed.length === 0)
    }
    readonly property string quickRowId: "quick:"
    // The list with the "Connect to …" row on top when the search reads as an address.
    readonly property var shownWithQuick: {
        var spec = root.quickSpec
        if (!spec)
            return root.listed
        // A saved connection to that very server is the one to use: no unsaved twin next to it.
        for (var i = 0; i < Store.connections.length; i++) {
            var c = Store.connections[i]
            if (c.protocol === spec.protocol && String(c.host).toLowerCase() === spec.host.toLowerCase()
                    && Number(c.port) === spec.port && (!spec.username || c.username === spec.username))
                return root.listed
        }
        var who = spec.username ? (spec.domain ? spec.domain + "\\" : "") + spec.username + "@" : ""
        var defaultPort = Format.defaultPort(spec.protocol)
        // A whole connection (a blank one with what was typed), so the detail pane reads like any other.
        var row = Object.assign(Store.blankIn(""), {
            id: root.quickRowId, protocol: spec.protocol, host: spec.host, port: spec.port,
            username: spec.username, domain: spec.domain, group: "", credential: "custom",
            credentialSource: "custom", secretKind: "connection", secretId: root.quickRowId,
            name: "Connect to " + who + spec.host + (spec.port !== defaultPort ? ":" + spec.port : "")
        })
        row.quickRow = true
        return [row].concat(root.listed)
    }
    readonly property var shown: shownWithQuick
    readonly property var listed: {
        if (root.inTrash)
            return Store.trashedConnections.filter(function (c) { return Format.matches(c, root.query) })
                                           .sort(function (a, b) { return b.trashedAt - a.trashedAt })
        // Quick connections show where they matter: in Recent and Active.
        var source = root.filter === "recent" || root.filter === "active"
                     ? Store.connections.concat(Store.quickConnections) : Store.connections
        var list = source.filter(function (c) {
            if (!Format.matches(c, root.query))
                return false
            if (root.filter === "favourites")
                return c.favourite
            if (root.filter === "recent")
                return c.lastConnected > 0
            if (root.filter === "active")
                return Sessions.activeFor(c.id).length > 0
            if (root.filter.indexOf("group:") === 0)
                return c.group === root.filter.slice(6)
            return true
        })
        if (root.filter === "recent")
            return list.sort(function (a, b) { return b.lastConnected - a.lastConnected })
        if (root.grouped)
            return list.sort(function (a, b) {
                // Groups by name, those without one last, each in the usual order.
                if (a.group !== b.group)
                    return !a.group ? 1 : !b.group ? -1 : a.group.localeCompare(b.group)
                return byName(a, b)
            })
        return list.sort(byName)
    }

    // All connections, unsearched, is shown under group headings once there are groups.
    readonly property bool grouped: filter === "all" && query === ""
                                    && Store.connections.some(function (c) { return !!c.group })

    // Favourites first, then by name: the list's order, and the pinned list's.
    function byName(a, b) {
        if (a.favourite !== b.favourite)
            return a.favourite ? -1 : 1
        return (a.name || a.host).localeCompare(b.name || b.host)
    }

    readonly property var selected: {
        Store.connections; Store.trashedConnections; Store.quickConnections
        if (root.selectedId === root.quickRowId)
            return root.shown.length > 0 && root.shown[0].quickRow ? root.shown[0] : null
        return root.inTrash ? Store.trashedGet(root.selectedId) : Store.get(root.selectedId)
    }
    // An emptied trash has nothing left to show.
    readonly property int trashCount: Store.trash.length
    onTrashCountChanged: if (trashCount === 0 && inTrash) filter = "all"

    // Keep a selection whenever there is something to select. Not while the file loads: the list
    // passes through a moment in another order (ungrouped, before `grouped` follows), and its first
    // row then would stay selected; once loaded, the list's real first row.
    function keepSelection() {
        if (!Store.loaded)
            return
        for (var i = 0; i < shown.length; i++)
            if (shown[i].id === selectedId)
                return
        // The first real match, before the "Connect to …" row, which is one ↑ away.
        if (!editing)
            selectedId = shown.length > 1 && shown[0].quickRow ? shown[1].id
                       : shown.length > 0 ? shown[0].id : ""
    }
    onShownChanged: keepSelection()
    Connections {
        target: Store
        function onLoadedChanged() { root.keepSelection() }
        // An edit the backend refused (or could not do): nothing was saved, and the window reloads.
        function onFailed(text) { root.say("Not saved: " + text, true) }
    }
    onSelectedIdChanged: {
        deleteArmed = false
        var c = Store.get(selectedId)
        if (c && c.savePassword)
            Sessions.checkSecret(c.secretKind, c.secretId)
    }

    function say(text, isError) {
        notice = text
        noticeIsError = !!isError
        noticeTimer.restart()
    }

    function move(delta) {
        if (shown.length === 0)
            return
        var at = 0
        for (var i = 0; i < shown.length; i++)
            if (shown[i].id === selectedId)
                at = i
        at = Math.max(0, Math.min(shown.length - 1, at + delta))
        selectedId = shown[at].id
        list.positionViewAtIndex(at, ListView.Contain)
    }

    // The "Connect to …" row: a quick connection for what was typed, then connected like any other.
    // Its id goes into connections.json first; the session starts once that is written.
    function connectQuick() {
        var spec = root.quickSpec
        if (!spec)
            return
        quickThenConnect(spec)
    }
    // A quick connection is made (the answer brings its id), the window shows it, then it is connected.
    // Only what the backend takes (the search field's spec also says whether the port was typed).
    function cleanSpec(spec) {
        var clean = {}
        var keys = ["protocol", "host", "port", "username", "domain", "credential", "sshKey"]
        for (var i = 0; i < keys.length; i++)
            if (spec[keys[i]] !== undefined && spec[keys[i]] !== null)
                clean[keys[i]] = spec[keys[i]]
        return clean
    }
    function quickThenConnect(spec) {
        Store.run("quick-connect", { spec: cleanSpec(spec) }, function (answer) {
            query = ""
            selectedId = answer.id
            quickLaunch.target = answer.id
            quickLaunch.restart()
        })
    }
    Timer { id: quickLaunch; property string target: ""; interval: 200; onTriggered: root.connect(target) }

    function connect(id) {
        if ((id || selectedId) === quickRowId)
            return connectQuick()
        var c = Store.get(id || selectedId)
        if (!c)
            return
        if (Sessions.isSelf(c.id)) {
            say((c.name || c.host) + " is this computer (or one with the same ssh host keys): Gliff cannot show a computer to itself")
            return
        }
        // RDP allows one session per user: a second connect would end the first, so go to it instead.
        var running = Sessions.activeFor(c.id)
        var hotkey = c.openIn === "hotkey" && c.protocol !== "vnc"
        // A hotkey window lives on its own special workspace: shown there, wherever that is.
        if (hotkey && running.length > 0 && (!running[0].tab || running[0].view === "window")) {
            Quickshell.execDetached([Sessions.bin, "toggle", "--show", c.id])
            return
        }
        if (running.length > 0) {
            if (running[0].tab && running[0].view !== "window")
                showTab(running[0].id)
            else
                Sessions.focus(running[0])
            say("Switched to " + (c.name || c.host))
            return
        }
        // Fullscreen (RDP) always opens in its own window, at the screen's size.
        var full = Format.fullscreenMode(c) !== ""
        if ((c.openIn === "window" || hotkey || full) && c.protocol !== "vnc") {
            say("Connecting to " + (c.name || c.host) + "…")
            var windowDpr = Sessions.monitorScale / 100
            var screen = root.host && root.host.screen
            var w = full && screen ? screen.width : 1280, h = full && screen ? screen.height : 800
            Sessions.launchInTab(c.id, Math.round(w * windowDpr), Math.round(h * windowDpr), Math.round(windowDpr * 100))
            pendingWindows = pendingWindows.concat([c.id])
            return
        }
        // Start the desktop at the size it will be shown at, in device pixels.
        var dpr = Sessions.monitorScale / 100
        launchPending(c.id, sessionArea, { })
    }

    // A session launched into this window at the size it will be shown at (logical pixels), and the
    // note of where it goes once it shows up (adoptTabs).
    function launchPending(connectionId, size, entry) {
        var dpr = Sessions.monitorScale / 100
        var known = {}
        for (var i = 0; i < Sessions.sessions.length; i++)
            known[Sessions.sessions[i].id] = true
        var sid = Sessions.newId() // so that closing() can stop it before it is listed
        Sessions.launchInTab(connectionId, Math.round(size.width * dpr), Math.round(size.height * dpr), Math.round(dpr * 100), sid)
        pendingTabs = waiting().concat([Object.assign({ connection: connectionId, sid: sid, known: known, at: Date.now() }, entry)])
    }
    // A launch whose session never showed up (refused before it had a record) is forgotten, so that
    // it cannot take a later session into its place.
    function waiting() {
        var since = Date.now() - 60000
        return pendingTabs.filter(function (p) { return p.at >= since })
    }

    // Another session to an SSH tab's connection, in a tab of its own (the + after the tabs,
    // ctrl+shift+t), also when the connection opens in a window otherwise. SSH only: a second RDP
    // session would end the first.
    function openAnother(s) {
        var c = sshConnectionFor(s)
        if (!c)
            return
        say("Connecting to " + (c.name || c.host) + " again…")
        launchPending(c.id, sessionArea, { })
    }
    // The connection an SSH session's tab can open again, or null (then it said why, or did what
    // the connection, edited since, calls for).
    function sshConnectionFor(s) {
        if (!s || s.protocol !== "ssh")
            return null
        var c = Store.get(s.connection)
        if (!c) {
            say("This connection was deleted: it cannot be opened again", true)
            return null
        }
        // Edited to another protocol while this session ran: connect() has that one's rules.
        if (c.protocol !== "ssh") {
            connect(c.id)
            return null
        }
        return c
    }

    // Ghostty's new_split (ctrl+shift+o right, ctrl+shift+e down): another session to the same host
    // in a pane beside this one.
    function splitPane(s, dir) {
        if (!s || openTabs.indexOf(s.id) < 0 || (dir !== "row" && dir !== "column"))
            return
        var c = sshConnectionFor(s)
        if (!c)
            return
        var sp = splitOf(s.id)
        var next = Splits.split(sp ? sp.tree : s.id, s.id, dir, "new")
        var all = Splits.rects(next, 0, 0, sessionArea.width, sessionArea.height, 1)
        var tooSmall = function (r) { return r.width < Splits.minWidth || r.height < Splits.minHeight }
        if (tooSmall(all["new"]) || tooSmall(all[s.id])) {
            say("No room to split this pane")
            return
        }
        if (sp && sp.zoomed)
            setSplit(s.id, { tree: sp.tree, active: sp.active, zoomed: false })
        say("Connecting to " + (c.name || c.host) + " again…")
        launchPending(c.id, all["new"], { beside: s.id, dir: dir })
    }

    // An ended pane of a split: a new session in its place, the panel staying until it is there.
    function reconnectPane(s) {
        var c = Store.get(s.connection)
        if (!c || c.protocol !== "ssh") {
            closeTab(s.id)
            connect(s.connection)
            return
        }
        if (waiting().some(function (p) { return p.replace === s.id }))
            return
        var sp = splitOf(s.id)
        var size = sp.zoomed && sp.active === s.id
                   ? sessionArea : Splits.rects(sp.tree, 0, 0, sessionArea.width, sessionArea.height, 1)[s.id]
        say("Reconnecting to " + (c.name || c.host) + "…")
        launchPending(c.id, size, { replace: s.id })
    }

    // ctrl+alt+arrows: the keyboard to the pane that way.
    function focusPane(direction) {
        var s = splitOf(currentTab)
        if (!s)
            return
        var all = Splits.rects(s.tree, 0, 0, sessionArea.width, sessionArea.height, 1)
        var next = Splits.neighbour(all, currentTab, direction)
        if (next)
            showTab(next)
    }
    // super+ctrl+alt+shift+arrows: the divider that way.
    function nudgePane(direction, px) {
        var s = splitOf(currentTab)
        if (s && !s.zoomed)
            setSplit(currentTab, { tree: Splits.nudge(s.tree, currentTab, direction, px, sessionArea.width, sessionArea.height, 1),
                                   active: s.active, zoomed: false })
    }
    function dragDivider(path, ratio) {
        var s = splitOf(currentTab)
        if (s)
            setSplit(currentTab, { tree: Splits.setRatio(s.tree, path, ratio, sessionArea.width, sessionArea.height, 1),
                                   active: s.active, zoomed: s.zoomed })
    }
    // ctrl+shift+enter: the active pane over the whole tab, and back.
    function toggleZoom() {
        var s = splitOf(currentTab)
        if (s)
            setSplit(currentTab, { tree: s.tree, active: currentTab, zoomed: !s.zoomed })
    }
    function tabSession(id) {
        return tabSessions.filter(function (s) { return s.id === id })[0] || null
    }

    // A connection edited, imported or synced may now reach this computer, or no longer; coming
    // back to the window, this computer may have another address (another network, a VPN). The
    // backend checks again at every Gliff connect, so this only keeps the greyed rows right.
    Connections {
        target: Store
        function onStoredChanged() { Sessions.refreshSelf() }
    }
    // A click on a terminal's desktop notification: its tab (or its window) to the front.
    Connections {
        target: Sessions
        function onNotificationClicked(sessionId) { root.showRunning(sessionId) }
    }
    readonly property bool windowActive: Window.active
    onWindowActiveChanged: if (windowActive) Sessions.refreshSelf()

    function showTab(id) {
        if (id !== "home" && openTabs.indexOf(id) < 0)
            openTabs = openTabs.concat([id])
        // Another pane of a split: the tab remembers it, and a zoom ends (as in Ghostty).
        var s = splitOf(id)
        if (s && s.active !== id)
            setSplit(id, { tree: s.tree, active: id, zoomed: false })
        currentTab = id
        if (id === "home")
            root.takeKeys()
    }

    // Takes a session out of this window's tabs; the keyboard goes to the pane that takes its
    // place, or else to the tab that does.
    function dropTab(id) {
        var at = groupIndex(id)
        var s = splitOf(id)
        var next = ""
        if (s) {
            var active = s.active === id ? Splits.successor(s.tree, id) : s.active
            next = active
            setSplit(id, { tree: Splits.remove(s.tree, id), active: active, zoomed: s.zoomed && s.active !== id })
        }
        openTabs = openTabs.filter(function (t) { return t !== id })
        if (currentTab !== id)
            return
        if (!next)
            next = tabGroups.length > 0 ? tabGroups[Math.max(0, Math.min(at, tabGroups.length - 1))].active : "home"
        showTab(next)
    }

    // The tab's x and middle click: every pane of it.
    function closeWholeTab(id) {
        var ids = panesOf(id).filter(function (t) { return t !== currentTab })
        if (panesOf(id).indexOf(currentTab) >= 0)
            ids.push(currentTab)
        for (var i = 0; i < ids.length; i++)
            closeTab(ids[i])
    }

    // One session: a tab, or one pane of it.
    function closeTab(id) {
        var s = null
        for (var i = 0; i < tabSessions.length; i++)
            if (tabSessions[i].id === id)
                s = tabSessions[i]
        // A reconnect under way for this tab goes with it: both sessions stop (the new one in
        // stepReplacing, as soon as it shows up).
        for (var conn in replacing) {
            var r = replacing[conn]
            if (r.old !== id && r.shown !== id)
                continue
            var next = Object.assign({}, replacing)
            next[conn] = Object.assign({}, r, { cancelled: true })
            replacing = next
            if (r.shown === id)
                Sessions.stop(r.old) // shown: the new one is this tab's, stopped below; the old ran behind it
        }
        // A new session on its way into this pane goes too, as soon as it shows up.
        pendingTabs = pendingTabs.map(function (p) {
            return p.replace === id ? Object.assign({}, p, { cancelled: true }) : p
        })
        // Closing a tab disconnects; the Windows session itself stays logged in.
        if (s && Sessions.isActive(s))
            Sessions.stop(s.id)
        dropTab(id)
    }

    // ctrl+alt+o: the session leaves its tab for a window of its own (the window takes over the
    // connection; nothing reconnects).
    // The window is closing (Hyprland's close key, super+w by default): the sessions shown in its tabs end
    // with it. Sessions in own windows, hotkey windows and FreeRDP's window are theirs, not ours.
    function closing() {
        var list = Sessions.sessions
        for (var i = 0; i < list.length; i++) {
            var s = list[i]
            if (s.tab && s.view !== "window" && Sessions.isActive(s))
                Sessions.stop(s.id)
        }
        // Launched into a tab a moment ago and not listed yet: those too.
        var launched = waiting().map(function (p) { return p.sid })
        for (var conn in replacing)
            launched.push(replacing[conn].sid)
        for (var j = 0; j < launched.length; j++)
            if (!list.some(function (x) { return x.id === launched[j] }))
                Sessions.stop(launched[j])
    }

    function popOut(id) {
        if (openTabs.indexOf(id) < 0)
            return
        // Not while it reconnects: the swap needs the tab (it would leave a session in neither).
        for (var conn in replacing)
            if (replacing[conn].old === id || replacing[conn].shown === id)
                return say("Reconnecting: move it to its own window once it is connected", true)
        dropTab(id)
        openWindow(id)
    }

    function openWindow(id) {
        Quickshell.execDetached(["uwsm-app", "--", Sessions.bin.replace(/omaremote-session$/, "omaremote"), "window", id])
    }

    // An own window's ctrl+alt+t (or omaremote adopt): the session moves into a tab here, shown there
    // without taking the focus; with home (ctrl+alt+home) the manager comes forward on its connections.
    function adoptSession(id, home) {
        var list = Sessions.sessions
        for (var i = 0; i < list.length; i++) {
            var s = list[i]
            if (s.id !== id)
                continue
            if (!s.tab || !Sessions.isActive(s))
                return "not a running session: " + id
            Quickshell.execDetached([Sessions.bin, "view", id, "tab"])
            if (openTabs.indexOf(id) < 0)
                openTabs = openTabs.concat([id])
            showTab(home ? "home" : id)
            // ctrl+alt+home goes to the manager (its workspace); ctrl+alt+t leaves you where you are.
            if (home)
                raise()
            return "ok"
        }
        return "unknown session: " + id
    }

    // Tabs, not panes: a split is one, entered at its active pane.
    function tabIds() {
        return ["home"].concat(tabGroups.map(function (g) { return g.active }))
    }
    function cycleTab(delta) {
        var all = tabIds()
        var at = currentTab === "home" ? 0 : groupIndex(currentTab) + 1
        showTab(all[(Math.max(0, at) + delta + all.length) % all.length])
    }

    // An ended session: its tab closes and the connection starts again. A live one (ctrl+alt+r, or
    // back after unlockAfter): a new session starts unseen and takes over the old one's tab once it
    // is up (Format.reconnectStep), so a locked Windows desktop comes back signed in.
    function reconnect(s) {
        if (!s)
            return
        if (!Sessions.isActive(s)) {
            if (splitOf(s.id))
                return reconnectPane(s)
            closeTab(s.id)
            // Beside another running session to it, connect() would only go to that one.
            if (s.protocol === "ssh" && Sessions.activeFor(s.connection).length > 0)
                openAnother(s)
            else
                connect(s.connection)
            return
        }
        var c = Store.get(s.connection)
        if (!c || replacing[c.id])
            return
        var next = Object.assign({}, replacing)
        var known = {} // another session to it opened just before is not the new one
        for (var i = 0; i < Sessions.sessions.length; i++)
            known[Sessions.sessions[i].id] = true
        var sid = Sessions.newId()
        next[c.id] = { old: s.id, sid: sid, at: Date.now(), known: known, shown: "", cancelled: false }
        replacing = next
        say("Reconnecting to " + (c.name || c.host) + "…")
        var dpr = Sessions.monitorScale / 100
        Sessions.launchInTab(c.id, Math.round(sessionArea.width * dpr), Math.round(sessionArea.height * dpr), Math.round(dpr * 100), sid)
    }

    function replaceTab(from, to) {
        var s = splitOf(from)
        if (s)
            setSplit(from, { tree: Splits.replace(s.tree, from, to), active: s.active === from ? to : s.active,
                             zoomed: s.zoomed })
        pendingTabs = pendingTabs.map(function (p) {
            return p.beside === from ? Object.assign({}, p, { beside: to }) : p
        })
        openTabs = openTabs.map(function (t) { return t === from ? to : t })
        if (currentTab === from)
            showTab(to)
    }

    // The reconnects under way, each {old, sid (the id its new session gets), at (ms), known (the sessions there were), shown (the new session once it has the tab),
    // cancelled (its tab was closed meanwhile)}.
    function stepReplacing() {
        var next = Object.assign({}, replacing)
        var now = Date.now()
        for (var id in replacing) {
            var r = Object.assign({}, replacing[id])
            var fresh = Sessions.sessions.filter(function (x) { return !r.known[x.id] })
            var s = Format.reconnectCandidate(fresh, id, r.old, r.at)
            var step = Format.reconnectStep(s, r.at, now)
            // Its tab left some other way: the session out of sight stops (the new one before it is
            // shown, the old one running behind a shown new one).
            if (!r.cancelled && openTabs.indexOf(r.shown || r.old) < 0) {
                if (r.shown) {
                    Sessions.stop(r.old)
                    delete next[id]
                    continue
                }
                r.cancelled = true
                next[id] = r
            }
            if (r.cancelled) {
                // Closed while it connected: the new one goes too, as soon as it shows up.
                if (s && Sessions.isActive(s))
                    Sessions.stop(s.id)
                if (s || step === "failed")
                    delete next[id]
                continue
            }
            if (step === "wait")
                continue
            if (step === "show" || step === "swap") {
                if (!r.shown) {
                    replaceTab(r.old, s.id)
                    r.shown = s.id
                }
                next[id] = r
                if (step === "swap") {
                    Sessions.stop(r.old)
                    delete next[id]
                }
                continue
            }
            // Failed: back to the old session while it runs; else the new one's panel says why.
            var old = Sessions.sessions.filter(function (x) { return x.id === r.old })[0]
            if (old && Sessions.isActive(old)) {
                if (r.shown)
                    replaceTab(r.shown, r.old)
                if (s)
                    Sessions.forget(s.id)
            }
            delete next[id]
        }
        replacing = next
    }
    Timer {
        interval: 500
        repeat: true
        running: Object.keys(root.replacing).length > 0
        onTriggered: root.stepReplacing()
    }

    function togglePinned() {
        Store.setUi("pinned", !pinned)
        say(pinned ? "Connections pinned beside sessions" : "Connections unpinned")
    }

    // ctrl+alt+⏎ in a tab: the manager goes fullscreen as Omarchy's SUPER+F does (the Omarchy bar
    // hidden), keeping its own tabs, pinned list and status bar.
    function toggleFullscreen() {
        Quickshell.execDetached([Sessions.bin, "fullscreen"])
    }

    function startNew() {
        var c = Store.blankIn(filter.indexOf("group:") === 0 ? filter.slice(6) : "")
        closePanels()
        editing = true
        editor.load(c)
    }

    function startEdit() {
        if (!selected || selected.quickRow)
            return
        if (selected.quick)
            return saveQuickSelected()
        closePanels()
        editing = true
        editor.load(selected)
        if (selected.savePassword)
            Sessions.checkSecret(selected.secretKind, selected.secretId)
        if (selected.gatewaySavePassword)
            Sessions.checkSecret("gateway", selected.id)
    }

    // The quick connect card (o, ctrl+l, the button, `omaremote quick`): opened on the home tab, with
    // the search text when that reads as an address.
    function openQuick(text) {
        showTab("home")
        closePanels()
        quickCard.open(text !== undefined ? text : (quickSpec ? query : ""))
    }
    // From the card: a quick connection now, or ("Also save it") the editor on a new connection that
    // connects once saved.
    property bool connectAfterSave: false
    function quickCardConnect(spec) {
        if (spec.save) {
            closePanels()
            editing = true
            connectAfterSave = true
            editor.load(Object.assign(Store.blankIn(""), {
                protocol: spec.protocol, host: spec.host, port: spec.port, name: spec.host,
                username: spec.username, domain: spec.domain, credential: spec.credential, sshKey: spec.sshKey
            }))
            return
        }
        quickThenConnect(spec)
    }

    // Saving a quick connection: the editor opens on it as a new connection; once saved, the quick
    // one is gone and the saved one syncs like any other.
    property string savingQuick: ""
    function saveQuickSelected() {
        if (!selected || !selected.quick)
            return
        var c = JSON.parse(JSON.stringify(selected))
        savingQuick = c.id
        delete c.used
        delete c.quick
        c.id = ""
        closePanels()
        editing = true
        editor.load(Object.assign(Store.blankIn(""), c))
    }

    function finishEdit() {
        closePanels()
        root.takeKeys()
    }

    // A save in flight (the editor closes when the answer and the reload are in): a second one
    // (Enter held, a double click) is ignored, or a new connection would be made twice. The panels
    // read it to disable their Save buttons.
    property bool saving: false
    // Counts every opening and closing of an editor: what finishes later only closes or selects
    // when the user is still in the editor it saved from (Esc, or another panel, since: not).
    property int panelSerial: 0
    function closePanels() {
        panelSerial++
        editing = false
        editingGroup = ""
        editingCredential = ""
    }

    function openGroup(name) {
        closePanels()
        editingGroup = name || newGroup
        groupEditor.load(name || "")
    }

    function openCredential(id) {
        closePanels()
        editingCredential = id || "new"
        credentialEditor.load(id ? Store.credential(id) : { username: "", domain: "", savePassword: true })
    }

    // A credential set made from the fields of an editor; done(id) once it is saved.
    function createCredential(username, domain, savePassword, password, done) {
        Store.run("upsert-credential", { credential: { username: username, domain: domain, savePassword: !!savePassword } },
                  function (answer) {
            if (savePassword && password !== "")
                Sessions.setSecret("credential", answer.id, password)
            done(answer.id)
        }, function () { root.saving = false })
    }

    // from: the name it had ("" for a new group); a different name renames it.
    function saveGroup(from, name, credential, newCredential, settings, apply) {
        if (saving)
            return
        var full = (from === "" ? Store.groupFull(name) : "") // a rename makes no more of them
            || (credential === "new" ? Store.credentialsFull() : "")
        if (full) {
            say(full, true)
            return
        }
        saving = true
        var serial = panelSerial
        var created = ""
        // A step failed after an earlier one went through: the editor is made to say what is true
        // now (the set exists, the group has its new name), so trying again does not repeat it.
        var failedLater = function () {
            saving = false
            if (serial !== panelSerial)
                return
            if (created !== "")
                groupEditor.credential = created
            if (from !== "" && from !== name && (Store.groups.indexOf(name) >= 0 || Store.groupSettings[name])) {
                groupEditor.originalName = name
                editingGroup = name
            }
        }
        // The credential set first (its id is the group's), then the group, then what follows it.
        var saveWith = function (credentialId) {
            var first = from === "" ? ["create-group", { name: name }] : ["rename-group", { from: from, to: name }]
            Store.run(first[0], first[1], function () {
                // The rename is on disk and shown: a failure of the next step starts from there.
                if (from !== "" && from !== name && serial === panelSerial) {
                    groupEditor.originalName = name
                    editingGroup = name
                }
                Store.run("set-group", { name: name, credential: credentialId, settings: settings,
                                         applyToMembers: !!(apply && from !== "") }, function () {
                    saving = false
                    var moving = pendingGroupMove
                    var here = serial === panelSerial
                    if (here) {
                        pendingGroupMove = []
                        finishEdit()
                    }
                    if (here && moving.length > 0) {
                        moveToGroup(moving, name)
                        return
                    }
                    say(from === "" ? "Made group " + name
                        : (from !== name ? "Renamed " + from + " to " + name : "Saved group " + name)
                          + (apply && Store.membersOf(name) > 0 ? ", applied to " + Store.membersOf(name) + " connections" : ""))
                }, failedLater)
            }, failedLater)
        }
        if (credential === "new")
            createCredential(newCredential.username, newCredential.domain, newCredential.savePassword,
                             newCredential.password, function (id) {
                created = id
                saveWith(id)
            })
        else
            saveWith(credential)
    }

    function deleteGroup(name) {
        if (saving)
            return
        saving = true
        var serial = panelSerial
        Store.run("delete-group", { name: name }, function (answer) {
            saving = false
            var n = answer.count
            if (filter === "group:" + name)
                filter = "all"
            if (serial === panelSerial)
                finishEdit()
            say("Deleted group " + name + (n > 0 ? "; its " + n + (n === 1 ? " connection is" : " connections are") + " in no group now" : ""))
        }, function () { saving = false })
    }

    function dragFrom(id) {
        if (busy || inTrash)
            return
        selectedId = id
        draggingId = id
    }
    function dragTo(sceneX, sceneY) {
        var p = root.mapFromItem(null, sceneX, sceneY)
        dragProxy.x = p.x
        dragProxy.y = p.y
    }
    function dragDone() {
        if (draggingId)
            dragProxy.Drag.drop()
        draggingId = ""
    }
    // A drop on a group (from the sidebar or a heading in the list): "" out of its group, "\n" a new one.
    function dropOnGroup(name) {
        var id = draggingId
        if (!id)
            return
        if (name === newGroup) {
            pendingGroupMove = [id]
            openGroup("")
        } else {
            moveToGroup([id], name)
        }
    }
    function chooseGroup(value) {
        if (value === newGroup) {
            pendingGroupMove = [selectedId]
            openGroup("")
        } else {
            moveToGroup([selectedId], value)
            takeKeys()
        }
    }

    // Drag and drop and m: into a group, "" for none. Says what happened to signing in.
    function moveToGroup(ids, name) {
        if (Store.groupFull(name)) {
            say(Store.groupFull(name), true)
            return
        }
        var before = {}
        for (var i = 0; i < ids.length; i++) {
            var c = Store.get(ids[i])
            if (c)
                before[c.id] = c.credentialSource || ""
        }
        Store.run("move-to-group", { ids: ids, name: name }, function (answer) {
            if (answer.moved.length === 0)
                return
            // `only` is the one that moved, as it is now (name, host, credential).
            var one = answer.only
            var what = one ? (one.name || one.host) : answer.moved.length + " connections"
            var after = one ? Store.get(answer.moved[0]) : null
            var signIn = ""
            if (one && after && after.protocol !== "ssh" && after.protocol !== "gliff") {
                if (one.credential === "inherit" && after.username)
                    signIn = "; signs in as " + (after.domain ? after.domain + "\\" : "") + after.username
                else if (before[answer.moved[0]] === "group" && one.credential === "custom")
                    signIn = "; asks for credentials when connecting"
            }
            say((name ? "Moved " + what + " to " + name : "Took " + what + " out of its group") + signIn)
        })
    }

    function saveCredential(cred, password, passwordTouched) {
        if (saving)
            return
        saving = true
        var serial = panelSerial
        var set = { id: cred.id, username: cred.username, domain: cred.domain, savePassword: !!cred.savePassword }
        Store.run("upsert-credential", { credential: set }, function (answer) {
            saving = false
            var id = answer.id
            if (!cred.savePassword)
                Sessions.clearSecret("credential", id)
            else if (passwordTouched && password !== "")
                Sessions.setSecret("credential", id, password)
            say("Saved " + Store.credentialLabel(cred))
            if (serial === panelSerial)
                finishEdit()
        }, function () { saving = false })
    }

    function deleteCredential(id) {
        if (saving)
            return
        saving = true
        var serial = panelSerial
        var label = Store.credentialLabel(Store.credential(id))
        Store.run("remove-credential", { id: id }, function () {
            saving = false
            Sessions.clearSecret("credential", id)
            say("Removed " + label)
            if (serial === panelSerial)
                finishEdit()
        }, function () { saving = false })
    }

    function saveEdit(c, password, passwordTouched, gatewayPassword, gatewayPasswordTouched) {
        if (saving)
            return
        if (Store.full(c)) {
            say(Store.full(c), true)
            return
        }
        saving = true
        var serial = panelSerial
        // Whether a gateway password was saved before this edit: only then can there be one to clear.
        var before = c.id ? Store.get(c.id) : null
        var hadGatewayPassword = !!before && !!before.gatewaySavePassword
        var save = function (onFail) {
            // A quick connection kept as an ordinary one is one edit: saved, and gone from the quick ones.
            var saving_ = savingQuick
            var args = saving_ !== "" ? { id: saving_, connection: c } : { connection: c }
            Store.run(saving_ !== "" ? "save-quick" : "upsert", args, function (answer) {
                saving = false
                var id = answer.id
                if (savingQuick === saving_)
                    savingQuick = ""
                if (connectAfterSave) {
                    connectAfterSave = false
                    quickLaunch.target = id
                    quickLaunch.restart()
                }
                if (c.credential !== "custom" || !c.savePassword)
                    Sessions.clearSecret("connection", id) // no password of its own any more
                else if (passwordTouched && password !== "")
                    Sessions.setSecret("connection", id, password)
                if (!c.gatewaySavePassword || !String(c.gateway || "").trim()) {
                    if (hadGatewayPassword)
                        Sessions.clearSecret("gateway", id)
                }
                else if (gatewayPasswordTouched && gatewayPassword !== "")
                    Sessions.setSecret("gateway", id, gatewayPassword)
                say("Saved " + (c.name || c.host))
                // Only while the user is still in this editor: after Esc, or in another panel, the
                // save is done and said, and nothing else moves under them.
                if (serial !== panelSerial)
                    return
                if (query !== "" && !Format.matches(c, query))
                    query = ""
                if (filter !== "all" && filter !== "favourites" && filter !== "group:" + c.group)
                    filter = "all"
                selectedId = id
                finishEdit()
            }, onFail || function () { saving = false })
        }
        if (c.credential === "new")
            createCredential(c.username.trim(), String(c.domain || "").trim(), !!c.savePassword, password, function (credId) {
                c.credential = credId
                // If the save fails, the editor holds the set that was made: trying again reuses it.
                save(function () {
                    saving = false
                    if (serial === panelSerial)
                        editor.set("credential", credId)
                })
            })
        else
            save()
    }

    function deleteSelected() {
        if (selected && selected.quick) {
            var host = selected.host
            Store.run("forget-quick", { id: selected.id }, function () { say("Forgot " + host) })
            return
        }
        if (!selected)
            return
        if (!deleteArmed) {
            deleteArmed = true
            disarm.restart()
            say(inTrash ? "Press delete again to delete " + (selected.name || selected.host) + " for good, password included"
                        : "Press delete again to move " + (selected.name || selected.host) + " to Recently deleted", true)
            return
        }
        var c = selected
        deleteArmed = false
        if (inTrash) {
            Store.run("purge", { id: c.id }, function () {
                Sessions.clearSecret("connection", c.id)
                Sessions.clearSecret("gateway", c.id)
                say("Deleted " + (c.name || c.host) + " for good")
            })
            return
        }
        // The trash keeps it 30 days, keyring password included (the oldest go when it is full).
        Store.run("trash", { ids: [c.id], from: "local" }, function (answer) {
            var dropped = answer.dropped || []
            for (var i = 0; i < dropped.length; i++) {
                Sessions.clearSecret("connection", dropped[i])
                Sessions.clearSecret("gateway", dropped[i])
            }
            say("Moved " + (c.name || c.host) + " to Recently deleted (5, then r restores it)")
        })
    }

    function restoreSelected() {
        if (!selected || !inTrash)
            return
        var c = selected
        var full = Store.full(c)
        if (full) {
            say(full, true)
            return
        }
        Store.run("restore", { id: c.id }, function () { say("Restored " + (c.name || c.host)) })
    }

    function duplicateSelected() {
        if (selected && (selected.quick || selected.quickRow))
            return
        if (!selected)
            return
        if (Store.full({ group: selected.group })) {
            say(Store.full({ group: selected.group }), true)
            return
        }
        Store.run("duplicate", { id: selected.id }, function (answer) {
            selectedId = answer.id
            say("Duplicated")
        })
    }

    Timer { id: noticeTimer; interval: 4000; onTriggered: root.notice = "" }
    Timer { id: disarm; interval: 3000; onTriggered: root.deleteArmed = false }

    Connections {
        target: Sessions
        function onLogRequested(s) {
            root.logSession = s
            logView.forceActiveFocus()
        }
    }

    function showLog() {
        var list = selected ? Sessions.forConnection(selected.id) : []
        if (list.length > 0)
            Sessions.openLog(list[0])
        else
            say("No sessions yet for " + (selected ? selected.name : "this connection"))
    }

    function closeLog() {
        logSession = null
        if (currentTab === "home")
            root.takeKeys()
        else {
            var view = tabViews.itemAt(openTabs.indexOf(currentTab))
            if (view && view.item)
                view.item.focusDesktop()
        }
    }

    // Gives the keyboard back to the app's own keys (the handler below). Focusing this FocusScope
    // itself would hand the keys to whichever child had them last, even one hidden since (the
    // editor's name field after a save, the closed keymap sheet), which then swallowed typed keys
    // while arrows still reached the list.
    function takeKeys() {
        keyHome.forceActiveFocus()
    }
    Item { id: keyHome; focus: true }

    // The tab shown is a terminal: its hints are copy and paste, not ctrl+alt+del.
    readonly property bool currentIsSsh: {
        var list = Sessions.sessions
        for (var i = 0; i < list.length; i++)
            if (list[i].id === currentTab)
                return list[i].protocol === "ssh"
        return false
    }

    readonly property bool currentIsGliff: {
        var list = Sessions.sessions
        for (var i = 0; i < list.length; i++)
            if (list[i].id === currentTab)
                return list[i].protocol === "gliff"
        return false
    }

    // While an SSH session is shown, the window is tagged as a terminal for Hyprland, so Omarchy's
    // Super+V and Super+C paste and copy there (Shift+Insert, Ctrl+Insert) instead of sending Ctrl+V
    // and Ctrl+C, which a terminal reads as a character and an interrupt. RDP and VNC tabs get
    // Ctrl+V and Ctrl+C, as Windows wants.
    property bool taggedTerminal: false
    readonly property bool wantsTerminalTag: root.currentTab !== "home" && root.currentIsSsh
    onWantsTerminalTagChanged: terminalTagTimer.restart()
    Timer {
        id: terminalTagTimer
        interval: 150
        onTriggered: {
            if (root.wantsTerminalTag === root.taggedTerminal)
                return
            root.taggedTerminal = root.wantsTerminalTag
            Quickshell.execDetached([Sessions.bin, "terminal-tag", String(Quickshell.processId),
                                     root.wantsTerminalTag ? "on" : "off"])
        }
    }

    // The tab shown holds a session that has ended or failed: its hints are the panel's keys.
    readonly property bool currentEnded: {
        var list = Sessions.sessions
        for (var i = 0; i < list.length; i++)
            if (list[i].id === currentTab)
                return !Sessions.isActive(list[i])
        return false
    }

    // Where list-or-sidebar keys go on the connections tab.
    property string focusArea: "list"
    property int sidebarCursor: 0

    // Right Ctrl held, when it is the session key (Settings › Keyboard): its chords work here too.
    property bool hostHeld: false
    Keys.onReleased: function (event) {
        if (Keymap.isHostKey(event)) {
            root.hostHeld = false
            event.accepted = true
        }
    }

    // Every key here goes through Keymap.qml, the same table the keymap sheet (?) draws.
    Keys.onPressed: function (event) {
        if (Keymap.isHostKey(event)) {
            root.hostHeld = true
            event.accepted = true
            return
        }
        if (root.currentTab !== "home")
            return
        // The settings panel owns the keys while it is open.
        if (settingsPanel.opened || aboutCard.opened || groupPicker.opened || quickCard.opened || importCard.opened) {
            event.accepted = true
            return
        }
        // Alt+1…9 picks a tab by number: one row in the table, nine keys.
        if ((event.modifiers & Qt.AltModifier) && event.key >= Qt.Key_1 && event.key <= Qt.Key_9) {
            var tabs = root.tabIds()
            if (event.key - Qt.Key_1 < tabs.length)
                root.showTab(tabs[event.key - Qt.Key_1])
            event.accepted = true
            return
        }
        // With an editor or the log open only the app-wide keys apply; the rest are theirs.
        var context = root.busy || root.logSession ? "none" : root.focusArea
        var action = Keymap.match(event, context, root.hostHeld)
        if (action === "")
            return
        root.runAction(action)
        event.accepted = true
    }

    function focusList() {
        focusArea = "list"
        root.takeKeys()
    }

    function runAction(action) {
        var sidebarEntry = sidebar.entries[sidebarCursor]
        // The "Connect to …" row and quick connections take only what fits them: a quick one is
        // saved with s (or e) and forgotten with delete; the rest waits until it is saved.
        if (selected && (selected.quickRow || selected.quick)
                && ["edit", "duplicate", "delete", "favourite", "moveGroup", "groupSettings"].indexOf(action) >= 0) {
            if (selected.quickRow)
                say("Press ⏎ to connect to it")
            else if (action === "edit" || action === "groupSettings")
                saveQuickSelected()
            else if (action === "delete") {
                var forgotten = selected.host
                Store.run("forget-quick", { id: selected.id }, function () { say("Forgot " + forgotten) })
            } else
                say("Save it as a connection first: s")
            return
        }
        // In the trash a connection can only come back or go for good.
        if (inTrash && ["connect", "edit", "duplicate", "favourite", "log", "groupSettings"].indexOf(action) >= 0) {
            if (action === "connect")
                restoreSelected()
            else if (selected)
                say("In Recently deleted: press r to restore it first")
            return
        }
        switch (action) {
        case "settings": settingsPanel.open(); break
        // Straight to the file chooser; without one, to the path field in Settings › Import & export.
        case "importConnections":
            if (Sync.noChooser) settingsPanel.open("transfer"); else Sync.importVia("")
            break
        case "exportConnections":
            if (Sync.noChooser) settingsPanel.open("transfer"); else Sync.exportVia("")
            break
        case "importRemmina":
            if (Sync.remminaFolders.length > 0) Sync.importRemmina(); else say("No Remmina profiles here (~/.local/share/remmina)")
            break
        case "import1Remote":
            if (Sync.noChooser) settingsPanel.open("transfer"); else Sync.import1Remote()
            break
        case "importSshConfig":
            if (Sync.sshConfigFound) Sync.importSshConfig(); else say("There is no ~/.ssh/config")
            break
        case "restore": if (inTrash) restoreSelected(); else say("Restore works in Recently deleted (5)"); break
        case "filterTrash":
            if (trashCount > 0) filter = "trash"
            else say("Recently deleted is empty")
            break
        case "connect": connect(); break
        case "quickConnect": openQuick(); break
        case "down": move(1); break
        case "up": move(-1); break
        case "first": move(-1e6); break
        case "last": move(1e6); break
        case "new": startNew(); break
        case "edit": startEdit(); break
        case "duplicate": duplicateSelected(); break
        case "delete": deleteSelected(); break
        case "favourite": if (selected) Store.toggleFavourite(selected.id); break
        case "log": showLog(); break
        case "browse":
            if (selected && selected.protocol === "ssh" && !inTrash)
                Sessions.browse(selected.id)
            else
                say("Files are for SSH connections")
            break
        case "unmount":
            if (selected && selected.protocol === "ssh" && Sessions.isMounted(selected.id))
                Sessions.unmountFiles(selected.id)
            else
                say("No files of this connection are mounted")
            break
        case "moveGroup":
            if (selected && !inTrash)
                groupPicker.open(selected.name || selected.host, selected.group)
            break
        case "groupSettings":
            if (selected && selected.group)
                openGroup(selected.group)
            else
                say("This connection is not in a group")
            break
        case "search":
            showTab("home")
            search.forceActiveFocus()
            search.selectAll()
            break
        case "clear":
            if (deleteArmed) deleteArmed = false
            else if (query !== "") query = ""
            else if (filter !== "all") filter = "all"
            break
        case "filterAll": filter = "all"; break
        case "filterFavourites": filter = "favourites"; break
        case "filterRecent": filter = "recent"; break
        case "filterActive": filter = "active"; break
        case "newCredential": openCredential(""); break
        case "focusSidebar":
            focusArea = "sidebar"
            sidebarCursor = Math.max(0, sidebar.indexOf(filter.indexOf("group:") === 0 ? "group" : "filter",
                                                        filter.indexOf("group:") === 0 ? filter.slice(6) : filter))
            break
        case "focusList": focusList(); break
        case "sidebarDown": sidebarCursor = Math.min(sidebar.entries.length - 1, sidebarCursor + 1); break
        case "sidebarUp": sidebarCursor = Math.max(0, sidebarCursor - 1); break
        case "sidebarOpen":
            if (!sidebarEntry) break
            if (sidebarEntry.kind === "filter") { filter = sidebarEntry.value; focusList() }
            else if (sidebarEntry.kind === "group") { filter = "group:" + sidebarEntry.value; focusList() }
            else if (sidebarEntry.kind === "credential") openCredential(sidebarEntry.value)
            else if (sidebarEntry.kind === "newGroup") openGroup("")
            else if (sidebarEntry.kind === "update") Updates.install()
            else if (sidebarEntry.kind === "pluginInstall") Updates.installPlugin()
            else if (sidebarEntry.kind === "pluginUpdate") Updates.updatePlugin()
            else openCredential("")
            break
        case "sidebarDismiss":
            if (sidebarEntry && sidebarEntry.kind === "pluginInstall") {
                Updates.declinePlugin(true)
                say("Bar plugin offer hidden; ? → \"Show the bar plugin offer again\" brings it back")
            }
            break
        case "pluginOffer":
            Updates.declinePlugin(false)
            say(Updates.pluginMissing ? "Bar plugin offer shown again" : "The bar plugin is installed already")
            break
        case "sidebarSettings":
            if (sidebarEntry && sidebarEntry.kind === "group") openGroup(sidebarEntry.value)
            else if (sidebarEntry && sidebarEntry.kind === "credential") openCredential(sidebarEntry.value)
            break
        case "pin": togglePinned(); break
        case "nextTab": cycleTab(1); break
        case "previousTab": cycleTab(-1); break
        case "keys": keymapSheet.open(); break
        }
    }

    // The window's ground. On glass the body draws none: each region draws its own
    // (Theme.ground), since two see-through planes over each other would add up.
    Rectangle {
        anchors.fill: parent
        color: Theme.glass.on ? "transparent" : Theme.background
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        // Header: tabs, then search and new while on the connections tab.
        Rectangle {
            id: header
            Layout.fillWidth: true
            implicitHeight: tabBar.implicitHeight
            color: Theme.ground(Theme.surface)

            RowLayout {
                anchors.fill: parent
                anchors.rightMargin: Theme.gap
                spacing: Theme.gap
                TabBar {
                    id: tabBar
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    current: root.currentTab
                    // A split is one tab: the active pane's state, a ring from any pane, and its first
                    // pane's name, which stays the same as you move between them.
                    tabs: root.tabGroups.map(function (g) {
                        var s = root.tabSession(g.active)
                        if (!s)
                            return null
                        var rings = g.ids.filter(function (id) { return !!Sessions.ringing[id] })
                        var progress = Sessions.progress[g.active] || null
                        for (var i = 0; i < g.ids.length && !progress; i++)
                            progress = Sessions.progress[g.ids[i]] || null
                        return { id: s.id, title: Sessions.bellTitle(rings[0] || s.id, (root.tabSession(g.ids[0]) || s).name), state: s.state,
                                 ringing: rings.length > 0, progress: progress, panes: g.ids.length }
                    }).filter(function (t) { return !!t })
                    onPicked: function (id) { root.showTab(id) }
                    onClosed: function (id) { root.closeWholeTab(id) }
                    canAdd: root.currentIsSsh
                    onAdded: function (x, y) { root.openAddMenu(x, y) }
                }
                Rectangle {
                    Layout.preferredWidth: Theme.chrome - 6
                    Layout.preferredHeight: Theme.chrome - 6
                    radius: Theme.radius
                    color: root.pinned ? Theme.selection : pinMouse.containsMouse ? Theme.hover : "transparent"
                    Glyph {
                        anchors.centerIn: parent
                        text: "\uf08d"
                        size: Theme.caption
                        color: root.pinned ? Theme.accent : Theme.muted
                        rotation: root.pinned ? 0 : 45
                    }
                    MouseArea {
                        id: pinMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: root.togglePinned()
                    }
                }
                ActionButton {
                    visible: root.currentTab === "home"
                    Layout.preferredHeight: Theme.chrome - 6
                    fontSize: Theme.caption
                    icon: "\u{f0241}"
                    text: "Quick connect"
                    hint: "o"
                    onClicked: root.openQuick()
                }
                ActionButton {
                    visible: root.currentTab === "home"
                    Layout.preferredHeight: Theme.chrome - 6
                    fontSize: Theme.caption
                    icon: "\uf067"
                    text: "New"
                    hint: "n"
                    onClicked: root.startNew()
                }
                Input {
                    id: search
                    maximumLength: Limits.address
                    visible: root.currentTab === "home"
                    Layout.preferredWidth: Math.min(260, root.width * 0.22)
                    Layout.preferredHeight: Theme.chrome - 6
                    width: Layout.preferredWidth
                    verticalPadding: 0
                    font.pixelSize: Theme.caption
                    placeholderText: "/  search"
                    text: root.query
                    onTextEdited: root.query = text
                    Keys.onPressed: function (event) {
                        if (event.key === Qt.Key_L && (event.modifiers & Qt.ControlModifier)) {
                            root.openQuick()
                            event.accepted = true
                        } else if (event.key === Qt.Key_Escape) {
                            root.query = ""
                            root.takeKeys()
                            event.accepted = true
                        } else if (event.key === Qt.Key_Down || event.key === Qt.Key_Return || event.key === Qt.Key_Enter) {
                            root.takeKeys()
                            if (event.key !== Qt.Key_Down && root.shown.length === 1)
                                root.connect(root.shown[0].id)
                            event.accepted = true
                        }
                    }
                }
                // Settings, as in Flea: after a short divider, at the far right.
                Rectangle {
                    Layout.preferredWidth: 1
                    Layout.preferredHeight: Theme.chrome - 12
                    color: Theme.foreground
                    opacity: 0.12
                }
                Rectangle {
                    Layout.preferredWidth: Theme.chrome - 6
                    Layout.preferredHeight: Theme.chrome - 6
                    radius: Theme.radius
                    color: settingsPanel.opened ? Theme.selection : settingsMouse.containsMouse ? Theme.hover : "transparent"
                    SettingsGlyph {
                        anchors.centerIn: parent
                        size: Theme.caption + 3
                        color: settingsPanel.opened ? Theme.accent : settingsMouse.containsMouse ? Theme.foreground : Theme.muted
                    }
                    MouseArea {
                        id: settingsMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: settingsPanel.opened ? settingsPanel.close() : settingsPanel.open()
                    }
                }
            }
            Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.foreground; opacity: 0.12 }
        }

        Item {
            id: content
            Layout.fillWidth: true
            Layout.fillHeight: true

        RowLayout {
            anchors.fill: parent
            visible: root.currentTab === "home"
            spacing: 0

            Sidebar {
                id: sidebar
                focused: root.focusArea === "sidebar" && !root.busy && root.activeFocus
                cursor: root.sidebarCursor
                Layout.preferredWidth: 210
                Layout.fillHeight: true
                filter: root.filter
                editingGroup: root.editingGroup
                creatingGroup: root.editingGroup === root.newGroup
                editingCredential: root.editingCredential
                onPicked: function (f) { if (root.busy) root.finishEdit(); root.filter = f; root.takeKeys() }
                onGroupSettingsRequested: function (name) { root.openGroup(name) }
                dragging: root.dragging !== null
                dragGroup: root.dragging ? root.dragging.group || "" : ""
                onDroppedOnGroup: function (name) { root.dropOnGroup(name) }
                onCredentialRequested: function (id) { root.openCredential(id) }
                onAboutRequested: aboutCard.open()
            }
            Rectangle { Layout.fillHeight: true; width: 1; color: Theme.hairline }

            Item {
                Layout.fillWidth: true
                Layout.fillHeight: true

                // The list's ground on glass (off glass the body's shows through).
                Rectangle {
                    anchors.fill: parent
                    visible: Theme.glass.on
                    color: Theme.ground(Theme.background)
                }

                ConnectionList {
                    id: list
                    anchors.fill: parent
                    model: root.shown
                    grouped: root.grouped
                    selectedId: root.selectedId
                    onPicked: function (id) { if (!root.busy) { root.selectedId = id; root.focusList() } }
                    onActivated: function (id) { if (!root.busy) { root.selectedId = id; root.connect(id) } }
                    rowDragging: root.dragging !== null
                    dragGroup: root.dragging ? root.dragging.group || "" : ""
                    onRowDragStarted: function (id) { root.dragFrom(id) }
                    onDragMoved: function (x, y) { root.dragTo(x, y) }
                    onRowDragEnded: root.dragDone()
                    onDroppedOnGroup: function (name) { root.dropOnGroup(name) }
                }

                Column {
                    anchors.centerIn: parent
                    visible: root.shown.length === 0 && Store.connections.length > 0
                    spacing: Theme.gap
                    Text {
                        textFormat: Text.PlainText
                        anchors.horizontalCenter: parent.horizontalCenter
                        text: root.query !== "" ? "No match for “" + root.query + "”" : "Nothing here yet"
                        color: Theme.muted
                        font.family: Theme.font
                        font.pixelSize: Theme.body
                    }
                    Text {
                        textFormat: Text.PlainText
                        anchors.horizontalCenter: parent.horizontalCenter
                        text: "esc to clear"
                        color: Theme.muted
                        font.family: Theme.font
                        font.pixelSize: Theme.caption
                    }
                }
            }

            Rectangle { Layout.fillHeight: true; width: 1; color: Theme.hairline }

            Item {
                Layout.preferredWidth: root.busy ? Math.max(460, Math.min(600, root.width * 0.46))
                                                    : Math.max(340, Math.min(440, root.width * 0.36))
                Layout.fillHeight: true

                Detail {
                    anchors.fill: parent
                    visible: !root.busy
                    connection: root.selected
                    deleteArmed: root.deleteArmed
                    onConnectRequested: root.connect()
                    onEditRequested: root.startEdit()
                    onDuplicateRequested: root.duplicateSelected()
                    onDeleteRequested: root.deleteSelected()
                    onRestoreRequested: root.restoreSelected()
                    onFavouriteRequested: root.runAction("favourite")
                    onNewRequested: root.startNew()
                    onSaveQuickRequested: root.saveQuickSelected()
                }
                Editor {
                    id: editor
                    saving: root.saving
                    anchors.fill: parent
                    visible: root.editing
                    focus: root.editing
                    onSaved: function (c, password, touched, gatewayPassword, gatewayTouched) {
                        root.saveEdit(c, password, touched, gatewayPassword, gatewayTouched)
                    }
                    onCancelled: { root.savingQuick = ""; root.connectAfterSave = false; root.finishEdit() }
                }
                GroupEditor {
                    id: groupEditor
                    saving: root.saving
                    anchors.fill: parent
                    visible: root.editingGroup !== ""
                    focus: visible
                    onSaved: function (from, name, credential, newCredential, settings, apply) {
                        root.saveGroup(from, name, credential, newCredential, settings, apply)
                    }
                    onDeleted: function (name) { root.deleteGroup(name) }
                    onCancelled: { root.pendingGroupMove = []; root.finishEdit() }
                }
                CredentialEditor {
                    id: credentialEditor
                    saving: root.saving
                    anchors.fill: parent
                    visible: root.editingCredential !== ""
                    focus: visible
                    onSaved: function (cred, password, touched) { root.saveCredential(cred, password, touched) }
                    onDeleted: function (id) { root.deleteCredential(id) }
                    onCancelled: root.finishEdit()
                }
            }
        }

            PinnedList {
                width: root.dockWidth
                height: parent.height
                visible: root.dockWidth > 0 && root.currentTab !== "home"
                // Every connection, whatever the connections tab is searching or showing.
                model: Store.connections.slice().sort(root.byName)
                currentConnection: {
                    for (var i = 0; i < root.tabSessions.length; i++)
                        if (root.tabSessions[i].id === root.currentTab)
                            return root.tabSessions[i].connection
                    return ""
                }
                onUnpin: root.togglePinned()
                onSwitchRequested: function (id) { root.connect(id) }
                onConnectRequested: function (id) { root.connect(id) }
            }

            // Where session tabs draw: right of the docked list while pinned. Sized the same on
            // the connections tab, so a new session starts at the size it will be shown at.
            Item {
                id: sessionArea
                anchors.fill: parent
                anchors.leftMargin: root.dockWidth

                // A remote desktop and the area around it stay opaque on glass. An SSH tab's terminal
                // draws its own see-through background (SessionView).
                Rectangle {
                    anchors.fill: parent
                    visible: Theme.glass.on && root.currentTab !== "home" && !root.currentIsSsh
                    color: Theme.background
                }

                // One view per open tab, kept alive while hidden so switching is instant. Loaded by
                // URL so a missing native plugin breaks only the tabs, not the whole window.
                // ScriptModel: a split, a close or a new tab leaves the other views as they are.
                Repeater {
                    id: tabViews
                    model: ScriptModel { values: root.openTabs }
                    delegate: Loader {
                        id: tabLoader
                        required property string modelData
                        readonly property var session: {
                            for (var i = 0; i < root.tabSessions.length; i++)
                                if (root.tabSessions[i].id === modelData)
                                    return root.tabSessions[i]
                            return null
                        }
                        // Its place in the split (none: the whole area), kept while the tab is
                        // hidden so that switching to it is instant.
                        readonly property var split: { root.splits; return root.splitOf(modelData) }
                        readonly property bool zoomed: !!split && split.zoomed && split.active === modelData
                        readonly property var rect: !split || zoomed ? null
                            : Splits.rects(split.tree, 0, 0, sessionArea.width, sessionArea.height, 1)[modelData]
                        x: rect ? rect.x : 0
                        y: rect ? rect.y : 0
                        width: rect ? rect.width : sessionArea.width
                        height: rect ? rect.height : sessionArea.height
                        readonly property bool onScreen: {
                            if (root.currentTab === modelData)
                                return true
                            var s = root.currentTab === "home" ? null : root.splitOf(root.currentTab)
                            return !!s && !s.zoomed && Splits.leaves(s.tree).indexOf(modelData) >= 0
                        }
                        visible: onScreen
                        focus: root.currentTab === modelData
                        // A click in a pane, or its view getting the keyboard any other way.
                        onActiveFocusChanged: if (activeFocus && visible && root.currentTab !== modelData
                                                  && root.panesOf(root.currentTab).indexOf(modelData) >= 0)
                            root.showTab(modelData)
                        property int made: 0 // for tests: which creation this view was
                        source: Qt.resolvedUrl("SessionView.qml")
                        onLoaded: {
                            made = ++root.viewsMade
                            item.session = Qt.binding(function () { return tabLoader.session })
                            item.pane = Qt.binding(function () { return tabLoader.split !== null })
                            item.shown = Qt.binding(function () { return tabLoader.onScreen && root.currentTab !== "home" })
                            item.current = Qt.binding(function () { return root.currentTab === tabLoader.modelData })
                            item.menuRequested.connect(function (x, y, selection) { root.openPaneMenu(tabLoader.modelData, x, y, selection) })
                            item.reconnectRequested.connect(function () { root.reconnect(tabLoader.session) })
                            item.closeRequested.connect(function () { root.closeTab(tabLoader.modelData) })
                            item.navigate.connect(function (where) {
                                if (where === "keys") keymapSheet.open()
                                else if (where === "quick") root.openQuick("")
                            else if (where === "window") root.popOut(tabLoader.modelData)
                            else if (where === "tab") return
                                else if (where === "another") root.openAnother(tabLoader.session)
                                else if (where.indexOf("split:") === 0) root.splitPane(tabLoader.session, where.slice(6))
                                else if (where.indexOf("pane:") === 0) root.focusPane(where.slice(5))
                                else if (where.indexOf("nudge:") === 0) root.nudgePane(where.split(":")[1], parseInt(where.split(":")[2]))
                                else if (where === "zoom") root.toggleZoom()
                                else if (where === "home") root.showTab("home")
                                else root.cycleTab(where === "next" ? 1 : -1)
                            })
                            item.toggleFullscreen.connect(root.toggleFullscreen)
                            item.togglePinned.connect(root.togglePinned)
                        }
                        Column {
                            anchors.centerIn: parent
                            visible: tabLoader.status === Loader.Error
                            spacing: Theme.gap
                            Text {
                                textFormat: Text.PlainText
                                text: "Sessions cannot be shown in a tab: the native renderer is not built."
                                color: Theme.urgent
                                font.family: Theme.font
                                font.pixelSize: Theme.body
                            }
                            Text {
                                textFormat: Text.PlainText
                                text: "Run ./install.sh, or set this connection to open in a window."
                                color: Theme.muted
                                font.family: Theme.font
                                font.pixelSize: Theme.small
                            }
                        }
                    }
                }

                // The lines between a split's panes, dragged to resize. The model is a count, so a
                // drag keeps the item (and its grab) while the divider moves.
                Repeater {
                    model: root.currentDividers.length
                    delegate: Rectangle {
                        id: divider
                        required property int index
                        readonly property var at: root.currentDividers[index] || null
                        readonly property bool upright: !!at && at.dir === "row"
                        visible: !!at
                        x: at ? at.x : 0
                        y: at ? at.y : 0
                        width: at ? at.width : 0
                        height: at ? at.height : 0
                        z: 2
                        color: Theme.hairline
                        MouseArea {
                            anchors.fill: parent
                            anchors.leftMargin: divider.upright ? -4 : 0
                            anchors.rightMargin: divider.upright ? -3 : 0
                            anchors.topMargin: divider.upright ? 0 : -4
                            anchors.bottomMargin: divider.upright ? 0 : -3
                            hoverEnabled: true
                            preventStealing: true
                            cursorShape: divider.upright ? Qt.SplitHCursor : Qt.SplitVCursor
                            onPositionChanged: function (mouse) {
                                if (!pressed || !divider.at)
                                    return
                                var p = mapToItem(sessionArea, mouse.x, mouse.y)
                                var a = divider.at.area
                                root.dragDivider(divider.at.path, divider.upright ? (p.x - a.x) / (a.width - 1)
                                                                                  : (p.y - a.y) / (a.height - 1))
                            }
                        }
                    }
                }
            }
        }

        StatusBar {
            info: root.debugStats || (root.currentIsGliff && !root.currentEnded ? (Sessions.stats[root.currentTab] || "") : "")
            id: statusBar
            Layout.fillWidth: true
            // A broken connections.json stays on screen: nothing is saved until it is fixed.
            notice: root.notice || (!Store.broken ? "" : Store.copied
                ? "connections.json could not be read: nothing is saved until it is fixed (a copy is in connections.json.broken)"
                : "connections.json could not be read: nothing is saved until it can be")
            noticeIsError: root.notice ? root.noticeIsError : Store.broken
            hints: root.currentTab !== "home" && root.currentEnded
                       ? [["⏎", "reconnect"], ["l", "log"], ["w", root.currentInSplit ? "close pane" : "close tab"],
                          ["ctrl+alt+home", "connections"], ["ctrl+alt+pgup/pgdn", "tabs"]]
                          .concat(root.currentInSplit ? [["ctrl+alt+arrows", "panes"]] : [], [["ctrl+alt+k", "keys"]])
                 : root.currentTab !== "home" ? [["ctrl+alt+home", "connections"], ["ctrl+alt+pgup/pgdn", "tabs"],
                                                 ["ctrl+alt+w", root.currentInSplit ? "close pane" : "close tab"]]
                                                .concat(root.currentIsSsh ? [["ctrl+shift+c/v", "copy/paste"], ["ctrl+shift+o/e", "split"]]
                                                                              .concat(root.currentInSplit ? [["ctrl+alt+arrows", "panes"]] : [])
                                                        : root.currentIsGliff ? [Format.gliffKeyHint(Sessions.capturedSession === root.currentTab)]
                                                        : [["ctrl+alt+end", "ctrl+alt+del"]])
                                                .concat([["ctrl+alt+⏎", "fullscreen"], ["ctrl+alt+o", "own window"], ["ctrl+alt+p", root.pinned ? "unpin" : "pin"], ["ctrl+alt+k", "keys"]])
                 : root.logSession ? [["w", "warnings only"], ["j k", "scroll"], ["G", "end"], ["esc", "close"]]
                 : root.busy ? [["tab", "next field"], ["←→", "choose"], ["space", "toggle"], ["ctrl+s", "save"], ["esc", "cancel"], ["f1", "keys"]]
                 : root.focusArea === "sidebar" ? [["j k", "move"], ["⏎", "open"], ["s", "group settings"], ["tab", "list"], ["?", "keys"]]
                 : root.inTrash ? [["r", "restore"], ["del del", "delete for good"], ["1", "all connections"], [",", "settings"], ["?", "keys"]]
                 : root.selected && root.selected.quickRow ? [["⏎", "connect"], ["j k", "move"], ["/", "search"], ["?", "keys"]]
                 : root.selected && root.selected.quick ? [["⏎", "connect"], ["s", "save"], ["del", "forget"], ["/", "search"], ["tab", "sidebar"], ["?", "keys"]]
                 : [["⏎", "connect"], ["n", "new"], ["e", "edit"], ["s", "group"], ["/", "search"], ["tab", "sidebar"], [",", "settings"], ["?", "keys"]]
        }
    }

    // The log covers everything right of the sidebar, between header and status bar.
    LogView {
        id: logView
        visible: root.logSession !== null
        session: root.logSession
        x: root.currentTab === "home" ? 211 : root.dockWidth
        y: header.height
        width: root.width - x
        height: root.height - header.height - statusBar.height
        onClosed: root.closeLog()
    }

    // Sync runs beside the window; it waits while an editor is open and speaks in the status bar.
    Binding { target: Sync; property: "paused"; value: root.busy }
    Connections {
        target: Sync
        function onNotice(text, isError) { root.say(text, isError) }
    }

    // A synced file that would move many connections to the trash at once: the user decides.
    Rectangle {
        id: deletionCard
        visible: !!Sync.pending
        z: 95
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: Theme.control * 2
        width: Math.min(560, parent.width - 2 * Theme.panelPad)
        height: cardBody.implicitHeight + 2 * Theme.panelPad
        radius: Theme.radius
        color: Theme.surface
        border.width: 1
        border.color: Theme.warning
        ColumnLayout {
            id: cardBody
            x: Theme.panelPad
            y: Theme.panelPad
            width: parent.width - 2 * Theme.panelPad
            spacing: Theme.gap
            Text {
                textFormat: Text.PlainText
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                text: Sync.pending ? Sync.pending.ids.length + " connections were deleted on " + Sync.pending.system : ""
                color: Theme.foreground
                font.family: Theme.font
                font.pixelSize: Theme.title
                font.bold: true
            }
            Text {
                textFormat: Text.PlainText
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                text: Sync.pending ? Sync.pending.names.join(", ")
                      + ".\n\nThat is a lot at once, so nothing happened yet. Move them to Recently deleted here too "
                      + "(restorable for 30 days), or keep them: they then go back to " + Sync.pending.system + "." : ""
                color: Theme.muted
                font.family: Theme.font
                font.pixelSize: Theme.small
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.gap
                Item { Layout.fillWidth: true }
                ActionButton { text: "Keep them"; onClicked: Sync.confirmPending(false) }
                ActionButton { danger: true; text: "Move to trash"; onClicked: Sync.confirmPending(true) }
            }
        }
    }

    // GVFS's folder layer is gone (Omarchy's suspend hook, omacom/omarchy#5214, fix pending in
    // PR #14496): restarting gvfs-daemon brings it back, but disconnects other network locations,
    // so only on the user's say-so.
    property string gvfsFor: ""

    // An SSH session that ended where no "Disconnected" panel is left to ask (its tab closed, its
    // own window closed): with Settings › SSH › After a session = Ask, the manager asks here,
    // once the last session to that connection is gone and its files are still mounted.
    property var filesAsk: []      // connection ids to ask about
    property var activeSsh: ({})   // session id -> connection id, as last seen running
    Connections {
        target: Sessions
        function onSessionsChanged() {
            var now = {}
            var ended = []
            var list = Sessions.sessions
            for (var i = 0; i < list.length; i++) {
                var s = list[i]
                if (s.protocol !== "ssh")
                    continue
                if (Sessions.isActive(s))
                    now[s.id] = s.connection
                else if (root.activeSsh[s.id] !== undefined
                         && root.openTabs.indexOf(s.id) < 0 && !(s.view === "window" && s.viewer))
                    ended.push(s.connection)
            }
            root.activeSsh = now
            if (ended.length > 0 && (Store.ui.sftpOnEnd || "ask") === "ask") {
                root.filesAsk = root.filesAsk.concat(ended.filter(function (c) { return root.filesAsk.indexOf(c) < 0 }))
                Sessions.refreshMounts()
            }
        }
    }
    // Asked about: mounted, and no session to it running any more.
    readonly property string filesAskFor: {
        Sessions.mountedFiles; Sessions.sessions
        for (var i = 0; i < filesAsk.length; i++)
            if (Sessions.isMounted(filesAsk[i]) && Sessions.activeFor(filesAsk[i]).length === 0)
                return filesAsk[i]
        return ""
    }
    function filesAnswered(id) {
        filesAsk = filesAsk.filter(function (c) { return c !== id })
    }
    Rectangle {
        visible: root.filesAskFor !== "" && root.gvfsFor === ""
        z: 96
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: Theme.control * 2
        width: Math.min(520, parent.width - 2 * Theme.panelPad)
        height: filesAskBody.implicitHeight + 2 * Theme.panelPad
        radius: Theme.radius
        color: Theme.surface
        border.width: 1
        border.color: Theme.hairline
        RowLayout {
            id: filesAskBody
            x: Theme.panelPad
            y: Theme.panelPad
            width: parent.width - 2 * Theme.panelPad
            spacing: Theme.gap
            Text {
                textFormat: Text.PlainText
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                text: { var c = Store.get(root.filesAskFor); return "Files of " + (c ? (c.name || c.host) : "it") + " are still mounted" }
                color: Theme.foreground
                font.family: Theme.font
                font.pixelSize: Theme.small
            }
            ActionButton { text: "Keep"; onClicked: root.filesAnswered(root.filesAskFor) }
            ActionButton { primary: true; text: "Unmount"; onClicked: { var id = root.filesAskFor; Sessions.unmountFiles(id); root.filesAnswered(id) } }
        }
    }
    Connections {
        target: Sessions
        function onFilesNotice(text, isError) { root.say(text, isError) }
        function onFilesNeedGvfs(id) { root.gvfsFor = id }
    }
    Rectangle {
        visible: root.gvfsFor !== ""
        z: 96
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: Theme.control * 2
        width: Math.min(600, parent.width - 2 * Theme.panelPad)
        height: gvfsBody.implicitHeight + 2 * Theme.panelPad
        radius: Theme.radius
        color: Theme.surface
        border.width: 1
        border.color: Theme.warning
        ColumnLayout {
            id: gvfsBody
            x: Theme.panelPad
            y: Theme.panelPad
            width: parent.width - 2 * Theme.panelPad
            spacing: Theme.gap
            Text {
                textFormat: Text.PlainText
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                text: "The files can't open as a folder"
                color: Theme.foreground
                font.family: Theme.font
                font.pixelSize: Theme.title
                font.bold: true
            }
            Text {
                textFormat: Text.PlainText
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                text: "GVFS's folder layer is gone since the last suspend (a known Omarchy issue, fixed in a pending "
                      + "update). Restarting GVFS brings it back; other network locations that are open now (SMB and "
                      + "the like) disconnect."
                color: Theme.muted
                font.family: Theme.font
                font.pixelSize: Theme.small
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.gap
                Item { Layout.fillWidth: true }
                ActionButton { text: "Cancel"; onClicked: root.gvfsFor = "" }
                ActionButton { primary: true; text: "Restart GVFS"; onClicked: { Sessions.restartGvfs(root.gvfsFor); root.gvfsFor = "" } }
            }
        }
    }

    // Another system changed where connections that sign in here point: the credentials would go
    // to the new address, so nothing changed yet (bin/omaremote-session, ADDRESS_KEYS and
    // SHARING_KEYS).
    Rectangle {
        visible: Sync.pendingAddress.length > 0 && !Sync.pending
        z: 95
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: Theme.control * 2
        width: Math.min(620, parent.width - 2 * Theme.panelPad)
        height: addressBody.implicitHeight + 2 * Theme.panelPad
        radius: Theme.radius
        color: Theme.surface
        border.width: 1
        border.color: Theme.warning
        ColumnLayout {
            id: addressBody
            x: Theme.panelPad
            y: Theme.panelPad
            width: parent.width - 2 * Theme.panelPad
            spacing: Theme.gap
            Text {
                textFormat: Text.PlainText
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                text: Sync.pendingAddress.length === 1
                      ? Sync.pendingAddress[0].system + " changed where " + Sync.pendingAddress[0].name
                        + " connects or what it shares"
                      : (Sync.pendingAddress.length > 0 ? Sync.pendingAddress[0].system : "") + " changed where "
                        + Sync.pendingAddress.length + " connections connect or what they share"
                color: Theme.foreground
                font.family: Theme.font
                font.pixelSize: Theme.title
                font.bold: true
            }
            Text {
                textFormat: Text.PlainText
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                text: Sync.pendingAddress.map(function (x) { return x.name + ":  " + x.from + "  →  " + x.to }).join("\n")
                color: Theme.foreground
                font.family: Theme.font
                font.pixelSize: Theme.small
            }
            Text {
                textFormat: Text.PlainText
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                text: "This system signs in there with a saved password, a credential set or an SSH key, which "
                      + "would then go to the new address, or would share your home folder or microphone with it. "
                      + "Accept it only if you made this change yourself; keep yours and it goes back to the other "
                      + "systems."
                color: Theme.muted
                font.family: Theme.font
                font.pixelSize: Theme.small
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.gap
                Item { Layout.fillWidth: true }
                ActionButton { text: "Keep mine"; onClicked: Sync.confirmAddress(false) }
                ActionButton { primary: true; text: "Accept"; onClicked: Sync.confirmAddress(true) }
            }
        }
    }

    SettingsPanel {
        id: settingsPanel
        anchors.fill: parent
        z: 90
        onClosed: {
            if (root.currentTab === "home" && !root.busy)
                root.takeKeys()
            else
                root.refocus()
        }
    }

    ImportCard {
        id: importCard
        anchors.fill: parent
        z: 96
        onClosed: settingsPanel.opened ? settingsPanel.forceActiveFocus() : root.takeKeys()
    }

    GroupPicker {
        id: groupPicker
        anchors.fill: parent
        z: 90
        onChosen: function (value) { root.chooseGroup(value) }
        onClosed: root.takeKeys()
    }

    // What follows the pointer while a connection is dragged onto a group. Its corner is the
    // pointer: that is where the groups look for it.
    Item {
        id: dragProxy
        z: 200
        visible: root.draggingId !== ""
        Drag.active: root.draggingId !== ""
        Drag.keys: ["connection"]
        Rectangle {
            x: 14
            y: 6
            width: dragLabel.implicitWidth + 2 * Theme.padX
            height: dragLabel.implicitHeight + Theme.gap
            radius: Theme.radius
            color: Theme.surface
            border.width: 1
            border.color: Theme.accent
            Text {
                textFormat: Text.PlainText
                id: dragLabel
                anchors.centerIn: parent
                text: root.dragging ? (root.dragging.name || root.dragging.host) : ""
                color: Theme.foreground
                font.family: Theme.font
                font.pixelSize: Theme.small
            }
        }
    }

    QuickConnectCard {
        id: quickCard
        anchors.fill: parent
        z: 90
        onConnectRequested: function (spec) { root.quickCardConnect(spec) }
        onClosed: root.takeKeys()
    }

    AboutCard {
        id: aboutCard
        anchors.fill: parent
        z: 90
        onClosed: {
            if (root.currentTab === "home" && !root.busy)
                root.takeKeys()
            else
                root.refocus()
        }
    }

    ActionMenu {
        id: actionMenu
        anchors.fill: parent
        z: 97
        onChosen: function (action, target) { root.menuChosen(action, target) }
        onClosed: root.refocus()
    }

    // The keymap sheet covers the whole window.
    KeymapSheet {
        id: keymapSheet
        anchors.fill: parent
        z: 100
        onRun: function (action) {
            root.takeKeys()
            root.runAction(action)
        }
        onClosed: {
            if (root.currentTab === "home" && !root.busy)
                root.takeKeys()
            else
                root.refocus()
        }
    }

    // The right-click menu of a terminal, at the pointer (window coordinates). The answer to a
    // click comes later: nothing when the keyboard has gone to another pane since.
    function openPaneMenu(sessionId, x, y, hasSelection) {
        if (sessionId !== currentTab)
            return
        var s = tabSession(sessionId)
        if (!s || s.protocol !== "ssh")
            return
        var at = actionMenu.mapFromItem(null, x, y)
        actionMenu.open(at.x, at.y, [
            { action: "copy", label: "Copy", cap: Keymap.cap("ctrl+shift+c"), enabled: hasSelection },
            { action: "paste", label: "Paste", cap: Keymap.cap("ctrl+shift+v") },
            { separator: true },
            { action: "split:row", label: "Split right", cap: Keymap.cap("ctrl+shift+o") },
            { action: "split:column", label: "Split down", cap: Keymap.cap("ctrl+shift+e") },
            { action: "another", label: "New tab to " + connectionName(s), cap: Keymap.cap("ctrl+shift+t") },
            { separator: true },
            { action: "close", label: splitOf(s.id) ? "Close pane" : "Close tab", cap: Keymap.cap("ctrl+alt+w") }
        ], s.id)
    }
    // The + after the tabs.
    function openAddMenu(x, y) {
        var s = tabSession(currentTab)
        if (!s || s.protocol !== "ssh")
            return
        var at = actionMenu.mapFromItem(null, x, y)
        actionMenu.open(at.x, at.y, [
            { action: "another", label: "New tab to " + connectionName(s), cap: Keymap.cap("ctrl+shift+t") },
            { action: "split:row", label: "Split right", cap: Keymap.cap("ctrl+shift+o") },
            { action: "split:column", label: "Split down", cap: Keymap.cap("ctrl+shift+e") },
            { action: "quick", label: "Other connection…", cap: Keymap.cap("ctrl+alt+n") }
        ], s.id)
    }
    // The connection's own name, not the session's ("web (2)").
    function connectionName(s) {
        var c = Store.get(s.connection)
        return c ? (c.name || c.host) : s.name
    }
    function menuChosen(action, sessionId) {
        if (action === "quick")
            return openQuick("")
        var s = tabSession(sessionId)
        if (!s || openTabs.indexOf(sessionId) < 0)
            return
        var view = tabViews.itemAt(openTabs.indexOf(sessionId))
        if (action === "another")
            openAnother(s)
        else if (action === "close")
            closeTab(s.id)
        else if (action.indexOf("split:") === 0)
            splitPane(s, action.slice(6))
        else if (view && view.item && action === "copy")
            view.item.copy()
        else if (view && view.item && action === "paste")
            view.item.paste()
    }
    // Another tab while it is open (a notification's click): the menu goes.
    onCurrentTabChanged: if (actionMenu.opened) actionMenu.close()

    // Puts focus back where it belongs after an overlay: the current session, or the open editor.
    function refocus() {
        if (currentTab !== "home") {
            var view = tabViews.itemAt(openTabs.indexOf(currentTab))
            if (view && view.item)
                view.item.focusDesktop()
        } else if (editing) editor.forceActiveFocus()
        else if (editingGroup) groupEditor.forceActiveFocus()
        else if (editingCredential) credentialEditor.forceActiveFocus()
        else root.takeKeys()
    }

    // Surface a failure the moment it happens, even while looking at another connection.
    property var seenFailures: ({})
    Connections {
        target: Sessions
        function onSessionsChanged() {
            var next = {}
            for (var i = 0; i < Sessions.sessions.length; i++) {
                var s = Sessions.sessions[i]
                if (s.state === "failed") {
                    next[s.id] = true
                    if (!root.seenFailures[s.id] && root.ready && !Format.failureReplaced(Sessions.sessions, s))
                        root.say(s.name + ": " + (s.error || "connection failed"), true)
                }
            }
            root.seenFailures = next
            root.adoptTabs()
            root.stepReplacing()
            root.sessionsKnown = true
        }
    }
    property bool sessionsKnown: false
    // Sessions and connections both known: connections.json is read by a process of its own, which
    // may answer after the first session list.
    readonly property bool ready: sessionsKnown && Store.loaded
    // An open that arrived before (over IPC): run once ready.
    property string pendingOpen: ""
    // `omaremote open <name>` while the app was not running: connect once sessions are known.
    onReadyChanged: {
        if (ready && pendingOpen !== "") {
            var name = pendingOpen
            pendingOpen = ""
            Qt.callLater(function () { root.openNamed(name) })
        }
        if (ready && Quickshell.env("OMAREMOTE_OPEN"))
            Qt.callLater(function () { root.openNamed(Quickshell.env("OMAREMOTE_OPEN")) })
        if (ready && Quickshell.env("OMAREMOTE_QUICK") === "1")
            Qt.callLater(function () { root.openQuick("") })
        if (ready && Quickshell.env("OMAREMOTE_ADOPT"))
            Qt.callLater(function () { root.adoptSession(Quickshell.env("OMAREMOTE_ADOPT"), Quickshell.env("OMAREMOTE_ADOPT_HOME") === "1") })
    }

    // For `omaremote open` and the Omarchy bar plugin: qs ipc --pid <pid> call omaremote open <name>.
    IpcHandler {
        target: "omaremote"
        function open(name: string): string { return root.openNamed(name) }
        function focus(): void { root.raise() }
        // omaremote quick: the quick connect card, the window brought forward.
        function quick(): void { root.raise(); root.openQuick("") }
        function adopt(id: string): string { return root.adoptSession(id, false) }
        // Into a tab, but the manager comes forward on its connections (an own window's ctrl+alt+home).
        function stash(id: string): string { return root.adoptSession(id, true) }
        // Out of its tab into a window of its own (omaremote open --window).
        function popout(id: string): string {
            if (root.openTabs.indexOf(id) >= 0) root.popOut(id)
            else root.openWindow(id)
            return "ok"
        }
        // For bin/omaremote-update, which restarts the window on the new version.
        // For bin/omaremote-update: a restart, so the tabs' sessions run on and come back.
        function quit(): void { if (root.host) root.host.quit() }
    }

    // A connection by id, then by name, then by host (names and hosts ignore case).
    function findConnection(name) {
        var want = String(name || "").trim()
        var lower = want.toLowerCase()
        var list = Store.connections
        var byId = Store.get(want)
        if (byId)
            return byId
        for (var i = 0; i < list.length; i++)
            if (String(list[i].name || "").toLowerCase() === lower)
                return list[i]
        for (var j = 0; j < list.length; j++)
            if (String(list[j].host || "").toLowerCase() === lower)
                return list[j]
        return null
    }

    // Shows the connection's running session, or connects it; brings this window forward unless
    // the session lives in its own window (connect() focuses that one).
    function openNamed(name) {
        if (!ready) {
            pendingOpen = name
            return "ok"
        }
        var c = findConnection(name)
        if (!c)
            return showRunning(name) ? "ok" : "unknown connection: " + name
        var running = Sessions.activeFor(c.id)
        var ownWindow = running.length > 0 ? (!running[0].tab || running[0].view === "window")
                                           : ((c.openIn === "window" || c.openIn === "hotkey") && c.protocol !== "vnc")
        selectedId = c.id
        connect(c.id)
        if (!ownWindow)
            raise()
        return "ok"
    }

    // This window, on whichever workspace it is.
    // A running session by its connection id or its own id: still there when its connection was
    // deleted while it ran (the bar plugin names sessions by connection id).
    function showRunning(name) {
        var want = String(name || "").trim()
        var list = Sessions.sessions
        for (var i = 0; i < list.length; i++) {
            var s = list[i]
            if (!Sessions.isActive(s) || (s.connection !== want && s.id !== want))
                continue
            if (s.tab && s.view !== "window") {
                showTab(s.id)
                raise()
            } else {
                Sessions.focus(s)
            }
            return true
        }
        return false
    }

    function raise() {
        Quickshell.execDetached([Sessions.bin, "focus", "class", "omaremote"])
    }

    // Gives every live tab session a tab: ones just launched (and switches to them), and on
    // startup the ones still running from before, which reattach.
    function adoptTabs() {
        var add = []
        var fresh = []
        var windows = pendingWindows.slice()
        for (var i = 0; i < Sessions.sessions.length; i++) {
            var s = Sessions.sessions[i]
            if (!s.tab || openTabs.indexOf(s.id) >= 0 || add.indexOf(s.id) >= 0)
                continue
            var forWindow = windows.indexOf(s.connection)
            if (forWindow >= 0 && s.view !== "window") {
                windows.splice(forWindow, 1)
                pendingWindows = windows
                s.view = "window" // until the window claims it, so this pass does not take it
                openWindow(s.id)
                continue
            }
            if (s.view === "window")
                continue
            fresh.push(s)
            if (!ready && Sessions.isActive(s)
                    && !pendingTabs.some(function (p) { return p.connection === s.connection && !p.known[s.id] }))
                add.push(s.id)
        }
        if (add.length > 0)
            openTabs = openTabs.concat(add)
        // The list is newest first, the launches were asked for oldest first.
        for (var j = fresh.length - 1; j >= 0; j--)
            placePending(fresh[j])
    }

    // A session that shows up goes where the oldest launch of its connection asked for it.
    function placePending(s) {
        pendingTabs = waiting()
        var at = -1
        for (var i = 0; i < pendingTabs.length && at < 0; i++)
            if (pendingTabs[i].connection === s.connection && !pendingTabs[i].known[s.id])
                at = i
        if (at < 0 || openTabs.indexOf(s.id) >= 0)
            return
        var p = pendingTabs[at]
        var rest = pendingTabs.slice()
        rest.splice(at, 1)
        pendingTabs = rest
        if (p.cancelled) {
            if (Sessions.isActive(s))
                Sessions.stop(s.id)
            return
        }
        if (p.replace && openTabs.indexOf(p.replace) >= 0) {
            replaceTab(p.replace, s.id)
            return
        }
        // Its pane gone meanwhile: a tab like any other.
        if (p.beside && openTabs.indexOf(p.beside) >= 0) {
            var sp = splitOf(p.beside)
            var panes = panesOf(p.beside)
            var after = Math.max.apply(null, panes.map(function (t) { return openTabs.indexOf(t) }))
            setSplit(p.beside, { tree: Splits.split(sp ? sp.tree : p.beside, p.beside, p.dir, s.id),
                                 active: s.id, zoomed: false })
            var list = openTabs.slice()
            list.splice(after + 1, 0, s.id)
            openTabs = list
        } else {
            openTabs = openTabs.concat([s.id])
        }
        showTab(s.id)
    }

    // Driven by the snapshot hook in boot/shell.qml: new, edit, down, connect, filter:<f>, query:<q>,
    // run:<keymap action>, focus (logs which item has the keyboard), update:<version> (as if GitHub had it).
    property string debugStats: ""
    function debugAction(a) {
        var parts = a.split(":")
        if (a === "new") startNew()
        else if (a === "edit") startEdit()
        else if (a === "down") move(1)
        else if (a === "connect") connect()
        else if (a === "another") openAnother(tabSession(currentTab))
        else if (parts[0] === "split") splitPane(tabSession(currentTab), parts[1] === "down" ? "column" : "row")
        else if (parts[0] === "pane") focusPane(parts[1])
        else if (parts[0] === "nudge") nudgePane(parts[1], 10)
        else if (parts[0] === "divider") dragDivider(parts[1] || "", parseFloat(parts[2]))
        else if (a === "zoom") toggleZoom()
        else if (a === "closepane") closeTab(currentTab)
        else if (a === "closing") closing()
        else if (a === "closewhole") closeWholeTab(currentTab)
        else if (a === "next" || a === "previous") cycleTab(a === "next" ? 1 : -1)
        else if (a === "addmenu") tabBar.pressAdd()
        else if (parts[0] === "menu") {
            // A right click in the middle of the pane; menu:selection as with text selected.
            var shownView = tabViews.itemAt(openTabs.indexOf(currentTab))
            if (shownView && shownView.item) {
                var mid = shownView.item.mapToItem(null, shownView.item.width / 2, shownView.item.height / 2)
                openPaneMenu(currentTab, mid.x, mid.y, parts[1] === "selection")
            }
        }
        // A view given the keyboard, as a click in its pane does.
        else if (parts[0] === "grab") tabViews.itemAt(openTabs.indexOf(parts[1])).item.focusDesktop()
        else if (parts[0] === "choose") actionMenu.choose(parts.slice(1).join(":"))
        // For tests: what is open and where it is drawn, on one line.
        else if (parts[0] === "state") {
            var views = []
            for (var v = 0; v < openTabs.length; v++) {
                var l = tabViews.itemAt(v)
                views.push({ id: l.modelData, visible: l.visible, x: l.x, y: l.y, width: l.width, height: l.height,
                             current: !!l.item && l.item.current, pane: !!l.item && l.item.pane,
                             made: l.made, focus: l.activeFocus })
            }
            console.log("STATE " + parts[1] + " " + JSON.stringify({
                tabs: openTabs, current: currentTab, views: views, made: viewsMade, menu: actionMenu.opened, items: actionMenu.items.map(function (i) { return i.label || "" }),
                splits: splits, groups: tabGroups, pending: pendingTabs.length,
                bar: tabBar.tabs.map(function (t) { return [t.id, t.title, t.panes, t.ringing] }),
                area: [sessionArea.width, sessionArea.height] }))
        }
        else if (a === "reconnect") reconnect(tabSession(currentTab))
        else if (a === "delete") deleteSelected()
        else if (a === "log") showLog()
        else if (a === "keys") keymapSheet.open()
        else if (parts[0] === "settings") settingsPanel.open(parts[1] || "")
        else if (a === "about") aboutCard.open()
        else if (parts[0] === "quickcard") openQuick(parts.slice(1).join(":"))
        else if (parts[0] === "quickset") quickCard[parts[1]] = parts[2] === "true" ? true : parts.slice(2).join(":")
        else if (a === "drag") { draggingId = selectedId; dragProxy.x = 140; dragProxy.y = 250 }
        else if (parts[0] === "move") moveToGroup([selectedId], parts.slice(1).join(":"))
        else if (parts[0] === "renamegroup") Store.run("rename-group", { from: parts[1], to: parts[2] })
        else if (parts[0] === "deletegroup") deleteGroup(parts[1])
        else if (parts[0] === "gname") groupEditor.name = parts.slice(1).join(":")
        else if (a === "movenew") chooseGroup(newGroup)
        else if (parts[0] === "quickentry")
            Store.run("quick-connect", { spec: cleanSpec(Format.quickSpec(parts.slice(1).join(":"), true)) },
                      function (answer) { selectedId = answer.id })
        else if (a === "gvfscard") gvfsFor = selectedId
        else if (a === "filescard") { Sessions.mountedFiles = [selectedId]; filesAsk = [selectedId] }
        else if (a === "settingsend") settingsPanel.scrollToEnd()
        // stats:<words, comma separated> shows a Gliff stats line in the bar; statscard opens its card.
        else if (parts[0] === "stats") debugStats = parts.slice(1).join(":").split(",").join(" ")
        else if (a === "statscard") statusBar.statsOpen = true
        else if (parts[0] === "ui") {
            var v = parts.slice(2).join(":")
            try { v = JSON.parse(v) } catch (e) {} // a JSON value, else the text
            Store.setUi(parts[1], v)
        }
        else if (parts[0] === "importcard") Sync.scanForeign(parts.slice(1).join(":").split(","), "sample")
        else if (a === "addresscard") Sync.pendingAddress = [{ system: "laptop", id: "c-1", name: "File Server", from: "files.acme.lan", to: "files.example.net" }]
        else if (a === "enter") keymapSheet.runPicked()
        else if (parts[0] === "walk") {
            // Walks the focus chain the way Tab does, n steps.
            for (var t = 0; t < parseInt(parts[1]); t++) {
                var w = root.Window.window
                var next = w.activeFocusItem ? w.activeFocusItem.nextItemInFocusChain(true) : null
                if (next) next.forceActiveFocus(Qt.TabFocusReason)
            }
        }
        else if (parts[0] === "type") { for (var i = 0; i < parts[1].length; i++) keymapSheet.query += parts[1][i] }
        else if (parts[0] === "winsize") {
            // winsize:WxH, a small screen.
            var wh = parts[1].split("x")
            root.Window.window.width = parseInt(wh[0])
            root.Window.window.height = parseInt(wh[1])
        }
        else if (a === "sidebar") runAction("focusSidebar")
        else if (parts[0] === "group") openGroup(parts.slice(1).join(":"))
        else if (parts[0] === "pick") editor.pickCredential(parts[1])
        else if (parts[0] === "set") editor.set(parts[1], parts.slice(2).join(":"))
        else if (a === "save") (editingGroup ? groupEditor : editingCredential ? credentialEditor : editor).save()
        else if (parts[0] === "cred") openCredential(parts[1] === "new" ? "" : parts[1])
        else if (a === "pin") togglePinned()
        // A session's tab, or one with no session behind it (glass tests: the area around a remote desktop).
        else if (parts[0] === "tab") showTab(parts[1])
        else if (a === "popout") popOut(currentTab)
        else if (parts[0] === "run") runAction(parts[1])
        else if (parts[0] === "update") { Updates.latest = parts.slice(1).join(":"); Updates.newer = true }
        else if (a === "plugin-missing") { Updates.pluginSupported = true; Updates.pluginInstalled = false }
        else if (a === "plugin-newer") { Updates.pluginSupported = true; Updates.pluginNewer = true }
        else if (a === "focus") {
            // Which item has the keyboard, and its parents: for chasing keys that go nowhere.
            var chain = []
            for (var f = root.Window.window.activeFocusItem; f; f = f.parent)
                chain.push(String(f).split("(")[0] + (f.visible ? "" : "[hidden]"))
            console.log("FOCUS " + (chain.join(" < ") || "nothing"))
        }
        else if (parts[0] === "tab") showTab(parts[1] === "1" ? openTabs[0] : parts[1])
        else if (parts[0] === "filter") filter = parts.slice(1).join(":")
        else if (parts[0] === "create") { startNew(); editor.set("host", parts[1]); editor.set("group", "Lab"); editor.save() }
        else if (parts[0] === "query") query = parts.slice(1).join(":")
        else if (parts[0] === "select") selectedId = parts[1]
        else if (parts[0] === "scroll") editor.children[0].children[1].contentY = parseInt(parts[1])
    }

    Component.onCompleted: {
        root.takeKeys()
        // The icon's templates for Omarchy's icon sets, once per manager start; detached.
        Quickshell.execDetached([Sessions.bin, "omarchy-icons"])
    }
}
