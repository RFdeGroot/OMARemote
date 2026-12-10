pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import DeskHatch
import "js/Plain.js" as Plain

// The places panel (as Dolphin's): library, groups and credential sets. `filter` is what is shown
// (Main owns it); a click says `chosen`. Filters: "all", "favourites", "recent", "active", "trash",
// "group:<name>" (an empty name is "No Group") or "credential:<id>".
QQC2.Control {
    id: root

    property string filter: "all"
    signal chosen(string f)
    // The editors live in the window; the sidebar asks for them.
    // A connection being dragged (see ConnectionList) and the group it is in: the groups take it.
    property bool dragging: false
    property string dragGroup: ""
    // "" is no group, "\n" a new one.
    signal droppedOnGroup(string name)
    signal newGroupRequested()
    signal groupEditRequested(string name, bool rename)
    signal newCredentialRequested()
    signal credentialEditRequested(string id)

    // How many connections a filter shows (quick ones count where they show: Recent and Active).
    function countOf(f) {
        if (f === "trash")
            return Store.trash.length
        const list = f === "recent" || f === "active" ? Store.connections.concat(Store.quick) : Store.connections
        let n = 0
        for (const c of list) {
            if (f === "favourites" ? c.favourite
                : f === "recent" ? c.lastConnected > 0
                : f === "active" ? Sessions.activeFor(c.id).length > 0
                : f.indexOf("group:") === 0 ? (c.group || "") === f.slice(6)
                : f.indexOf("credential:") === 0 ? (c.secretKind === "credential" && c.secretId === f.slice(11))
                : true)
                n++
        }
        return n
    }

    readonly property bool hasUngrouped: Store.connections.some(c => !c.group)

    Kirigami.Theme.colorSet: Kirigami.Theme.View
    Kirigami.Theme.inherit: false
    padding: 0
    background: Rectangle { color: Kirigami.Theme.backgroundColor }

    component Place: QQC2.ItemDelegate {
        id: place
        property string target: ""
        property int count: -1
        // The group has settings or a credential set of its own.
        property bool configured: false
        // A row that does something (makes a new group) instead of choosing a filter.
        property bool isAction: false
        // Takes a dragged connection: lit while one hovers over it. Its drop says what group it is.
        property bool dropTarget: false
        property string dropName: ""
        // A group or credential set that can be edited: a configure button and a context menu.
        property bool editable: false
        signal invoked()
        signal configure()
        signal contextMenu()
        width: parent ? parent.width : 0
        highlighted: root.filter === target || drop.containsDrag
        DropArea {
            id: drop
            anchors.fill: parent
            enabled: place.dropTarget
            keys: ["connection"]
            onDropped: root.droppedOnGroup(place.dropName)
        }
        onClicked: isAction ? invoked() : root.chosen(target)
        TapHandler {
            acceptedButtons: Qt.RightButton
            enabled: place.editable
            onTapped: place.contextMenu()
        }
        contentItem: RowLayout {
            spacing: Kirigami.Units.smallSpacing
            Kirigami.Icon {
                source: place.icon.name
                Layout.preferredWidth: Kirigami.Units.iconSizes.small
                Layout.preferredHeight: Kirigami.Units.iconSizes.small
            }
            QQC2.Label {
                textFormat: Text.PlainText
                text: place.text
                elide: Text.ElideRight
                Layout.fillWidth: true
            }
            QQC2.ToolButton {
                visible: place.editable && (place.configured || place.hovered)
                icon.name: "configure"
                display: QQC2.AbstractButton.IconOnly
                flat: true
                Layout.preferredWidth: Kirigami.Units.iconSizes.small + Kirigami.Units.smallSpacing * 2
                Layout.preferredHeight: Kirigami.Units.iconSizes.small + Kirigami.Units.smallSpacing * 2
                opacity: place.configured ? 0.8 : 0.6
                QQC2.ToolTip.text: qsTr("Edit")
                QQC2.ToolTip.visible: hovered
                onClicked: place.configure()
            }
            QQC2.Label {
                visible: place.count >= 0
                textFormat: Text.PlainText
                text: place.count
                opacity: 0.6
            }
        }
    }

    contentItem: QQC2.ScrollView {
        contentWidth: availableWidth
        ColumnLayout {
            width: parent.width
            spacing: 0

            Kirigami.ListSectionHeader { Layout.fillWidth: true; text: qsTr("Library") }
            Place {
                Layout.fillWidth: true
                target: "all"; text: qsTr("All Connections"); icon.name: "view-list-details"
                count: { Store.connections; return root.countOf("all") }
            }
            Place {
                Layout.fillWidth: true
                target: "favourites"; text: qsTr("Favourites"); icon.name: "starred-symbolic"
                count: { Store.connections; return root.countOf("favourites") }
            }
            Place {
                Layout.fillWidth: true
                target: "recent"; text: qsTr("Recent"); icon.name: "document-open-recent"
                count: { Store.connections; Store.quick; return root.countOf("recent") }
            }
            Place {
                Layout.fillWidth: true
                target: "active"; text: qsTr("Active"); icon.name: "network-connect"
                count: { Store.connections; Store.quick; Sessions.sessions; return root.countOf("active") }
            }
            Place {
                Layout.fillWidth: true
                visible: Store.trash.length > 0 || root.filter === "trash"
                target: "trash"; text: qsTr("Recently Deleted"); icon.name: "user-trash"
                count: Store.trash.length
            }

            Kirigami.ListSectionHeader { Layout.fillWidth: true; text: qsTr("Groups") }
            Repeater {
                model: Store.groups
                Place {
                    id: groupPlace
                    required property string modelData
                    Layout.fillWidth: true
                    target: "group:" + modelData; text: modelData; icon.name: "folder"
                    editable: true
                    dropTarget: root.dragging && root.dragGroup !== modelData
                    dropName: modelData
                    onConfigure: root.groupEditRequested(modelData, false)
                    onContextMenu: { groupMenu.name = modelData; groupMenu.popup() }
                    configured: { const g = Store.groupSettings[modelData]; return !!g && (!!g.credential || Object.keys(g.settings || {}).length > 0) }
                    count: { Store.connections; return root.countOf(target) }
                }
            }
            Place {
                Layout.fillWidth: true
                isAction: true
                target: "new-group"; text: root.dragging ? qsTr("Into a New Group…") : qsTr("New Group"); icon.name: "list-add"
                dropTarget: root.dragging
                dropName: "\n"
                onInvoked: root.newGroupRequested()
            }
            Place {
                Layout.fillWidth: true
                // While dragging a grouped connection: out of its group.
                visible: (Store.groups.length > 0 && root.hasUngrouped) || (root.dragging && root.dragGroup !== "")
                dropTarget: root.dragging && root.dragGroup !== ""
                dropName: ""
                target: "group:"; text: qsTr("No Group"); icon.name: "folder-open"
                count: { Store.connections; return root.countOf(target) }
            }

            Kirigami.ListSectionHeader { Layout.fillWidth: true; text: qsTr("Credentials") }
            Repeater {
                model: Store.credentials
                Place {
                    id: credPlace
                    required property var modelData
                    Layout.fillWidth: true
                    target: "credential:" + modelData.id
                    text: Store.credentialLabel(modelData)
                    icon.name: "dialog-password"
                    editable: true
                    onConfigure: root.credentialEditRequested(modelData.id)
                    onContextMenu: { credMenu.cid = modelData.id; credMenu.popup() }
                    count: { Store.connections; return root.countOf(target) }
                }
            }
            Place {
                Layout.fillWidth: true
                isAction: true
                target: "new-credential"; text: qsTr("New Credential Set"); icon.name: "list-add"
                onInvoked: root.newCredentialRequested()
            }
        }
    }

    QQC2.Menu {
        id: groupMenu
        property string name: ""
        QQC2.MenuItem { icon.name: "document-edit"; text: qsTr("Edit Group…"); onTriggered: root.groupEditRequested(groupMenu.name, false) }
        QQC2.MenuItem { icon.name: "edit-rename"; text: qsTr("Rename…"); onTriggered: root.groupEditRequested(groupMenu.name, true) }
        QQC2.MenuSeparator {}
        QQC2.MenuItem {
            icon.name: "edit-delete"
            text: qsTr("Delete…")
            onTriggered: { deleteGroupDialog.name = groupMenu.name; deleteGroupDialog.open() }
        }
    }

    QQC2.Menu {
        id: credMenu
        property string cid: ""
        QQC2.MenuItem { icon.name: "document-edit"; text: qsTr("Edit…"); onTriggered: root.credentialEditRequested(credMenu.cid) }
        QQC2.MenuSeparator {}
        QQC2.MenuItem {
            icon.name: "edit-delete"
            text: qsTr("Delete…")
            onTriggered: { deleteCredentialDialog.cid = credMenu.cid; deleteCredentialDialog.open() }
        }
    }

    Kirigami.PromptDialog {
        id: deleteGroupDialog
        property string name: ""
        readonly property int members: { Store.connections; return Store.membersOf(name) }
        title: Plain.plain(qsTr("Delete group \"%1\"?").arg(name))
        subtitle: members > 0 ? qsTr("Its %n connection(s) stay, without a group.", "", members) : qsTr("The group has no connections.") // plain-ok: constants
        standardButtons: Kirigami.Dialog.Ok | Kirigami.Dialog.Cancel
        onAccepted: {
            const gone = name
            Store.deleteGroup(gone, function () {
                if (root.filter === "group:" + gone)
                    root.chosen("all")
            })
        }
    }

    Kirigami.PromptDialog {
        id: deleteCredentialDialog
        property string cid: ""
        readonly property var users: { Store.connections; Store.groupSettings; return Store.credentialUsers(cid) }
        title: Plain.plain(qsTr("Delete \"%1\"?").arg(Store.credentialLabel(Store.credential(cid))))
        subtitle: users.connections || users.groups ? qsTr("Its connections will ask for credentials. Its password leaves the keyring.") // plain-ok: constants
                                                   : qsTr("Its password leaves the keyring.")
        standardButtons: Kirigami.Dialog.Ok | Kirigami.Dialog.Cancel
        onAccepted: {
            const gone = cid
            Store.deleteCredential(gone, function () {
                if (root.filter === "credential:" + gone)
                    root.chosen("all")
            })
        }
    }
}
