import QtQuick
import QtTest

// Run by tests/test_split_keys.py through qmltestrunner (offscreen), beside a copy of
// ui/ActionMenu.qml. `under` stands for a pane: it has the keyboard before and after the menu.
Item {
    id: root
    width: 600
    height: 400
    property var typed: []
    property var picked: []

    FocusScope {
        anchors.fill: parent
        Item {
            id: under
            anchors.fill: parent
            focus: true
            Keys.onPressed: function (event) { root.typed = root.typed.concat([event.key]) }
        }
    }
    // As in Body.qml: a key the menu let through would reach its parent.
    Keys.onPressed: function (event) { root.typed = root.typed.concat([event.key]) }

    ActionMenu {
        id: menu
        anchors.fill: parent
        onClosed: under.forceActiveFocus()
        onChosen: function (action, target) { root.picked = root.picked.concat([action + " " + target]) }
    }

    TestCase {
        name: "ActionMenu"
        when: windowShown

        function init() {
            under.forceActiveFocus()
            root.typed = []
            root.picked = []
            menu.open(590, 390, [{ action: "copy", label: "Copy", cap: "c", enabled: false },
                                 { action: "paste", label: "Paste", cap: "v" }, { separator: true },
                                 { action: "split", label: "Split right", cap: "o" }], "s-one")
        }

        function test_keys_stay_in_the_menu() {
            keyClick(Qt.Key_A)
            keyClick(Qt.Key_O, Qt.ControlModifier | Qt.ShiftModifier)
            keyClick(Qt.Key_Left, Qt.ControlModifier | Qt.AltModifier)
            compare(root.typed, [])
            // The greyed first row is passed over; j and k step over the line.
            keyClick(Qt.Key_J)
            keyClick(Qt.Key_K)
            keyClick(Qt.Key_Down)
            keyClick(Qt.Key_Return)
            compare(root.picked, ["split s-one"])
            verify(!menu.opened)
            verify(under.activeFocus)
            compare(root.typed, [])
        }

        function test_escape_and_a_click_outside_close_it() {
            keyClick(Qt.Key_Escape)
            verify(!menu.opened)
            verify(under.activeFocus)
            init()
            mouseClick(root, 20, 20)
            verify(!menu.opened)
            verify(under.activeFocus)
            compare(root.picked, [])
        }

        function test_it_stays_inside_the_window() {
            wait(50)
            var card = findChild(menu, "menuCard")
            verify(card.x + card.width <= root.width)
            verify(card.y + card.height <= root.height)
            keyClick(Qt.Key_Escape)
        }
    }
}
