"""RdpView and a terminal's right-click menu: a `menu` line opens one only as the answer to a right
click the view just sent, in the view's own coordinates; its Copy and Paste go to the session."""
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.join(os.path.dirname(HERE), "native", "build", "qml")
TESTRUNNER = shutil.which("qmltestrunner6") or shutil.which("qmltestrunner") or (
    "/usr/lib/qt6/bin/qmltestrunner" if os.access("/usr/lib/qt6/bin/qmltestrunner", os.X_OK) else None)


@unittest.skipUnless(TESTRUNNER and os.path.isdir(os.path.join(PLUGIN, "OMARemote")),
                     "needs qmltestrunner and the native build")
class Menu(unittest.TestCase):
    def test_only_after_its_own_right_click(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "s")
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            server.bind(path)
            server.listen(1)
            server.settimeout(10)
            said = []

            def session():
                conn, _ = server.accept()
                with conn:
                    conn.settimeout(20)
                    fd = os.memfd_create("frame")
                    os.ftruncate(fd, 400 * 200 * 4)
                    socket.send_fds(conn, [b"frame 400 200 1600\n"], [fd])
                    os.close(fd)
                    conn.sendall(b"menu 100 40 1\n")  # no click yet
                    buf, clicks = b"", 0
                    while True:
                        try:
                            data = conn.recv(4096)
                        except OSError:
                            break
                        if not data:
                            break
                        buf += data
                        *lines, buf = buf.split(b"\n")
                        for line in lines:
                            said.append(line.decode())
                            if line == b"disconnect":
                                return
                            if not line.startswith(b"button 2 1 "):
                                continue
                            clicks += 1
                            if clicks == 1:
                                conn.sendall(b"menu 100 40 1\nmenu 100 40 1\n")
                            elif clicks == 2:
                                time.sleep(1.3)
                                conn.sendall(b"menu 100 40 1\n")
                            else:
                                conn.sendall(b"menu a b 1\nmenu 1 2\nmenu 999999 -5 0\n")

            thread = threading.Thread(target=session, daemon=True)
            thread.start()
            with open(os.path.join(HERE, "qml", "tst_menu.qml")) as f:
                qml = f.read().replace("@SOCKET@", path)
            test = os.path.join(folder, "tst_menu.qml")
            with open(test, "w") as f:
                f.write(qml)
            # No Wayland display: this desktop's clipboard is never read or written.
            env = {k: v for k, v in os.environ.items() if k not in ("WAYLAND_DISPLAY", "DISPLAY")}
            env.update(QT_QPA_PLATFORM="offscreen", QT_SCALE_FACTOR="2", QT_FORCE_STDERR_LOGGING="1",
                       QML_IMPORT_PATH=PLUGIN)
            p = subprocess.run([TESTRUNNER, "-import", PLUGIN, "-input", test], env=env,
                               capture_output=True, text=True, timeout=60)
            server.close()
            thread.join(5)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("copy", said)
        self.assertIn("paste", said)


if __name__ == "__main__":
    unittest.main()
