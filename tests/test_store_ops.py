"""The store edits of omaremote-session (`store <op>`, `sync`, `import`; bin/omaremote-session).

Every edit of connections.json is the backend's: under a lock, written atomically, nothing lost when two
writers meet, every key it does not know kept, a file that does not read never written, bounds on what
arrives on stdin. (Until the window switched over, these ran in step with ui/Store.qml's own functions;
the parity tests went with that copy.)"""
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
BIN = os.path.join(HERE, "..", "bin", "omaremote-session")
_loader = importlib.machinery.SourceFileLoader("session_store_ops", BIN)
_spec = importlib.util.spec_from_loader("session_store_ops", _loader)
session = importlib.util.module_from_spec(_spec)
_loader.exec_module(session)

T0 = 1_800_000_000_000  # a fake "now" (ms)
DAY = 24 * 3600 * 1000


def full(**kw):
    """A connection as the editor holds it: every default, then what is given."""
    return dict(session.STORE_VIEW_DEFAULTS, **kw)


def start_file():
    """What the steps start from: every list filled, every kind of entry there once, and a key
    nobody here knows at every level."""
    return {
        "version": 3,
        "ui": {"pinned": True, "sync": {"folder": "/sync", "future": 1}, "other": {"a": [1, 2]}},
        "credentials": [{"id": "k1", "username": "svc", "domain": "ACME", "savePassword": True},
                        {"id": "k3", "username": "adm", "domain": "", "savePassword": False}],
        "groups": {"Office": {"credential": "k1", "settings": {"display": "fixed", "width": 1280},
                              "modified": 5},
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
            # past 30 days and never restored: what purge-old takes (with the old tombstones)
            {"connection": {"id": "t3", "name": "Ancient", "host": "anc.acme.lan"}, "deleted": T0 - 50 * DAY,
             "from": "local"},
        ],
        "deleted": {"t1": T0 - 40 * DAY, "t2": T0 - 2 * DAY, "t3": T0 - 50 * DAY, "t9": T0 - 35 * DAY},
        "deletedGroups": {"Gone": 5},
        "quick": [{"id": "q1", "protocol": "rdp", "name": "qq.acme.lan", "host": "qq.acme.lan", "port": 3389,
                   "username": "", "domain": "", "credential": "custom", "group": "", "used": 1700000000000}],
    }


class ReadResolved(unittest.TestCase):
    """`read resolved`: the connections, the trash and the quick ones as the window shows them, and the
    blank connection of every group."""

    def test_the_view_resolves_every_way_to_sign_in(self):
        # ports, inheritance from the group, last-connected stamps (the file's own and the supervisor's),
        # junk kept out.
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
        with tempfile.TemporaryDirectory() as d:
            path, last = os.path.join(d, "connections.json"), os.path.join(d, "last-connected.json")
            with open(path, "w") as f:
                json.dump(initial, f)
            with open(last, "w") as f:
                json.dump(stamps, f)
            answer = session.read_store("resolved", path, last)
        self.assertEqual(answer["data"], initial)
        by = {c["id"]: c for c in answer["connections"]}
        self.assertEqual(len(answer["connections"]), len(initial["connections"]) - 1)  # none without an id
        self.assertEqual(by["c1"]["lastConnected"], 200)                              # the supervisor's stamp
        self.assertEqual(by["r6"]["lastConnected"], 90)                               # the file's own, newer
        self.assertEqual((by["c1"]["credentialSource"], by["c1"]["username"]), ("group", "svc"))
        self.assertEqual((by["r1"]["credentialSource"], by["r1"]["username"], by["r1"]["port"]), ("set", "adm", 3389))
        self.assertEqual(by["r2"]["port"], 5900)
        self.assertEqual(by["r5"]["port"], "2201")
        self.assertEqual((by["c5"]["secretKind"], by["c5"]["secretId"]), ("connection", "c5"))
        self.assertEqual(by["c1"]["width"], 1280)                                      # from the group
        self.assertEqual([t["id"] for t in answer["trash"]], ["t1", "t2", "t3"])
        self.assertEqual((answer["trash"][1]["trashedFrom"], answer["trash"][1]["width"]), ("laptop", 1280))
        self.assertEqual(answer["quick"][0]["lastConnected"], 1700000000)
        self.assertTrue(answer["quick"][0]["quick"])

    def test_a_blank_connection_per_group(self):
        initial = start_file()
        initial["groups"]["Lab"]["credential"] = "k3"
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "connections.json")
            with open(path, "w") as f:
                json.dump(initial, f)
            blank = session.read_store("resolved", path)["blank"]
        self.assertEqual(set(blank), {"", "Office", "Lab"})
        self.assertEqual((blank[""]["id"], blank[""]["port"], blank[""]["credential"], blank[""]["secretId"]),
                         ("", 3389, "custom", ""))
        self.assertEqual((blank["Office"]["width"], blank["Office"]["credential"], blank["Office"]["username"]),
                         (1280, "inherit", "svc"))
        self.assertEqual((blank["Lab"]["credential"], blank["Lab"]["username"], blank["Lab"]["group"]),
                         ("inherit", "adm", "Lab"))


# ---------------------------------------------------------------- the file, the lock, the bounds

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


def peer_file(*conns, system="laptop"):
    return {"format": "omaremote-sync", "version": 1, "system": system, "written": session.now_ms() - 1000,
            "connections": list(conns), "groups": {}, "deleted": {}}


def peer_conn(cid, host):
    return {"id": cid, "name": cid, "host": host, "protocol": "rdp", "port": 3389, "modified": session.now_ms() - 5000}


class Syncing(Case):
    """`sync` and `import` write their merge themselves, under the store's lock."""

    def setUp(self):
        super().setUp()
        self.folder = os.path.join(self.dir, "sync")
        os.makedirs(self.folder)
        base = start_file()
        base["ui"] = dict(base.get("ui") or {}, sync={"folder": self.folder, "system": "here"})
        base["unk_top"] = {"keep": [1, 2]}
        self.put(base)
        self.base = base

    def peer(self, *conns):
        with open(os.path.join(self.folder, "laptop.omaremote.json"), "w") as f:
            json.dump(peer_file(*conns), f)

    def sync_cli(self):
        done = subprocess.run([BIN, "sync"], capture_output=True, env=env_for(self.dir), timeout=60)
        return done.returncode, json.loads(done.stdout.decode())

    def test_a_round_writes_the_merge_and_keeps_the_rest(self):
        self.peer(peer_conn("c-peer", "peer1.example.com"))
        code, answer = self.sync_cli()
        self.assertEqual(code, 0, answer)
        self.assertEqual(answer["report"]["added"], ["c-peer"])
        self.assertNotIn("data", answer)  # written, not handed to the window to apply
        data = self.get()
        self.assertIn("c-peer", [c["id"] for c in data["connections"]])
        self.assertEqual(data["unk_top"], {"keep": [1, 2]})
        self.assertEqual(data["ui"], self.base["ui"])
        self.assertEqual(data["credentials"], self.base["credentials"])
        self.assertEqual(data["quick"], self.base["quick"])

    def test_an_import_writes_the_merge_and_keeps_the_rest(self):
        path = os.path.join(self.dir, "export.json")
        with open(path, "w") as f:
            json.dump(dict(peer_file(peer_conn("c-in", "in1.example.com")), format="omaremote-export"), f)
        done = subprocess.run([BIN, "import", path], capture_output=True, env=env_for(self.dir), timeout=60)
        answer = json.loads(done.stdout.decode())
        self.assertEqual(done.returncode, 0, answer)
        self.assertEqual(answer["report"]["added"], ["c-in"])
        self.assertNotIn("data", answer)
        data = self.get()
        self.assertIn("c-in", [c["id"] for c in data["connections"]])
        self.assertEqual(data["unk_top"], {"keep": [1, 2]})
        self.assertEqual(data["ui"], self.base["ui"])

    def test_a_sync_and_store_ops_at_once_lose_nothing(self):
        self.peer(*[peer_conn("c-peer%d" % i, "peer%d.example.com" % i) for i in range(5)])
        stop = []

        def ops():
            for i in range(30):
                code, answer = cli(self.dir, "upsert", {"connection": {"id": "", "name": "mine-%d" % i,
                                                                       "host": "m%d.example.com" % i}})
                if code != 0 or not answer["ok"]:
                    return (code, answer)
            return None

        def rounds():
            for _ in range(8):
                code, answer = self.sync_cli()
                if code != 0:
                    return (code, answer)
            return None
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            a, b = pool.submit(ops), pool.submit(rounds)
            self.assertIsNone(a.result())
            self.assertIsNone(b.result())
        names = {c.get("name") for c in self.get()["connections"]}
        self.assertTrue({"mine-%d" % i for i in range(30)} <= names)
        self.assertTrue({"c-peer%d" % i for i in range(5)} <= names)

    def test_a_file_that_does_not_read_is_never_written_by_sync_or_import(self):
        self.peer(peer_conn("c-peer", "peer1.example.com"))
        path = os.path.join(self.dir, "export.json")
        with open(path, "w") as f:
            json.dump(peer_file(peer_conn("c-in", "in1.example.com")), f)
        for text in ('{"connections": [{"id": "c1"},]}', "5", '{"connections": {}}'):
            self.put(text=text)
            with self.assertRaises(ValueError):
                session.sync_folder(self.path, T0)
            with self.assertRaises(ValueError):
                session.import_file(path, self.path, T0)
            self.assertEqual(self.raw().decode(), text)
        # A newer file, and one over the counts: the same.
        for data in ({"version": 4, "connections": [], "ui": self.base["ui"]},
                     {"connections": [{"id": "c%d" % i, "host": "a"} for i in range(2001)], "ui": self.base["ui"]}):
            self.put(data)
            before = self.raw()
            with self.assertRaises(ValueError):
                session.sync_folder(self.path, T0)
            with self.assertRaises(ValueError):
                session.import_file(path, self.path, T0)
            self.assertEqual(self.raw(), before)

    def test_a_merge_that_would_not_read_back_is_not_written(self):
        self.peer(peer_conn("c-peer", "peer1.example.com"))
        before = self.raw()
        with mock.patch.object(session, "store_counts", lambda d: ["more than 0 connections"]):
            with self.assertRaises(ValueError):
                session.sync_folder(self.path, T0)
        self.assertEqual(self.raw(), before)

    def test_the_settings_changing_under_a_round_stop_it(self):
        self.peer(peer_conn("c-peer", "peer1.example.com"))
        real = session.sync_peers

        def changed(folder, system):
            out = real(folder, system)
            self.ok("set-ui", {"key": "sync", "value": {"folder": self.folder, "system": "other"}})
            return out
        with mock.patch.object(session, "sync_peers", changed):
            with self.assertRaises(ValueError):
                session.sync_folder(self.path, T0)
        self.assertNotIn("c-peer", [c["id"] for c in self.get()["connections"]])

    def test_an_idle_round_writes_nothing(self):
        self.peer(peer_conn("c-peer", "peer1.example.com"))
        session.sync_folder(self.path, session.now_ms())       # takes the peer in
        session.sync_folder(self.path, session.now_ms())       # nothing new: the same again
        before, st = self.raw(), os.stat(self.path)
        for _ in range(2):
            answer = session.sync_folder(self.path, session.now_ms())
            self.assertEqual(answer["report"]["added"], [])
            now = os.stat(self.path)
            self.assertEqual((self.raw(), now.st_ino, now.st_mtime_ns), (before, st.st_ino, st.st_mtime_ns),
                             "an idle round rewrote connections.json")

    def test_this_systems_file_is_written_outside_the_lock(self):
        # A stalled share must not hold up the store's edits: the folder is touched before the lock.
        self.peer(peer_conn("c-peer", "peer1.example.com"))
        seen = []
        real = session.write_json_atomic

        def probe(path, data):
            try:
                with session.store_locked(self.path, wait=0.3):
                    seen.append("free")
            except session.StoreRefused:
                seen.append("held")
            return real(path, data)
        with mock.patch.object(session, "write_json_atomic", probe):
            session.sync_folder(self.path, session.now_ms())
        self.assertEqual(seen, ["free"])

    def test_a_round_waits_for_the_lock_and_does_not_read_the_folder_under_it(self):
        # What the round reads from the folder (the slow part) happens before the lock is taken.
        self.peer(peer_conn("c-peer", "peer1.example.com"))
        held = []
        real = session.sync_peers

        def check(folder, system):
            try:
                with session.store_locked(self.path, wait=0.5):
                    held.append(False)
            except session.StoreRefused:
                held.append(True)
            return real(folder, system)
        with mock.patch.object(session, "sync_peers", check):
            session.sync_folder(self.path, T0)
        self.assertEqual(held, [False])


class Quirks(Case):
    """What the JavaScript copy of these ops did oddly, now settled."""

    def setUp(self):
        super().setUp()
        self.put(start_file())

    def test_a_duplicate_has_no_aliases_and_is_named(self):
        data = self.get()
        by = {c["id"]: c for c in data["connections"]}
        self.assertEqual(by["c5"]["aliases"], ["x9"])
        copy_id = self.ok("duplicate", {"id": "c5"})["id"]
        copy = {c["id"]: c for c in self.get()["connections"]}[copy_id]
        self.assertNotIn("aliases", copy)
        self.assertEqual(copy["name"], "Own login (copy)")
        self.assertEqual({c["id"]: c for c in self.get()["connections"]}["c5"]["aliases"], ["x9"])  # the original keeps them
        # no name: the host says which one
        nameless = {c["id"]: c for c in self.get()["connections"]}["c7"]
        self.assertNotIn("name", nameless)
        copy_id = self.ok("duplicate", {"id": "c7"})["id"]
        self.assertEqual({c["id"]: c for c in self.get()["connections"]}[copy_id]["name"], "rd07.acme.lan (copy)")
        # neither name nor host
        data = self.get()
        data["connections"].append({"id": "c8"})
        self.put(data)
        copy_id = self.ok("duplicate", {"id": "c8"})["id"]
        self.assertEqual({c["id"]: c for c in self.get()["connections"]}[copy_id]["name"], "Connection (copy)")

    def test_renaming_a_group_that_is_not_there_is_refused(self):
        self.refused("rename-group", {"from": "Nowhere", "to": "Anywhere"}, "no such group")
        self.assertNotIn("Anywhere", self.get()["groups"])
        self.assertNotIn("Nowhere", self.get()["deletedGroups"])

    def test_renaming_onto_a_group_that_is_there_is_refused(self):
        self.refused("rename-group", {"from": "Lab", "to": "Office"}, "already")
        self.refused("rename-group", {"from": "Lab", "to": "office"}, "already")  # whatever the case
        data = self.get()
        data["connections"].append({"id": "c9", "host": "g.acme.lan", "group": "OnlyHere"})  # a group by its members only
        self.put(data)
        self.refused("rename-group", {"from": "Lab", "to": "OnlyHere"}, "already")

    def test_a_group_known_by_its_connections_alone_renames(self):
        data = self.get()
        data["connections"].append({"id": "c9", "host": "g.acme.lan", "group": "OnlyHere"})
        self.put(data)
        self.ok("rename-group", {"from": "OnlyHere", "to": "Moved"})
        by = {c["id"]: c for c in self.get()["connections"]}
        self.assertEqual(by["c9"]["group"], "Moved")
        self.assertIn("Moved", self.get()["groups"])
        # and a rename that only changes the case of its own name
        self.ok("rename-group", {"from": "Moved", "to": "moved"})
        self.assertIn("moved", self.get()["groups"])

    def test_quick_connect_compares_ports_as_numbers(self):
        data = self.get()
        data["quick"][0]["port"] = "3389"  # a hand edit
        self.put(data)
        answer = self.ok("quick-connect", {"spec": {"protocol": "rdp", "host": "QQ.acme.lan", "port": 3389}})
        self.assertEqual(answer["id"], "q1")
        self.assertEqual(len(self.get()["quick"]), 1)

    def test_what_changes_nothing_writes_nothing(self):
        steps = [
            ("toggle-favourite", {"id": "nope"}),
            ("set-not-this-computer", {"id": "c1", "on": False}),
            ("set-not-this-computer", {"id": "nope", "on": True}),
            ("touch", {"ids": ["nope"]}),
            ("touch", {"ids": []}),
            ("touch-groups", {"names": ["Nope"]}),
            ("set-ui", {"key": "pinned", "value": True}),
            ("set-ui", {"key": "other", "value": {"a": [1, 2]}}),
            ("forget-quick", {"id": "q-nope"}),
            ("purge", {"id": "nope"}),
            ("create-group", {"name": "Office"}),
        ]
        before = self.raw()
        mtime = os.stat(self.path).st_mtime_ns
        inode = os.stat(self.path).st_ino
        for op, args in steps:
            with self.subTest(op=op, args=args):
                self.ok(op, args)
                self.assertEqual(self.raw(), before)
                self.assertEqual((os.stat(self.path).st_mtime_ns, os.stat(self.path).st_ino), (mtime, inode),
                                 "written again though nothing changed")

    def test_a_toggle_that_changes_something_writes(self):
        self.ok("set-ui", {"key": "pinned", "value": False})
        self.assertFalse(self.get()["ui"]["pinned"])
        self.ok("toggle-favourite", {"id": "c1"})
        self.assertTrue({c["id"]: c for c in self.get()["connections"]}["c1"]["favourite"])
        self.ok("set-not-this-computer", {"id": "c4", "on": True})
        self.assertEqual({c["id"]: c for c in self.get()["connections"]}["c4"]["notThisComputer"], "gl01.acme.lan:2200")
        self.ok("set-not-this-computer", {"id": "c4", "on": False})
        self.assertNotIn("notThisComputer", {c["id"]: c for c in self.get()["connections"]}["c4"])
        self.ok("forget-quick", {"id": "q1"})
        self.assertEqual(self.get()["quick"], [])
        self.ok("purge", {"id": "t2"})
        self.assertNotIn("t2", [t["connection"]["id"] for t in self.get()["trash"]])

    def test_a_move_names_the_one_that_moved(self):
        answer = self.ok("move-to-group", {"ids": ["c2"], "name": "Lab"})
        self.assertEqual(answer["moved"], ["c2"])
        self.assertEqual(answer["only"], {"name": "Build box", "host": "sh01.acme.lan", "credential": "custom"})
        answer = self.ok("move-to-group", {"ids": ["c3", "c2", "c6"], "name": "Lab"})
        self.assertEqual(answer["moved"], ["c3"])  # c2 and c6 are in Lab already
        answer = self.ok("move-to-group", {"ids": ["c1", "c3"], "name": "Lab"})
        self.assertEqual(sorted(answer["moved"]), ["c1"])
        answer = self.ok("move-to-group", {"ids": ["c1", "c4", "c5"], "name": "Office"})
        self.assertEqual(sorted(answer["moved"]), ["c1", "c4", "c5"])  # c1 went to Lab above
        self.assertNotIn("only", answer)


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


class Private(Case):
    """Reading the store tightens the modes, as the window did at its start."""

    def test_a_read_makes_the_file_and_folder_private(self):
        self.put(start_file())
        os.chmod(self.path, 0o644)
        os.chmod(self.cfg, 0o755)
        for what in ("connections", "resolved"):
            os.chmod(self.path, 0o666)
            os.chmod(self.cfg, 0o775)
            session.read_store(what, self.path)
            self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600, what)
            self.assertEqual(os.stat(self.cfg).st_mode & 0o777, 0o700, what)
        # the command, as the window and the plugin run it
        os.chmod(self.path, 0o644)
        done = subprocess.run([BIN, "read", "connections"], capture_output=True, env=env_for(self.dir), timeout=60)
        self.assertEqual(done.returncode, 0)
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)

    def test_a_link_and_a_file_that_is_not_there_are_left_alone(self):
        target = os.path.join(self.dir, "dotfiles.json")
        with open(target, "w") as f:
            json.dump(start_file(), f)
        os.chmod(target, 0o644)
        os.symlink(target, self.path)
        session.read_store("connections", self.path)
        self.assertEqual(os.stat(target).st_mode & 0o777, 0o644)  # the target keeps its own mode
        os.unlink(self.path)
        self.assertEqual(session.read_store("connections", self.path), {"exists": False, "data": {}})
        self.assertFalse(os.path.exists(self.path))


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
        code, answer = cli(self.dir, "set-ui", None, raw=b'{"key": "k", "value": "' + b"x" * (50 << 10) + b'"}')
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
        data = start_file()  # a file just under 16 MiB (one `ui` value is bounded, the file's own are not)
        data["ui"].update({"big%d" % i: "x" * 1_046_000 for i in range(16)})
        self.put(data)
        self.assertLess(len(self.raw()), 16 << 20)
        self.refused("set-ui", {"key": "k", "value": "x" * 60000}, "16 MiB")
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


def nested(depth, leaf=1):
    """A list nested `depth` levels deep."""
    v = leaf
    for _ in range(depth):
        v = [v]
    return v


class Hardening(Case):
    """What the review of the first version found: a write that does not read back, answers that do
    not fit, input that never ends, files left behind."""

    def setUp(self):
        super().setUp()
        self.put(start_file())

    # -- an op never writes a file the reader refuses

    def test_what_is_written_reads_back_whatever_the_arguments_nest(self):
        # values sit deeper in the file than in the arguments: each path, a value that went in fine
        # makes a file `read connections` refuses (JSON_MAX_DEPTH 64)
        for depth in (62, 63, 64, 70):
            with self.subTest(op="set-ui", depth=depth):
                self.refused("set-ui", {"key": "k", "value": nested(depth)})
            with self.subTest(op="upsert", depth=depth):
                self.refused("upsert", {"connection": full(id="", host="x.lan", unknown=nested(depth))})
            with self.subTest(op="set-group", depth=depth):
                self.refused("set-group", {"name": "Lab", "settings": {"scale": nested(depth)}})
        self.ok("set-ui", {"key": "k", "value": 1})  # and the store still reads

    def test_the_file_check_itself_refuses_a_value_too_deep(self):
        # not the bounds of the ops: the round trip through the reader's own checks
        data = session.store_filled(json.loads(json.dumps(start_file())))
        data["ui"]["k"] = nested(63)
        with self.assertRaises(session.StoreRefused) as caught:
            session.store_text(data)
        self.assertIn("read back", str(caught.exception))
        data["ui"]["k"] = nested(62)
        session.store_text(data)  # the file's own two levels above it, 64 in all: still read
        # and the unknown key of a connection, at the depth where the file stops reading
        for depth, readable in ((60, True), (61, True), (62, False)):
            data = session.store_filled(json.loads(json.dumps(start_file())))
            data["connections"][0]["unknown"] = nested(depth)
            with self.subTest(depth=depth):
                if readable:
                    session.store_text(data)
                else:
                    with self.assertRaises(session.StoreRefused):
                        session.store_text(data)

    def test_a_value_that_is_no_number_is_refused_on_stdin_and_in_the_text(self):
        before = self.raw()
        for text in ("NaN", "Infinity", "-Infinity", "1e999", "-1e999"):
            with self.subTest(text=text):
                code, answer = cli(self.dir, "set-ui", None, raw=('{"key": "k", "value": %s}' % text).encode())
                self.assertEqual(code, 1)
                self.assertFalse(answer["ok"])
                code, answer = cli(self.dir, "set-ui", None, raw=('{"key": "k", "value": [1, {"a": %s}]}' % text).encode())
                self.assertEqual(code, 1)
                self.assertFalse(answer["ok"])
        self.assertEqual(self.raw(), before)
        for text in ("NaN", "[Infinity]", '{"a": -Infinity}', "1e999"):
            with self.assertRaises(ValueError):
                session.parse_json(text, finite=True)
        self.assertEqual(session.parse_json("[1, 2.5, 1e5]", finite=True), [1, 2.5, 100000.0])
        data = session.store_filled(json.loads(json.dumps(start_file())))
        data["ui"]["k"] = float("nan")
        with self.assertRaises(session.StoreRefused):
            session.store_text(data)  # even where the argument check let it by
        self.assertNotIn(b"NaN", self.raw())

    def test_scale_is_auto_or_a_percentage(self):
        for scale in ("auto", "100", "150", "500", 100, 150, 150.5, 500):
            with self.subTest(scale=scale):
                self.ok("set-group", {"name": "Lab", "settings": {"scale": scale}})
                self.ok("upsert", {"connection": full(id="c6", host="lab06.acme.lan", scale=scale)})
        for scale in ("", "abc", "99", "501", "1e2", " 150", "１５０", "150\n", 99, 501, -150, True, False, None,
                      float("nan"), [150], {"a": 1}, "9" * 400):
            with self.subTest(scale=scale):
                self.refused("set-group", {"name": "Lab", "settings": {"scale": scale}}, "scale")
                self.refused("upsert", {"connection": full(id="c6", host="lab06.acme.lan", scale=scale)}, "scale")

    # -- the numbers JavaScript reads from text

    def test_a_long_string_of_digits_is_not_a_number_and_is_quick(self):
        import time
        for text in ("1" * 100_000 + "x", "1" * 100_000, "1." + "1" * 100_000 + "x", " " * 50_000 + "1" * 50_000 + "e"):
            start = time.monotonic()
            self.assertTrue(session.js_number(text) != session.js_number(text))  # NaN
            self.assertLess(time.monotonic() - start, 1.0)
        self.assertEqual(session.js_number("1" * 400), float("1" * 400))
        self.assertEqual(session.js_number(" 12.5e1 "), 125)
        self.assertEqual(session.js_number(".5"), 0.5)
        self.assertEqual(session.js_number("5."), 5)
        # the long string in a field: the op answers at once
        start = time.monotonic()
        self.refused("upsert", {"connection": full(id="", host="x.lan", port="1" * 100_000 + "x")})
        self.assertLess(time.monotonic() - start, 2.0)

    # -- junk in a hand-edited file: an answer, not a traceback

    def test_read_resolved_leaves_out_what_it_cannot_resolve(self):
        data = start_file()
        data["connections"] += [{"id": ["a"], "host": "x.lan"}, {"id": "ok1", "host": "ok.lan", "group": ["x"]},
                                {"id": {"a": 1}, "host": "y.lan"}, {"id": "ok2", "host": "ok2.lan"}]
        data["quick"].append({"id": ["q"], "host": "q.lan"})
        data["trash"].append({"connection": {"id": ["t"], "host": "t.lan"}, "deleted": 1})
        self.put(data)
        for what in ("connections", "resolved"):
            with self.subTest(what=what):
                done = subprocess.run([BIN, "read", what], capture_output=True, env=env_for(self.dir), timeout=60)
                self.assertEqual(done.returncode, 0, done.stderr.decode()[-500:])
                answer = json.loads(done.stdout)
                self.assertNotIn("error", answer)
        ids = [c["id"] for c in answer["connections"]]
        self.assertIn("ok2", ids)
        self.assertEqual(len(answer["connections"]), len(start_file()["connections"]) + 1)
        self.assertEqual(len(answer["quick"]), 1)
        self.assertEqual(len(answer["trash"]), len(start_file()["trash"]))

    def test_read_answers_json_for_what_no_check_foresaw(self):
        with mock.patch.object(session, "store_resolved", side_effect=TypeError("unhashable type: 'list'")):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), mock.patch.object(session, "CONNECTIONS", self.path):
                with mock.patch.object(session, "read_store", side_effect=TypeError("unhashable type: 'list'")):
                    rc = session.main(["x", "read", "resolved"])
        self.assertEqual(rc, 2)
        answer = json.loads(out.getvalue())
        self.assertTrue(answer["broken"])
        self.assertIn("unhashable", answer["error"])

    def test_a_connection_whose_group_is_a_list_does_not_stop_the_counts(self):
        data = start_file()
        data["connections"].append({"id": "g1", "host": "g.lan", "group": ["x"]})
        self.put(data)
        self.assertEqual(session.store_counts(session.read_store("connections", self.path)["data"]), [])
        self.ok("set-ui", {"key": "k", "value": 1})

    # -- a link to nothing

    def test_a_link_to_a_file_that_is_not_there_is_not_written_through(self):
        os.unlink(self.path)
        target = os.path.join(self.dir, "dotfiles", "connections.json")
        os.makedirs(os.path.dirname(target))
        os.symlink(target, self.path)
        for op, args in (("set-ui", {"key": "k", "value": 1}), ("create-group", {"name": "G"})):
            answer = self.op(op, args)
            self.assertFalse(answer["ok"], answer)
            self.assertIn("link", answer["error"])
        self.assertFalse(os.path.exists(target))
        self.assertEqual(os.listdir(os.path.dirname(target)), [])
        self.assertTrue(os.path.islink(self.path))
        # the target there again: written through, as before
        with open(target, "w") as f:
            json.dump(start_file(), f)
        self.ok("set-ui", {"key": "k", "value": 1})
        with open(target) as f:
            self.assertEqual(json.load(f)["ui"]["k"], 1)

    # -- the answer fits

    def test_the_answer_of_a_move_of_two_thousand_fits(self):
        data = start_file()
        data["connections"] = [{"id": "m%d" % i, "name": "\u00e9" * 256, "host": "\u00e9" * 253, "group": "Lab",
                                "credential": "inherit"} for i in range(2000)]
        self.put(data)
        code, answer = cli(self.dir, "move-to-group", {"ids": ["m%d" % i for i in range(2000)], "name": "Moved"})
        self.assertEqual(code, 0, answer)
        self.assertTrue(answer["ok"])
        self.assertEqual(answer["moved"], ["m%d" % i for i in range(2000)])
        self.assertNotIn("only", answer)
        self.assertEqual({c["group"] for c in self.get()["connections"]}, {"Moved"})
        # one connection: what the window says about it comes with the answer
        code, answer = cli(self.dir, "move-to-group", {"ids": ["m5"], "name": "Lab"})
        self.assertEqual(code, 0, answer)
        self.assertEqual(answer["moved"], ["m5"])
        self.assertEqual(set(answer["only"]), {"name", "host", "credential"})
        self.assertEqual(answer["only"]["host"], "\u00e9" * 253)

    def test_what_an_error_echoes_is_cut(self):
        for op, args in (("set-ui", {"key" * 20000: 1}), ("set-group", {"name": "Lab", "settings": {"q" * 100000: 1}}),
                         ("nope" * 100000, {})):
            answer = self.op(op, args)
            self.assertFalse(answer["ok"])
            self.assertLess(len(answer["error"]), 400)
        code, answer = cli(self.dir, "set-ui", {"x" * 500000: 1})
        self.assertEqual(code, 1)
        self.assertLess(len(json.dumps(answer)), 400)

    def test_the_ids_an_answer_lists_are_ids(self):
        data = start_file()
        data["trash"] = [{"connection": {"id": "J" * 100000 + str(i), "host": "a"}, "deleted": 1 + i, "from": "local"}
                         for i in range(20)] + [{"connection": {"id": "good", "host": "a"}, "deleted": 5}]
        self.put(data)
        answer = self.ok("purge-old", {})
        self.assertEqual(answer["purged"], ["good"])
        self.assertLess(len(json.dumps(answer)), 1000)

    # -- ui

    def test_ui_is_bounded(self):
        for i in range(session.STORE_UI_KEYS - len(self.get()["ui"])):
            self.ok("set-ui", {"key": "e%d" % i, "value": i})
        self.assertEqual(len(self.get()["ui"]), session.STORE_UI_KEYS)
        self.refused("set-ui", {"key": "one-too-many", "value": 1}, "entries")
        self.ok("set-ui", {"key": "e1", "value": "changed"})  # one that is there still changes
        self.assertEqual(self.get()["ui"]["e1"], "changed")

    def test_a_ui_value_is_bounded_in_size_and_depth(self):
        self.refused("set-ui", {"key": "k", "value": "x" * ((64 << 10) + 1)}, "larger")
        self.refused("set-ui", {"key": "k", "value": ["x" * 1000] * 70}, "larger")
        self.ok("set-ui", {"key": "k", "value": "x" * ((64 << 10) - 2)})  # with its quotes: 64 KiB
        self.refused("set-ui", {"key": "k2", "value": nested(session.STORE_UI_DEPTH + 1)}, "nested")
        self.refused("set-ui", {"key": "k2", "value": {"a": {"b": nested(session.STORE_UI_DEPTH)}}}, "nested")
        self.ok("set-ui", {"key": "k2", "value": nested(session.STORE_UI_DEPTH)})

    # -- the file's version

    def test_a_version_that_is_not_a_whole_number_is_refused(self):
        for version in ("9", "3", True, 3.5, None, [3], {"v": 3}):
            data = start_file()
            data["version"] = version
            self.put(data)
            with self.subTest(version=version):
                self.refused("set-ui", {"key": "k", "value": 1}, "version")
        data = start_file()
        data["version"] = 2
        self.put(data)
        self.ok("set-ui", {"key": "k", "value": 1})
        self.assertEqual(self.get()["version"], 3)

    # -- what a killed write leaves

    def test_a_stale_temporary_file_is_swept(self):
        import time
        old = os.path.join(self.cfg, ".connections.json.abcd1234.tmp")
        fresh = os.path.join(self.cfg, ".connections.json.efgh5678.tmp")
        other = os.path.join(self.cfg, ".connections.json.not-ours.tmp")
        unrelated = os.path.join(self.cfg, ".other.json.abcd1234.tmp")
        for path in (old, fresh, other, unrelated):
            with open(path, "w") as f:
                f.write("{")
        stale = time.time() - 3600
        for path in (old, other, unrelated):
            os.utime(path, (stale, stale))
        victim = os.path.join(self.dir, "victim")
        with open(victim, "w") as f:
            f.write("keep")
        link = os.path.join(self.cfg, ".connections.json.link0000.tmp")
        os.symlink(victim, link)
        os.utime(link, (stale, stale), follow_symlinks=False)
        folder = os.path.join(self.cfg, ".connections.json.dir00000.tmp")
        os.mkdir(folder)
        os.utime(folder, (stale, stale))
        self.ok("set-ui", {"key": "k", "value": 1})
        self.assertFalse(os.path.exists(old))
        for kept in (fresh, other, unrelated, folder):
            self.assertTrue(os.path.exists(kept), kept)
        self.assertTrue(os.path.islink(link))  # a link is not a regular file: left, and not followed
        with open(victim) as f:
            self.assertEqual(f.read(), "keep")

    # -- stdin and the lock do not wait for ever

    def test_stdin_that_is_never_closed_is_not_waited_for(self):
        import time
        r, w = os.pipe()
        os.write(w, b'{"key": "k", ')  # the caller started, and never ends
        out = io.StringIO()
        start = time.monotonic()
        with os.fdopen(r, "rb") as stdin, mock.patch.object(session, "STORE_STDIN_WAIT", 0.5), \
                contextlib.redirect_stdout(out):
            rc = session.store_command("set-ui", stdin)
        os.close(w)
        self.assertEqual(rc, 1)
        answer = json.loads(out.getvalue())
        self.assertFalse(answer["ok"])
        self.assertIn("did not arrive", answer["error"])
        self.assertLess(time.monotonic() - start, 5)
        # one that ends in time is read whole
        r, w = os.pipe()
        os.write(w, b'{"key": "k", "value": 4}')
        os.close(w)
        out = io.StringIO()
        with os.fdopen(r, "rb") as stdin, mock.patch.object(session, "store_op", lambda op, args: dict(args, ok=True)), \
                contextlib.redirect_stdout(out):
            self.assertEqual(session.store_command("set-ui", stdin), 0)
        self.assertEqual(json.loads(out.getvalue()), {"key": "k", "value": 4, "ok": True})

    def test_a_waiting_edit_backs_off_with_jitter(self):
        import time
        sleeps = []
        real_sleep = time.sleep
        with session.store_locked(self.path), mock.patch.object(session, "STORE_LOCK_WAIT", 0.6), \
                mock.patch.object(session.time, "sleep", lambda t: (sleeps.append(t), real_sleep(t))):
            answer = session.store_op("set-ui", {"key": "k", "value": 1}, self.path)
        self.assertFalse(answer["ok"])
        # a fixed 5 ms poll would be about a hundred wakeups in 0.6 s
        self.assertLess(len(sleeps), 30, sleeps)
        self.assertGreater(max(sleeps), 0.05)
        self.assertLessEqual(max(sleeps), 0.15)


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
