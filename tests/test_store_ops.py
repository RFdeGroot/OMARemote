"""The store edits of omaremote-session (`store <op>`, bin/omaremote-session) against ui/Store.qml.

Parity: the same steps through Store.qml (run headless in Quickshell, as tests/test_store.py does) and
through the backend leave the same connections.json. The time and the random part of an id are made
equal on both sides (Date.now and Math.random replaced in the QML run, now_ms and store_random in the
backend), so the files are compared as they are, not normalised: ids, `modified` and `deleted` stamps
included. Only JSON is compared, not bytes: key order inside an object and the white space are not
part of the format.

Then what Store.qml cannot do: two processes at once, unknown keys, a file that does not read,
a symlinked lock, the bounds on what arrives on stdin."""
import concurrent.futures
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
UI = os.path.join(HERE, "..", "ui")
BIN = os.path.join(HERE, "..", "bin", "omaremote-session")
QS = shutil.which("qs")
_loader = importlib.machinery.SourceFileLoader("session_store_ops", BIN)
_spec = importlib.util.spec_from_loader("session_store_ops", _loader)
session = importlib.util.module_from_spec(_spec)
_loader.exec_module(session)

T0 = 1_800_000_000_000  # the fake "now" of the first step (ms)
DAY = 24 * 3600 * 1000
STEP_MS = 300           # how long the QML run gives each step to write

# The QML run: starts when the Store has read its file, runs the steps one per tick (so each write
# has landed, and the Store's own read of it has settled, before the next), then prints what Store
# holds. A step is [function, arguments, now]; an argument "@N" is what step N returned.
SHELL = """import Quickshell
import QtQuick
import "store"
ShellRoot {
    property var steps: JSON.parse(Quickshell.env("STEPS"))
    property int step: 0
    property int waited: 0
    property var results: []
    function subst(v) {
        if (typeof v === "string" && v.charAt(0) === "@")
            return results[Number(v.substring(1))]
        if (Array.isArray(v))
            return v.map(subst)
        if (v && typeof v === "object") {
            var o = {}
            for (var k in v)
                o[k] = subst(v[k])
            return o
        }
        return v
    }
    Timer {
        interval: %(step)d; running: true; repeat: true
        onTriggered: {
            waited += %(step)d
            if (!Store.loaded && waited < 8000)
                return
            if (step < steps.length) {
                var s = steps[step]
                Store.clock = s[2]
                var r = Store[s[0]].apply(Store, subst(s[1]))
                results.push(r === undefined ? null : r)
                console.log("RES " + step + " " + JSON.stringify(r === undefined ? null : r))
                step++
                return
            }
            stop()
            console.log("VIEW " + JSON.stringify({ loaded: Store.loaded, broken: Store.broken,
                connections: Store.connections, trash: Store.trashedConnections, quick: Store.quickConnections }))
            done.start()
        }
    }
    Timer { id: done; interval: 800; onTriggered: Qt.quit() }
}
""" % {"step": STEP_MS}


def run_js(initial, steps, stamps=None):
    """The steps through ui/Store.qml: (the file it wrote, what each step returned, the view)."""
    with tempfile.TemporaryDirectory() as d:
        shell = os.path.join(d, "shell")
        os.makedirs(os.path.join(shell, "store"))
        with open(os.path.join(UI, "Store.qml")) as f:
            text = f.read()
        # Date.now and Math.random cannot be replaced from outside (Quickshell's engine refuses), so
        # the two calls go through a clock and a counter the run sets: the only change to the file.
        self_check = (text.count("Date.now()"), text.count("Math.random()"))
        assert self_check[0] >= 1 and self_check[1] == 1, self_check
        text = text.replace("Date.now()", "root.clock").replace("Math.random()", "root.random()")
        text = text.replace("    id: root\n", "    id: root\n    property real clock: 0\n    property int counter: 0\n"
                            "    function random() { counter++; return (counter + 0.5) / 1e6 }\n", 1)
        with open(os.path.join(shell, "store", "Store.qml"), "w") as f:
            f.write(text)
        shutil.copytree(os.path.join(UI, "js"), os.path.join(shell, "store", "js"))
        with open(os.path.join(shell, "store", "qmldir"), "w") as f:
            f.write("singleton Store 1.0 Store.qml\n")
        with open(os.path.join(shell, "shell.qml"), "w") as f:
            f.write(SHELL)
        cfg = os.path.join(d, "config", "omaremote")
        os.makedirs(cfg)
        path = os.path.join(cfg, "connections.json")
        with open(path, "w") as f:
            json.dump(initial, f)
        if stamps is not None:
            with open(os.path.join(cfg, "last-connected.json"), "w") as f:
                json.dump(stamps, f)
        env = dict(os.environ, XDG_CONFIG_HOME=os.path.join(d, "config"), QT_QPA_PLATFORM="offscreen",
                   QT_FORCE_STDERR_LOGGING="1", XDG_RUNTIME_DIR=d, OMAREMOTE_BIN=BIN,
                   STEPS=json.dumps([[s[0], s[1], s[2]] for s in steps]))
        proc = subprocess.run([QS, "-p", shell], env=env, capture_output=True, text=True, timeout=120)
        lines = (proc.stdout + proc.stderr).splitlines()
        results = {}
        view = None
        for line in lines:
            if "RES " in line:
                n, text = line.split("RES ", 1)[1].split(" ", 1)
                results[int(n)] = json.loads(text)
            elif "VIEW " in line:
                view = json.loads(line.split("VIEW ", 1)[1])
        if view is None:
            raise AssertionError("no answer from Quickshell:\n" + proc.stderr[-2000:])
        with open(path) as f:
            return json.load(f), [results.get(i) for i in range(len(steps))], view


# Store.qml's function -> (the op, its arguments from the function's, how the answer reads like its return value)
def _ids(rows):
    return [r["id"] for r in rows]


OPS = {
    "upsert": ("upsert", lambda c: {"connection": c}, lambda a: a.get("id", "")),
    "duplicate": ("duplicate", lambda i: {"id": i}, lambda a: a.get("id", "")),
    "trashConnections": ("trash", lambda ids, origin=None: dict({"ids": ids}, **({"from": origin} if origin else {})),
                         lambda a: a["dropped"]),
    "restore": ("restore", lambda i: {"id": i}, lambda a: None),
    "purge": ("purge", lambda i: {"id": i}, lambda a: None),
    "purgeOld": ("purge-old", lambda: {}, lambda a: a["purged"]),
    "touch": ("touch", lambda ids: {"ids": ids}, lambda a: None),
    "touchGroups": ("touch-groups", lambda names: {"names": names}, lambda a: None),
    "toggleFavourite": ("toggle-favourite", lambda i: {"id": i}, lambda a: None),
    "setNotThisComputer": ("set-not-this-computer", lambda i, on: {"id": i, "on": on}, lambda a: None),
    "upsertCredential": ("upsert-credential", lambda c: {"credential": c}, lambda a: a["id"]),
    "removeCredential": ("remove-credential", lambda i: {"id": i}, lambda a: None),
    "setGroup": ("set-group", lambda name, cred, settings, apply: {"name": name, "credential": cred,
                                                                    "settings": settings, "applyToMembers": apply},
                 lambda a: None),
    "createGroup": ("create-group", lambda n: {"name": n}, lambda a: None),
    "renameGroup": ("rename-group", lambda a, b: {"from": a, "to": b}, lambda a: None),
    "deleteGroup": ("delete-group", lambda n: {"name": n}, lambda a: a["count"]),
    "moveToGroup": ("move-to-group", lambda ids, n: {"ids": ids, "name": n}, lambda a: _ids(a["moved"])),
    "quickConnect": ("quick-connect", lambda spec: {"spec": spec}, lambda a: a["id"]),
    "saveQuick": ("save-quick", lambda i, c=None: dict({"id": i}, **({"connection": c} if c else {})),
                  lambda a: a.get("id", "")),
    "forgetQuick": ("forget-quick", lambda i: {"id": i}, lambda a: None),
    "setUi": ("set-ui", lambda k, v: {"key": k, "value": v}, lambda a: None),
}


def _subst(v, results):
    if isinstance(v, str) and v.startswith("@"):
        return results[int(v[1:])]
    if isinstance(v, list):
        return [_subst(x, results) for x in v]
    if isinstance(v, dict):
        return {k: _subst(x, results) for k, x in v.items()}
    return v


def run_py(initial, steps, stamps=None):
    """The same steps through store_op: (the file, what each step returned, the answers, the view)."""
    with tempfile.TemporaryDirectory() as d:
        cfg = os.path.join(d, "omaremote")
        os.makedirs(cfg)
        path = os.path.join(cfg, "connections.json")
        with open(path, "w") as f:
            json.dump(initial, f)
        clock = [0]
        counter = [0]

        def rand():
            counter[0] += 1
            return counter[0]
        results, answers = [], []
        with mock.patch.object(session, "now_ms", lambda: clock[0]), mock.patch.object(session, "store_random", rand):
            for name, args, now in steps:
                clock[0] = now
                op, convert, ret = OPS[name]
                answer = session.store_op(op, convert(*_subst(args, results)), path)
                answers.append(answer)
                # Where Store.qml finds nothing to do it returns "" (or nothing); the backend answers ok: false.
                results.append(ret(answer) if answer["ok"] else ("" if name in ("duplicate", "saveQuick") else None))
        with open(path) as f:
            final = json.load(f)
        view = session.store_resolved(session.read_store("connections", path)["data"], stamps or {})
        return final, results, answers, view


def full(**kw):
    """A connection as the editor holds it (Store.withDefaults)."""
    return dict(session.STORE_VIEW_DEFAULTS, **kw)


def start_file():
    """What the steps start from: every list filled, every kind of entry there once, and a key
    nobody here knows at every level."""
    return {
        "version": 3,
        "ui": {"pinned": True, "sync": {"folder": "/sync", "future": 1}, "other": {"a": [1, 2]}},
        "credentials": [{"id": "k1", "username": "svc", "domain": "ACME", "savePassword": True, "kx": 1},
                        {"id": "k3", "username": "adm", "domain": "", "savePassword": False}],
        "groups": {"Office": {"credential": "k1", "settings": {"display": "fixed", "width": 1280, "zz": 1},
                              "modified": 5, "gx": "kept"},
                   "Lab": {"credential": "", "settings": {}, "modified": 6}},
        "connections": [
            {"id": "c1", "name": "Office DC", "host": "dc01.acme.lan", "group": "Office", "credential": "inherit",
             "modified": 10},
            {"id": "c2", "name": "Build box", "host": "sh01.acme.lan", "protocol": "ssh", "port": 2222, "modified": 11},
            {"id": "c3", "name": "Console", "host": "vnc01.acme.lan", "protocol": "vnc", "favourite": True,
             "modified": 12},
            {"id": "c4", "name": "Gliff one", "host": "[GL01.acme.lan]", "protocol": "gliff", "port": "2200",
             "modified": 13},
            {"id": "c5", "name": "Own login", "host": "rd05.acme.lan", "username": "bob", "domain": "ACME",
             "savePassword": True, "gatewaySavePassword": True, "aliases": ["x9"], "future": {"deep": [1]},
             "lastConnected": 50, "modified": 14},
            {"id": "c6", "name": "Lab PC", "host": "lab06.acme.lan", "group": "Lab", "width": 800, "modified": 15},
            {"id": "c7", "host": "rd07.acme.lan", "group": "Office", "credential": "k1", "modified": 16},
        ],
        "trash": [
            {"connection": {"id": "t1", "name": "Old", "host": "old.acme.lan"}, "deleted": T0 - 40 * DAY, "from": "local"},
            {"connection": {"id": "t2", "name": "Recent", "host": "rec.acme.lan", "group": "Office"},
             "deleted": T0 - 2 * DAY, "from": "laptop"},
        ],
        "deleted": {"t1": T0 - 40 * DAY, "t2": T0 - 2 * DAY, "t9": T0 - 35 * DAY},
        "deletedGroups": {"Gone": 5},
        "quick": [{"id": "q1", "protocol": "rdp", "name": "qq.acme.lan", "host": "qq.acme.lan", "port": 3389,
                   "username": "", "domain": "", "credential": "custom", "group": "", "used": 1700000000000}],
    }


def scenario():
    """Every op of Store.qml, with the cases that differ: new and existing, found and not, empty."""
    steps = []

    def add(name, *args):
        steps.append((name, list(args), T0 + 1000 * (len(steps) + 1)))
        return "@%d" % (len(steps) - 1)
    # upsert: new (an id is made), existing with resolved-only keys and a set's user name that goes,
    # one that sets what its group sets (dropped), the unknown key still in what the editor holds.
    add("upsert", full(id="", name="Fresh", host="n1.acme.lan", group="Office", credential="inherit"))
    add("upsert", full(id="c1", name="Office DC 2", host="dc01.acme.lan", group="Office", credential="inherit",
                       display="fixed", username="ignored", credentialSource="group", secretKind="credential",
                       secretId="k1", modified=10))
    add("upsert", full(id="c5", name="Own login", host="rd05.acme.lan", username="bob", domain="ACME",
                       savePassword=True, gatewaySavePassword=True, aliases=["x9"], future={"deep": [1]},
                       lastConnected=50, port=3390))
    add("upsert", full(id="", name="Plain", host="p1.acme.lan", protocol="vnc", port=""))
    add("duplicate", "c5")
    add("duplicate", "c1")
    add("duplicate", "nope")
    add("toggleFavourite", "c3")
    add("toggleFavourite", "c3")
    add("toggleFavourite", "c1")
    add("toggleFavourite", "nope")
    add("setNotThisComputer", "c4", True)
    add("setNotThisComputer", "c2", True)
    add("setNotThisComputer", "c4", False)
    add("setNotThisComputer", "c4", True)
    add("touch", ["c1", "t2", "nope"])
    add("touchGroups", ["Office", "nope"])
    add("touchGroups", [])
    add("trashConnections", ["c2", "c6"])
    add("trashConnections", ["c3", "c7"], "laptop")
    add("trashConnections", [])
    add("restore", "c2")
    add("restore", "nope")
    add("restore", "t1")
    add("purge", "t2")
    add("purge", "nope")
    add("purgeOld")
    add("purgeOld")
    add("upsertCredential", {"username": "u2", "domain": "ACME", "savePassword": True})
    add("upsertCredential", {"id": "k1", "username": "svc2", "savePassword": False})
    add("upsertCredential", {"id": "k4", "username": "x"})
    add("setGroup", "Office", "k3", {"display": "fit", "openIn": "window"}, True)
    add("setGroup", "NewG", "", {}, False)
    add("setGroup", "Lab", "k1", {"width": 800, "scale": "150"}, False)
    add("setGroup", "NoMembers", "", {"width": 1000}, True)
    add("createGroup", "Empty")
    add("createGroup", "Empty")
    add("createGroup", "Lab")
    add("moveToGroup", ["c1", "c4", "c5", "c2"], "Empty")
    add("moveToGroup", ["c1"], "Empty")
    add("moveToGroup", ["c5", "c6"], "")
    add("moveToGroup", ["c1", "c7"], "Office")
    add("moveToGroup", ["nope"], "Lab")
    add("renameGroup", "Empty", "Renamed")
    add("renameGroup", "same", "same")
    add("renameGroup", "Ghost", "Spirit")
    add("deleteGroup", "Office")
    add("deleteGroup", "nonexistent")
    add("removeCredential", "k1")
    add("removeCredential", "nope")
    # quick connections: new, the same server again (any case: found, moved first), another
    # user, ssh with a key, the card's credential; then more than ten.
    q1 = add("quickConnect", {"protocol": "rdp", "host": "Q1.acme.lan", "port": 3389, "username": "bob",
                              "domain": "ACME", "credential": "custom"})
    add("quickConnect", {"protocol": "rdp", "host": "q1.ACME.lan", "port": 3389, "username": "bob", "credential": "k3"})
    add("quickConnect", {"protocol": "rdp", "host": "q1.acme.lan", "port": 3389, "username": "amy"})
    q4 = add("quickConnect", {"protocol": "ssh", "host": "s1.acme.lan", "port": 22, "sshKey": "~/.ssh/id_x"})
    for i in range(10):
        add("quickConnect", {"protocol": "vnc", "host": "v%d.acme.lan" % i, "port": 5900})
    add("quickConnect", {"protocol": "rdp", "host": "qq.acme.lan", "port": 3389})
    add("forgetQuick", "nope")
    add("saveQuick", q4)
    add("saveQuick", "q1", full(name="Saved q1", host="qq.acme.lan", port=3389, id="q1", used=5, quick=True))
    add("saveQuick", "nope")
    add("setUi", "pinned", False)
    add("setUi", "newKey", {"a": {"b": [1, "x", None]}})
    add("setUi", "sync", {"folder": "/other"})
    add("forgetQuick", q1)
    return steps


def same_json(test, a, b, msg=None):
    test.assertEqual(json.dumps(a, sort_keys=True, indent=1), json.dumps(b, sort_keys=True, indent=1), msg)


@unittest.skipUnless(QS, "needs quickshell (qs)")
class ParityWithStoreQml(unittest.TestCase):
    def test_every_op_leaves_the_file_store_qml_leaves(self):
        steps = scenario()
        initial = start_file()
        js_file, js_results, js_view = run_js(initial, steps)
        py_file, py_results, answers, py_view = run_py(initial, steps)
        # What they returned, step by step (a quirk shows by its step, not by a diff of the end).
        for i, step in enumerate(steps):
            if step[0] == "moveToGroup":
                js_results[i] = _ids(js_results[i])  # Store.qml returns the connections, the backend a summary
            self.assertEqual(js_results[i], py_results[i], "step %d: %s %s -> %s" % (i, step[0], step[1], answers[i]))
        same_json(self, js_file, py_file)
        self.assertTrue(len(py_file["connections"]) > 5)

    def test_the_view_is_what_store_qml_shows(self):
        # connections, the trash and the quick ones resolved: every way to sign in, ports, inheritance
        # from the group, last-connected stamps (the file's own and the supervisor's), junk kept out.
        initial = start_file()
        initial["connections"] += [
            {"id": "r1", "host": "a.acme.lan", "credential": "k3", "port": 0},
            {"id": "r2", "host": "b.acme.lan", "credential": "gone", "protocol": "vnc"},
            {"id": "r3", "host": "c.acme.lan", "credential": "inherit"},
            {"id": "r4", "host": "d.acme.lan", "group": "Lab", "credential": "inherit", "lastConnected": "70"},
            {"id": "r5", "host": "e.acme.lan", "protocol": "gliff", "port": "2201", "scale": 150, "group": "Office"},
            {"id": "r6", "host": "f.acme.lan", "lastConnected": 90},
            {"host": "no-id.acme.lan"},
        ]
        initial["groups"]["Lab"]["credential"] = "k3"
        stamps = {"c1": 200, "r6": 40, "r4": 10, "x": 5}
        js_file, _, js_view = run_js(initial, [], stamps)
        py_file, _, _, py_view = run_py(initial, [], stamps)
        for key in ("connections", "trash", "quick"):
            same_json(self, js_view[key], py_view[key], key)
        self.assertEqual(len(py_view["connections"]), len(initial["connections"]) - 1)
        self.assertEqual(py_view["quick"][0]["lastConnected"], 1700000000)
        # and the way a front end asks for it
        with tempfile.TemporaryDirectory() as d:
            path, last = os.path.join(d, "connections.json"), os.path.join(d, "last-connected.json")
            with open(path, "w") as f:
                json.dump(initial, f)
            with open(last, "w") as f:
                json.dump(stamps, f)
            answer = session.read_store("resolved", path, last)
            self.assertEqual(answer["data"], session.read_store("connections", path)["data"])
            same_json(self, answer["connections"], js_view["connections"])
            same_json(self, answer["trash"], js_view["trash"])
            same_json(self, answer["quick"], js_view["quick"])


# ---------------------------------------------------------------- what Store.qml cannot do

def env_for(d):
    return dict(os.environ, XDG_CONFIG_HOME=os.path.join(d, "config"), XDG_RUNTIME_DIR=os.path.join(d, "run"),
                XDG_CACHE_HOME=os.path.join(d, "cache"), HOME=d)


def cli(d, op, args, raw=None):
    """`omaremote-session store <op>` with the arguments on stdin: (exit code, the answer)."""
    done = subprocess.run([BIN, "store", op], input=raw if raw is not None else json.dumps(args).encode(),
                          capture_output=True, env=env_for(d), timeout=60)
    text = done.stdout.decode()
    return done.returncode, json.loads(text) if text.strip() else None


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        os.makedirs(os.path.join(self.dir, "run"), mode=0o700)
        self.cfg = os.path.join(self.dir, "config", "omaremote")
        os.makedirs(self.cfg, mode=0o700)
        self.path = os.path.join(self.cfg, "connections.json")

    def put(self, data=None, text=None):
        with open(self.path, "w") as f:
            f.write(text if text is not None else json.dumps(data))

    def get(self):
        with open(self.path) as f:
            return json.load(f)

    def raw(self):
        with open(self.path, "rb") as f:
            return f.read()

    def op(self, op, args):
        return session.store_op(op, args, self.path)

    def ok(self, op, args):
        answer = self.op(op, args)
        self.assertTrue(answer["ok"], answer)
        return answer

    def refused(self, op, args, containing=None):
        before = self.raw() if os.path.isfile(self.path) else None
        answer = self.op(op, args)
        self.assertFalse(answer["ok"], answer)
        self.assertTrue(answer["error"])
        if containing:
            self.assertIn(containing, answer["error"])
        self.assertEqual(self.raw() if os.path.isfile(self.path) else None, before, "refused, and yet written")
        return answer


class Concurrent(Case):
    def test_two_processes_at_once_lose_nothing(self):
        def worker(tag):
            for i in range(50):
                code, answer = cli(self.dir, "upsert", {"connection": {"id": "", "name": "%s-%d" % (tag, i),
                                                                       "host": "h%d.acme.lan" % i}})
                if code != 0 or not answer["ok"]:
                    return (code, answer)
            return None
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            failed = [r for r in pool.map(worker, ("a", "b")) if r]
        self.assertEqual(failed, [])
        names = sorted(c["name"] for c in self.get()["connections"])
        self.assertEqual(names, sorted("%s-%d" % (t, i) for t in "ab" for i in range(50)))
        self.assertEqual(len({c["id"] for c in self.get()["connections"]}), 100)

    def test_a_lock_that_is_never_let_go_is_not_waited_for_for_ever(self):
        self.put(start_file())
        before = self.raw()
        with session.store_locked(self.path), mock.patch.object(session, "STORE_LOCK_WAIT", 0.2):
            answer = session.store_op("set-ui", {"key": "k", "value": 1}, self.path)
        self.assertFalse(answer["ok"])
        self.assertIn("another edit", answer["error"])
        self.assertEqual(self.raw(), before)
        self.ok("set-ui", {"key": "k", "value": 1})  # let go: the next one goes through


class Kept(Case):
    MARKERS = ("unk_top", "unk_ui", "unk_cred", "unk_group", "unk_set", "unk_conn", "unk_tconn", "unk_entry",
               "unk_quick", "unk_conn2")

    def seed(self):
        data = start_file()
        data["unk_top"] = {"a": 1}
        data["ui"]["unk_ui"] = 1
        data["credentials"][0]["unk_cred"] = 1
        data["groups"]["Lab"]["unk_group"] = 1
        data["groups"]["Lab"]["settings"]["unk_set"] = 1
        data["connections"][0]["unk_conn"] = 1
        data["connections"][1]["unk_conn2"] = 1
        data["trash"][1]["unk_entry"] = 1
        data["trash"][1]["connection"]["unk_tconn"] = 1
        data["quick"][0]["unk_quick"] = 1
        self.put(data)

    def found(self):
        seen = {}

        def walk(v):
            if isinstance(v, dict):
                for k, x in v.items():
                    if k in self.MARKERS:
                        seen[k] = seen.get(k, 0) + 1
                    walk(x)
            elif isinstance(v, list):
                for x in v:
                    walk(x)
        walk(self.get())
        return seen

    CASES = [
        ("upsert", {"connection": full(id="c1", name="Renamed", host="dc01.acme.lan", group="Office", credential="inherit")}, ()),
        ("upsert", {"connection": full(id="", name="Another", host="n.acme.lan")}, ()),
        ("duplicate", {"id": "c1"}, ()),
        ("trash", {"ids": ["c1", "c2"]}, ()),
        ("restore", {"id": "t2"}, ("unk_entry",)),
        ("purge", {"id": "nope"}, ()),
        ("purge-old", {}, ()),
        ("touch", {"ids": ["c1", "t2"]}, ()),
        ("touch-groups", {"names": ["Lab"]}, ()),
        ("toggle-favourite", {"id": "c1"}, ()),
        ("set-not-this-computer", {"id": "c1", "on": True}, ()),
        ("upsert-credential", {"credential": {"id": "k1", "username": "new"}}, ()),
        ("remove-credential", {"id": "k3"}, ()),
        ("set-group", {"name": "Lab", "settings": {"width": 100}}, ()),
        ("set-group", {"name": "Lab", "settings": {"width": 100}, "applyToMembers": True}, ()),
        ("create-group", {"name": "Fresh"}, ()),
        ("rename-group", {"from": "Lab", "to": "Lab2"}, ()),
        ("delete-group", {"name": "Nothing"}, ()),
        ("move-to-group", {"ids": ["c1", "c2"], "name": "Lab"}, ()),
        ("quick-connect", {"spec": {"protocol": "rdp", "host": "QQ.acme.lan", "port": 3389}}, ()),
        ("quick-connect", {"spec": {"protocol": "ssh", "host": "new.acme.lan", "port": 22}}, ()),
        ("save-quick", {"id": "q1"}, ()),
        ("forget-quick", {"id": "nope"}, ()),
        ("set-ui", {"key": "pinned", "value": False}, ()),
    ]

    def test_every_op_keeps_every_key_it_does_not_know(self):
        covered = set()
        for op, args, lost in self.CASES:
            with self.subTest(op=op, args=args):
                self.seed()
                before = self.found()
                self.assertEqual(set(before), set(self.MARKERS))
                self.ok(op, args)
                after = self.found()
                for key, n in before.items():
                    if key not in lost:
                        self.assertGreaterEqual(after.get(key, 0), n, "%s lost by %s" % (key, op))
                self.assertEqual(self.get()["unk_top"], {"a": 1})
            covered.add(op)
        self.assertEqual(covered, set(session.STORE_OPS))

    def test_a_group_keeps_the_settings_this_build_does_not_know(self):
        self.seed()
        self.ok("set-group", {"name": "Lab", "settings": {"width": 100}})
        self.assertEqual(self.get()["groups"]["Lab"]["settings"], {"width": 100, "unk_set": 1})


class Unreadable(Case):
    def test_a_file_that_does_not_read_is_never_written(self):
        bad = {
            "a trailing comma": ('{"connections": [{"id": "c1", "host": "a.lan"},]}', True),
            "not an object": ("5", True),
            "connections not a list": ('{"connections": {}}', True),
            "too many connections": (json.dumps({"connections": [{"id": "c%d" % i, "host": "a"} for i in range(2001)]}), True),
            "too deep": ("[" * 100 + "]" * 100, True),
        }
        for what, (text, copied) in bad.items():
            for op, args in (("set-ui", {"key": "k", "value": 1}), ("create-group", {"name": "G"}),
                             ("upsert", {"connection": full(id="", host="x.lan")}), ("purge-old", {})):
                with self.subTest(what=what, op=op):
                    self.put(text=text)
                    self.refused(op, args, "not read")
            self.assertEqual(self.raw().decode(), text)
            if copied:
                with open(self.path + ".broken") as f:  # the copy `read` makes, as the window's reads do
                    self.assertEqual(f.read(), text)
            os.path.exists(self.path + ".broken") and os.unlink(self.path + ".broken")

    def test_a_newer_file_is_left_as_it_is(self):
        text = json.dumps({"version": 4, "connections": [], "future": 1})
        self.put(text=text)
        self.refused("set-ui", {"key": "k", "value": 1}, "newer")

    def test_a_folder_or_a_fifo_where_the_file_belongs_is_not_waited_for(self):
        os.mkdir(self.path)
        self.assertFalse(self.op("set-ui", {"key": "k", "value": 1})["ok"])
        self.assertTrue(os.path.isdir(self.path))
        os.rmdir(self.path)
        os.mkfifo(self.path)
        self.assertFalse(self.op("set-ui", {"key": "k", "value": 1})["ok"])
        self.assertTrue(stat.S_ISFIFO(os.stat(self.path).st_mode))

    def test_no_file_is_a_fresh_start_written_for_the_user_alone(self):
        shutil.rmtree(os.path.join(self.dir, "config"))
        old = os.umask(0o022)
        try:
            self.ok("create-group", {"name": "G"})
        finally:
            os.umask(old)
        data = self.get()
        self.assertEqual(data["version"], 3)
        self.assertIn("G", data["groups"])
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(self.cfg).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(self.path + ".lock").st_mode), 0o600)

    def test_a_file_with_looser_modes_is_made_private(self):
        self.put(start_file())
        os.chmod(self.path, 0o644)
        self.ok("set-ui", {"key": "k", "value": 1})
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)

    def test_no_temporary_file_is_left(self):
        self.put(start_file())
        self.ok("set-ui", {"key": "k", "value": 1})
        self.assertEqual(sorted(os.listdir(self.cfg)), ["connections.json", "connections.json.lock"])


class Links(Case):
    def test_a_symlinked_lock_file_is_refused(self):
        self.put(start_file())
        elsewhere = os.path.join(self.dir, "elsewhere")
        with open(elsewhere, "w") as f:
            f.write("mine")
        os.symlink(elsewhere, self.path + ".lock")
        self.refused("set-ui", {"key": "k", "value": 1}, "symlink")
        with open(elsewhere) as f:
            self.assertEqual(f.read(), "mine")

    def test_a_fifo_as_lock_file_is_refused_not_waited_for(self):
        self.put(start_file())
        os.mkfifo(self.path + ".lock")
        self.refused("set-ui", {"key": "k", "value": 1}, "lock file")

    def test_a_symlinked_connections_file_is_written_through_and_stays_a_link(self):
        # a dotfile manager's link: its target changes, the link stays (as write_user_file does)
        target = os.path.join(self.dir, "dotfiles", "connections.json")
        os.makedirs(os.path.dirname(target))
        with open(target, "w") as f:
            json.dump(start_file(), f)
        os.chmod(target, 0o640)
        os.symlink(target, self.path)
        self.ok("set-ui", {"key": "k", "value": 7})
        self.assertTrue(os.path.islink(self.path))
        self.assertEqual(os.readlink(self.path), target)
        with open(target) as f:
            self.assertEqual(json.load(f)["ui"]["k"], 7)
        self.assertEqual(stat.S_IMODE(os.stat(target).st_mode), 0o640)
        self.assertEqual(sorted(os.listdir(os.path.dirname(target))), ["connections.json"])

    def test_a_link_to_nothing_readable_is_left_alone(self):
        os.symlink("/dev/zero", self.path)
        self.assertFalse(self.op("set-ui", {"key": "k", "value": 1})["ok"])
        self.assertTrue(os.path.islink(self.path))

    def test_a_planted_temporary_name_is_not_written_through(self):
        # the temporary file has a random name (O_EXCL): a link planted at a fixed one changes nothing
        self.put(start_file())
        victim = os.path.join(self.dir, "victim")
        for name in ("connections.json.tmp", ".connections.json.tmp"):
            os.symlink(victim, os.path.join(self.cfg, name))
        self.ok("set-ui", {"key": "k", "value": 1})
        self.assertFalse(os.path.exists(victim))


class Bounds(Case):
    def setUp(self):
        super().setUp()
        self.put(start_file())

    def test_stdin_over_the_bound_is_refused(self):
        before = self.raw()
        code, answer = cli(self.dir, "set-ui", None, raw=b'{"key": "k", "value": "' + b"x" * (1 << 20) + b'"}')
        self.assertEqual(code, 1)
        self.assertFalse(answer["ok"])
        self.assertIn("larger", answer["error"])
        code, answer = cli(self.dir, "set-ui", None, raw=b'{"key": "k", "value": "' + b"x" * (1 << 19) + b'"}')
        self.assertEqual((code, answer), (0, {"ok": True}))
        self.assertNotEqual(self.raw(), before)

    def test_stdin_that_is_not_an_object_is_refused(self):
        before = self.raw()
        for raw in (b"", b"[]", b"5", b"null", b'{"key": ', b"\xff\xfe", b"[" * 200):
            with self.subTest(raw=raw[:10]):
                code, answer = cli(self.dir, "set-ui", None, raw=raw)
                self.assertEqual(code, 1)
                self.assertFalse(answer["ok"])
        self.assertEqual(self.raw(), before)

    def test_an_op_that_is_not_one_is_refused(self):
        for op in ("nope", "UPSERT", "../x", ""):
            self.refused(op, {}, "not a store op")
        self.assertEqual(cli(self.dir, "nope", {})[0], 1)

    def test_names_on_the_command_line_are_not_arguments(self):
        # the arguments come on stdin only: an extra word on the command line is not an op
        done = subprocess.run([BIN, "store", "set-ui", "Secret Office PC"], input=b"{}", capture_output=True,
                              env=env_for(self.dir))
        self.assertEqual(done.returncode, 2)

    def test_wrong_types_and_missing_arguments(self):
        c = full(id="", host="x.lan")
        cases = [
            ("upsert", {}), ("upsert", {"connection": []}), ("upsert", {"connection": "x"}),
            ("upsert", {"connection": dict(c, host=5)}), ("upsert", {"connection": dict(c, port=[1])}),
            ("upsert", {"connection": dict(c, port=70000)}), ("upsert", {"connection": dict(c, savePassword="yes")}),
            ("upsert", {"connection": dict(c, aliases="a")}), ("upsert", {"connection": dict(c, modified="x")}),
            ("upsert", {"connection": dict(c, id=5)}), ("upsert", {"connection": dict(c, id="-x")}),
            ("upsert", {"connection": dict(c, id="a b")}), ("upsert", {"connection": dict(c, credential=5)}),
            ("upsert", {"connection": c, "extra": 1}), ("upsert", {"connection": c, "id": "c1"}),
            ("duplicate", {"id": 5}), ("duplicate", {"id": "-x"}), ("duplicate", {"id": "x" * 65}), ("duplicate", {}),
            ("trash", {"ids": "c1"}), ("trash", {"ids": [5]}), ("trash", {"ids": ["c1"], "from": 5}),
            ("trash", {"ids": ["c1"], "from": "x" * 257}),
            ("restore", {"id": ""}), ("purge", {"id": None}), ("purge-old", {"x": 1}),
            ("touch", {"ids": "c1"}), ("touch-groups", {"names": "Lab"}), ("touch-groups", {"names": [5]}),
            ("toggle-favourite", {"id": ["c1"]}),
            ("set-not-this-computer", {"id": "c1"}), ("set-not-this-computer", {"id": "c1", "on": "yes"}),
            ("upsert-credential", {"credential": "k"}), ("upsert-credential", {"credential": {"username": 5}}),
            ("upsert-credential", {"credential": {"id": "bad id"}}), ("upsert-credential", {"credential": {"zz": 1}}),
            ("upsert-credential", {"credential": {"username": "u" * 1025}}),
            ("upsert-credential", {"credential": {"domain": "d" * 513}}),
            ("remove-credential", {"id": 1}),
            ("set-group", {"name": ""}), ("set-group", {"name": 5}), ("set-group", {"name": "G", "settings": []}),
            ("set-group", {"name": "G", "settings": {"host": "x"}}), ("set-group", {"name": "G", "settings": {"width": []}}),
            ("set-group", {"name": "G", "settings": {"extraArgs": "x" * 4097}}),
            ("set-group", {"name": "G", "credential": "bad id"}), ("set-group", {"name": "G", "applyToMembers": 1}),
            ("create-group", {"name": ""}), ("create-group", {"name": "g" * 257}), ("create-group", {}),
            ("rename-group", {"from": "a"}), ("rename-group", {"from": "a", "to": ""}),
            ("delete-group", {"name": ""}), ("delete-group", {"name": None}),
            ("move-to-group", {"ids": ["c1"]}), ("move-to-group", {"ids": ["c1"], "name": 5}),
            ("move-to-group", {"ids": ["c1"], "name": "g" * 257}),
            ("quick-connect", {"spec": {}}), ("quick-connect", {"spec": {"protocol": "rdp", "host": "h", "port": "3389"}}),
            ("quick-connect", {"spec": {"protocol": "rdp", "host": "h", "port": True}}),
            ("quick-connect", {"spec": {"protocol": "rdp", "host": "h" * 254, "port": 1}}),
            ("quick-connect", {"spec": {"protocol": "rdp", "host": "h", "port": 0}}),
            ("quick-connect", {"spec": {"protocol": "rdp", "host": "h", "port": 1, "username": 5}}),
            ("quick-connect", {"spec": {"protocol": "rdp", "host": "h", "port": 1, "x": 1}}),
            ("quick-connect", {"spec": {"protocol": "rdp", "host": "", "port": 1}}),
            ("save-quick", {"id": "q1", "connection": 5}), ("save-quick", {"id": "q1", "connection": {"host": 5}}),
            ("forget-quick", {"id": 5}), ("set-ui", {"key": "", "value": 1}), ("set-ui", {"key": 5, "value": 1}),
            ("set-ui", {"key": "k"}), ("set-ui", {"value": 1}),
        ]
        for op, args in cases:
            with self.subTest(op=op, args=str(args)[:60]):
                self.refused(op, args)

    def test_too_long_fields(self):
        for key, limit in (("name", 256), ("host", 253), ("group", 256), ("username", 1024), ("domain", 512),
                           ("gateway", 253), ("extraArgs", 4096), ("sshKey", 4096), ("hotkey", 128), ("kdc", 2048)):
            with self.subTest(key=key):
                self.ok("upsert", {"connection": dict(full(id="long", host="x.lan"), **{key: "é" * limit})})
                self.refused("upsert", {"connection": dict(full(id="long", host="x.lan"), **{key: "é" * (limit + 1)})}, key)

    def test_too_many_ids_and_too_many_things(self):
        self.refused("trash", {"ids": ["c%d" % i for i in range(2001)]})
        self.refused("touch", {"ids": ["c%d" % i for i in range(2001)]})
        data = start_file()
        data["connections"] = [{"id": "c%d" % i, "host": "a"} for i in range(2000)]
        self.put(data)
        self.refused("upsert", {"connection": full(id="", host="x.lan")}, "at most 2000 connections")
        self.refused("duplicate", {"id": "c1"}, "2000")
        self.ok("upsert", {"connection": full(id="c5", host="y.lan")})  # one that is there is not one more
        data = start_file()
        data["connections"] = []
        data["groups"] = {"g%d" % i: {"credential": "", "settings": {}} for i in range(200)}
        self.put(data)
        self.refused("create-group", {"name": "one more"}, "200 groups")
        self.refused("upsert", {"connection": full(id="", host="x.lan", group="one more")}, "groups")
        self.ok("create-group", {"name": "g1"})
        data["credentials"] = [{"id": "k%d" % i} for i in range(200)]
        data["groups"] = {}
        self.put(data)
        self.refused("upsert-credential", {"credential": {"username": "x"}}, "200 credential")
        data["credentials"] = []
        data["quick"] = [{"id": "q%d" % i, "protocol": "rdp", "host": "h%d" % i, "port": 1} for i in range(50)]
        self.put(data)
        self.ok("quick-connect", {"spec": {"protocol": "rdp", "host": "n.lan", "port": 1}})
        self.assertEqual(len(self.get()["quick"]), 10)  # the newest ten

    def test_a_full_trash_makes_room_for_the_oldest(self):
        data = start_file()
        data["trash"] = [{"connection": {"id": "t%d" % i, "host": "a"}, "deleted": 1000 + i, "from": "local"}
                         for i in range(2000)]
        self.put(data)
        answer = self.ok("trash", {"ids": ["c1"]})
        self.assertEqual(answer["dropped"], ["t0"])
        self.assertEqual(len(self.get()["trash"]), 2000)

    def test_a_result_over_16_mib_is_refused(self):
        for i in range(17):
            answer = self.op("set-ui", {"key": "k%d" % i, "value": "x" * (1000 << 10)})
            if not answer["ok"]:
                self.assertIn("16 MiB", answer["error"])
                break
        else:
            self.fail("a file over 16 MiB was written")
        self.assertLessEqual(len(self.raw()), 16 << 20)

    def test_ids_the_backend_makes(self):
        ids = set()
        for i in range(30):
            ids.add(self.ok("upsert", {"connection": full(id="", host="x.lan")})["id"])
        self.assertEqual(len(ids), 30)
        for i in ids:
            self.assertRegex(i, r"^c-[0-9a-z]+$")
            self.assertTrue(session.ID_RE.match(i))
        q = self.ok("quick-connect", {"spec": {"protocol": "vnc", "host": "v.lan", "port": 5900}})["id"]
        self.assertRegex(q, r"^q-[0-9a-z]+$")
        k = self.ok("upsert-credential", {"credential": {"username": "u"}})["id"]
        self.assertRegex(k, r"^k-[0-9a-z]+$")

    def test_a_made_id_is_never_one_taken(self):
        taken = {"c-1"}
        with mock.patch.object(session, "store_random", iter([1, 1, 2]).__next__):
            made = session.store_new_id("c-", 1, taken | {"c-" + session._base36(1) + session._base36(1)})
        self.assertEqual(made, "c-" + session._base36(1) + session._base36(2))

    def test_the_stamp_is_the_time(self):
        import time
        before = int(time.time() * 1000)
        cid = self.ok("upsert", {"connection": full(id="", host="x.lan")})["id"]
        stamp = [c for c in self.get()["connections"] if c["id"] == cid][0]["modified"]
        self.assertTrue(before <= stamp <= int(time.time() * 1000))


class NothingPrivateInArgv(unittest.TestCase):
    """The ops start no program: a name, host or user name could only reach a command line there."""

    def test_an_edit_runs_no_subprocess(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "connections.json")
            calls = []
            boom = lambda *a, **k: calls.append(a) or self.fail("a process was started")
            with mock.patch.object(session.subprocess, "run", boom), mock.patch.object(session.subprocess, "Popen", boom), \
                    mock.patch.object(os, "system", boom):
                for op, args in (("upsert", {"connection": full(id="", name="Secret Office PC", host="pc.secret.lan",
                                                                username="alice", domain="SECRET.LAN")}),
                                 ("create-group", {"name": "Secret group"}),
                                 ("quick-connect", {"spec": {"protocol": "rdp", "host": "pc.secret.lan", "port": 3389,
                                                              "username": "alice"}})):
                    self.assertTrue(session.store_op(op, args, path)["ok"])
            self.assertEqual(calls, [])

    def test_the_command_takes_only_the_op_on_the_command_line(self):
        out = io.StringIO()
        with mock.patch.object(session, "store_command", lambda op: out.write(op) and 0), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(session.main(["x", "store", "set-ui", "Secret Office PC"]), 2)
        self.assertEqual(out.getvalue(), "")


class UsageText(unittest.TestCase):
    def test_the_commands_are_in_the_usage_text_and_the_answers_are_bounded(self):
        self.assertIn("omaremote-session store <op>", session.__doc__)
        self.assertIn("store", session.ANSWER_LIMITS)
        self.assertIn("resolved", session.__doc__)

    def test_the_ops_are_the_documented_ones(self):
        with open(os.path.join(HERE, "..", "docs", "backend-contract.md"), encoding="utf-8") as f:
            text = f.read()
        for op in session.STORE_OPS:
            self.assertIn("`%s`" % op, text, op)


if __name__ == "__main__":
    unittest.main()
