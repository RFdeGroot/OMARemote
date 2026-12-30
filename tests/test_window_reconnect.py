"""Reconnect in a session's own window (ui/SessionWindow.qml), offscreen over session records of its
own: the window takes the session it launched, never another one of the same connection. It has no
test hook, so the window runs from a copy of ui/ whose shell calls reconnect() and prints where the
window then is (`state:<name>`). The backend only notes `launch`; the test writes the record that a
launch would, or none for a refused one."""
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.join(HERE, "..")
QS = shutil.which("qs")
PLUGIN = os.path.join(REPO, "native", "build", "qml")

# Only what reads is passed on: nothing here may reach Hyprland or start a session.
BACKEND = """#!/bin/bash
case $1 in
  launch|view|stop|forget) echo "$*" >> "$OMAREMOTE_TEST_CALLS" ;;
  read|list|paths|omarchy-icons|icon-mark) exec "$OMAREMOTE_TEST_REAL" "$@" ;;
esac
exit 0
"""

SCRIPT = """
        Timer {
            property var actions: Quickshell.env("OMAREMOTE_ACTIONS").split(" ")
            property int wait: 0
            interval: 100
            repeat: true
            running: true
            onTriggered: {
                var w = body.item
                if (!w || !w.session && wait === 0 && actions[0] === "reconnect")
                    return
                if (wait > 0) {
                    wait -= 100
                    return
                }
                var parts = (actions.shift() || "quit").split(":")
                if (parts[0] === "wait") wait = parseInt(parts[1])
                else if (parts[0] === "reconnect") w.reconnect()
                else if (parts[0] === "closing") w.closing()
                else if (parts[0] === "totab") w.toTab(false)
                else if (parts[0] === "state")
                    console.log("STATE " + parts[1] + " " + JSON.stringify({ sid: w.sessionId,
                        pending: w.pendingConnection, notice: w.notice }))
                else Qt.quit()
            }
        }
"""


class Window:
    """One run of the window on the session `s-one`. `sessions` are (id, connection, state, age in
    seconds); `when` maps a state's name to what happens outside at that point."""

    def __init__(self, test, sessions, actions, when, limit=None):
        self.states, self.calls, self.log = {}, [], ""
        with tempfile.TemporaryDirectory() as d:
            ui = os.path.join(d, "ui")
            shutil.copytree(os.path.join(REPO, "ui"), ui, symlinks=True)
            self.patch(test, os.path.join(ui, "window", "shell.qml"), "        Loader {", SCRIPT + "        Loader {")
            if limit:  # the minute a launch is waited for, shortened
                self.patch(test, os.path.join(ui, "SessionWindow.qml"), "interval: 60000", "interval: %d" % limit)
            cfg = os.path.join(d, "config", "omaremote")
            self.run_dir = os.path.join(d, "run")
            os.makedirs(cfg, mode=0o700)
            os.makedirs(os.path.join(self.run_dir, "sessions"), mode=0o700)
            with open(os.path.join(cfg, "connections.json"), "w") as f:
                json.dump({"connections": [{"id": "c-ssh", "name": "web", "host": "web.acme.lan",
                                            "protocol": "ssh"}]}, f)
            self.keeper = subprocess.Popen(["sleep", "90"])  # the supervisor of every record: alive
            test.addCleanup(self.keeper.wait)
            test.addCleanup(self.keeper.kill)
            with open(f"/proc/{self.keeper.pid}/stat") as f:
                self.start = f.read().rsplit(")", 1)[1].split()[19]
            for sid, connection, state, age in sessions:
                self.add(sid, connection, state, age)
            backend, calls = os.path.join(d, "omaremote-session"), os.path.join(d, "calls")
            with open(backend, "w") as f:
                f.write(BACKEND)
            os.chmod(backend, 0o700)
            env = {k: v for k, v in os.environ.items()
                   if k not in ("WAYLAND_DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE", "DISPLAY", "OMAREMOTE_SNAPSHOT")}
            env.update(HOME=d, XDG_CONFIG_HOME=os.path.join(d, "config"), XDG_RUNTIME_DIR=d,
                       OMAREMOTE_RUNTIME_DIR=self.run_dir, QT_QPA_PLATFORM="offscreen",
                       OMAREMOTE_NO_UPDATE_CHECK="1", OMAREMOTE_NOTIFY="0", OMAREMOTE_VERSION="dev",
                       OMAREMOTE_INSTALL="package", OMAREMOTE_BIN=backend, OMAREMOTE_TEST_CALLS=calls,
                       OMAREMOTE_TEST_REAL=os.path.join(REPO, "bin", "omaremote-session"),
                       OMAREMOTE_SESSION="s-one", QML_IMPORT_PATH=PLUGIN, OMAREMOTE_ACTIONS=" ".join(actions))
            p = subprocess.Popen([QS, "-p", os.path.join(ui, "window")], env=env, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, text=True)
            watchdog = threading.Timer(60, p.kill)
            watchdog.start()
            try:
                for line in p.stdout:
                    self.log += line
                    if "STATE " in line:
                        name, _, body = line.split("STATE ", 1)[1].partition(" ")
                        self.states[name] = json.loads(body[:body.rindex("}") + 1])
                        if name in when:
                            with open(calls) if os.path.exists(calls) else open(os.devnull) as f:
                                self.calls = f.read().split("\n")[:-1]
                            when[name](self)
                p.wait()
            finally:
                watchdog.cancel()
                if p.poll() is None:
                    p.kill()
                    p.wait()
                p.stdout.close()
            if os.path.exists(calls):
                with open(calls) as f:
                    self.calls = f.read().split("\n")[:-1]
        for word in ("TypeError", "ReferenceError", "Binding loop"):
            test.assertNotIn(word, self.log)

    def patch(self, test, path, old, new):
        with open(path) as f:
            text = f.read()
        test.assertIn(old, text)
        with open(path, "w") as f:
            f.write(text.replace(old, new, 1))

    def add(self, sid, connection="c-ssh", state="connected", age=0):
        """A session's record, started `age` seconds ago, and the word that the list changed."""
        now = int(time.time())
        record = {"id": sid, "connection": connection, "name": "web", "host": "web.acme.lan", "protocol": "ssh",
                  "state": state, "started": now - age, "connectedAt": now - age, "supervisor": self.keeper.pid,
                  "supervisorStart": self.start, "view": "window", "socket": os.path.join(self.run_dir, "none")}
        if state in ("ended", "failed"):
            record["ended"] = now
        path = os.path.join(self.run_dir, "sessions", sid + ".json")
        with open(path + ".tmp", "w") as f:
            json.dump(record, f)
        os.replace(path + ".tmp", path)
        self.changed()

    def changed(self):
        with open(os.path.join(self.run_dir, "changes"), "w") as f:
            f.write(str(time.time()))

    def of(self, verb):
        return [c for c in self.calls if c.split()[0] == verb]

    def launched(self):
        """The id the window gave the session it launched last."""
        return self.of("launch")[-1].split("--session ")[1]


def viewed(w):
    """The sessions the window claimed, in order (the first one more than once as it starts)."""
    return list(dict.fromkeys(c.split()[1] for c in w.of("view")))


# The window's session over, another one of its connection still running.
ENDED = [("s-one", "c-ssh", "ended", 90), ("s-two", "c-ssh", "connected", 60)]
# Both running, the other one started late enough to pass for the reconnect's own by its time.
LIVE = [("s-one", "c-ssh", "connected", 90), ("s-two", "c-ssh", "connected", -30)]
WAIT = "wait:1500"


@unittest.skipUnless(QS and os.path.isdir(os.path.join(PLUGIN, "OMARemote")),
                     "needs quickshell (qs) and the native build (ninja -C native/build)")
class InItsOwnWindow(unittest.TestCase):
    def slow_launch(self, state):
        w = Window(self, ENDED, [WAIT, "reconnect", WAIT, "state:launched", WAIT, "state:waiting", WAIT,
                                 "state:after"],
                   {"launched": lambda w: w.changed(), "waiting": lambda w: w.add(w.launched(), state=state)})
        self.assertEqual(len(w.of("launch")), 1)
        waiting = w.states["waiting"]
        self.assertEqual((waiting["sid"], waiting["pending"]), ("s-one", "c-ssh"))
        self.assertEqual((w.states["after"]["sid"], w.states["after"]["pending"]), (w.launched(), ""))
        self.assertEqual(viewed(w), ["s-one", w.launched()])

    def test_a_slow_launch_is_waited_for(self):
        self.slow_launch("connected")

    def test_a_new_session_that_failed_already_is_shown(self):
        self.slow_launch("failed")

    def test_a_refused_launch_leaves_the_window_where_it_is(self):
        w = Window(self, ENDED, [WAIT, "reconnect", WAIT, "state:launched", "wait:2500", "state:gaveup",
                                 "reconnect", "wait:500", "state:again"],
                   {"launched": lambda w: w.changed()}, limit=3000)
        self.assertEqual((w.states["launched"]["sid"], w.states["launched"]["pending"]), ("s-one", "c-ssh"))
        self.assertEqual(w.states["gaveup"], {"sid": "s-one", "pending": "", "notice": "Reconnect failed"})
        self.assertEqual(len(w.of("launch")), 2)  # Reconnect works again
        self.assertEqual(viewed(w), ["s-one"])

    def test_a_live_reconnect_does_not_take_another_session(self):
        w = Window(self, LIVE, [WAIT, "reconnect", WAIT, "state:launched", WAIT, "state:after", "closing"],
                   {"launched": lambda w: w.changed()})
        self.assertEqual((w.states["after"]["sid"], w.states["after"]["pending"]), ("s-one", "c-ssh"))
        self.assertEqual(viewed(w), ["s-one"])
        # Closing: the window's own and the one it launched, never the other.
        self.assertEqual(sorted(w.of("stop")), sorted(["stop s-one --wait", f"stop {w.launched()} --wait"]))

    def test_moved_to_a_tab_during_a_reconnect_the_new_session_stops(self):
        w = Window(self, LIVE, [WAIT, "reconnect", "totab", "wait:500"], {})
        self.assertEqual(w.of("stop"), [f"stop {w.launched()} --wait"])  # the one moved runs on

    def test_closed_right_after_reconnect_the_new_session_stops(self):
        w = Window(self, ENDED, [WAIT, "reconnect", "closing", "wait:500"], {})
        self.assertRegex(w.launched(), r"^[0-9]{8}-[0-9]{6}-[0-9a-f]{6}$")
        self.assertEqual(w.of("stop"), [f"stop {w.launched()} --wait"])

    def test_closed_after_the_reconnect_only_its_session_stops(self):
        w = Window(self, ENDED, [WAIT, "reconnect", WAIT, "state:launched", WAIT, "closing", "wait:500"],
                   {"launched": lambda w: w.add(w.launched())})
        self.assertEqual(w.of("stop"), [f"stop {w.launched()} --wait"])

    def deleted(self, state):
        w = Window(self, [("s-one", "c-gone", state, 90)], [WAIT, "reconnect", WAIT, "state:a"], {})
        self.assertEqual(w.of("launch"), [])
        self.assertEqual(w.of("stop"), [])
        self.assertEqual(w.states["a"], {"sid": "s-one", "pending": "",
                                         "notice": "This connection was deleted: it cannot be opened again"})

    def test_an_ended_session_of_a_deleted_connection(self):
        self.deleted("ended")

    def test_a_live_session_of_a_deleted_connection(self):
        self.deleted("connected")


if __name__ == "__main__":
    unittest.main()
