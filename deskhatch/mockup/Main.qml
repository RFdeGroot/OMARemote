// DeskHatch look mock-up (roadmap step 3): the desktop parts of Kirigami only, on qqc2-desktop-style,
// to judge next to System Settings and Dolphin before the real front end starts. Fake data, no backend.
// Run: deskhatch/mockup/run.sh
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import QtQuick.Window
import org.kde.kirigami as Kirigami

QQC2.ApplicationWindow {
    id: root
    width: 1280
    height: 800
    visible: true
    title: tabs.currentIndex > 0 ? openTabs.get(tabs.currentIndex - 1).name + " — DeskHatch" : "DeskHatch"

    readonly property var current: connections.count && list.currentIndex >= 0 ? connections.get(list.currentIndex) : null
    // The session in the shown tab (null on Overview): its actions join the main toolbar, as Dolphin's do
    readonly property var session: tabs.currentIndex > 0 && tabs.currentIndex <= openTabs.count
                                   ? openTabs.get(tabs.currentIndex - 1) : null

    function protocolIcon(p) {
        return p === "ssh" ? "utilities-terminal" : p === "vnc" ? "krdc" : p === "gliff" ? "video-display" : "computer"
    }
    function openSession(c) {
        for (let i = 0; i < openTabs.count; ++i)
            if (openTabs.get(i).name === c.name) { tabs.currentIndex = i + 1; return }
        openTabs.append({ name: c.name, host: c.host, protocol: c.protocol })
        for (let j = 0; j < connections.count; ++j)
            if (connections.get(j).name === c.name) connections.setProperty(j, "connected", true)
        tabs.currentIndex = openTabs.count
    }
    function closeSession(i) {
        const name = openTabs.get(i).name
        for (let j = 0; j < connections.count; ++j)
            if (connections.get(j).name === name) connections.setProperty(j, "connected", false)
        openTabs.remove(i)
        tabs.currentIndex = Math.min(tabs.currentIndex, openTabs.count)
    }

    ListModel {
        id: connections
        ListElement { group: "Office"; name: "Office PC"; host: "pc-01.example.lan"; protocol: "rdp"; user: "alex"; domain: "example.lan"; connected: true; last: "Today, 09:12" }
        ListElement { group: "Office"; name: "File server"; host: "files.example.lan"; protocol: "rdp"; user: "alex"; domain: "example.lan"; connected: false; last: "Yesterday" }
        ListElement { group: "Office"; name: "Build box"; host: "build.example.lan"; protocol: "ssh"; user: "alex"; domain: ""; connected: false; last: "3 days ago" }
        ListElement { group: "Home"; name: "NAS"; host: "nas.home.example"; protocol: "ssh"; user: "admin"; domain: ""; connected: false; last: "Last week" }
        ListElement { group: "Home"; name: "MacBook"; host: "macbook.home.example"; protocol: "vnc"; user: ""; domain: ""; connected: false; last: "Never" }
        ListElement { group: "Home"; name: "Desktop (Gliff)"; host: "desktop.home.example"; protocol: "gliff"; user: "alex"; domain: ""; connected: false; last: "Today, 08:40" }
    }
    ListModel {
        id: openTabs
        ListElement { name: "Office PC"; host: "pc-01.example.lan"; protocol: "rdp" }
    }

    Shortcut { sequences: [StandardKey.New]; onActivated: editor.open(null) }
    Shortcut { sequences: ["F2", "Ctrl+E"]; onActivated: if (root.current) editor.open(root.current) }
    Shortcut { sequences: [StandardKey.Find]; onActivated: search.forceActiveFocus() }
    Shortcut { sequences: [StandardKey.Close]; onActivated: if (tabs.currentIndex > 0) root.closeSession(tabs.currentIndex - 1) }

    header: QQC2.ToolBar {
        RowLayout {
            anchors.fill: parent
            spacing: Kirigami.Units.smallSpacing
            QQC2.ToolButton {
                icon.name: "network-connect"
                text: "Connect"
                display: QQC2.AbstractButton.TextBesideIcon
                enabled: root.current !== null
                onClicked: root.openSession(root.current)
            }
            QQC2.ToolButton {
                icon.name: "network-disconnect"
                text: "Disconnect"
                display: QQC2.AbstractButton.TextBesideIcon
                enabled: tabs.currentIndex > 0
                onClicked: root.closeSession(tabs.currentIndex - 1)
            }
            QQC2.ToolSeparator {}
            QQC2.ToolButton {
                icon.name: "list-add"
                text: "New"
                display: QQC2.AbstractButton.TextBesideIcon
                onClicked: editor.open(null)
            }
            QQC2.ToolButton {
                icon.name: "document-edit"
                text: "Edit"
                display: QQC2.AbstractButton.TextBesideIcon
                enabled: root.current !== null
                onClicked: editor.open(root.current)
            }
            QQC2.ToolSeparator { visible: root.session !== null }
            QQC2.ToolButton {
                visible: root.session !== null && (root.session.protocol === "rdp" || root.session.protocol === "vnc")
                text: "Ctrl+Alt+Del"
                icon.name: "input-keyboard"
                display: QQC2.AbstractButton.TextBesideIcon
            }
            QQC2.ToolButton {
                visible: root.session !== null
                text: "Share Clipboard"
                icon.name: "edit-paste"
                checkable: true
                checked: true
                display: QQC2.AbstractButton.TextBesideIcon
            }
            Item { Layout.fillWidth: true }
            QQC2.ToolButton {
                icon.name: "view-fullscreen"
                text: "Full Screen"
                display: QQC2.AbstractButton.IconOnly
                enabled: tabs.currentIndex > 0
                QQC2.ToolTip.text: text
                QQC2.ToolTip.visible: hovered
                onClicked: root.visibility = root.visibility === Window.FullScreen ? Window.Windowed : Window.FullScreen
            }
            QQC2.ToolButton {
                id: menuButton
                icon.name: "application-menu"
                text: "Menu"
                display: QQC2.AbstractButton.IconOnly
                onClicked: appMenu.popup(menuButton, 0, menuButton.height)
                QQC2.Menu {
                    id: appMenu
                    QQC2.MenuItem { icon.name: "document-import"; text: "Import Connections…" }
                    QQC2.MenuItem { icon.name: "document-export"; text: "Export Connections…" }
                    QQC2.MenuItem { icon.name: "folder-sync"; text: "Sync Folder…" }
                    QQC2.MenuSeparator {}
                    QQC2.MenuItem { icon.name: "configure-shortcuts"; text: "Configure Keyboard Shortcuts…" }
                    QQC2.MenuItem { icon.name: "configure"; text: "Configure DeskHatch…" }
                    QQC2.MenuSeparator {}
                    QQC2.MenuItem { icon.name: "help-about"; text: "About DeskHatch" }
                }
            }
        }
    }

    QQC2.SplitView {
        anchors.fill: parent

        // ---------------------------------------------------------------- sidebar
        QQC2.Control {
            QQC2.SplitView.preferredWidth: Kirigami.Units.gridUnit * 16
            QQC2.SplitView.minimumWidth: Kirigami.Units.gridUnit * 11
            Kirigami.Theme.colorSet: Kirigami.Theme.View
            Kirigami.Theme.inherit: false
            padding: 0
            background: Rectangle { color: Kirigami.Theme.backgroundColor }

            contentItem: ColumnLayout {
                spacing: 0
                Kirigami.SearchField {
                    id: search
                    Layout.fillWidth: true
                    Layout.margins: Kirigami.Units.smallSpacing
                    placeholderText: "Search connections…"
                }
                QQC2.ScrollView {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    ListView {
                        id: list
                        model: connections
                        currentIndex: 0
                        clip: true
                        section.property: "group"
                        section.delegate: Kirigami.ListSectionHeader {
                            required property string section
                            width: ListView.view.width
                            text: section
                        }
                        delegate: QQC2.ItemDelegate {
                            id: row
                            required property int index
                            required property string name
                            required property string host
                            required property string protocol
                            required property bool connected
                            readonly property bool matches: search.text === ""
                                || (name + " " + host).toLowerCase().includes(search.text.toLowerCase())
                            width: ListView.view.width
                            visible: matches
                            height: matches ? implicitHeight : 0
                            highlighted: ListView.isCurrentItem
                            onClicked: list.currentIndex = index
                            onDoubleClicked: root.openSession(connections.get(index))
                            contentItem: RowLayout {
                                spacing: Kirigami.Units.largeSpacing
                                Kirigami.Icon {
                                    source: root.protocolIcon(row.protocol)
                                    Layout.preferredWidth: Kirigami.Units.iconSizes.medium
                                    Layout.preferredHeight: Kirigami.Units.iconSizes.medium
                                }
                                ColumnLayout {
                                    spacing: 0
                                    Layout.fillWidth: true
                                    QQC2.Label { text: row.name; elide: Text.ElideRight; Layout.fillWidth: true }
                                    QQC2.Label {
                                        text: row.protocol.toUpperCase() + " · " + row.host
                                        elide: Text.ElideRight
                                        Layout.fillWidth: true
                                        font: Kirigami.Theme.smallFont
                                        opacity: 0.7
                                    }
                                }
                                Rectangle {
                                    visible: row.connected
                                    width: Kirigami.Units.smallSpacing * 2
                                    height: width
                                    radius: width / 2
                                    color: Kirigami.Theme.positiveTextColor
                                }
                            }
                            QQC2.ToolTip.text: row.connected ? "Connected" : ""
                            QQC2.ToolTip.visible: hovered && row.connected
                        }
                    }
                }
            }
        }

        // ---------------------------------------------------------------- tabs
        ColumnLayout {
            spacing: 0
            QQC2.TabBar {
                id: tabs
                Layout.fillWidth: true
                currentIndex: 1
                QQC2.TabButton {
                    text: "Overview"
                    icon.name: "view-list-details"
                    width: implicitWidth
                }
                Repeater {
                    model: openTabs
                    QQC2.TabButton {
                        id: tab
                        required property int index
                        required property string name
                        required property string protocol
                        width: implicitWidth + close.width
                        text: name
                        icon.name: root.protocolIcon(protocol)
                        rightPadding: close.width + Kirigami.Units.smallSpacing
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
                            QQC2.ToolTip.text: "Close Tab"
                            QQC2.ToolTip.visible: hovered
                            onClicked: root.closeSession(tab.index)
                        }
                    }
                }
            }

            StackLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                currentIndex: tabs.currentIndex

                // Overview: the selected connection, in the window's own colours
                QQC2.Page {
                    padding: Kirigami.Units.gridUnit * 2
                    Kirigami.PlaceholderMessage {
                        anchors.centerIn: parent
                        visible: root.current === null
                        icon.name: "network-workgroup"
                        text: "No connection selected"
                        explanation: "Pick one in the sidebar, or make a new one."
                    }
                    ColumnLayout {
                        visible: root.current !== null
                        anchors.left: parent.left
                        anchors.right: parent.right
                        spacing: Kirigami.Units.largeSpacing
                        RowLayout {
                            spacing: Kirigami.Units.largeSpacing
                            Kirigami.Icon {
                                source: root.current ? root.protocolIcon(root.current.protocol) : ""
                                Layout.preferredWidth: Kirigami.Units.iconSizes.huge
                                Layout.preferredHeight: Kirigami.Units.iconSizes.huge
                            }
                            ColumnLayout {
                                spacing: 0
                                Kirigami.Heading { text: root.current ? root.current.name : ""; level: 1 }
                                QQC2.Label {
                                    text: root.current ? root.current.protocol.toUpperCase() + " · " + root.current.host : ""
                                    opacity: 0.7
                                }
                            }
                            Item { Layout.fillWidth: true }
                            QQC2.Button {
                                text: "Edit…"
                                icon.name: "document-edit"
                                onClicked: editor.open(root.current)
                            }
                            QQC2.Button {
                                text: root.current && root.current.connected ? "Show" : "Connect"
                                icon.name: "network-connect"
                                highlighted: true
                                onClicked: root.openSession(root.current)
                            }
                        }
                        Kirigami.Separator { Layout.fillWidth: true }
                        Kirigami.FormLayout {
                            Layout.fillWidth: true
                            QQC2.Label { Kirigami.FormData.label: "User:"; text: root.current && root.current.user ? root.current.user : "Asked when connecting" }
                            QQC2.Label { Kirigami.FormData.label: "Domain:"; text: root.current && root.current.domain ? root.current.domain : "—" }
                            QQC2.Label { Kirigami.FormData.label: "Group:"; text: root.current ? root.current.group : "" }
                            QQC2.Label { Kirigami.FormData.label: "Last connected:"; text: root.current ? root.current.last : "" }
                        }
                    }
                }

                Repeater {
                    model: openTabs
                    // A session: the remote picture fills the tab; its actions are in the main toolbar
                    ColumnLayout {
                        id: session
                        required property string name
                        required property string host
                        required property string protocol
                        spacing: 0
                        // Stand-in for RdpView
                        Rectangle {
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            color: session.protocol === "ssh" ? "#1e1e2e" : "#0b5394"
                            gradient: session.protocol === "ssh" ? null : desktopGradient
                            Gradient {
                                id: desktopGradient
                                GradientStop { position: 0; color: "#1c6fb8" }
                                GradientStop { position: 1; color: "#0b3a66" }
                            }
                            QQC2.Label {
                                visible: session.protocol === "ssh"
                                anchors.fill: parent
                                anchors.margins: Kirigami.Units.largeSpacing
                                color: "#cdd6f4"
                                font.family: "monospace"
                                text: "alex@" + session.host.split(".")[0] + ":~$ uptime\n 09:14:02 up 12 days,  3:41,  1 user,  load average: 0.08, 0.11, 0.09\nalex@" + session.host.split(".")[0] + ":~$ █"
                            }
                            Rectangle {
                                visible: session.protocol !== "ssh"
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.bottom: parent.bottom
                                height: 40
                                color: "#cc1b1b1f"
                                QQC2.Label {
                                    anchors.centerIn: parent
                                    color: "white"
                                    text: "Remote desktop of " + session.name
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    // ---------------------------------------------------------------- edit dialog
    // Its own window, as KDE apps edit things (Konsole's profiles, Dolphin's settings)
    Window {
        id: editor
        property var connection: null
        function open(c) {
            connection = c
            nameField.text = c ? c.name : ""
            hostField.text = c ? c.host : ""
            userField.text = c ? c.user : ""
            domainField.text = c ? c.domain : ""
            protocolBox.currentIndex = c ? ["rdp", "vnc", "ssh", "gliff"].indexOf(c.protocol) : 0
            groupBox.currentIndex = c && c.group === "Home" ? 1 : 0
            show()
            raise()
            nameField.forceActiveFocus()
        }
        transientParent: root
        modality: Qt.WindowModal
        title: connection ? "Edit Connection — " + connection.name : "New Connection"
        width: Kirigami.Units.gridUnit * 30
        height: Kirigami.Units.gridUnit * 30
        minimumWidth: Kirigami.Units.gridUnit * 24
        color: Kirigami.Theme.backgroundColor

        QQC2.Page {
            anchors.fill: parent
            QQC2.ScrollView {
                anchors.fill: parent
                contentWidth: availableWidth
                Kirigami.FormLayout {
                    width: parent.width
                    QQC2.TextField { id: nameField; Kirigami.FormData.label: "Name:" }
                    QQC2.ComboBox {
                        id: protocolBox
                        Kirigami.FormData.label: "Protocol:"
                        model: ["RDP (Windows)", "VNC", "SSH", "Gliff (Omarchy)"]
                    }
                    QQC2.TextField { id: hostField; Kirigami.FormData.label: "Host:"; placeholderText: "name or address" }
                    QQC2.ComboBox { id: groupBox; Kirigami.FormData.label: "Group:"; model: ["Office", "Home"]; editable: true }

                    Kirigami.Separator { Kirigami.FormData.isSection: true; Kirigami.FormData.label: "Sign In" }
                    QQC2.TextField { id: userField; Kirigami.FormData.label: "User:"; placeholderText: "Asked when connecting" }
                    QQC2.TextField {
                        id: domainField
                        Kirigami.FormData.label: "Domain:"
                        visible: protocolBox.currentIndex === 0
                        placeholderText: "example.lan"
                    }
                    QQC2.CheckBox { text: "Remember the password in KWallet"; visible: protocolBox.currentIndex <= 1 }
                    RowLayout {
                        Kirigami.FormData.label: "Key:"
                        visible: protocolBox.currentIndex >= 2
                        QQC2.TextField { placeholderText: "~/.ssh/id_ed25519"; Layout.fillWidth: true }
                        QQC2.Button { icon.name: "document-open"; QQC2.ToolTip.text: "Choose a key…"; QQC2.ToolTip.visible: hovered }
                    }

                    Kirigami.Separator { Kirigami.FormData.isSection: true; Kirigami.FormData.label: "Display" }
                    QQC2.ComboBox {
                        Kirigami.FormData.label: "Size:"
                        model: ["Follow the window", "Fixed size", "Full screen"]
                    }
                    QQC2.ComboBox {
                        Kirigami.FormData.label: "Scale:"
                        visible: protocolBox.currentIndex === 0
                        model: ["Like this screen", "100%", "125%", "150%", "200%"]
                    }
                    QQC2.CheckBox { Kirigami.FormData.label: "Clipboard:"; text: "Share with the remote computer"; checked: true }
                    QQC2.CheckBox { Kirigami.FormData.label: "Sound:"; text: "Play remote sound here"; checked: true; visible: protocolBox.currentIndex === 0 }
                }
            }
            footer: QQC2.DialogButtonBox {
                standardButtons: QQC2.DialogButtonBox.Ok | QQC2.DialogButtonBox.Cancel
                onAccepted: editor.close()
                onRejected: editor.close()
            }
        }
        Shortcut { sequences: [StandardKey.Cancel]; onActivated: editor.close() }
    }
}
