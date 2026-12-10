pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import DeskHatch
import "js/Icons.js" as Icons
import "js/Plain.js" as Plain

// The connections list docked beside the session tabs while pinned: running sessions under Active,
// the rest under their groups. The session area gives up this width.
QQC2.Control {
    id: root

    // The connection of the session on screen.
    property string currentConnection: ""
    // A click on a running connection switches to its tab; any other connects.
    signal switchRequested(string id)
    signal connectRequested(string id)

    // [{title, connections}]: Active first, then each group, then those without one.
    readonly property var sections: {
        Sessions.sessions
        const sorted = Store.connections.slice().sort(Store.byName)
        const active = []
        const byGroup = {}
        const loose = []
        for (const c of sorted) {
            if (Sessions.activeFor(c.id).length > 0)
                active.push(c)
            else if (c.group)
                (byGroup[c.group] = byGroup[c.group] || []).push(c)
            else
                loose.push(c)
        }
        const out = []
        if (active.length > 0)
            out.push({ title: qsTr("Active"), connections: active })
        const groups = Object.keys(byGroup).sort((a, b) => a.localeCompare(b))
        for (const g of groups)
            out.push({ title: g, connections: byGroup[g] })
        if (loose.length > 0)
            out.push({ title: groups.length > 0 ? qsTr("Other") : qsTr("Connections"), connections: loose })
        return out
    }

    Kirigami.Theme.colorSet: Kirigami.Theme.View
    Kirigami.Theme.inherit: false
    padding: 0
    background: Rectangle { color: Kirigami.Theme.backgroundColor }

    contentItem: QQC2.ScrollView {
        contentWidth: availableWidth
        ColumnLayout {
            width: parent.width
            spacing: 0
            Repeater {
                model: root.sections
                ColumnLayout {
                    id: section
                    required property var modelData
                    required property int index
                    Layout.fillWidth: true
                    spacing: 0
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 0
                        Kirigami.ListSectionHeader { Layout.fillWidth: true; text: Plain.plain(section.modelData.title) }
                        // The unpin button sits on the first heading, as in Omarchy.
                        QQC2.ToolButton {
                            visible: section.index === 0
                            icon.name: "window-unpin"
                            display: QQC2.AbstractButton.IconOnly
                            text: qsTr("Unpin")
                            flat: true
                            QQC2.ToolTip.text: qsTr("Unpin the list (Ctrl+Shift+P)")
                            QQC2.ToolTip.visible: hovered
                            onClicked: Store.setUi("pinned", false)
                        }
                    }
                    Repeater {
                        model: section.modelData.connections
                        QQC2.ItemDelegate {
                            id: row
                            required property var modelData
                            readonly property bool running: Sessions.activeFor(modelData.id).length > 0
                            Layout.fillWidth: true
                            highlighted: modelData.id === root.currentConnection
                            text: Plain.plain(modelData.name || modelData.host)
                            icon.name: Icons.protocol(modelData.protocol)
                            onClicked: running ? root.switchRequested(modelData.id) : root.connectRequested(modelData.id)
                            contentItem: RowLayout {
                                spacing: Kirigami.Units.smallSpacing
                                Kirigami.Icon {
                                    source: row.icon.name
                                    Layout.preferredWidth: Kirigami.Units.iconSizes.small
                                    Layout.preferredHeight: Kirigami.Units.iconSizes.small
                                }
                                QQC2.Label { text: row.text; textFormat: Text.PlainText; elide: Text.ElideRight; Layout.fillWidth: true }
                                QQC2.Label {
                                    textFormat: Text.PlainText
                                    text: String(row.modelData.protocol || "rdp").toUpperCase()
                                    font: Kirigami.Theme.smallFont
                                    opacity: 0.7
                                }
                                Rectangle {
                                    visible: row.running
                                    implicitWidth: Kirigami.Units.smallSpacing * 2
                                    implicitHeight: implicitWidth
                                    radius: width / 2
                                    color: Sessions.stateFor(row.modelData.id) === "connected" ? Kirigami.Theme.positiveTextColor : Kirigami.Theme.neutralTextColor
                                }
                            }
                            QQC2.ToolTip.text: row.running ? qsTr("Show session") : qsTr("Connect") // plain-ok: constants
                            QQC2.ToolTip.visible: hovered
                            QQC2.ToolTip.delay: Kirigami.Units.toolTipDelay
                        }
                    }
                }
            }
        }
    }
}
