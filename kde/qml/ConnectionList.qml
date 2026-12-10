pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import DeskHatch
import "js/Format.js" as Format
import "js/Icons.js" as Icons
import "js/Plain.js" as Plain

// The middle pane: search and the connections of the chosen place. It only reports what the user
// asked for; Main does it. The sort and what each filter shows follow ui/Body.qml.
QQC2.Control {
    id: root

    // What to show (Main owns it): see PlacesSidebar. selectedId is the one highlighted.
    property string filter: "all"
    property string selectedId: ""
    // The search text (the header owns the field).
    property string query: ""
    readonly property bool inTrash: filter === "trash"
    // All connections, unsearched, go under group headings once there are groups.
    readonly property bool grouped: filter === "all" && query === "" && Store.connections.some(c => !!c.group)

    signal connectRequested(string id)
    signal editRequested(string id)
    signal duplicateRequested(string id)
    signal favouriteRequested(string id)
    signal deleteRequested(string id)
    signal restoreRequested(string id)
    signal purgeRequested(string id)
    // A quick connection (typed, not saved; this system's only): kept as a connection, or forgotten.
    signal saveQuickRequested(string id)
    signal forgetQuickRequested(string id)
    // Dragging a row: the group headings take it, as do the groups in the sidebar (Main draws what
    // follows the pointer and moves the connection).
    property bool rowDragging: false
    property string dragGroup: ""
    signal rowDragStarted(string id)
    signal dragMoved(real sceneX, real sceneY)
    signal rowDragEnded()
    // The rows were rebuilt under a drag (a sync, an edit): the row that was dragged is gone.
    signal rowDragCancelled()
    signal droppedOnGroup(string name)
    // The selection is not in this list (a new or duplicated connection): show everything.
    signal showAllRequested()

    function focusList() {
        list.forceActiveFocus()
    }
    readonly property alias listView: list

    // The connections this filter and search show, in order.
    function listed() {
        const q = query
        if (inTrash)
            return Store.trash.filter(c => Format.matches(c, q)).sort((a, b) => b.trashedAt - a.trashedAt)
        // Quick connections show where they matter: Recent and Active.
        const source = filter === "recent" || filter === "active" ? Store.connections.concat(Store.quick) : Store.connections
        const rows = source.filter(c => {
            if (!Format.matches(c, q))
                return false
            if (filter === "favourites")
                return !!c.favourite
            if (filter === "recent")
                return c.lastConnected > 0
            if (filter === "active")
                return Sessions.activeFor(c.id).length > 0
            if (filter.indexOf("group:") === 0)
                return (c.group || "") === filter.slice(6)
            if (filter.indexOf("credential:") === 0)
                return c.secretKind === "credential" && c.secretId === filter.slice(11)
            return true
        })
        if (filter === "recent")
            return rows.sort((a, b) => b.lastConnected - a.lastConnected)
        if (grouped)
            // Groups by name, those without one last, each in the usual order.
            return rows.sort((a, b) => {
                if ((a.group || "") !== (b.group || ""))
                    return !a.group ? 1 : !b.group ? -1 : a.group.localeCompare(b.group)
                return Store.byName(a, b)
            })
        return rows.sort(Store.byName)
    }

    // Rebuilds the rows; the selection stays by id, else the first row is selected.
    function rebuild() {
        const rows = listed()
        if (filter === "active")
            activeKey = activeIds()
        if (rowDragging)
            rowDragCancelled()
        rowsModel.clear()
        for (const c of rows)
            rowsModel.append({ cid: c.id, name: c.name || c.host || "", address: Format.address(c), protocol: c.protocol || "rdp",
                               section: grouped ? "G" + (c.group || "") : "", quick: c.quick === true, group: c.group || "",
                               account: Format.account(c), seen: c.lastConnected > 0 ? Format.ago(c.lastConnected) : "",
                               favourite: c.favourite === true, trashedAt: c.trashedAt || 0,
                               status: Sessions.stateFor(c.id) })
        list.restoring = true
        let at = -1
        for (let i = 0; i < rowsModel.count; ++i)
            if (rowsModel.get(i).cid === selectedId)
                at = i
        if (at < 0 && rowsModel.count > 0)
            at = 0
        list.currentIndex = at
        list.restoring = false
        const id = at >= 0 ? rowsModel.get(at).cid : ""
        if (id !== selectedId)
            root.selectedId = id
    }

    // A selection made from outside (a saved or duplicated connection) moves the highlight too.
    onSelectedIdChanged: {
        if (selectedId === "")
            return
        for (let i = 0; i < rowsModel.count; ++i) {
            if (rowsModel.get(i).cid === selectedId) {
                if (list.currentIndex !== i) {
                    list.restoring = true
                    list.currentIndex = i
                    list.restoring = false
                }
                return
            }
        }
        if (Store.get(selectedId))
            Qt.callLater(root.showAllRequested)
    }
    // Later: the bindings that depend on the filter (inTrash, grouped) update after this handler.
    onFilterChanged: Qt.callLater(rebuild)
    onQueryChanged: Qt.callLater(rebuild)

    // The active filter: the ids of the rows as last built, and whether a rebuild waits for a drag to end.
    property string activeKey: ""
    property bool activeStale: false
    function activeIds() {
        return Store.connections.concat(Store.quick).filter(c => Sessions.activeFor(c.id).length > 0)
            .map(c => c.id).sort().join(",")
    }
    // A drag that ends brings the rebuild that was held back.
    onRowDraggingChanged: {
        if (!rowDragging && activeStale) {
            activeStale = false
            Qt.callLater(refreshStates)
        }
    }

    function refreshStates() {
        if (filter === "active") {
            // Only when the set of active connections changed, and never under a drag.
            const key = activeIds()
            if (key !== activeKey) {
                if (rowDragging) {
                    activeStale = true
                    return
                }
                activeKey = key
                rebuild()
                return
            }
        }
        for (let i = 0; i < rowsModel.count; ++i)
            rowsModel.setProperty(i, "status", Sessions.stateFor(rowsModel.get(i).cid))
    }

    function popupMenu(cid, favourite, quick) {
        rowMenu.cid = cid
        rowMenu.favourite = favourite
        rowMenu.quick = quick
        rowMenu.popup()
    }

    Connections {
        target: Store
        function onConnectionsChanged() { root.rebuild() }
        function onTrashChanged() { root.rebuild() }
        function onQuickChanged() { root.rebuild() }
    }
    Connections {
        target: Sessions
        function onSessionsChanged() { root.refreshStates() }
    }
    Component.onCompleted: rebuild()

    Kirigami.Theme.colorSet: Kirigami.Theme.View
    Kirigami.Theme.inherit: false
    padding: 0
    background: Rectangle { color: Kirigami.Theme.backgroundColor }

    ListModel { id: rowsModel }

    QQC2.Menu {
        id: rowMenu
        property string cid: ""
        property bool favourite: false
        property bool quick: false
        // Recently deleted: it can come back or go for good, nothing else. A quick connection can be
        // kept as a connection or forgotten.
        QQC2.MenuItem { visible: !root.inTrash; height: visible ? implicitHeight : 0; icon.name: "network-connect"; text: qsTr("Connect"); onTriggered: root.connectRequested(rowMenu.cid) }
        QQC2.MenuItem { visible: rowMenu.quick; height: visible ? implicitHeight : 0; icon.name: "document-save"; text: qsTr("Save as Connection…"); onTriggered: root.saveQuickRequested(rowMenu.cid) }
        QQC2.MenuItem { visible: rowMenu.quick; height: visible ? implicitHeight : 0; icon.name: "edit-delete"; text: qsTr("Forget"); onTriggered: root.forgetQuickRequested(rowMenu.cid) }
        QQC2.MenuItem { visible: !root.inTrash && !rowMenu.quick; height: visible ? implicitHeight : 0; icon.name: "document-edit"; text: qsTr("Edit…"); onTriggered: root.editRequested(rowMenu.cid) }
        QQC2.MenuItem { visible: !root.inTrash && !rowMenu.quick; height: visible ? implicitHeight : 0; icon.name: "edit-copy"; text: qsTr("Duplicate"); onTriggered: root.duplicateRequested(rowMenu.cid) }
        QQC2.MenuItem {
            visible: !root.inTrash && !rowMenu.quick
            height: visible ? implicitHeight : 0
            icon.name: rowMenu.favourite ? "bookmark-remove" : "bookmark-new"
            text: rowMenu.favourite ? qsTr("Remove from Favourites") : qsTr("Add to Favourites") // plain-ok: constants
            onTriggered: root.favouriteRequested(rowMenu.cid)
        }
        QQC2.MenuItem { visible: !root.inTrash && !rowMenu.quick; height: visible ? implicitHeight : 0; icon.name: "edit-delete"; text: qsTr("Delete…"); onTriggered: root.deleteRequested(rowMenu.cid) }
        QQC2.MenuItem { visible: root.inTrash; height: visible ? implicitHeight : 0; icon.name: "edit-undo"; text: qsTr("Restore"); onTriggered: root.restoreRequested(rowMenu.cid) }
        QQC2.MenuItem { visible: root.inTrash; height: visible ? implicitHeight : 0; icon.name: "edit-delete"; text: qsTr("Delete Now…"); onTriggered: root.purgeRequested(rowMenu.cid) }
    }

    contentItem: ColumnLayout {
        spacing: 0
        QQC2.ScrollView {
            Layout.fillWidth: true
            Layout.fillHeight: true
            ListView {
                id: list
                property bool restoring: false
                model: rowsModel
                clip: true
                currentIndex: -1
                keyNavigationEnabled: true
                // The wheel and touchpad scroll; a pressed button drags a connection instead of the list.
                acceptedButtons: Qt.NoButton
                boundsBehavior: Flickable.StopAtBounds
                activeFocusOnTab: true
                onCurrentIndexChanged: if (!restoring && currentIndex >= 0 && currentIndex < rowsModel.count) root.selectedId = rowsModel.get(currentIndex).cid
                Keys.onReturnPressed: if (currentIndex >= 0 && !root.inTrash) root.connectRequested(root.selectedId)
                Keys.onEnterPressed: if (currentIndex >= 0 && !root.inTrash) root.connectRequested(root.selectedId)
                Keys.onDeletePressed: {
                    if (currentIndex < 0)
                        return
                    if (rowsModel.get(currentIndex).quick)
                        root.forgetQuickRequested(root.selectedId)
                    else
                        root.inTrash ? root.purgeRequested(root.selectedId) : root.deleteRequested(root.selectedId)
                }
                section.property: root.grouped ? "section" : ""
                // "G" and the group's name ("G" alone: no group), so a heading says which group it is.
                section.delegate: Item {
                    id: heading
                    required property string section
                    readonly property string groupName: section.slice(1)
                    width: ListView.view.width
                    height: headingText.implicitHeight
                    Kirigami.ListSectionHeader {
                        id: headingText
                        width: parent.width
                        text: Plain.plain(heading.groupName !== "" ? heading.groupName.toUpperCase() : qsTr("OTHER"))
                    }
                    Rectangle {
                        anchors.fill: parent
                        visible: headingDrop.containsDrag
                        radius: 3
                        color: "transparent"
                        border.width: 2
                        border.color: Kirigami.Theme.highlightColor
                    }
                    DropArea {
                        id: headingDrop
                        anchors.fill: parent
                        enabled: root.rowDragging && heading.groupName !== root.dragGroup
                        keys: ["connection"]
                        onDropped: root.droppedOnGroup(heading.groupName)
                    }
                }

                Kirigami.PlaceholderMessage {
                    anchors.centerIn: parent
                    width: parent.width - Kirigami.Units.gridUnit * 2
                    visible: rowsModel.count === 0
                    icon.name: query !== "" ? "edit-find"
                             : root.inTrash ? "user-trash"
                             : root.filter === "favourites" ? "starred-symbolic"
                             : root.filter === "active" ? "network-disconnect" : "network-workgroup"
                    text: query !== "" ? qsTr("No matches") // plain-ok: constants
                        : root.inTrash ? qsTr("Nothing deleted")
                        : root.filter === "favourites" ? qsTr("No favourites yet")
                        : root.filter === "recent" ? qsTr("Nothing connected to yet")
                        : root.filter === "active" ? qsTr("No active sessions")
                        : root.filter === "all" ? qsTr("No connections yet")
                        : qsTr("Nothing here")
                    explanation: root.inTrash ? qsTr("Deleted connections are kept here for 30 days.") // plain-ok: constants
                               : root.filter === "favourites" ? qsTr("Mark a connection with the star to find it here.") : ""
                }

                delegate: QQC2.ItemDelegate {
                    id: row
                    required property int index
                    required property string cid
                    required property string name
                    required property string address
                    required property string protocol
                    required property string group
                    required property bool quick
                    required property string account
                    required property string seen
                    required property bool favourite
                    required property double trashedAt
                    required property string status
                    width: ListView.view.width
                    highlighted: ListView.isCurrentItem
                    onClicked: { ListView.view.currentIndex = index; ListView.view.forceActiveFocus() }
                    onDoubleClicked: if (!root.inTrash) root.connectRequested(cid)
                    Kirigami.Separator { anchors.bottom: parent.bottom; width: parent.width; opacity: 0.4 }
                    TapHandler {
                        acceptedButtons: Qt.RightButton
                        onTapped: {
                            row.ListView.view.currentIndex = row.index
                            root.popupMenu(row.cid, row.favourite, row.quick)
                        }
                    }
                    // A saved connection is dragged onto a group; the drag starts after a small move.
                    DragHandler {
                        enabled: !root.inTrash && !row.quick
                        target: null
                        dragThreshold: Kirigami.Units.gridUnit / 2
                        onActiveChanged: active ? root.rowDragStarted(row.cid) : root.rowDragEnded()
                        onCentroidChanged: if (active) root.dragMoved(centroid.scenePosition.x, centroid.scenePosition.y)
                    }
                    contentItem: RowLayout {
                        spacing: Kirigami.Units.largeSpacing
                        Kirigami.Icon {
                            source: Icons.protocol(row.protocol)
                            Layout.preferredWidth: Kirigami.Units.iconSizes.medium
                            Layout.preferredHeight: Kirigami.Units.iconSizes.medium
                        }
                        ColumnLayout {
                            spacing: 0
                            Layout.fillWidth: true
                            RowLayout {
                                spacing: Kirigami.Units.smallSpacing
                                QQC2.Label { text: row.name; textFormat: Text.PlainText; elide: Text.ElideRight }
                                Kirigami.Icon {
                                    visible: row.favourite && !root.inTrash
                                    source: "starred-symbolic"
                                    Layout.preferredWidth: Kirigami.Units.iconSizes.small
                                    Layout.preferredHeight: Kirigami.Units.iconSizes.small
                                }
                                // The protocol in a small frame.
                                Rectangle {
                                    implicitWidth: chip.implicitWidth + Kirigami.Units.smallSpacing * 2
                                    implicitHeight: chip.implicitHeight + 2
                                    radius: 3
                                    color: "transparent"
                                    border.width: 1
                                    border.color: Kirigami.Theme.disabledTextColor
                                    QQC2.Label {
                                        id: chip
                                        anchors.centerIn: parent
                                        textFormat: Text.PlainText
                                        text: row.protocol.toUpperCase()
                                        font: Kirigami.Theme.smallFont
                                        opacity: 0.7
                                    }
                                }
                                Item { Layout.fillWidth: true }
                            }
                            QQC2.Label {
                                textFormat: Text.PlainText
                                text: row.account ? row.account + " @ " + row.address : row.address
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                                font: Kirigami.Theme.smallFont
                                opacity: 0.7
                            }
                        }
                        ColumnLayout {
                            spacing: 0
                            QQC2.Label {
                                Layout.alignment: Qt.AlignRight
                                textFormat: Text.PlainText
                                text: root.inTrash ? qsTr("Deleted %1").arg(Format.ago(Math.floor(row.trashedAt / 1000))) : row.seen
                                font: Kirigami.Theme.smallFont
                                opacity: 0.7
                            }
                            QQC2.Label {
                                Layout.alignment: Qt.AlignRight
                                textFormat: Text.PlainText
                                text: row.quick ? qsTr("Quick") : row.group
                                font: Kirigami.Theme.smallFont
                                opacity: 0.7
                            }
                        }
                        Rectangle {
                            visible: row.status !== ""
                            implicitWidth: Kirigami.Units.smallSpacing * 2
                            implicitHeight: implicitWidth
                            radius: width / 2
                            color: row.status === "connected" ? Kirigami.Theme.positiveTextColor
                                 : row.status === "failed" ? Kirigami.Theme.negativeTextColor
                                 : Kirigami.Theme.neutralTextColor
                        }
                    }
                    QQC2.ToolTip.text: row.status === "connected" ? qsTr("Connected") // plain-ok: constants
                                     : row.status === "connecting" ? qsTr("Connecting…")
                                     : row.status === "failed" ? qsTr("Last connection failed") : ""
                    QQC2.ToolTip.visible: hovered && row.status !== ""
                    QQC2.ToolTip.delay: Kirigami.Units.toolTipDelay
                }
            }
        }
    }
}
