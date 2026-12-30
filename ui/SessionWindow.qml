import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import qs.Commons
import "js/Format.js" as Format

// A session in a window of its own: a title bar, the session as a tab draws it (connecting, prompts,
// why it ended), and the keys that work here at the bottom. ctrl+alt+t hands it to a tab.
FocusScope {
    id: root
    property var host: null
    // The window (window/shell.qml) shows from then on: the theme is in, and place waits for it.
    readonly property bool showable: Theme.loaded && placeReady

    property string sessionId: Quickshell.env("OMAREMOTE_SESSION") || ""
    readonly property var session: {
        var list = Sessions.sessions
        for (var i = 0; i < list.length; i++)
            if (list[i].id === sessionId)
                return list[i]
        return null
    }
    readonly property bool live: !!session && Sessions.isActive(session)
    // A click on this session's desktop notification: this window to the front.
    Connections {
        target: Sessions
        function onNotificationClicked(id) { if (id === root.sessionId && root.session) Sessions.focus(root.session) }
    }
    readonly property string title: session ? Sessions.bellTitle(session.id, session.name) : "OMARemote"
    readonly property string launcher: Sessions.bin.replace(/omaremote-session$/, "omaremote")

    property bool movingToTab: false
    // Hyprland fullscreen (the bar hidden): the window covers its whole screen. Only the remote
    // desktop shows; the top edge slides in a bar to leave (connectionBar). Maximised keeps the
    // Omarchy bar, so it is not this.
    readonly property bool wholeScreen: !!host && !!host.screen && host.screen.width > 0 && host.screen.height > 0
                                        && host.width >= host.screen.width && host.height >= host.screen.height
    property bool barShown: false
    // Set once the window was really whole screen: a new window can look like one for a moment
    // before Hyprland places it, and must not be centred again for that.
    property bool wasWholeScreen: false
    Timer { id: settled; interval: 500; onTriggered: root.wasWholeScreen = root.wholeScreen }
    onWholeScreenChanged: {
        barShown = false
        if (wholeScreen) {
            settled.restart()
            return
        }
        settled.stop()
        // Hyprland brings a floating window back at its size but not centred (part off screen). A
        // hotkey window hangs from the top edge again instead.
        if (wasWholeScreen)
            Quickshell.execDetached([Sessions.bin, "center", String(Quickshell.processId)])
        wasWholeScreen = false
    }
    // Kept on a special workspace of its own, shown and hidden by its shortcut (omaremote toggle).
    readonly property bool hotkey: {
        Store.stored
        var c = root.session ? Store.get(root.session.connection) : null
        return !!c && c.openIn === "hotkey"
    }
    // Reconnecting: the connection whose new session this window waits for.
    property string pendingConnection: ""
    // The live session a reconnect replaces, stopped once the new one is shown.
    property string replacedSession: ""
    property real reconnectAt: 0
    // The id the last reconnect gave its new session: another session to the same connection is
    // never taken for it, and closing the window stops it before it is even listed.
    property string launchedId: ""
    function newSessions() {
        return Sessions.sessions.filter(function (s) { return s.id === root.launchedId })
    }
    // Why the last reconnect failed, in the status bar for a while (the old session kept running).
    property string notice: ""
    Timer { id: noticeTimer; interval: 6000; onTriggered: root.notice = "" }

    // "show" puts the new session on screen with the old one still running behind it; "swap"
    // stops the old one; "failed" goes back to the old one while it runs.
    function stepReplacing() {
        if (pendingConnection === "" || replacedSession === "")
            return
        var s = Format.reconnectCandidate(newSessions(), pendingConnection, replacedSession, reconnectAt)
        var step = Format.reconnectStep(s, reconnectAt, Date.now())
        if (step === "wait")
            return
        if (step === "show") {
            sessionId = s.id
            return
        }
        pendingConnection = ""
        if (step === "swap") {
            sessionId = s.id
            Sessions.stop(replacedSession)
        } else {
            // Back to the old one while it runs; else the failed new one, whose panel says why.
            var old = Sessions.sessions.filter(function (x) { return x.id === root.replacedSession })[0]
            notice = "Reconnect failed" + (s && s.error ? ": " + s.error : "")
            noticeTimer.restart()
            if (old && Sessions.isActive(old)) {
                sessionId = replacedSession
                if (s)
                    Sessions.forget(s.id)
            } else if (s) {
                sessionId = s.id
            }
        }
        replacedSession = ""
    }
    Timer {
        interval: 500
        repeat: true
        running: root.replacedSession !== ""
        onTriggered: root.stepReplacing()
    }
    // Reconnecting an ended session: a launch refused before it had a record never shows up (the
    // same limit as Format.reconnectStep, which a live session's reconnect goes by).
    Timer {
        interval: 60000
        running: root.pendingConnection !== "" && root.replacedSession === ""
        onTriggered: {
            root.pendingConnection = ""
            root.notice = "Reconnect failed"
            noticeTimer.restart()
        }
    }

    focus: true

    // Claims the session as shown here, so the manager leaves it alone and brings this window forward.
    function claim() {
        if (sessionId !== "")
            Quickshell.execDetached([Sessions.bin, "view", sessionId, "window", String(Quickshell.processId)])
    }
    // A new window floats at 90% of its monitor, centred; after that it is an ordinary window
    // (Omarchy's keys resize it, tile it, move it). Not again after a reconnect in it. A hotkey
    // window goes to its special workspace instead, hanging from the top edge (place in
    // bin/omaremote-session).
    Component.onCompleted: {
        claim()
        placer.running = true
        tagTerminal()
    }

    // An SSH session's window is a terminal to Hyprland (Omarchy's Super+V/Super+C), as in a tab.
    // Tagged once the session is known: when the window starts, the session list is not read yet.
    readonly property bool isSsh: !!session && session.protocol === "ssh"
    property bool taggedTerminal: false
    onIsSshChanged: tagTerminal()
    function tagTerminal() {
        if (!isSsh || taggedTerminal)
            return
        taggedTerminal = true
        Quickshell.execDetached([Sessions.bin, "terminal-tag", String(Quickshell.processId), "on"])
    }
    onSessionIdChanged: claim()

    // ctrl+alt+t: into a tab of the manager, which comes forward on it. ctrl+alt+home (home): into
    // a tab too, but the manager comes forward on its connections.
    function toTab(home) {
        if (!live)
            return
        movingToTab = true
        endReconnect()
        Quickshell.execDetached([Sessions.bin, "view", sessionId, "tab"])
        Quickshell.execDetached(["uwsm-app", "--", launcher, "adopt", sessionId].concat(home ? ["--home"] : []))
        Qt.callLater(function () { if (root.host) root.host.quit() })
    }

    // A live session (ctrl+alt+r, or back after unlockAfter) stays on screen until the new one is
    // up (Format.reconnectStep), then stops: a locked Windows desktop comes back signed in.
    function reconnect() {
        if (!session || pendingConnection !== "")
            return
        if (!Store.get(session.connection)) {
            notice = "This connection was deleted: it cannot be opened again"
            noticeTimer.restart()
            return
        }
        launchedId = Sessions.newId()
        replacedSession = live ? sessionId : ""
        reconnectAt = Date.now()
        pendingConnection = session.connection
        var dpr = Sessions.monitorScale / 100
        Sessions.launchInTab(session.connection, Math.round(view.width * dpr), Math.round(view.height * dpr), Math.round(dpr * 100),
                             launchedId)
    }

    // Called as the window closes: a live session ends with it, unless it moved to a tab.
    function closing() {
        endReconnect()
        if (!movingToTab && live)
            Sessions.stop(sessionId)
    }

    // A reconnect under way ends with the session shown here: the other one of the two stops.
    function endReconnect() {
        if (replacedSession !== "" && replacedSession !== sessionId)
            Sessions.stop(replacedSession) // the old one ran behind the new one
        if (pendingConnection !== "" && sessionId !== launchedId)
            Sessions.stop(launchedId) // the new one, not shown here yet
        pendingConnection = ""
        replacedSession = ""
    }

    Connections {
        target: Sessions
        function onSessionsChanged() {
            if (root.pendingConnection === "")
                return
            if (root.replacedSession !== "")
                return root.stepReplacing()
            // A new one even when it ended or failed already: its panel says why.
            var list = root.newSessions()
            for (var i = 0; i < list.length; i++) {
                var s = list[i]
                if (s.connection === root.pendingConnection) {
                    root.pendingConnection = ""
                    root.sessionId = s.id
                    return
                }
            }
        }
    }

    // The window's ground. On a see-through window (Theme.glass) the bars draw their own, the area
    // of a remote desktop an opaque one, and an SSH terminal its own see-through background.
    Rectangle {
        anchors.fill: parent
        color: Theme.glass.on ? "transparent" : Theme.background
    }

    // Hyprland maps a new window tiled, at a tile's size, until place floats it. The window shows
    // only once place has read what it needs and waits for it ("ready"), so it is floated within
    // a few hyprctl calls; until then it is its background only, so its title and bars at that size
    // do not flash by. At the latest after 1.5 s (place waits up to 5 s for a window to show).
    property bool placeReady: false
    property bool placed: false
    Process {
        id: placer
        command: [Sessions.bin, "place", root.sessionId, String(Quickshell.processId)]
        stdout: SplitParser {
            onRead: function (line) { if (line === "ready") root.placeReady = true }
        }
        onExited: {
            root.placeReady = true
            root.placed = true
        }
    }
    Timer { interval: 1500; running: true; onTriggered: root.placed = true }
    Rectangle {
        anchors.fill: parent
        z: 100
        visible: !root.placed
        color: Theme.background
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        // Title bar: what this window shows, in the manager's tab style.
        Rectangle {
            visible: !root.wholeScreen
            Layout.fillWidth: true
            implicitHeight: Theme.chrome
            color: Theme.ground(Theme.surface)
            Row {
                anchors.left: parent.left
                anchors.leftMargin: Theme.padX
                anchors.verticalCenter: parent.verticalCenter
                spacing: Theme.gap
                Glyph {
                    anchors.verticalCenter: parent.verticalCenter
                    text: ""
                    size: Theme.caption - 3
                    color: !root.session ? Theme.muted
                         : root.session.state === "connected" ? Theme.success
                         : root.session.state === "connecting" ? Theme.warning : Theme.urgent
                }
                Text {
                    textFormat: Text.PlainText
                    anchors.verticalCenter: parent.verticalCenter
                    text: root.title
                    color: Theme.foreground
                    font.family: Theme.font
                    font.pixelSize: Theme.caption
                    font.bold: true
                }
                Text {
                    textFormat: Text.PlainText
                    anchors.verticalCenter: parent.verticalCenter
                    visible: !!root.session
                    text: root.session ? String(root.session.protocol || "rdp").toUpperCase() + " · " + root.session.host : ""
                    color: Theme.muted
                    font.family: Theme.font
                    font.pixelSize: Theme.caption
                }
            }
            Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.hairline }
        }

        SessionView {
            id: view
            Layout.fillWidth: true
            Layout.fillHeight: true
            session: root.session
            current: true
            inWindow: true
            onNavigate: function (where) {
                if (where === "tab") root.toTab(false)
                else if (where === "home") root.toTab(true)
                else if (where === "hide" && root.hotkey) Quickshell.execDetached([Sessions.bin, "hide", root.sessionId])
                // The manager comes forward with the quick connect card; this session stays here.
                else if (where === "quick") Quickshell.execDetached(["uwsm-app", "--", root.launcher, "quick"])
            }
            onToggleFullscreen: Quickshell.execDetached([Sessions.bin, "fullscreen"])
            onReconnectRequested: root.reconnect()
            // ctrl+alt+w, or Close on an ended session: as the close key, it disconnects.
            onCloseRequested: { root.closing(); if (root.host) root.host.quit() }
            // A terminal's right click: Copy, Paste and Close (tabs and splits are the manager's).
            onMenuRequested: function (x, y, hasSelection) {
                var at = paneMenu.mapFromItem(null, x, y)
                paneMenu.open(at.x, at.y, [
                    { action: "copy", label: "Copy", cap: Keymap.cap("ctrl+shift+c"), enabled: hasSelection },
                    { action: "paste", label: "Paste", cap: Keymap.cap("ctrl+shift+v") },
                    { separator: true },
                    { action: "close", label: "Close", cap: Keymap.cap("ctrl+alt+w") }
                ], "")
            }
        }

        StatusBar {
            visible: !root.wholeScreen
            Layout.fillWidth: true
            showCounts: false
            notice: root.notice
            noticeIsError: true
            info: root.live && root.session.protocol === "gliff" ? (Sessions.stats[root.session.id] || "") : ""
            hints: (root.hotkey ? [["ctrl+alt+h", "hide"]] : []).concat([["ctrl+alt+t", "to a tab"], ["ctrl+alt+⏎", "fullscreen"],
                    root.session && root.session.protocol === "ssh" ? ["ctrl+shift+c/v", "copy/paste"]
                    : root.session && root.session.protocol === "gliff" ? Format.gliffKeyHint(Sessions.capturedSession === root.session.id)
                    : ["ctrl+alt+end", "ctrl+alt+del"],
                    ["ctrl+alt+home", "to connections"], [Sessions.closeKey, "disconnect"]])
        }
    }

    ActionMenu {
        id: paneMenu
        anchors.fill: parent
        z: 50
        onClosed: view.focusDesktop()
        onChosen: function (action) {
            if (action === "copy")
                view.copy()
            else if (action === "paste")
                view.paste()
            else if (action === "close")
                view.closeRequested()
        }
    }

    // Whole screen: resting the pointer on the top edge slides in a bar to leave fullscreen (as
    // Windows' own Remote Desktop bar does); ctrl+alt+⏎ does the same. Only the edge's top two
    // pixels are taken from the remote desktop, and only for hovering: clicks still go through.
    Item {
        visible: root.wholeScreen
        anchors.top: parent.top
        anchors.left: parent.left
        anchors.right: parent.right
        height: 2
        z: 10
        HoverHandler {
            onHoveredChanged: hovered ? showDelay.restart() : showDelay.stop()
        }
    }
    Timer { id: showDelay; interval: 250; onTriggered: { root.barShown = true; hideDelay.restart() } }
    Timer { id: hideDelay; interval: 1500; onTriggered: if (!barHover.hovered) root.barShown = false }

    Rectangle {
        id: connectionBar
        visible: root.wholeScreen
        z: 11
        anchors.horizontalCenter: parent.horizontalCenter
        y: root.barShown ? 0 : -height - 1
        Behavior on y { NumberAnimation { duration: 160; easing.type: Easing.OutCubic } }
        width: barRow.implicitWidth + 2 * Theme.padX
        height: Theme.control + 2 * Theme.gap
        color: Theme.surface
        border.width: 1
        border.color: Theme.hairline
        HoverHandler {
            id: barHover
            onHoveredChanged: if (!hovered) hideDelay.restart()
        }
        Row {
            id: barRow
            anchors.centerIn: parent
            spacing: Theme.gap
            Glyph {
                anchors.verticalCenter: parent.verticalCenter
                text: ""
                size: Theme.caption - 3
                color: !root.session ? Theme.muted
                     : root.session.state === "connected" ? Theme.success
                     : root.session.state === "connecting" ? Theme.warning : Theme.urgent
            }
            Text {
                textFormat: Text.PlainText
                anchors.verticalCenter: parent.verticalCenter
                text: root.title
                color: Theme.foreground
                font.family: Theme.font
                font.pixelSize: Theme.caption
                font.bold: true
            }
            Item { width: Theme.gap; height: 1 }
            ActionButton {
                anchors.verticalCenter: parent.verticalCenter
                primary: true
                text: "Exit fullscreen"
                hint: Keymap.session("ctrl+alt+⏎")
                onClicked: { root.barShown = false; Quickshell.execDetached([Sessions.bin, "fullscreen"]) }
            }
            ActionButton {
                anchors.verticalCenter: parent.verticalCenter
                visible: root.live
                text: "To a tab"
                hint: Keymap.session("ctrl+alt+t")
                onClicked: root.toTab(false)
            }
            ActionButton {
                anchors.verticalCenter: parent.verticalCenter
                danger: true
                text: "Disconnect"
                hint: Keymap.session(Sessions.closeKey)
                onClicked: { root.closing(); if (root.host) root.host.quit() }
            }
        }
    }
}
