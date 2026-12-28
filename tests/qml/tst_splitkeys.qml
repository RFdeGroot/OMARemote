import QtQuick
import QtTest

// Run by tests/test_split_keys.py through qmltestrunner (offscreen), beside a copy of
// ui/SessionView.qml and stand-ins for its singletons: real key events into a session's view.
// `passed` gets what the view did not take for itself.
Item {
    id: root
    width: 800
    height: 500
    property var did: []
    property var passed: []
    Keys.onPressed: function (event) {
        if (event.key !== Qt.Key_Control && event.key !== Qt.Key_Shift && event.key !== Qt.Key_Alt
                && event.key !== Qt.Key_Meta)
            passed = passed.concat([event.key])
    }

    SessionView {
        id: view
        anchors.fill: parent
        current: true
        onNavigate: function (where) { root.did = root.did.concat([where]) }
    }

    TestCase {
        name: "SplitKeys"
        when: windowShown

        readonly property int cs: Qt.ControlModifier | Qt.ShiftModifier
        readonly property int ca: Qt.ControlModifier | Qt.AltModifier

        function session(protocol, state, pane, inWindow) {
            view.pane = pane
            view.inWindow = !!inWindow
            view.session = { id: "s", connection: "c", protocol: protocol, state: state, host: "web.acme.lan" }
            wait(50)
            view.focusDesktop()
            root.did = []
            root.passed = []
        }
        function press(key, mods) {
            root.did = []
            root.passed = []
            keyClick(key, mods)
        }

        // The right-click menu's Paste and Copy: the fake session (@SOCKET@) gets both.
        function test_the_menus_paste_and_copy_reach_the_session() {
            view.session = { id: "s", connection: "c", protocol: "ssh", state: "connected", host: "web.acme.lan",
                             socket: "@SOCKET@" }
            wait(500)
            view.paste()
            view.copy()
            wait(500)
            view.session = null
        }

        function test_one_pane() {
            session("ssh", "connected", false)
            press(Qt.Key_O, cs); compare(root.did, ["split:row"]); compare(root.passed, [])
            press(Qt.Key_E, cs); compare(root.did, ["split:column"])
            press(Qt.Key_T, cs); compare(root.did, ["another"])
            // Nothing to move between: these are the session's.
            var keys = [[Qt.Key_Left, ca], [Qt.Key_Down, ca], [Qt.Key_Return, cs],
                        [Qt.Key_Right, Qt.MetaModifier | cs]]
            for (var i = 0; i < keys.length; i++) {
                press(keys[i][0], keys[i][1])
                compare(root.did, [], i)
                // RdpView takes a key that carries text itself; an arrow without a scan code it passes on.
                if (keys[i][0] !== Qt.Key_Return)
                    compare(root.passed, [keys[i][0]], i)
            }
        }

        function test_in_a_split() {
            session("ssh", "connected", true)
            var ways = [[Qt.Key_Left, "left"], [Qt.Key_Right, "right"], [Qt.Key_Up, "up"], [Qt.Key_Down, "down"]]
            for (var i = 0; i < ways.length; i++) {
                press(ways[i][0], ca); compare(root.did, ["pane:" + ways[i][1]]); compare(root.passed, [])
                press(ways[i][0], Qt.MetaModifier | cs); compare(root.did, ["nudge:" + ways[i][1] + ":10"]); compare(root.passed, [])
                // Omarchy's: ctrl+alt is in it, yet it is no step to another pane.
                press(ways[i][0], Qt.MetaModifier | Qt.AltModifier | cs)
                compare(root.did, ["nudge:" + ways[i][1] + ":100"]); compare(root.passed, [])
            }
            press(Qt.Key_Return, cs); compare(root.did, ["zoom"]); compare(root.passed, [])
            // Without super, ctrl+shift+up is the terminal's (the previous prompt).
            press(Qt.Key_Up, cs); compare(root.did, []); compare(root.passed, [Qt.Key_Up])
        }

        function test_an_ended_pane_takes_them_too() {
            session("ssh", "failed", true)
            press(Qt.Key_O, cs); compare(root.did, ["split:row"])
            press(Qt.Key_Left, ca); compare(root.did, ["pane:left"])
        }

        function test_not_a_remote_desktop_nor_an_own_window() {
            session("rdp", "connected", false)
            press(Qt.Key_O, cs); compare(root.did, [])
            press(Qt.Key_Left, ca); compare(root.did, []); compare(root.passed, [Qt.Key_Left])
            press(Qt.Key_E, cs); compare(root.did, [])
            session("ssh", "connected", false, true)
            press(Qt.Key_O, cs); compare(root.did, [])
            press(Qt.Key_T, cs); compare(root.did, [])
        }
    }
}
