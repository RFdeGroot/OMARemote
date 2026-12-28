import QtQuick
import QtTest
import OMARemote

// Run by tests/test_pane_menu.py through qmltestrunner (offscreen, scale 2): an RdpView on a fake
// session (@SOCKET@) that says `menu` lines, asked for and not.
Item {
    width: 200
    height: 100

    RdpView {
        id: view
        anchors.fill: parent
        socketPath: "@SOCKET@"
        followSize: false
        property var menus: []
        onContextMenu: function (x, y, hasSelection) { menus = menus.concat([[x, y, hasSelection]]) }
    }

    TestCase {
        name: "Menu"
        when: windowShown

        function rightClick() {
            mousePress(view, 20, 20, Qt.RightButton)
            mouseRelease(view, 20, 20, Qt.RightButton)
        }

        function test_only_after_its_own_right_click() {
            tryVerify(function () { return view.attached && view.remoteSize.width === 400 }, 5000)
            wait(300) // the session's first `menu`, before any click
            compare(view.menus.length, 0)
            rightClick()
            wait(500) // answered twice: once
            compare(view.menus, [[50, 20, true]])
            rightClick()
            wait(1800) // answered too late
            compare(view.menus.length, 1)
            rightClick()
            wait(500) // nonsense first, then a place outside the picture: kept inside
            compare(view.menus.length, 2)
            compare(view.menus[1], [200, 0, false])
            view.copy()
            view.paste()
            view.disconnectSession()
            tryVerify(function () { return !view.attached }, 10000)
        }
    }
}
