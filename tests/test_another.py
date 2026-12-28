"""A second SSH session to the same connection (the + after the tabs, ctrl+shift+t): the window
(ui/Body.qml) offscreen over session records of its own, with a backend that notes each launch instead
of connecting. Driven through the snapshot hook's actions (Body.debugAction)."""
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.join(HERE, "..")
QS = shutil.which("qs")
PLUGIN = os.path.join(REPO, "native", "build", "qml")

BACKEND = """#!/bin/bash
if [[ $1 == launch || $1 == stop ]]; then echo "$1 $2" >> "$OMAREMOTE_TEST_CALLS"; exit 0; fi
exec "$OMAREMOTE_TEST_REAL" "$@"
"""


@unittest.skipUnless(QS and os.path.isdir(os.path.join(PLUGIN, "OMARemote")),
                     "needs quickshell (qs) and the native build (ninja -C native/build)")
class Another(unittest.TestCase):
    def calls(self, sessions, *actions):
        """What the window asked the backend to launch and stop. sessions: (id, protocol, state)."""
        with tempfile.TemporaryDirectory() as d:
            cfg = os.path.join(d, "config", "omaremote")
            run = os.path.join(d, "run")
            os.makedirs(cfg, mode=0o700)
            os.makedirs(os.path.join(run, "sessions"), mode=0o700)
            with open(os.path.join(cfg, "connections.json"), "w") as f:
                json.dump({"connections": [{"id": "c-" + p, "name": p, "host": p + ".example.com", "protocol": p}
                                           for p in sorted({s[1] for s in sessions})]}, f)
            keeper = subprocess.Popen(["sleep", "60"])  # the supervisor of every record: alive
            self.addCleanup(keeper.wait)
            self.addCleanup(keeper.kill)
            with open(f"/proc/{keeper.pid}/stat") as f:
                start = f.read().rsplit(")", 1)[1].split()[19]
            for n, (sid, protocol, state) in enumerate(sessions):
                with open(os.path.join(run, "sessions", sid + ".json"), "w") as f:
                    json.dump({"id": sid, "connection": "c-" + protocol, "name": protocol, "host": "h",
                               "protocol": protocol, "state": state, "started": int(time.time()) - 60 + n,
                               "supervisor": keeper.pid, "supervisorStart": start, "tab": True, "view": "tab",
                               "socket": os.path.join(d, "none")}, f)
            backend, calls = os.path.join(d, "omaremote-session"), os.path.join(d, "calls")
            with open(backend, "w") as f:
                f.write(BACKEND)
            os.chmod(backend, 0o700)
            env = dict(os.environ, HOME=d, XDG_CONFIG_HOME=os.path.join(d, "config"), XDG_RUNTIME_DIR=d,
                       OMAREMOTE_RUNTIME_DIR=run, QT_QPA_PLATFORM="offscreen",
                       OMAREMOTE_NO_UPDATE_CHECK="1", OMAREMOTE_NOTIFY="0", OMAREMOTE_VERSION="dev",
                       OMAREMOTE_INSTALL="package", OMAREMOTE_BIN=backend, OMAREMOTE_TEST_CALLS=calls,
                       OMAREMOTE_TEST_REAL=os.path.join(REPO, "bin", "omaremote-session"),
                       QML_IMPORT_PATH=PLUGIN, OMAREMOTE_SNAPSHOT=os.path.join(d, "s.png"),
                       OMAREMOTE_ACTIONS=" ".join(actions), OMAREMOTE_SNAP_DELAY="2000")
            done = subprocess.run([QS, "-p", os.path.join(REPO, "ui", "boot")], env=env, capture_output=True,
                                  text=True, timeout=60)
            self.assertNotIn("TypeError", done.stdout + done.stderr)
            self.assertNotIn("ReferenceError", done.stdout + done.stderr)
            if not os.path.exists(calls):
                return []
            with open(calls) as f:
                return f.read().split("\n")[:-1]

    def test_an_ssh_tab_opens_another_session_to_its_connection(self):
        self.assertEqual(self.calls([("s-one", "ssh", "connected")], "tab:s-one", "another"), ["launch c-ssh"])

    def test_connecting_from_the_list_still_goes_to_the_running_one(self):
        self.assertEqual(self.calls([("s-one", "ssh", "connected")], "connect"), [])

    def test_a_remote_desktop_tab_opens_no_second_session(self):
        self.assertEqual(self.calls([("r-one", "rdp", "connected")], "tab:r-one", "another"), [])

    def test_an_ended_one_reconnects_beside_a_running_one(self):
        # connect() alone would only switch to the running one.
        both = [("s-ended", "ssh", "ended"), ("s-two", "ssh", "connected")]
        self.assertEqual(self.calls(both, "tab:s-ended", "reconnect"), ["launch c-ssh"])
        self.assertEqual(self.calls(both[:1], "tab:s-ended", "reconnect"), ["launch c-ssh"])


if __name__ == "__main__":
    unittest.main()
