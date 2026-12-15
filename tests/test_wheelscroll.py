import glob
import os
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
UI = os.path.join(HERE, "..", "ui")

TESTRUNNER = shutil.which("qmltestrunner6") or shutil.which("qmltestrunner") or (
    "/usr/lib/qt6/bin/qmltestrunner" if os.access("/usr/lib/qt6/bin/qmltestrunner", os.X_OK) else None)


@unittest.skipUnless(TESTRUNNER, "needs qmltestrunner")
class WheelScrollBehaviour(unittest.TestCase):
    """ui/WheelScroll.qml: a touchpad moves one to one and glides on after a fast lift, a wheel
    notch animates a hundred pixels, clamped at both ends; real wheel events reach a row and an empty area, and an inner
    pane takes the event alone."""

    def test_steps_clamps_and_events(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("WheelScroll.qml",):
                shutil.copy(os.path.join(UI, name), d)
            shutil.copy(os.path.join(HERE, "qml", "tst_wheelscroll.qml"), d)
            env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_FORCE_STDERR_LOGGING="1")
            p = subprocess.run([TESTRUNNER, "-import", d, "-input", os.path.join(d, "tst_wheelscroll.qml")],
                               env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)


class EveryScrollingPaneHasIt(unittest.TestCase):
    """Every pane with a ScrollHint on a Flickable scrolls with WheelScroll too (Omarchy's slow
    touchpad), for the same flickable. The session view's wheel goes to the remote: no WheelScroll."""

    def test_pairing(self):
        for path in sorted(glob.glob(os.path.join(UI, "*.qml"))):
            if os.path.basename(path) == "ScrollHint.qml":
                continue            # its own comment shows the usage
            with open(path) as f:
                text = f.read()
            for m in re.finditer(r"ScrollHint\s*\{[^}]*?flickable:\s*(\w+)", text):
                view = m.group(1)
                self.assertRegex(text, r"WheelScroll\s*\{[^}]*?view:\s*" + view + r"\b",
                                 "%s: ScrollHint on %s without WheelScroll" % (os.path.basename(path), view))

    def test_not_in_the_session_view(self):
        for name in ("SessionView.qml", "RdpView.qml"):
            path = os.path.join(UI, name)
            if os.path.exists(path):
                with open(path) as f:
                    self.assertNotIn("WheelScroll", f.read(), name)

    def test_connection_list_uses_it(self):
        with open(os.path.join(UI, "ConnectionList.qml")) as f:
            self.assertRegex(f.read(), r"WheelScroll\s*\{\s*view:\s*root")


if __name__ == "__main__":
    unittest.main()
