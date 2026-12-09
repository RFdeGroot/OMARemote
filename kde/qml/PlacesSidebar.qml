pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import DeskHatch

// The places panel (as Dolphin's): library, groups and credential sets. `filter` is what is shown
// (Main owns it); a click says `chosen`. Filters: "all", "favourites", "recent", "active", "trash",
// "group:<name>" (an empty name is "No Group") or "credential:<id>".
QQC2.Control {
    id: root

    property string filter: "all"
    signal chosen(string f)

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
        // Not built yet: shown so the panel has its final shape.
        property bool later: false
        width: parent ? parent.width : 0
        highlighted: root.filter === target
        enabled: !later
        QQC2.ToolTip.text: qsTr("Later")
        QQC2.ToolTip.visible: later && hovered
        onClicked: root.chosen(target)
        contentItem: RowLayout {
            spacing: Kirigami.Units.smallSpacing
            Kirigami.Icon {
                source: place.icon.name
                Layout.preferredWidth: Kirigami.Units.iconSizes.small
                Layout.preferredHeight: Kirigami.Units.iconSizes.small
            }
            QQC2.Label {
                text: place.text
                elide: Text.ElideRight
                Layout.fillWidth: true
            }
            Kirigami.Icon {
                visible: place.configured
                source: "configure"
                Layout.preferredWidth: Kirigami.Units.iconSizes.small
                Layout.preferredHeight: Kirigami.Units.iconSizes.small
                opacity: 0.6
            }
            QQC2.Label {
                visible: place.count >= 0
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
                    configured: { const g = Store.groupSettings[modelData]; return !!g && (!!g.credential || Object.keys(g.settings || {}).length > 0) }
                    count: { Store.connections; return root.countOf(target) }
                }
            }
            Place {
                Layout.fillWidth: true
                later: true
                target: "new-group"; text: qsTr("New Group"); icon.name: "list-add"
            }
            Place {
                Layout.fillWidth: true
                visible: Store.groups.length > 0 && root.hasUngrouped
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
                    count: { Store.connections; return root.countOf(target) }
                }
            }
            Place {
                Layout.fillWidth: true
                later: true
                target: "new-credential"; text: qsTr("New Credential Set"); icon.name: "list-add"
            }
        }
    }
}
