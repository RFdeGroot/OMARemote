"""Splits in an SSH tab: the window (ui/Body.qml) offscreen over session records of its own, with a
backend whose `launch` writes the new session's record, so that it is adopted as a real one is.
Driven through the snapshot hook's actions (Body.debugAction); `state:<name>` prints what is open
and where it is drawn."""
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
  launch) echo "$*" >> "$OMAREMOTE_TEST_CALLS"; exec /usr/bin/python3 -I "$OMAREMOTE_TEST_RECORD" "$2" ;;
  stop) echo "$*" >> "$OMAREMOTE_TEST_CALLS"; exit 0 ;;
  read|list|paths|omarchy-icons|icon-mark) exec "$OMAREMOTE_TEST_REAL" "$@" ;;
  mounts) echo "${OMAREMOTE_TEST_MOUNTS:-[]}" ;;
esac
exit 0
"""

# A launched session's record, connected at once, and the word that the list changed.
RECORD = """import fcntl, json, os, sys, time
run = os.environ["OMAREMOTE_RUNTIME_DIR"]
if os.path.exists(os.path.join(run, "refuse")):
    sys.exit(1)
with open(os.path.join(run, "lock"), "w") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    path = os.path.join(run, "count")
    n = int(open(path).read()) + 1 if os.path.exists(path) else 1
    open(path, "w").write(str(n))
    sid = "s-new-%d" % n
    record = {"id": sid, "connection": sys.argv[1], "name": "web (%d)" % (n + 1), "host": "web.acme.lan",
              "protocol": sys.argv[1][2:], "state": "connected", "started": int(time.time()) + n,
              "connectedAt": int(time.time()), "supervisor": int(os.environ["KEEPER"]),
              "supervisorStart": os.environ["KEEPER_START"], "tab": True, "view": "tab",
              "socket": os.path.join(run, "none")}
    tmp = os.path.join(run, sid + ".tmp")
    json.dump(record, open(tmp, "w"))
    os.replace(tmp, os.path.join(run, "sessions", sid + ".json"))
    open(os.path.join(run, "changes"), "w").write(sid)
"""


class Window:
    """One run of the window. `when` maps a state's name to what happens outside at that point."""

    def __init__(self, test, sessions, actions, when=None, ui=None, snapshot=None, mounts=()):
        self.states, self.calls, self.log = {}, [], ""
        with tempfile.TemporaryDirectory() as d:
            cfg = os.path.join(d, "config", "omaremote")
            self.run_dir = os.path.join(d, "run")
            os.makedirs(cfg, mode=0o700)
            os.makedirs(os.path.join(self.run_dir, "sessions"), mode=0o700)
            with open(os.path.join(cfg, "connections.json"), "w") as f:
                json.dump({"connections": [{"id": "c-" + p, "name": n, "host": n + ".acme.lan", "protocol": p}
                                           for p, n in (("ssh", "web"), ("rdp", "desk"))], "ui": ui or {}}, f)
            keeper = subprocess.Popen(["sleep", "90"])  # the supervisor of every record: alive
            test.addCleanup(keeper.wait)
            test.addCleanup(keeper.kill)
            with open(f"/proc/{keeper.pid}/stat") as f:
                start = f.read().rsplit(")", 1)[1].split()[19]
            for n, (sid, protocol) in enumerate(sessions):
                with open(self.record(sid), "w") as f:
                    json.dump({"id": sid, "connection": "c-" + protocol, "name": "web", "host": "web.acme.lan",
                               "protocol": protocol, "state": "connected", "started": int(time.time()) - 90 + n,
                               "connectedAt": int(time.time()) - 80, "supervisor": keeper.pid,
                               "supervisorStart": start, "tab": True, "view": "tab",
                               "socket": os.path.join(d, "none")}, f)
            backend, calls, record = (os.path.join(d, x) for x in ("omaremote-session", "calls", "record.py"))
            for path, text in ((backend, BACKEND), (record, RECORD)):
                with open(path, "w") as f:
                    f.write(text)
            os.chmod(backend, 0o700)
            env = {k: v for k, v in os.environ.items()
                   if k not in ("WAYLAND_DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE", "DISPLAY")}
            env.update(HOME=d, XDG_CONFIG_HOME=os.path.join(d, "config"), XDG_RUNTIME_DIR=d,
                       OMAREMOTE_RUNTIME_DIR=self.run_dir, QT_QPA_PLATFORM="offscreen",
                       OMAREMOTE_NO_UPDATE_CHECK="1", OMAREMOTE_NOTIFY="0", OMAREMOTE_VERSION="dev",
                       OMAREMOTE_INSTALL="package", OMAREMOTE_BIN=backend, OMAREMOTE_TEST_CALLS=calls,
                       OMAREMOTE_TEST_RECORD=record, KEEPER=str(keeper.pid), KEEPER_START=start,
                       OMAREMOTE_TEST_MOUNTS=json.dumps(list(mounts)),
                       OMAREMOTE_TEST_REAL=os.path.join(REPO, "bin", "omaremote-session"),
                       QML_IMPORT_PATH=PLUGIN, OMAREMOTE_SNAPSHOT=snapshot or os.path.join(d, "s.png"),
                       OMAREMOTE_ACTIONS=" ".join(actions), OMAREMOTE_SNAP_DELAY="300")
            p = subprocess.Popen([QS, "-p", os.path.join(REPO, "ui", "boot")], env=env, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, text=True)
            watchdog = threading.Timer(60, p.kill)
            watchdog.start()
            try:
                for line in p.stdout:
                    self.log += line
                    if "STATE " in line:
                        name, _, body = line.split("STATE ", 1)[1].partition(" ")
                        self.states[name] = json.loads(body[:body.rindex("}") + 1])
                        if when and name in when:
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

    def record(self, sid):
        return os.path.join(self.run_dir, "sessions", sid + ".json")

    def change(self, sid, **values):
        with open(self.record(sid)) as f:
            record = json.load(f)
        record.update(values)
        with open(self.record(sid), "w") as f:
            json.dump(record, f)
        with open(os.path.join(self.run_dir, "changes"), "w") as f:
            f.write(f"{sid} {time.time()}")

    def launches(self):
        return [c for c in self.calls if c.startswith("launch")]


def views(state):
    return {v["id"]: v for v in state["views"]}


def on_screen(state):
    return sorted(v["id"] for v in state["views"] if v["visible"])


def tree(state):
    def walk(t):
        return t if isinstance(t, str) else (t["dir"], walk(t["a"]), walk(t["b"]))
    return [walk(s["tree"]) for s in state["splits"]]


SSH = [("s-one", "ssh")]
# The SSH tab first and another after it, so that a new pane goes in between.
BOTH = [("r-one", "rdp"), ("s-one", "ssh")]
WAIT = "wait:1200"


@unittest.skipUnless(QS and os.path.isdir(os.path.join(PLUGIN, "OMARemote")),
                     "needs quickshell (qs) and the native build (ninja -C native/build)")
class InTheWindow(unittest.TestCase):
    def test_splits_are_drawn_in_place_and_views_stay(self):
        w = Window(self, BOTH, ["tab:s-one", "state:before", "split:right", WAIT, "state:two", "split:down", WAIT,
                                "state:three", "pane:left", "state:left", "nudge:right", "state:nudged", "zoom",
                                "state:zoomed", "pane:right", "state:unzoomed", "next", "state:next", "previous",
                                "state:back", "closepane", "state:closed", "closewhole", "state:whole"])
        before, two, three = w.states["before"], w.states["two"], w.states["three"]
        area_w, area_h = two["area"]
        # Right of its pane, the keyboard with it, both on screen, one tab for the two.
        self.assertEqual(tree(two), [("row", "s-one", "s-new-1")])
        self.assertEqual(two["current"], "s-new-1")
        self.assertEqual(on_screen(two), ["s-new-1", "s-one"])
        self.assertEqual([t[2] for t in two["bar"]].count(2), 1)
        left, right = views(two)["s-one"], views(two)["s-new-1"]
        self.assertEqual((left["x"], left["width"] + 1 + right["width"], right["x"]), (0, area_w, left["width"] + 1))
        self.assertEqual((left["height"], right["height"]), (area_h, area_h))
        self.assertEqual((left["current"], right["current"], left["pane"], right["focus"]), (False, True, True, True))
        # The view that was there is the same one still (not made again), in the right places.
        self.assertEqual(before["made"], 2)
        self.assertEqual(two["made"], 3)
        self.assertEqual(views(two)["s-one"]["made"], views(before)["s-one"]["made"])
        self.assertEqual(before["tabs"], ["s-one", "r-one"])
        self.assertEqual(two["tabs"], ["s-one", "s-new-1", "r-one"])
        self.assertEqual([v["id"] for v in two["views"]], two["tabs"])
        # Launched at the size the pane then has (offscreen: scale 1).
        self.assertIn(f"--tab {right['width']}x{area_h}@100", w.launches()[0])
        self.assertEqual(tree(three), [("row", "s-one", ("column", "s-new-1", "s-new-2"))])
        self.assertEqual(three["made"], 4)
        self.assertEqual([t[2] for t in three["bar"] if t[0] == "s-new-2"], [3])
        # Its first pane names the tab, whichever pane is active.
        name = [t[1] for t in before["bar"] if t[0] == "s-one"]
        self.assertEqual([t[1] for t in three["bar"] if t[0] == "s-new-2"], name)
        # The arrows, the divider, the zoom.
        self.assertEqual(w.states["left"]["current"], "s-one")
        self.assertEqual(views(w.states["nudged"])["s-one"]["width"], views(three)["s-one"]["width"] + 10)
        zoomed = w.states["zoomed"]
        self.assertEqual(on_screen(zoomed), ["s-one"])
        self.assertEqual((views(zoomed)["s-one"]["width"], views(zoomed)["s-one"]["height"]), (area_w, area_h))
        self.assertEqual(len(on_screen(w.states["unzoomed"])), 3)
        self.assertNotEqual(w.states["unzoomed"]["current"], "s-one")
        # ctrl+alt+pgdown goes over tabs, not panes, and comes back to the pane left.
        self.assertEqual(w.states["next"]["current"] in ("home", "r-one"), True)
        self.assertEqual(w.states["back"]["current"], w.states["unzoomed"]["current"])
        # Closing a pane: the one beside it takes the keyboard; closing the tab: all of them.
        closed = w.states["closed"]
        self.assertEqual(len(closed["splits"][0]["tree"]), 4)
        self.assertEqual(closed["current"], "s-new-2")
        self.assertEqual(closed["made"], 4)
        self.assertEqual([v["id"] for v in closed["views"]], closed["tabs"])
        self.assertEqual(w.states["whole"]["tabs"], ["r-one"])
        self.assertEqual(w.states["whole"]["splits"], [])
        self.assertEqual(sorted(c for c in w.calls if c.startswith("stop")),
                         ["stop s-new-1 --wait", "stop s-new-2 --wait", "stop s-one --wait"])

    def test_the_pane_given_the_keyboard_is_the_active_one(self):
        w = Window(self, BOTH, ["tab:s-one", "split:right", WAIT, "grab:s-one", "wait:300", "state:a", "tab:r-one",
                                "next", "next", "state:b", "divider::0.3", "state:c", "divider::0", "state:d"])
        a = w.states["a"]
        self.assertEqual((a["current"], a["splits"][0]["active"]), ("s-one", "s-one"))
        # Away and back: the tab is entered at the pane last used.
        self.assertEqual(w.states["b"]["current"], "s-one")
        area = a["area"][0]
        self.assertAlmostEqual(views(w.states["c"])["s-one"]["width"], 0.3 * area, delta=2)
        self.assertEqual(views(w.states["d"])["s-one"]["width"], 100)

    def test_a_remote_desktop_tab_does_not_split(self):
        w = Window(self, BOTH, ["tab:r-one", "split:right", "split:down", "menu", "state:a", "addmenu", "state:b"])
        self.assertEqual(w.launches(), [])
        self.assertEqual((w.states["a"]["splits"], w.states["a"]["menu"], w.states["b"]["menu"]), ([], False, False))

    def test_a_new_tab_and_a_split_asked_for_together(self):
        w = Window(self, SSH, ["tab:s-one", "another", "split:right", WAIT, "state:a"])
        a = w.states["a"]
        self.assertEqual(len(a["tabs"]), 3)
        self.assertEqual(len(a["groups"]), 2)
        self.assertEqual(len(a["splits"]), 1)
        self.assertEqual(a["pending"], 0)

    def test_a_pane_closed_before_its_split_shows_up(self):
        w = Window(self, SSH, ["tab:s-one", "split:right", "closepane", WAIT, "state:a"])
        a = w.states["a"]
        self.assertEqual((a["tabs"], a["splits"], a["current"]), (["s-new-1"], [], "s-new-1"))

    def test_exit_closes_a_pane_whatever_the_settings_say(self):
        def end(w):
            w.change("s-new-1", state="ended", connectedAt=int(time.time()) - 60, ended=int(time.time()))
        w = Window(self, SSH, ["tab:s-one", "split:right", WAIT, "state:two", "wait:1500", "state:after"],
                   when={"two": end}, ui={"sessionEnd": "panel"})
        after = w.states["after"]
        self.assertEqual((after["tabs"], after["splits"], after["current"]), (["s-one"], [], "s-one"))

    def test_mounted_files_hold_only_the_last_pane_back(self):
        def end(sid):
            return lambda w: w.change(sid, state="ended", connectedAt=int(time.time()) - 60, ended=int(time.time()))
        w = Window(self, SSH, ["tab:s-one", "split:right", WAIT, "state:two", "wait:1500", "state:one", "wait:1500",
                               "state:last"],
                   when={"two": end("s-new-1"), "one": end("s-one")}, mounts=["c-ssh"])
        # Another session still runs: nothing to ask yet, so the pane closes.
        self.assertEqual((w.states["one"]["tabs"], w.states["one"]["splits"]), (["s-one"], []))
        # The last one stays, with the question about the files.
        self.assertEqual(w.states["last"]["tabs"], ["s-one"])

    def test_a_live_reconnect_does_not_take_a_session_opened_just_before(self):
        def refuse(w):
            # Started late enough to pass for the reconnect's own by its time; the launch itself fails.
            w.change("s-new-1", started=int(time.time()) + 30)
            open(os.path.join(w.run_dir, "refuse"), "w").close()
        w = Window(self, SSH, ["tab:s-one", "addmenu", "choose:another", WAIT, "tab:s-one", "state:two", WAIT,
                               "reconnect", "wait:2000", "state:after"], when={"two": refuse})
        self.assertEqual(w.states["two"]["tabs"], ["s-one", "s-new-1"])
        self.assertEqual(w.states["after"]["tabs"], ["s-one", "s-new-1"])
        self.assertEqual([c for c in w.calls if c.startswith("stop")], [])
        self.assertEqual(len([c for c in w.calls if c.startswith("launch")]), 2)

    def closed_during(self, *actions):
        """The window closed right after a launch that is not listed yet: what it stopped."""
        w = Window(self, SSH, ["tab:s-one", *actions, "closing"])
        (launch,), stops = w.launches(), [c for c in w.calls if c.startswith("stop")]
        self.assertRegex(launch, r"--session [0-9]{8}-[0-9]{6}-[0-9a-f]{6}$")
        # The test's window lives on after closing: a reconnect may stop the old one once more.
        self.assertEqual(set(stops), {"stop s-one --wait", f"stop {launch.split()[-1]} --wait"})

    def test_closing_the_window_stops_a_session_just_launched(self):
        self.closed_during("another")

    def test_closing_the_window_stops_a_reconnects_new_session(self):
        self.closed_during("reconnect")

    def test_a_failed_pane_stays_and_reconnects_in_its_place(self):
        def fail(w):
            w.change("s-new-1", state="failed", error="connection lost", ended=int(time.time()))
        w = Window(self, SSH, ["tab:s-one", "split:right", WAIT, "split:down", WAIT, "pane:up", "state:three",
                               "wait:1500", "state:failed", "reconnect", "reconnect", WAIT, "state:again"],
                   when={"three": fail})
        self.assertEqual(w.states["three"]["current"], "s-new-1")
        self.assertEqual(w.states["failed"]["tabs"], w.states["three"]["tabs"])
        again = w.states["again"]
        self.assertEqual(tree(again), [("row", "s-one", ("column", "s-new-3", "s-new-2"))])
        self.assertEqual(again["current"], "s-new-3")
        self.assertNotIn("s-new-1", again["tabs"])
        self.assertEqual(len(w.launches()), 3)  # asked twice, launched once
        kept = {v["id"]: v["made"] for v in w.states["failed"]["views"]}
        for sid in ("s-one", "s-new-2"):
            self.assertEqual(views(again)[sid]["made"], kept[sid])

    def test_a_live_reconnect_keeps_the_panes_place(self):
        w = Window(self, SSH, ["tab:s-one", "split:right", WAIT, "pane:left", "reconnect", "wait:2000", "state:a"])
        a = w.states["a"]
        self.assertEqual(tree(a), [("row", "s-new-2", "s-new-1")])
        self.assertEqual(a["current"], "s-new-2")

    def test_popping_out_a_pane_leaves_the_others(self):
        w = Window(self, SSH, ["tab:s-one", "split:right", WAIT, "popout", "state:a"])
        a = w.states["a"]
        self.assertEqual((a["tabs"], a["splits"], a["current"]), (["s-one"], [], "s-one"))
        self.assertEqual([c for c in w.calls if c.startswith("stop")], [])

    def test_the_menus(self):
        w = Window(self, SSH, ["tab:s-one", "menu", "state:right", "choose:copy", "state:greyed",
                               "choose:split:row", WAIT, "state:split", "addmenu", "state:add", "choose:split:column",
                               WAIT, "state:down", "addmenu", "choose:another", WAIT, "state:tab"])
        self.assertTrue(w.states["right"]["menu"])
        self.assertTrue(w.states["greyed"]["menu"])  # no selection: Copy does nothing
        self.assertEqual((w.states["split"]["menu"], len(w.states["split"]["splits"])), (False, 1))
        self.assertTrue(w.states["add"]["menu"])
        self.assertEqual(len(w.states["down"]["groups"][0]["ids"]), 3)
        self.assertEqual(len(w.states["tab"]["groups"]), 2)
        # The keyboard is back in the pane once a menu is gone.
        self.assertTrue(views(w.states["tab"])[w.states["tab"]["current"]]["focus"])

    def test_the_menus_paste(self):
        # The harness refuses a TypeError in the log: a view whose paste() is not a function.
        w = Window(self, SSH, ["tab:s-one", WAIT, "menu", "state:open", "choose:paste", "wait:500", "state:end"])
        self.assertIn("Paste", w.states["open"]["items"])
        self.assertFalse(w.states["end"]["menu"])

    def test_the_menus_close_takes_the_pane_then_the_tab(self):
        w = Window(self, SSH, ["tab:s-one", "split:right", WAIT, "menu", "state:split", "choose:close", "state:one",
                               "menu", "state:tab", "choose:close", "state:none"])
        self.assertEqual(w.states["split"]["items"][-1], "Close pane")
        self.assertEqual((w.states["one"]["tabs"], w.states["one"]["splits"], w.states["one"]["current"]),
                         (["s-one"], [], "s-one"))
        self.assertEqual(w.states["tab"]["items"][-1], "Close tab")
        self.assertEqual((w.states["none"]["tabs"], w.states["none"]["current"]), ([], "home"))
        self.assertEqual([c for c in w.calls if c.startswith("stop")], ["stop s-new-1 --wait", "stop s-one --wait"])


if __name__ == "__main__":
    unittest.main()
