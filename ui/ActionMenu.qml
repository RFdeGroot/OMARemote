import QtQuick
import qs.Commons

// A small popup menu in the app's card style: the terminal's right click and the + after the tabs.
// At the pointer, kept inside the window; j/k or the arrows move, enter picks (when let go), esc or a click
// outside closes; a click picks too. While it is open it has the keyboard, so nothing typed reaches
// the session.
FocusScope {
    id: root
    property bool opened: false
    // [{action, label, cap, enabled}] or {separator: true}
    property var items: []
    // Whatever the items are about (a session id), handed back with the choice.
    property string target: ""
    property int cursor: -1
    property real atX: 0
    property real atY: 0
    signal chosen(string action, string target)
    signal closed()
    // Enter was pressed in this menu: letting go picks. Not on the press: the keyboard goes back to
    // the terminal with the pick, and a key still held would send its repeats after a paste.
    property bool armed: false
    onOpenedChanged: armed = false

    function usable(i) {
        return i >= 0 && i < items.length && !items[i].separator && items[i].enabled !== false
    }
    function open(x, y, list, about) {
        items = list
        target = about || ""
        atX = x
        atY = y
        cursor = -1
        step(1)
        armed = false
        opened = true
        forceActiveFocus()
    }
    function close() {
        if (!opened)
            return
        opened = false
        closed() // the keyboard goes back first: a copy or paste needs the pane to have it
    }
    function pick(i) {
        if (!usable(i))
            return
        var action = items[i].action
        var about = target
        close()
        chosen(action, about)
    }
    // For tests: the item with this action.
    function choose(action) {
        for (var i = 0; i < items.length; i++)
            if (opened && items[i].action === action)
                return pick(i)
    }
    function step(delta) {
        for (var i = cursor + delta; i >= 0 && i < items.length; i += delta)
            if (usable(i)) {
                cursor = i
                return
            }
    }

    visible: opened
    // Something else took the keyboard (a question from a session): the menu goes, without taking it back.
    onActiveFocusChanged: if (!activeFocus && opened) opened = false

    function isEnter(key) {
        return key === Qt.Key_Return || key === Qt.Key_Enter
    }
    Keys.onPressed: function (event) {
        event.accepted = true
        if (isEnter(event.key)) {
            if (!event.isAutoRepeat)
                armed = true
            return
        }
        armed = false
        if (event.key === Qt.Key_Escape)
            root.close()
        else if (event.key === Qt.Key_J || event.key === Qt.Key_Down || event.key === Qt.Key_Tab)
            step(1)
        else if (event.key === Qt.Key_K || event.key === Qt.Key_Up || event.key === Qt.Key_Backtab)
            step(-1)
    }
    Keys.onReleased: function (event) {
        event.accepted = true
        if (armed && isEnter(event.key) && !event.isAutoRepeat) {
            armed = false
            pick(cursor)
        }
    }

    MouseArea {
        anchors.fill: parent
        acceptedButtons: Qt.AllButtons
        hoverEnabled: true
        onPressed: root.close()
        onWheel: function (wheel) { wheel.accepted = true }
    }

    // How wide the widest row asks to be.
    FontMetrics { id: labelMetrics; font.family: Theme.font; font.pixelSize: Theme.small }
    FontMetrics { id: capMetrics; font.family: Theme.font; font.pixelSize: Theme.caption; font.bold: true }
    readonly property real wanted: {
        var w = 0
        for (var i = 0; i < items.length; i++)
            if (!items[i].separator)
                w = Math.max(w, labelMetrics.advanceWidth(items[i].label)
                                + capMetrics.advanceWidth(items[i].cap || "") + 3 * Theme.padX)
        return Math.ceil(w)
    }

    Rectangle {
        id: card
        objectName: "menuCard" // for the tests
        x: Math.round(Math.max(Theme.gap, Math.min(root.atX, root.width - width - Theme.gap)))
        y: Math.round(Math.max(Theme.gap, Math.min(root.atY, root.height - height - Theme.gap)))
        width: Math.min(Math.max(200, root.wanted + 2 * Theme.gap), root.width - 2 * Theme.gap)
        height: rows.implicitHeight + 2 * Theme.gap
        radius: Theme.radius
        color: Theme.surface
        border.width: 1
        border.color: Theme.hairline
        MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons }

        Column {
            id: rows
            x: Theme.gap
            y: Theme.gap
            width: parent.width - 2 * Theme.gap
            Repeater {
                model: root.items
                delegate: Item {
                    id: row
                    required property var modelData
                    required property int index
                    readonly property bool separator: !!modelData.separator
                    width: rows.width
                    height: separator ? Theme.gap + 1 : Math.round(Theme.body * 2.1)
                    Rectangle {
                        visible: row.separator
                        anchors.verticalCenter: parent.verticalCenter
                        width: parent.width
                        height: 1
                        color: Theme.hairline
                    }
                    Rectangle {
                        anchors.fill: parent
                        visible: !row.separator && root.cursor === row.index
                        radius: Theme.radius
                        color: Theme.selection
                    }
                    Text {
                        textFormat: Text.PlainText
                        visible: !row.separator
                        anchors.left: parent.left
                        anchors.leftMargin: Theme.padX
                        anchors.right: cap.left
                        anchors.rightMargin: Theme.padX
                        anchors.verticalCenter: parent.verticalCenter
                        text: row.modelData.label || ""
                        elide: Text.ElideRight
                        color: row.modelData.enabled === false ? Theme.muted : Theme.foreground
                        opacity: row.modelData.enabled === false ? 0.55 : 1
                        font.family: Theme.font
                        font.pixelSize: Theme.small
                    }
                    Text {
                        id: cap
                        textFormat: Text.PlainText
                        visible: !row.separator
                        anchors.right: parent.right
                        anchors.rightMargin: Theme.padX
                        anchors.verticalCenter: parent.verticalCenter
                        text: row.modelData.cap || ""
                        color: Theme.muted
                        opacity: row.modelData.enabled === false ? 0.55 : 1
                        font.family: Theme.font
                        font.pixelSize: Theme.caption
                        font.bold: true
                    }
                    MouseArea {
                        anchors.fill: parent
                        enabled: root.usable(row.index)
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onEntered: root.cursor = row.index
                        onClicked: root.pick(row.index)
                    }
                }
            }
        }
    }
}
