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
    property var letGo: []

    FocusScope {
        anchors.fill: parent
        Item {
            id: under
            anchors.fill: parent
            focus: true
            Keys.onPressed: function (event) { root.typed = root.typed.concat([event.key]) }
            Keys.onReleased: function (event) { root.letGo = root.letGo.concat([event.key]) }
        }
    }
    // As in Body.qml: a key the menu let through would reach its parent.
    Keys.onPressed: function (event) { root.typed = root.typed.concat([event.key]) }
    Keys.onReleased: function (event) { root.letGo = root.letGo.concat([event.key]) }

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
            root.letGo = []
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

        // Picking gives the keyboard back to the terminal: only once Enter is let go, so a held
        // key cannot send its repeats there.
        function test_enter_picks_when_let_go() {
            keyPress(Qt.Key_Return)
            compare(root.picked, [])
            verify(menu.opened)
            keyRelease(Qt.Key_Return)
            compare(root.picked, ["paste s-one"])
            verify(under.activeFocus)
            compare(root.typed, [])
            compare(root.letGo, [])
            init()
            keyPress(Qt.Key_Enter)
            keyRelease(Qt.Key_Enter)
            compare(root.picked, ["paste s-one"])
        }

        function test_an_enter_this_menu_did_not_see_pressed_does_nothing() {
            // Held when the menu opened.
            keyRelease(Qt.Key_Return)
            verify(menu.opened)
            // Pressed in the menu before this one.
            keyPress(Qt.Key_Return)
            menu.close()
            init()
            keyRelease(Qt.Key_Return)
            verify(menu.opened)
            // Another key in between.
            keyPress(Qt.Key_Return)
            keyClick(Qt.Key_J)
            keyRelease(Qt.Key_Return)
            verify(menu.opened)
            compare(root.picked, [])
            compare(root.typed, [])
            compare(root.letGo, [])
            keyClick(Qt.Key_Escape)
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
