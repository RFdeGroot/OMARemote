import QtQuick
import qs.Commons

// Connections, then one tab per session, drawn the way Flea draws its tabs: a compact strip,
// caption-size titles, fixed-width tabs, an accent edge under the current one.
Item {
    id: root
    // [{id, title, state, ringing, progress, panes}] for the session tabs (ringing: its bell rang,
    // Sessions.ringing; progress: {state, percent} while its terminal reports some, Sessions.progress;
    // panes: how many the tab is split into).
    property var tabs: []
    property string current: "home"
    signal picked(string id)
    signal closed(string id)
    // A + after the tabs, on an SSH tab: its menu (another session, a split). x, y: where the menu
    // goes, under the +, in window coordinates.
    property bool canAdd: false
    signal added(real x, real y)
    function pressAdd() {
        if (!canAdd)
            return
        var at = addButton.mapToItem(null, 0, addButton.height)
        added(at.x, at.y)
    }

    implicitHeight: Theme.chrome
    // Every session tab is the same width until the strip runs out of room, then they share it.
    readonly property int tabWidth: {
        var full = Math.round(Theme.caption * 12) + Theme.hitMin + 2 * Theme.padX
        var room = (width - home.width - (canAdd ? Theme.hitMin : 0)) / Math.max(1, tabs.length)
        return Math.round(Math.max(Theme.hitMin * 3, Math.min(full, room)))
    }

    component Tab: Item {
        id: tab
        property string tabId: ""
        property string title: ""
        property string mark: ""
        property color markColor: Theme.muted
        property real markSize: Theme.caption
        property bool closable: false
        property bool last: false
        property bool ringing: false // Ghostty's tab that needs attention: coloured until selected
        property var progress: null  // {state, percent}: a thin bar along its top edge
        property int panes: 1        // a split tab says into how many
        readonly property bool on: root.current === tabId
        height: root.height

        Rectangle {
            anchors.fill: parent
            color: tab.on ? Theme.background : (mouse.containsMouse ? Theme.hover : "transparent")
        }
        // Flush on the strip's bottom edge, replacing the hairline there.
        Rectangle {
            visible: tab.on
            anchors.bottom: parent.bottom
            width: parent.width
            height: 3
            color: Theme.accent
        }
        Rectangle {
            visible: !tab.on && !tab.last
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            width: 1
            height: parent.height * 0.45
            color: Theme.foreground
            opacity: 0.12
        }
        ProgressStrip {
            anchors.top: parent.top
            anchors.left: parent.left
            anchors.right: parent.right
            height: 2
            state_: tab.progress ? tab.progress.state : ""
            percent: tab.progress ? tab.progress.percent : -1
        }
        Glyph {
            id: markGlyph
            visible: tab.mark !== ""
            anchors.left: parent.left
            anchors.leftMargin: Theme.padX
            anchors.verticalCenter: parent.verticalCenter
            text: tab.mark
            size: tab.markSize
            color: tab.markColor
        }
        Text {
            anchors.left: markGlyph.visible ? markGlyph.right : parent.left
            anchors.leftMargin: markGlyph.visible ? Theme.gap * 0.75 : Theme.padX
            anchors.right: paneCount.visible ? paneCount.left : tab.closable ? closeHit.left : parent.right
            anchors.rightMargin: paneCount.visible ? Theme.gap : tab.closable ? 0 : Theme.padX
            anchors.verticalCenter: parent.verticalCenter
            text: tab.title
            elide: Text.ElideRight
            textFormat: Text.PlainText
            color: tab.on ? Theme.foreground : tab.ringing ? Theme.accent : Theme.muted
            font.family: Theme.font
            font.pixelSize: Theme.caption
        }
        Row {
            id: paneCount
            visible: tab.panes > 1
            anchors.right: closeHit.left
            anchors.verticalCenter: parent.verticalCenter
            spacing: 3
            Glyph {
                anchors.verticalCenter: parent.verticalCenter
                text: "\uf0db"
                size: Math.round(Theme.caption * 0.85)
                color: Theme.muted
            }
            Text {
                textFormat: Text.PlainText
                anchors.verticalCenter: parent.verticalCenter
                text: tab.panes
                color: Theme.muted
                font.family: Theme.font
                font.pixelSize: Math.round(Theme.caption * 0.85)
            }
        }
        MouseArea {
            id: mouse
            anchors.fill: parent
            hoverEnabled: true
            acceptedButtons: Qt.LeftButton | Qt.MiddleButton
            onClicked: function (event) {
                if (event.button === Qt.MiddleButton && tab.closable)
                    root.closed(tab.tabId)
                else
                    root.picked(tab.tabId)
            }
        }
        // The mark stays put and its target never shrinks; only the ink answers the pointer.
        Item {
            id: closeHit
            visible: tab.closable
            anchors.right: parent.right
            width: Theme.hitMin
            height: parent.height
            Glyph {
                anchors.centerIn: parent
                text: ""
                size: Theme.caption
                color: closeMouse.containsMouse ? Theme.urgent : (tab.on ? Theme.foreground : Theme.muted)
            }
            MouseArea {
                id: closeMouse
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: root.closed(tab.tabId)
            }
        }
    }

    Row {
        height: parent.height
        Tab {
            id: home
            tabId: "home"
            title: "Connections"
            mark: ""
            markColor: on ? Theme.accent : Theme.muted
            width: implicitTitle.implicitWidth + Theme.caption * 1.5 + Theme.gap * 0.75 + 2 * Theme.padX
            last: root.tabs.length === 0
            Text { textFormat: Text.PlainText; id: implicitTitle; visible: false; text: "Connections"; font.family: Theme.font; font.pixelSize: Theme.caption }
        }
        Repeater {
            model: root.tabs
            delegate: Tab {
                required property var modelData
                required property int index
                width: root.tabWidth
                tabId: modelData.id
                title: modelData.title
                mark: ""
                markSize: Math.round(Theme.caption * 0.6)
                markColor: modelData.state === "connected" ? Theme.success
                         : modelData.state === "connecting" ? Theme.warning
                         : modelData.state === "failed" ? Theme.urgent : Theme.muted
                closable: true
                ringing: !!modelData.ringing
                progress: modelData.progress || null
                panes: modelData.panes || 1
                last: index === root.tabs.length - 1
            }
        }
        Item {
            id: addButton
            visible: root.canAdd
            width: Theme.hitMin
            height: root.height
            Rectangle {
                anchors.fill: parent
                color: addMouse.containsMouse ? Theme.hover : "transparent"
            }
            Glyph {
                anchors.centerIn: parent
                text: "\uf067"
                size: Theme.caption
                color: addMouse.containsMouse ? Theme.foreground : Theme.muted
            }
            MouseArea {
                id: addMouse
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: root.pressAdd()
            }
        }
    }
}
