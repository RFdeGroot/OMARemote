pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import QtQuick.Window
import QtCore
import org.kde.kirigami as Kirigami
import OMARemote
import DeskHatch
import "js/Icons.js" as Icons
import "js/Format.js" as Format
import "js/Plain.js" as Plain

QQC2.ApplicationWindow {
    id: root
    width: 1280
    height: 800
    visible: true
    title: shown ? shown.name + " — DeskHatch" : "DeskHatch"

    // This computer's own layout (window and pane sizes): kept per computer, never in connections.json.
    Settings {
        id: layout
        category: "Window"
        property alias width: root.width
        property alias height: root.height
    }
    Settings {
        id: splitSettings
        category: "ConnectionsSplit"
        property var state: null
    }

    // Session ids shown in tabs, in tab order.
    property var openTabs: []
    // Connection id -> {at (ms), replace (a session id whose tab the new session takes)}: launched,
    // waiting for the session to show up in the list.
    property var pending: ({})
    // The first list of sessions has been seen: later ones only add what was asked for.
    property bool ready: false
    // Why the last edit failed, or "".
    property string notice: ""

    // What the connections list shows (see PlacesSidebar) and which connection is selected in it.
    property string filter: "all"
    property alias selectedId: list.selectedId
    property string query: ""
    // The connections list is docked beside the session tabs.
    readonly property bool pinned: !!Store.ui.pinned
    readonly property real dockWidth: pinned ? Kirigami.Units.gridUnit * 14 + 1 : 0
    readonly property var current: Store.entry(selectedId)
    readonly property bool inTrash: !!current && !!current.trashedAt
    // The session in the shown tab (null on the Connections tab).
    readonly property var shown: tabs.currentIndex > 0 && tabs.currentIndex <= openTabs.length ? Sessions.get(openTabs[tabs.currentIndex - 1]) : null
    readonly property var shownTab: tabs.currentIndex > 0 ? sessionRepeater.itemAt(tabs.currentIndex - 1) : null
    // While the remote computer has the keyboard it gets every key: no app shortcut fires.
    readonly property bool keysToRemote: !!shownTab && shownTab.hasFocus

    // ---------------------------------------------------------------- sessions in tabs
    function launch(id, replace) {
        const dpr = Screen.devicePixelRatio
        const next = Object.assign({}, pending)
        next[id] = { at: Date.now(), replace: replace || "" }
        pending = next
        Sessions.launchInTab(id, (stack.width - dockWidth) * dpr, stack.height * dpr, Math.round(dpr * 100))
    }

    function connectTo(id) {
        if (!id)
            return
        const open = Sessions.activeFor(id).filter(s => openTabs.indexOf(s.id) >= 0)
        if (open.length > 0) {
            tabs.currentIndex = openTabs.indexOf(open[0].id) + 1
            return
        }
        const p = pending[id]
        if (p && Date.now() - p.at < 20000)
            return // asked a moment ago
        launch(id)
    }

    // Gives a tab to every session this window asked for, and on the first list to the ones still
    // running from before (they reattach).
    function adoptTabs() {
        const next = Object.assign({}, pending)
        let tabsNow = openTabs.slice()
        let focus = ""
        for (const s of Sessions.sessions) {
            if (!s.tab || s.view === "window" || tabsNow.indexOf(s.id) >= 0)
                continue
            const p = next[s.connection]
            if (p && Date.now() - p.at < 30000) {
                delete next[s.connection]
                const at = p.replace ? tabsNow.indexOf(p.replace) : -1
                if (at >= 0) {
                    const old = Sessions.get(p.replace)
                    if (old && !Sessions.isActive(old))
                        Sessions.forget(old.id)
                    tabsNow[at] = s.id
                } else {
                    tabsNow.push(s.id)
                }
                focus = s.id
            } else if (!ready && Sessions.isActive(s)) {
                tabsNow.push(s.id)
            }
        }
        pending = next
        if (tabsNow.length !== openTabs.length || tabsNow.some((id, i) => id !== openTabs[i]))
            openTabs = tabsNow
        if (focus)
            tabs.currentIndex = openTabs.indexOf(focus) + 1
    }

    function closeTab(i) {
        const sid = openTabs[i]
        const s = Sessions.get(sid)
        if (Sessions.isActive(s))
            Sessions.stop(sid)
        else
            Sessions.forget(sid)
        const keep = tabs.currentIndex
        openTabs = openTabs.filter(id => id !== sid)
        tabs.currentIndex = Math.min(keep > i + 1 ? keep - 1 : keep, openTabs.length)
    }

    function reconnect(i) {
        const s = Sessions.get(openTabs[i])
        if (s)
            launch(s.connection, s.id)
    }

    Connections {
        target: Sessions
        function onSessionsChanged() {
            root.adoptTabs()
            root.ready = true
        }
    }
    Component.onCompleted: {
        if (Sessions.loaded) {
            adoptTabs()
            ready = true
        }
    }

    Connections {
        target: Store
        function onFailed(text) { root.notice = text }
    }

    // What the last sync round said, once: shown for a few seconds (an error stays until closed).
    property string syncNotice: ""
    property bool syncNoticeError: false
    Connections {
        target: Sync
        function onNotice(text, isError) {
            root.syncNotice = text
            root.syncNoticeError = isError
            if (!isError)
                syncNoticeTimer.restart()
        }
        function onPendingChanged() { if (Sync.pending) deletionDialog.open() }
        function onPendingAddressChanged() { if (Sync.pendingAddress.length > 0) addressDialog.open() }
    }
    Timer { id: syncNoticeTimer; interval: 8000; onTriggered: root.syncNotice = "" }
    // A merge never lands under someone's typing.
    Binding { target: Sync; property: "paused"; value: editor.visible || groupEditor.visible || credentialEditor.visible || root.draggingId !== "" }

    // ---------------------------------------------------------------- connection actions
    function duplicate(id) {
        Store.run("duplicate", { id: id }, answer => { root.selectedId = answer.id })
    }

    function remove(id) {
        // The trash keeps it 30 days, keyring password included (the oldest go when it is full).
        Store.run("trash", { ids: [id], from: "local" }, answer => {
            for (const gone of (answer.dropped || [])) {
                Secrets.clear("connection", gone)
                Secrets.clear("gateway", gone)
            }
        })
    }

    function restore(id) {
        Store.run("restore", { id: id })
    }

    // Gone for good: its keyring passwords go too.
    function purge(id) {
        Store.run("purge", { id: id }, () => {
            Secrets.clear("connection", id)
            Secrets.clear("gateway", id)
        })
    }

    function showList() {
        tabs.currentIndex = 0
    }

    // A line that says what happened, for a few seconds (the sync notice's place).
    function say(text) {
        root.syncNotice = text
        root.syncNoticeError = false
        syncNoticeTimer.restart()
    }

    // The editor opens on a connection: it is the one place that clears "connect once saved".
    property bool connectAfterSave: false
    function openEditor(c, group, quick) {
        connectAfterSave = false
        editor.open(c, group, quick)
    }

    // ---------------------------------------------------------------- quick connections
    // Quick connect (Ctrl+L): the dialog, with the search text when that reads as an address.
    function openQuick() {
        showList()
        quickDialog.open(Format.quickSpec(query, true) ? query : "")
    }

    // From the dialog: a quick connection now, or ("Also save it") the editor on a new connection
    // that connects once saved.
    function quickConnect(spec) {
        if (spec.save) {
            const c = Store.blankIn("")
            Object.assign(c, { protocol: spec.protocol, host: spec.host, port: spec.port, name: spec.host,
                               username: spec.username, domain: spec.domain, credential: spec.credential, sshKey: spec.sshKey })
            openEditor(c, "")
            connectAfterSave = true
            return
        }
        // Only what the backend takes.
        const clean = {}
        for (const k of ["protocol", "host", "port", "username", "domain", "credential", "sshKey"])
            if (spec[k] !== undefined && spec[k] !== null)
                clean[k] = spec[k]
        Store.run("quick-connect", { spec: clean }, answer => {
            searchField.text = ""
            root.connectTo(answer.id)
        })
    }

    // A quick connection kept as an ordinary one: the editor opens on a copy; saving it is one
    // edit that drops the quick one.
    function saveQuick(id) {
        const q = Store.get(id)
        if (!q || !q.quick)
            return
        const c = Object.assign(Store.blankIn(""), JSON.parse(JSON.stringify(q)))
        delete c.used
        delete c.quick
        c.id = ""
        openEditor(c, "", id)
    }

    function forgetQuick(id) {
        const q = Store.get(id)
        if (!q || !q.quick)
            return
        Store.run("forget-quick", { id: id }, () => root.say(qsTr("Forgot %1").arg(q.host)))
    }

    // ---------------------------------------------------------------- groups: dragging connections
    // The connection being dragged onto a group, if any, and what the new group takes in once saved.
    property string draggingId: ""
    readonly property var dragging: { Store.connections; return draggingId ? Store.get(draggingId) : null }
    property var pendingGroupMove: []

    function dragFrom(id) {
        if (inTrash || !Store.get(id) || Store.get(id).quick)
            return
        selectedId = id
        draggingId = id
    }
    function dragTo(sceneX, sceneY) {
        const p = dragLayer.mapFromItem(null, sceneX, sceneY)
        dragProxy.x = p.x
        dragProxy.y = p.y
    }
    function dragDone() {
        if (draggingId)
            dragProxy.Drag.drop()
        draggingId = ""
    }
    // Esc, or the rows were rebuilt under the drag: nothing is dropped.
    function dragCancel() {
        draggingId = ""
    }
    // A drop on a group (in the sidebar or a heading in the list): "" out of its group, "\n" a new one.
    function dropOnGroup(name) {
        const id = draggingId
        if (!id)
            return
        if (name === "\n") {
            groupEditor.open("", false)
            pendingGroupMove = [id]   // after open: opening from elsewhere clears it
        } else {
            moveToGroup([id], name)
        }
    }

    // Into a group, "" for none. The backend sets the credential as the group needs it (the rule of
    // Store.credentialAfterMove); this says what happened to signing in.
    function moveToGroup(ids, name) {
        const full = Store.groupFull(name)
        if (full) {
            root.notice = full
            return
        }
        const before = {}
        for (const id of ids) {
            const c = Store.get(id)
            if (c)
                before[c.id] = c.credentialSource || ""
        }
        Store.run("move-to-group", { ids: ids, name: name }, answer => {
            const moved = answer.moved || []
            if (moved.length === 0)
                return
            const one = answer.only
            const what = one ? (one.name || one.host) : qsTr("%1 connections").arg(moved.length)
            const after = one ? Store.get(moved[0]) : null
            let signIn = ""
            if (one && after && after.protocol !== "ssh" && after.protocol !== "gliff") {
                if (one.credential === "inherit" && after.username)
                    signIn = qsTr("; signs in as %1").arg((after.domain ? after.domain + "\\" : "") + after.username)
                else if (before[moved[0]] === "group" && one.credential === "custom")
                    signIn = qsTr("; asks for credentials when connecting")
            }
            root.say((name ? qsTr("Moved %1 to %2").arg(what).arg(name) : qsTr("Took %1 out of its group").arg(what)) + signIn)
        })
    }

    function nextTab(step) {
        const n = openTabs.length + 1
        tabs.currentIndex = (tabs.currentIndex + step + n) % n
    }

    // ---------------------------------------------------------------- shortcuts
    // Only while focus is outside the remote picture.
    Shortcut { enabled: root.draggingId !== ""; sequences: ["Escape"]; onActivated: root.dragCancel() }
    Shortcut { enabled: !root.keysToRemote; sequences: [StandardKey.Preferences, "Ctrl+,"]; onActivated: settings.open() }
    Shortcut { enabled: !root.keysToRemote; sequences: [StandardKey.New]; onActivated: root.openEditor(null, root.current ? root.current.group : "") }
    Shortcut { enabled: !root.keysToRemote; sequences: ["F2", "Ctrl+E"]; onActivated: if (root.current && !root.current.quick) root.openEditor(root.current) }
    Shortcut { enabled: !root.keysToRemote; sequences: ["Ctrl+L"]; onActivated: root.openQuick() }
    Shortcut { enabled: !root.keysToRemote; sequences: [StandardKey.Find]; onActivated: { root.showList(); searchField.forceActiveFocus() } }
    Shortcut { enabled: !root.keysToRemote; sequences: [StandardKey.Close]; onActivated: if (tabs.currentIndex > 0) root.closeTab(tabs.currentIndex - 1) }
    Shortcut { enabled: !root.keysToRemote; sequences: ["Ctrl+Shift+P"]; onActivated: Store.setUi("pinned", !root.pinned) }
    Shortcut { enabled: !root.keysToRemote; sequences: ["Ctrl+Tab"]; onActivated: root.nextTab(1) }
    Shortcut { enabled: !root.keysToRemote; sequences: ["Ctrl+Shift+Tab", "Ctrl+Backtab"]; onActivated: root.nextTab(-1) }

    // ---------------------------------------------------------------- close
    onClosing: close => {
        split.save()
        if (Sessions.activeCount > 0) {
            close.accepted = false
            quitDialog.open()
        }
    }

    Kirigami.PromptDialog {
        id: quitDialog
        title: qsTr("Disconnect %1 sessions?").arg(Sessions.activeCount) // plain-ok: a count
        subtitle: qsTr("Closing the window ends the sessions that are still connected.")
        standardButtons: Kirigami.Dialog.Ok | Kirigami.Dialog.Cancel
        onAccepted: {
            for (const s of Sessions.sessions)
                if (Sessions.isActive(s))
                    Sessions.stop(s.id)
            Qt.quit()
        }
    }

    Kirigami.PromptDialog {
        id: deleteDialog
        property string cid: ""
        property string label: ""
        title: Plain.plain(qsTr("Delete \"%1\"?").arg(label))
        subtitle: qsTr("It goes to the trash and is kept for 30 days.")
        standardButtons: Kirigami.Dialog.Ok | Kirigami.Dialog.Cancel
        onAccepted: root.remove(cid)
    }

    Kirigami.PromptDialog {
        id: purgeDialog
        property string cid: ""
        property string label: ""
        title: Plain.plain(qsTr("Delete \"%1\" for good?").arg(label))
        subtitle: qsTr("Its user name and password go with it. This cannot be undone.")
        standardButtons: Kirigami.Dialog.Ok | Kirigami.Dialog.Cancel
        onAccepted: root.purge(cid)
    }

    Kirigami.PromptDialog {
        id: aboutDialog
        title: qsTr("About DeskHatch")
        subtitle: qsTr("The KDE front end of OMARemote: remote desktops over RDP, VNC, SSH and Gliff.")
        standardButtons: Kirigami.Dialog.Close
    }

    // A file from another system would move many connections to Recently Deleted.
    Kirigami.PromptDialog {
        id: deletionDialog
        readonly property var p: Sync.pending
        readonly property var names: p && p.names ? p.names : []
        title: p ? Plain.plain(qsTr("%1 would move %2 connections to Recently Deleted").arg(p.system).arg(p.ids ? p.ids.length : names.length)) : ""
        subtitle: Plain.plain(names.slice(0, 10).join("\n") + (names.length > 10 ? "\n" + qsTr("and %1 more").arg(names.length - 10) : ""))
        standardButtons: Kirigami.Dialog.NoButton
        property bool answered: false
        onOpened: answered = false
        customFooterActions: [
            Kirigami.Action {
                text: qsTr("Move Them")
                icon.name: "edit-delete"
                onTriggered: { deletionDialog.answered = true; deletionDialog.close(); Sync.confirmPending(true) }
            },
            Kirigami.Action {
                text: qsTr("Keep Them")
                icon.name: "dialog-ok"
                onTriggered: { deletionDialog.answered = true; deletionDialog.close(); Sync.confirmPending(false) }
            }
        ]
        onClosed: if (!answered) Sync.dismissDeletion()
    }

    // A file from another system points connections that sign in here somewhere else.
    Kirigami.PromptDialog {
        id: addressDialog
        readonly property var changes: Sync.pendingAddress
        title: changes.length > 0 ? Plain.plain(qsTr("%1 changed where %2 connections point").arg(changes[0].system).arg(changes.length)) : ""
        subtitle: Plain.plain(changes.slice(0, 8).map(x => (x.name || x.id) + ": " + x.from + " → " + x.to).join("\n")
                  + (changes.length > 8 ? "\n" + qsTr("and %1 more").arg(changes.length - 8) : ""))
        standardButtons: Kirigami.Dialog.NoButton
        property bool answered: false
        onOpened: answered = false
        customFooterActions: [
            Kirigami.Action {
                text: qsTr("Accept")
                icon.name: "dialog-ok"
                onTriggered: { addressDialog.answered = true; addressDialog.close(); Sync.confirmAddress(true) }
            },
            Kirigami.Action {
                text: qsTr("Keep Mine")
                icon.name: "dialog-cancel"
                onTriggered: { addressDialog.answered = true; addressDialog.close(); Sync.confirmAddress(false) }
            }
        ]
        onClosed: if (!answered) Sync.dismissAddress()
    }

    function askPurge(id) {
        const c = Store.trashedGet(id)
        if (!c)
            return
        purgeDialog.cid = id
        purgeDialog.label = c.name || c.host
        purgeDialog.open()
    }

    function askDelete(id) {
        const c = Store.get(id)
        if (!c)
            return
        deleteDialog.cid = id
        deleteDialog.label = c.name || c.host
        deleteDialog.open()
    }

    // ---------------------------------------------------------------- toolbar
    header: QQC2.ToolBar {
        RowLayout {
            anchors.fill: parent
            spacing: Kirigami.Units.smallSpacing
            QQC2.ToolButton {
                icon.name: "network-connect"
                text: qsTr("Connect")
                display: QQC2.AbstractButton.TextBesideIcon
                enabled: root.current !== null && !root.inTrash
                onClicked: root.connectTo(root.selectedId)
            }
            QQC2.ToolButton {
                icon.name: "network-disconnect"
                text: qsTr("Disconnect")
                display: QQC2.AbstractButton.TextBesideIcon
                enabled: Sessions.isActive(root.shown)
                onClicked: Sessions.stop(root.shown.id)
            }
            QQC2.ToolButton {
                icon.name: "document-edit"
                text: qsTr("Edit")
                display: QQC2.AbstractButton.TextBesideIcon
                QQC2.ToolTip.text: qsTr("Edit (F2)")
                QQC2.ToolTip.visible: hovered
                enabled: root.current !== null && !root.inTrash && !root.current.quick
                onClicked: root.openEditor(root.current)
            }
            QQC2.ToolSeparator { visible: root.shown !== null }
            QQC2.ToolButton {
                visible: root.shown !== null && (root.shown.protocol === "rdp" || root.shown.protocol === "vnc")
                enabled: !!root.shownTab && Sessions.isActive(root.shown)
                text: "Ctrl+Alt+Del"
                icon.name: "input-keyboard"
                display: QQC2.AbstractButton.TextBesideIcon
                onClicked: root.shownTab.view.sendCtrlAltDel()
            }
            Item { Layout.fillWidth: true }
            QQC2.ToolButton {
                id: pinButton
                icon.name: "window-pin"
                text: qsTr("Pin Connections")
                display: QQC2.AbstractButton.TextBesideIcon
                checkable: true
                QQC2.ToolTip.text: qsTr("Show the connections list beside sessions (Ctrl+Shift+P)")
                QQC2.ToolTip.visible: hovered
                QQC2.ToolTip.delay: Kirigami.Units.toolTipDelay
                onClicked: Store.setUi("pinned", !root.pinned)
                // The click toggles `checked`; the store is the truth.
                Binding { target: pinButton; property: "checked"; value: root.pinned }
            }
            QQC2.ToolButton {
                icon.name: "list-add"
                text: qsTr("New")
                display: QQC2.AbstractButton.TextBesideIcon
                QQC2.ToolTip.text: qsTr("New Connection (Ctrl+N)")
                QQC2.ToolTip.visible: hovered
                onClicked: root.openEditor(null, root.current ? root.current.group : "")
            }
            QQC2.ToolButton {
                icon.name: "quickopen"
                text: qsTr("Quick Connect")
                display: QQC2.AbstractButton.TextBesideIcon
                QQC2.ToolTip.text: qsTr("Connect to an address without saving it (Ctrl+L)")
                QQC2.ToolTip.visible: hovered
                onClicked: root.openQuick()
            }
            Kirigami.SearchField {
                id: searchField
                Layout.preferredWidth: Kirigami.Units.gridUnit * 16
                placeholderText: qsTr("Search connections…")
                enabled: tabs.currentIndex === 0
                onTextChanged: root.query = text
                onAccepted: list.focusList()
                Keys.onDownPressed: list.focusList()
            }
            QQC2.ToolButton {
                icon.name: "view-fullscreen"
                text: qsTr("Full Screen")
                display: QQC2.AbstractButton.IconOnly
                enabled: tabs.currentIndex > 0
                QQC2.ToolTip.text: text // plain-ok: the constant text above
                QQC2.ToolTip.visible: hovered
                onClicked: root.visibility = root.visibility === Window.FullScreen ? Window.Windowed : Window.FullScreen
            }
            QQC2.ToolButton {
                id: menuButton
                icon.name: "application-menu"
                text: qsTr("Menu")
                display: QQC2.AbstractButton.IconOnly
                onClicked: appMenu.popup(menuButton, 0, menuButton.height)
                QQC2.Menu {
                    id: appMenu
                    // Import and export are in Settings (Import & Export).
                    QQC2.MenuItem { icon.name: "configure"; text: qsTr("Settings…"); onTriggered: settings.open() }
                    QQC2.MenuSeparator {}
                    QQC2.MenuItem { icon.name: "help-about"; text: qsTr("About DeskHatch"); onTriggered: aboutDialog.open() }
                }
            }
        }
    }

    // The count, left; the right stays empty (KDE shows shortcuts in menus and tooltips).
    footer: QQC2.ToolBar {
        position: QQC2.ToolBar.Footer
        implicitHeight: footerLabel.implicitHeight + Kirigami.Units.smallSpacing * 2
        QQC2.Label {
            id: footerLabel
            anchors.verticalCenter: parent.verticalCenter
            anchors.left: parent.left
            anchors.leftMargin: Kirigami.Units.smallSpacing
            textFormat: Text.PlainText
            text: Store.connections.length === 1 ? qsTr("1 connection") : qsTr("%1 connections").arg(Store.connections.length)
            font: Kirigami.Theme.smallFont
            opacity: 0.7
        }
        QQC2.Label {
            visible: Sync.enabled
            anchors.verticalCenter: parent.verticalCenter
            anchors.right: parent.right
            anchors.rightMargin: Kirigami.Units.smallSpacing
            textFormat: Text.PlainText
            text: Sync.busy ? qsTr("Syncing…")
                  : Sync.lastError !== "" ? qsTr("Sync failed")
                  : Sync.lastSync ? qsTr("Synced %1").arg(Qt.formatTime(new Date(Sync.lastSync), Locale.ShortFormat)) : ""
            color: Sync.lastError !== "" ? Kirigami.Theme.negativeTextColor : Kirigami.Theme.textColor
            font: Kirigami.Theme.smallFont
            opacity: 0.7
        }
        RowLayout {
            visible: Sessions.activeCount > 0
            anchors.verticalCenter: parent.verticalCenter
            anchors.left: footerLabel.right
            anchors.leftMargin: Kirigami.Units.largeSpacing
            spacing: Kirigami.Units.smallSpacing
            Rectangle {
                implicitWidth: Kirigami.Units.smallSpacing * 2
                implicitHeight: implicitWidth
                radius: width / 2
                color: Kirigami.Theme.positiveTextColor
            }
            QQC2.Label {
                textFormat: Text.PlainText
                text: qsTr("%1 active").arg(Sessions.activeCount)
                font: Kirigami.Theme.smallFont
                color: Kirigami.Theme.positiveTextColor
            }
        }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0
        Kirigami.InlineMessage {
            Layout.fillWidth: true
            visible: Store.broken
            type: Kirigami.MessageType.Error
            text: qsTr("connections.json could not be read. Nothing is changed until it reads again.")
        }
        Kirigami.InlineMessage {
            Layout.fillWidth: true
            visible: root.notice !== ""
            type: Kirigami.MessageType.Error
            text: Plain.plain(qsTr("Not saved: %1").arg(root.notice))
            showCloseButton: true
            onVisibleChanged: if (!visible) root.notice = ""
        }
        Kirigami.InlineMessage {
            Layout.fillWidth: true
            visible: root.syncNotice !== ""
            type: root.syncNoticeError ? Kirigami.MessageType.Warning : Kirigami.MessageType.Positive
            text: Plain.plain(root.syncNotice)
            showCloseButton: true
            onVisibleChanged: if (!visible) root.syncNotice = ""
        }
        QQC2.TabBar {
            id: tabs
            Layout.fillWidth: true
            QQC2.TabButton {
                text: qsTr("Connections")
                icon.name: "network-workgroup"
                width: implicitWidth
            }
            Repeater {
                model: root.openTabs
                QQC2.TabButton {
                    id: tab
                    required property int index
                    required property string modelData
                    readonly property var session: Sessions.get(modelData)
                    width: implicitWidth + close.width
                    text: session ? Plain.plain(session.name) : ""
                    icon.name: Icons.protocol(session ? session.protocol : "")
                    rightPadding: close.width + Kirigami.Units.smallSpacing
                    // A green dot while the session is up, amber while it connects.
                    Rectangle {
                        visible: !!tab.session && Sessions.isActive(tab.session)
                        x: Kirigami.Units.smallSpacing
                        y: Kirigami.Units.smallSpacing
                        implicitWidth: Kirigami.Units.smallSpacing * 2
                        implicitHeight: implicitWidth
                        width: implicitWidth
                        height: implicitHeight
                        radius: width / 2
                        color: tab.session && tab.session.state === "connected" ? Kirigami.Theme.positiveTextColor : Kirigami.Theme.neutralTextColor
                    }
                    QQC2.ToolButton {
                        id: close
                        anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        icon.name: "window-close-symbolic"
                        icon.width: Kirigami.Units.iconSizes.small
                        icon.height: Kirigami.Units.iconSizes.small
                        flat: true
                        implicitWidth: Kirigami.Units.iconSizes.small + Kirigami.Units.smallSpacing * 2
                        implicitHeight: implicitWidth
                        QQC2.ToolTip.text: qsTr("Close Tab")
                        QQC2.ToolTip.visible: hovered
                        onClicked: root.closeTab(tab.index)
                    }
                }
            }
        }

        StackLayout {
            id: stack
            Layout.fillWidth: true
            Layout.fillHeight: true
            currentIndex: tabs.currentIndex < 1 ? 0 : 1

            // ---------------------------------------------------------- the connections tab
            QQC2.SplitView {
                id: split
                function save() { splitSettings.state = saveState() }
                // A handle was let go: remember the sizes.
                onResizingChanged: if (!resizing) save()
                Component.onCompleted: if (splitSettings.state) restoreState(splitSettings.state)
                PlacesSidebar {
                    QQC2.SplitView.preferredWidth: Kirigami.Units.gridUnit * 12
                    QQC2.SplitView.minimumWidth: Kirigami.Units.gridUnit * 8
                    filter: root.filter
                    onChosen: f => root.filter = f
                    dragging: root.dragging !== null
                    dragGroup: root.dragging ? root.dragging.group || "" : ""
                    onDroppedOnGroup: name => root.dropOnGroup(name)
                    onNewGroupRequested: { groupEditor.open("", false); root.pendingGroupMove = [] }
                    onGroupEditRequested: (name, rename) => { groupEditor.open(name, rename); root.pendingGroupMove = [] }
                    onNewCredentialRequested: credentialEditor.open(null)
                    onCredentialEditRequested: id => credentialEditor.open(Store.credential(id))
                }
                ConnectionList {
                    id: list
                    QQC2.SplitView.fillWidth: true
                    QQC2.SplitView.minimumWidth: Kirigami.Units.gridUnit * 12
                    filter: root.filter
                    query: root.query
                    onShowAllRequested: { searchField.text = ""; root.filter = "all" }
                    onConnectRequested: id => root.connectTo(id)
                    onEditRequested: id => root.openEditor(Store.get(id))
                    onDuplicateRequested: id => root.duplicate(id)
                    onFavouriteRequested: id => Store.toggleFavourite(id)
                    onDeleteRequested: id => root.askDelete(id)
                    onRestoreRequested: id => root.restore(id)
                    onPurgeRequested: id => root.askPurge(id)
                    onSaveQuickRequested: id => root.saveQuick(id)
                    onForgetQuickRequested: id => root.forgetQuick(id)
                    rowDragging: root.dragging !== null
                    dragGroup: root.dragging ? root.dragging.group || "" : ""
                    onRowDragStarted: id => root.dragFrom(id)
                    onDragMoved: (x, y) => root.dragTo(x, y)
                    onRowDragEnded: root.dragDone()
                    onRowDragCancelled: root.dragCancel()
                    onDroppedOnGroup: name => root.dropOnGroup(name)
                }
                Detail {
                    QQC2.SplitView.preferredWidth: Kirigami.Units.gridUnit * 24
                    QQC2.SplitView.minimumWidth: Kirigami.Units.gridUnit * 14
                    connection: root.current
                    onConnectRequested: root.connectTo(root.selectedId)
                    onEditRequested: root.openEditor(root.current)
                    onDuplicateRequested: root.duplicate(root.selectedId)
                    onFavouriteRequested: Store.toggleFavourite(root.selectedId)
                    onDeleteRequested: root.askDelete(root.selectedId)
                    onRestoreRequested: root.restore(root.selectedId)
                    onPurgeRequested: root.askPurge(root.selectedId)
                    onSaveQuickRequested: root.saveQuick(root.selectedId)
                    onForgetQuickRequested: root.forgetQuick(root.selectedId)
                    onNewRequested: root.openEditor(null, "")
                }
            }

            // ---------------------------------------------------------- the sessions, with the docked list
            RowLayout {
                spacing: 0
                PinnedList {
                    visible: root.pinned
                    Layout.fillHeight: true
                    Layout.preferredWidth: Kirigami.Units.gridUnit * 14
                    currentConnection: root.shown ? root.shown.connection : ""
                    onSwitchRequested: id => root.connectTo(id)
                    onConnectRequested: id => root.connectTo(id)
                }
                Kirigami.Separator { visible: root.pinned; Layout.fillHeight: true }
                StackLayout {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    currentIndex: tabs.currentIndex - 1

                    Repeater {
                        id: sessionRepeater
                        model: root.openTabs
                        SessionTab {
                            id: sessionTab
                            required property int index
                            required property string modelData
                            session: Sessions.get(modelData)
                            current: tabs.currentIndex === index + 1
                            onReconnectRequested: root.reconnect(index)
                            onCloseRequested: root.closeTab(index)
                        }
                    }
                }
            }
        }
    }

    GroupEditor {
        id: groupEditor
        transientParent: root
        // A connection dropped on "New group" moves in once the group is made.
        onSaved: name => {
            const moving = root.pendingGroupMove
            root.pendingGroupMove = []
            if (moving.length > 0)
                root.moveToGroup(moving, name)
        }
        // Deleted or renamed away from under the filter: show everything.
        onRenamed: (from, to) => { if (root.filter === "group:" + from) root.filter = "group:" + to }
        onDeleted: name => { if (root.filter === "group:" + name) root.filter = "all" }
    }

    CredentialEditor {
        id: credentialEditor
        transientParent: root
    }

    SettingsDialog {
        id: settings
        transientParent: root
    }

    Editor {
        id: editor
        transientParent: root
        onSaved: id => {
            root.selectedId = id
            if (root.connectAfterSave) {
                root.connectAfterSave = false
                root.connectTo(id)
            }
        }
    }

    QuickConnect {
        id: quickDialog
        transientParent: root
        onConnectRequested: spec => root.quickConnect(spec)
    }

    // What follows the pointer while a connection is dragged onto a group. Its corner is the
    // pointer: that is where the groups look for it.
    Item {
        id: dragLayer
        anchors.fill: parent
        z: 1000
        enabled: false
        Item {
            id: dragProxy
            visible: root.draggingId !== ""
            Drag.active: root.draggingId !== ""
            Drag.keys: ["connection"]
            Rectangle {
                x: Kirigami.Units.largeSpacing
                y: Kirigami.Units.smallSpacing
                width: dragLabel.implicitWidth + Kirigami.Units.largeSpacing * 2
                height: dragLabel.implicitHeight + Kirigami.Units.smallSpacing * 2
                radius: 3
                color: Kirigami.Theme.backgroundColor
                border.width: 1
                border.color: Kirigami.Theme.highlightColor
                QQC2.Label {
                    id: dragLabel
                    anchors.centerIn: parent
                    textFormat: Text.PlainText
                    text: root.dragging ? (root.dragging.name || root.dragging.host) : ""
                }
            }
        }
    }
}
