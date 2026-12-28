"""An SSH tab's keys for splits (ctrl+shift+o/e/t, ctrl+alt+arrows, super+ctrl+(alt+)shift+arrows,
ctrl+shift+enter) as real key events into ui/SessionView.qml, and the popup menu's own keys and
clicks (ui/ActionMenu.qml); the singletons stood in for."""
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
UI = os.path.join(HERE, "..", "ui")
PLUGIN = os.path.join(os.path.dirname(HERE), "native", "build", "qml")
TESTRUNNER = shutil.which("qmltestrunner6") or shutil.which("qmltestrunner") or (
    "/usr/lib/qt6/bin/qmltestrunner" if os.access("/usr/lib/qt6/bin/qmltestrunner", os.X_OK) else None)

COPIED = ["SessionView.qml", "Keymap.qml", "ActionButton.qml", "Glyph.qml", "Input.qml", "ScrollHint.qml",
          "ProgressStrip.qml", "ActionMenu.qml"]

SINGLETON = "pragma Singleton\nimport QtQuick\nQtObject {\n%s\n}\n"

STUBS = {
    "qmldir": "singleton Theme 1.0 Theme.qml\nsingleton Store 1.0 Store.qml\n"
              "singleton Sessions 1.0 Sessions.qml\nsingleton Keymap 1.0 Keymap.qml\n",
    "Theme.qml": SINGLETON % """
    property color background: "black"
    property color foreground: "white"
    property color muted: "grey"
    property color accent: "blue"
    property color surface: "black"
    property color urgent: "red"
    property color warning: "yellow"
    property color hairline: "grey"
    property var glass: ({ on: false, terminal: 255 })
    property string font: "monospace"
    property int body: 13
    property int small: 12
    property int caption: 11
    property int title: 14
    property int heading: 16
    property int display: 20
    property int icon: 14
    property int gap: 6
    property int padX: 8
    property int panelPad: 16
    property int control: 28
    property int radius: 4""",
    "Store.qml": SINGLETON % """
    property var ui: ({})
    property var connections: []
    function get(id) { return null }""",
    "Sessions.qml": SINGLETON % """
    property var sessions: []
    property var mountedFiles: []
    property string capturedSession: ""
    property string closeKey: "super+w"
    function isActive(s) { return s.state === "connecting" || s.state === "connected" }
    function isMounted(id) { return false }
    function activeFor(id) { return [] }
    function refreshMounts() {}
    function setRinging(id, features) {}
    function setStats(id, text) {}
    function setProgress(id, state, percent) {}
    function setCwd(a, b, c) {}
    function withdrawNotifications(id) {}""",
    "Quickshell/qmldir": "module Quickshell\nSingleton 1.0 Singleton.qml\n",
    "Quickshell/Singleton.qml": "import QtQuick\nItem {}\n",
    "qs/Commons/qmldir": "module qs.Commons\nsingleton Style 1.0 Style.qml\nsingleton Util 1.0 Util.qml\n",
    "qs/Commons/Style.qml": SINGLETON % """
    property color hoverFill: "grey"
    property color pressedFill: "grey"
    property color normalFill: "black"
    property color hoverBorderColor: "grey"
    property color normalBorderColor: "grey"
    property int normalBorderWidth: 1
    property var spacing: ({ controlPaddingX: 8, md: 6 })""",
    "qs/Commons/Util.qml": SINGLETON % "    function alpha(c, a) { return Qt.rgba(c.r, c.g, c.b, a) }",
    "qs/Ui/qmldir": "module qs.Ui\nTextField 1.0 TextField.qml\nPanelToolTip 1.0 PanelToolTip.qml\n",
    "qs/Ui/PanelToolTip.qml": "import QtQuick\nItem {\n    property string text\n    property int delay\n"
                              "    function show(t, ms) {}\n}\n",
    "qs/Ui/TextField.qml": "import QtQuick\nimport QtQuick.Controls\nTextField {\n"
                           "    property int verticalPadding: 0\n    property color foreground: \"white\"\n    property bool password\n}\n",
}


@unittest.skipUnless(TESTRUNNER and os.path.isdir(os.path.join(PLUGIN, "OMARemote")),
                     "needs qmltestrunner and the native build")
class Keys(unittest.TestCase):
    def test_real_key_events(self):
        said = self.run_qml("tst_splitkeys.qml")
        for line in ("paste", "copy"):
            self.assertIn(line, said)

    def test_the_menu_keeps_the_keys_and_gives_them_back(self):
        self.run_qml("tst_actionmenu.qml")

    def run_qml(self, test):
        with tempfile.TemporaryDirectory() as d:
            for name, text in STUBS.items():
                path = os.path.join(d, name)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w") as f:
                    f.write(text)
            for name in COPIED:
                shutil.copy(os.path.join(UI, name), d)
            shutil.copytree(os.path.join(UI, "js"), os.path.join(d, "js"))
            # A session that only listens: `said` is what the view told it.
            said, path = [], os.path.join(d, "s")
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.addCleanup(server.close)
            server.bind(path)
            server.listen(1)
            server.settimeout(30)

            def session():
                try:
                    conn, _ = server.accept()
                    with conn:
                        conn.settimeout(30)
                        said.extend(conn.makefile().read().split("\n"))
                except OSError:
                    pass  # no view attached

            thread = threading.Thread(target=session, daemon=True)
            thread.start()
            with open(os.path.join(HERE, "qml", test)) as f:
                qml = f.read()
            with open(os.path.join(d, test), "w") as f:
                f.write(qml.replace("@SOCKET@", path))
            env = {k: v for k, v in os.environ.items() if k not in ("WAYLAND_DISPLAY", "DISPLAY")}
            env.update(QT_QPA_PLATFORM="offscreen", QT_FORCE_STDERR_LOGGING="1", QML_IMPORT_PATH=PLUGIN)
            p = subprocess.run([TESTRUNNER, "-import", d, "-import", PLUGIN,
                                "-input", os.path.join(d, test)],
                               env=env, capture_output=True, text=True, timeout=60)
            if "@SOCKET@" in qml:
                thread.join(5)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return said


if __name__ == "__main__":
    unittest.main()
