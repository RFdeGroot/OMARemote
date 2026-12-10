pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import DeskHatch
import "js/Format.js" as Format
import "js/Icons.js" as Icons

// The right pane: the selected connection, how to start it, its sessions and its facts.
// It only reports what the user asked for; Main does it.
QQC2.Control {
    id: root

    // A resolved connection (saved, quick or trashed), or null.
    property var connection: null

    signal connectRequested()
    signal editRequested()
    signal duplicateRequested()
    signal favouriteRequested()
    signal deleteRequested()
    signal restoreRequested()
    signal purgeRequested()
    signal newRequested()
    signal saveQuickRequested()
    signal forgetQuickRequested()

    // In Recently deleted: it can come back or go for good, nothing else.
    readonly property bool inTrash: !!connection && !!connection.trashedAt
    // Typed in the search and not saved: this system's only.
    readonly property bool quick: !!connection && !!connection.quick
    readonly property bool ssh: !!connection && (connection.protocol === "ssh" || connection.protocol === "gliff")
    readonly property var sessions: { Sessions.sessions; return connection ? Sessions.forConnection(connection.id) : [] }
    readonly property bool running: sessions.some(s => Sessions.isActive(s))

    // The keyring is asked, not the file: a password is "saved" only when it is there.
    readonly property bool passwordStored: !!connection && !!connection.savePassword
        && Secrets.stored(connection.secretKind, connection.secretId) === true
    function askKeyring() {
        if (connection && connection.savePassword && connection.secretId && !ssh)
            Secrets.check(connection.secretKind, connection.secretId)
    }
    onConnectionChanged: askKeyring()

    function account(c) {
        if (c.protocol === "ssh" || c.protocol === "gliff")
            return c.username ? c.username : qsTr("From ~/.ssh/config, else yours")
        const who = Format.account(c) || qsTr("Asked when connecting")
        if (c.credentialSource === "group")
            return c.secretId ? qsTr("%1 (from group %2)").arg(who).arg(c.group)
                              : qsTr("Asked when connecting (group %1 has no credentials)").arg(c.group)
        if (c.credentialSource === "set")
            return qsTr("%1 (credential set)").arg(who)
        return who
    }

    LogDialog { id: logDialog }

    Kirigami.Theme.colorSet: Kirigami.Theme.Window
    Kirigami.Theme.inherit: false
    padding: 0
    background: Rectangle { color: Kirigami.Theme.backgroundColor }

    // Nothing to show: the library is empty or the filter hides everything.
    contentItem: Item {
        Kirigami.PlaceholderMessage {
            anchors.centerIn: parent
            width: parent.width - Kirigami.Units.gridUnit * 4
            visible: root.connection === null
            icon.name: Store.connections.length === 0 ? "network-workgroup" : "preferences-system-network"
            text: Store.connections.length === 0 ? qsTr("No connections yet") : qsTr("Nothing selected") // plain-ok: constants
            explanation: Store.connections.length === 0 ? qsTr("Add a computer you want to connect to.") // plain-ok: constants
                                                        : qsTr("Pick a connection from the list.")
            helpfulAction: Kirigami.Action {
                icon.name: "list-add"
                text: qsTr("New Connection…")
                onTriggered: root.newRequested()
            }
        }

        QQC2.ScrollView {
            anchors.fill: parent
            visible: root.connection !== null
            contentWidth: availableWidth
            ColumnLayout {
                x: Kirigami.Units.gridUnit
                y: Kirigami.Units.gridUnit
                width: parent.width - 2 * Kirigami.Units.gridUnit
                spacing: Kirigami.Units.largeSpacing

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Kirigami.Units.largeSpacing
                    Rectangle {
                        implicitWidth: Kirigami.Units.iconSizes.huge + Kirigami.Units.largeSpacing * 2
                        implicitHeight: implicitWidth
                        radius: Kirigami.Units.cornerRadius
                        color: Qt.alpha(Kirigami.Theme.highlightColor, 0.18)
                        Kirigami.Icon {
                            anchors.centerIn: parent
                            source: root.connection ? Icons.protocol(root.connection.protocol) : ""
                            width: Kirigami.Units.iconSizes.large
                            height: width
                        }
                    }
                    ColumnLayout {
                        spacing: 0
                        Layout.fillWidth: true
                        Kirigami.Heading {
                            textFormat: Text.PlainText
                            text: root.connection ? (root.connection.name || root.connection.host) : ""
                            level: 1
                            elide: Text.ElideRight
                            Layout.fillWidth: true
                        }
                        QQC2.Label {
                            textFormat: Text.PlainText
                            text: root.connection ? String(root.connection.protocol || "rdp").toUpperCase() + " · " + Format.address(root.connection) : ""
                            elide: Text.ElideRight
                            Layout.fillWidth: true
                            opacity: 0.7
                        }
                    }
                    QQC2.ToolButton {
                        visible: !root.inTrash && !root.quick
                        Layout.alignment: Qt.AlignTop
                        readonly property bool on: !!root.connection && !!root.connection.favourite
                        icon.name: on ? "starred-symbolic" : "non-starred-symbolic"
                        text: on ? qsTr("Remove from Favourites") : qsTr("Add to Favourites") // plain-ok: constants
                        display: QQC2.AbstractButton.IconOnly
                        QQC2.ToolTip.text: text // plain-ok: the constant text above
                        QQC2.ToolTip.visible: hovered
                        onClicked: root.favouriteRequested()
                    }
                }

                QQC2.Label {
                    Layout.fillWidth: true
                    visible: root.inTrash
                    wrapMode: Text.Wrap
                    opacity: 0.7
                    textFormat: Text.PlainText
                    text: !root.inTrash ? "" : qsTr("Deleted %1").arg(Format.ago(Math.floor(root.connection.trashedAt / 1000)))
                          + (root.connection.trashedFrom && root.connection.trashedFrom !== "local" ? qsTr(" on %1").arg(root.connection.trashedFrom) : "")
                          + qsTr(". Kept for 30 days, with its user name and password, then deleted for good.")
                }
                QQC2.Label {
                    Layout.fillWidth: true
                    visible: root.quick
                    wrapMode: Text.Wrap
                    opacity: 0.7
                    text: qsTr("A quick connection: kept on this system only, not synced.")
                }

                QQC2.Button {
                    Layout.fillWidth: true
                    highlighted: true
                    icon.name: root.inTrash ? "edit-undo" : "network-connect"
                    text: root.inTrash ? qsTr("Restore") : root.running ? qsTr("Show Session") : qsTr("Connect") // plain-ok: constants
                    QQC2.ToolTip.text: root.inTrash ? qsTr("Restore") : qsTr("%1 (Enter)").arg(text) // plain-ok: constants
                    QQC2.ToolTip.visible: hovered
                    onClicked: root.inTrash ? root.restoreRequested() : root.connectRequested()
                }
                RowLayout {
                    Layout.fillWidth: true
                    visible: root.quick
                    spacing: Kirigami.Units.smallSpacing
                    QQC2.Button {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        icon.name: "document-save"
                        text: qsTr("Save as Connection…")
                        onClicked: root.saveQuickRequested()
                    }
                    QQC2.Button {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        icon.name: "edit-delete"
                        icon.color: Kirigami.Theme.negativeTextColor
                        palette.buttonText: Kirigami.Theme.negativeTextColor
                        text: qsTr("Forget")
                        QQC2.ToolTip.text: qsTr("Forget (Del)")
                        QQC2.ToolTip.visible: hovered
                        onClicked: root.forgetQuickRequested()
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    visible: !root.quick
                    spacing: Kirigami.Units.smallSpacing
                    QQC2.Button {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        visible: !root.inTrash
                        icon.name: "document-edit"
                        text: qsTr("Edit…")
                        QQC2.ToolTip.text: qsTr("Edit (F2)")
                        QQC2.ToolTip.visible: hovered
                        onClicked: root.editRequested()
                    }
                    QQC2.Button {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        visible: !root.inTrash
                        icon.name: "edit-copy"
                        text: qsTr("Duplicate")
                        onClicked: root.duplicateRequested()
                    }
                    QQC2.Button {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        icon.name: "edit-delete"
                        icon.color: Kirigami.Theme.negativeTextColor
                        palette.buttonText: Kirigami.Theme.negativeTextColor
                        text: root.inTrash ? qsTr("Delete Now…") : qsTr("Delete…") // plain-ok: constants
                        QQC2.ToolTip.text: qsTr("Delete (Del)")
                        QQC2.ToolTip.visible: hovered
                        onClicked: root.inTrash ? root.purgeRequested() : root.deleteRequested()
                    }
                }

                // Sessions of this connection, newest first.
                Kirigami.Heading {
                    visible: root.sessions.length > 0
                    level: 5
                    text: qsTr("Sessions")
                    type: Kirigami.Heading.Primary
                }
                Repeater {
                    model: root.sessions
                    delegate: Kirigami.AbstractCard {
                        id: card
                        required property var modelData
                        readonly property bool live: Sessions.isActive(modelData)
                        Layout.fillWidth: true
                        contentItem: ColumnLayout {
                            spacing: Kirigami.Units.smallSpacing
                            RowLayout {
                                spacing: Kirigami.Units.smallSpacing
                                Rectangle {
                                    implicitWidth: Kirigami.Units.smallSpacing * 2
                                    implicitHeight: implicitWidth
                                    radius: width / 2
                                    color: card.modelData.state === "connected" ? Kirigami.Theme.positiveTextColor
                                         : card.modelData.state === "failed" ? Kirigami.Theme.negativeTextColor
                                         : card.modelData.state === "connecting" ? Kirigami.Theme.neutralTextColor
                                         : Kirigami.Theme.disabledTextColor
                                }
                                QQC2.Label {
                                    Layout.fillWidth: true
                                    elide: Text.ElideRight
                                    textFormat: Text.PlainText
                                    text: (card.modelData.state === "connected" ? qsTr("Connected")
                                         : card.modelData.state === "connecting" ? (card.modelData.stage || qsTr("Connecting")) + "…"
                                         : card.modelData.state === "failed" ? qsTr("Failed") : qsTr("Ended"))
                                         + (card.modelData.auth ? " · " + card.modelData.auth : "")
                                         + " · " + Format.clock(card.modelData.started)
                                         + (card.modelData.ended ? "–" + Format.clock(card.modelData.ended) : "")
                                }
                            }
                            QQC2.Label {
                                Layout.fillWidth: true
                                visible: !!card.modelData.error
                                wrapMode: Text.Wrap
                                textFormat: Text.PlainText
                                color: Kirigami.Theme.negativeTextColor
                                text: card.modelData.error || ""
                            }
                            RowLayout {
                                spacing: Kirigami.Units.smallSpacing
                                QQC2.Button {
                                    visible: card.live
                                    icon.name: "network-disconnect"
                                    icon.color: Kirigami.Theme.negativeTextColor
                                    palette.buttonText: Kirigami.Theme.negativeTextColor
                                    text: qsTr("Disconnect")
                                    onClicked: Sessions.stop(card.modelData.id)
                                }
                                QQC2.Button {
                                    visible: !!card.modelData.log
                                    icon.name: "text-x-log"
                                    text: qsTr("Log")
                                    onClicked: logDialog.show(card.modelData)
                                }
                                QQC2.Button {
                                    visible: !card.live
                                    icon.name: "dialog-close"
                                    text: qsTr("Dismiss")
                                    onClicked: Sessions.forget(card.modelData.id)
                                }
                            }
                        }
                    }
                }

                Kirigami.Separator { Layout.fillWidth: true }

                // Facts stacked: the label small and dimmed above, the value below.
                component Fact: ColumnLayout {
                    property string label: ""
                    property string value: ""
                    visible: value !== ""
                    Layout.fillWidth: true
                    spacing: 0
                    QQC2.Label { text: parent.label; textFormat: Text.PlainText; font: Kirigami.Theme.smallFont; opacity: 0.7 }
                    QQC2.Label { text: parent.value; textFormat: Text.PlainText; wrapMode: Text.Wrap; Layout.fillWidth: true }
                }
                Fact { label: qsTr("Account"); value: root.connection ? root.account(root.connection) : "" }
                Fact {
                    label: root.ssh ? qsTr("Sign in") : qsTr("Password")
                    value: !root.connection ? "" : root.ssh ? qsTr("Keys and ssh-agent; ssh asks for anything else")
                         : root.passwordStored ? qsTr("Saved in the keyring") : qsTr("Asks when connecting")
                }
                Fact {
                    readonly property bool terminal: !!root.connection && root.connection.protocol === "ssh"
                    label: terminal ? qsTr("Opens in") : qsTr("Display")
                    value: !root.connection ? "" : terminal ? Format.openInLabel(root.connection) : Format.displayLabel(root.connection, 100)
                }
                Fact { label: qsTr("Devices"); value: root.connection && (!root.ssh || root.connection.protocol === "gliff") ? Format.devicesLabel(root.connection) : "" }
                Fact { label: qsTr("Key"); value: root.ssh && root.connection ? (root.connection.sshKey || qsTr("Default (agent and ~/.ssh)")) : "" }
                Fact { label: qsTr("Gateway"); value: root.connection && !root.ssh && root.connection.gateway ? root.connection.gateway : "" }
                Fact { label: qsTr("Group"); value: root.connection && root.connection.group ? root.connection.group : "" }
                Fact { label: qsTr("Last connected"); value: root.connection ? (root.connection.lastConnected ? Format.ago(root.connection.lastConnected) : qsTr("Never")) : "" }
            }
        }
    }
}
