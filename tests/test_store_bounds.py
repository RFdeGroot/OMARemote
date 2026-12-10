"""Bounds found in the 0.12.0 review: an entry's unknown keys count toward its size, the store and
its answer fit together, a guard regex takes no trailing newline, the config folder is never chmodded
through a link, every store answer is bounded, and an import scans without holding the lock."""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import stat
import sys
import tempfile
import unittest
from unittest import mock

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
_loader = importlib.machinery.SourceFileLoader("session_bounds", os.path.join(HERE, "..", "bin", "omaremote-session"))
_spec = importlib.util.spec_from_loader("session_bounds", _loader)
session = importlib.util.module_from_spec(_spec)
_loader.exec_module(session)

NOW = 1_800_000_000_000


def peer(*conns, groups=None):
    return {"format": "omaremote-sync", "version": 1, "system": "laptop", "written": 1,
            "connections": list(conns), "groups": groups or {}, "deleted": {}}


def local(*conns):
    return {"connections": list(conns), "groups": {}, "trash": [], "deleted": {}}


def conn(i="c1", **kw):
    return dict({"id": i, "name": "Files", "host": "files.acme.lan", "protocol": "rdp", "port": 3389, "modified": 100}, **kw)


class Dir(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = os.path.join(self.tmp.name, "config")
        os.mkdir(self.dir, 0o700)
        self.path = os.path.join(self.dir, "connections.json")

    def put(self, data):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)


class EntrySize(Dir):
    def test_an_entry_with_a_big_unknown_key_is_not_merged(self):
        big = conn("c2", blob="x" * (session.ENTRY_MAX_BYTES + 1))
        data, report = session.merge(local(conn()), [peer(big, conn("c3", host="b.acme.lan"))], NOW)
        self.assertEqual(sorted(c["id"] for c in data["connections"]), ["c1", "c3"])
        self.assertTrue(any("larger than 64 KiB" in e for e in report["errors"]), report["errors"])
        # and a group
        group = {"settings": {"blob": "x" * (session.ENTRY_MAX_BYTES + 1)}, "modified": 9}
        data, report = session.merge(local(), [peer(groups={"G": group})], NOW)
        self.assertNotIn("G", data["groups"])
        self.assertTrue(any("larger than 64 KiB" in e for e in report["errors"]), report["errors"])
        # a little one is kept as before
        data, _ = session.merge(local(), [peer(conn("c2", blob="x" * 1000))], NOW)
        self.assertEqual(data["connections"][0]["blob"], "x" * 1000)

    def test_a_round_does_not_take_in_more_than_the_file_may_hold(self):
        entries = [conn("c%d" % i, host="h%d.acme.lan" % i, blob="x" * 60000) for i in range(80)]
        data, report = session.merge(local(), [peer(*entries)], NOW)
        self.assertLess(len(data["connections"]), 80)
        self.assertTrue(any("MiB" in e for e in report["errors"]), report["errors"])
        session.store_text(data)  # and what was taken in writes

    def test_a_sync_round_with_a_big_peer_leaves_the_store_reading(self):
        folder = os.path.join(self.tmp.name, "sync")
        os.mkdir(folder)
        self.put({"connections": [conn()], "ui": {"sync": {"folder": folder, "system": "here"}}})
        for name, first in (("laptop", 2), ("tablet", 100)):
            big = dict(peer(*[conn("c%d" % i, host="h%d.acme.lan" % i, blob="x" * 60000) for i in range(first, first + 58)]),
                       system=name)
            with open(os.path.join(folder, name + ".omaremote.json"), "w") as f:
                json.dump(big, f)
        result = session.sync_folder(self.path, NOW)
        self.assertTrue(result["report"]["errors"])
        answer = session.read_store("resolved", self.path)
        text = session.answer_json(answer, session.ANSWER_LIMITS["read"])
        self.assertIn("connections", json.loads(text))
        self.assertLessEqual(os.stat(self.path).st_size, session.STORE_FILE_MAX)

    def test_a_store_op_that_would_make_one_is_refused(self):
        self.put({"connections": [conn()]})
        data = {"connections": [conn(blob="x" * (session.ENTRY_MAX_BYTES + 1))]}
        with self.assertRaises(session.StoreRefused):
            session.store_text(data)
        for key, value in (("groups", {"G": {"settings": {"blob": "x" * (session.ENTRY_MAX_BYTES + 1)}}}),
                           ("trash", [{"connection": conn("t1", blob="x" * (session.ENTRY_MAX_BYTES + 1)), "deleted": 1}]),
                           ("quick", [conn("q1", blob="x" * (session.ENTRY_MAX_BYTES + 1))])):
            with self.assertRaises(session.StoreRefused, msg=key):
                session.store_text({key: value})
        # a whole file over the limit
        with self.assertRaises(session.StoreRefused):
            session.store_text({"ui": {"k%d" % i: "x" * 1_000_000 for i in range(7)}})

    def test_the_answer_of_read_resolved_fits_for_every_store_that_reads(self):
        # The worst the reader accepts: the file as large as it may be, in wide characters (each
        # escaped to six bytes in the answer), in as many entries as allowed.
        n = session.STORE_MAX_CONNECTIONS
        room = session.STORE_FILE_MAX - 400_000
        text = "中" * (room // n // 3 - 200)
        conns = [{"id": "c%d" % i, "name": "n", "host": "h%d.acme.lan" % i, "blob": text} for i in range(n)]
        trash = []
        self.put({"connections": conns, "trash": trash})
        self.assertLessEqual(os.stat(self.path).st_size, session.STORE_FILE_MAX)
        answer = session.read_store("resolved", self.path)
        out = session.answer_json(answer, session.ANSWER_LIMITS["read"])
        self.assertLess(len(out), session.ANSWER_LIMITS["read"])
        # and a file above the reader's limit is refused as a file, with a reason
        with open(self.path, "w") as f:
            f.write(json.dumps({"ui": {"k": "x" * (session.STORE_FILE_MAX + 1)}}))
        with self.assertRaises(ValueError):
            session.read_store("resolved", self.path)

    def test_the_answer_limit_is_the_budget_and_a_margin(self):
        self.assertGreaterEqual(session.ANSWER_LIMITS["read"], session.RESOLVED_MAX + (8 << 20))

    def test_a_group_past_what_the_editor_accepts_is_not_taken_in_or_written(self):
        big = {"settings": {"blob": "x" * session.GROUP_SETTINGS_MAX_BYTES}, "modified": 9}
        data, report = session.merge(local(), [peer(groups={"G": big})], NOW)
        self.assertNotIn("G", data["groups"])
        self.assertTrue(any("settings are larger" in e for e in report["errors"]), report["errors"])
        with self.assertRaises(session.StoreRefused):
            session.store_text({"groups": {"G": big}})

    def at_limits(self, char="x"):
        """A group with every setting at the length the editor accepts."""
        return {k: ("1" if k in ("width", "height") else char) * session.LIMITS[session.FIELD_LIMITS[k]]
                for k in session.SETTING_KEYS if k in session.FIELD_LIMITS}

    def test_a_group_at_every_field_limit_saves_and_syncs(self):
        for char in ("x", "\u00e9", "\u4e2d"):
            settings = self.at_limits(char)
            self.assertLessEqual(session.entry_bytes(settings), session.GROUP_SETTINGS_MAX_BYTES, char)
            self.put({"connections": [conn()], "groups": {}})
            answer = session.store_op("set-group", {"name": "G", "settings": settings}, self.path)
            self.assertTrue(answer["ok"], (char, answer))
            with open(self.path, encoding="utf-8") as f:
                self.assertEqual(json.load(f)["groups"]["G"]["settings"], settings)
            self.assertIn("G", session.read_store("resolved", self.path)["blank"])
            data, report = session.merge(local(conn()), [peer(groups={"G": {"settings": settings, "modified": 9}})], NOW)
            shared = {k: v for k, v in settings.items() if k not in session.GROUP_LOCAL_SETTINGS}  # sign-in fields stay local
            self.assertEqual(data["groups"]["G"]["settings"], shared, (char, report["errors"]))
            session.store_text(data)  # and it writes

    def test_a_big_group_for_many_members_is_refused_by_an_op_and_left_out_by_sync(self):
        settings = self.at_limits("\u4e2d")
        members = [conn("m%d" % i, host="h%d.acme.lan" % i, group="G") for i in range(1990)]
        trashed = [{"connection": conn("t%d" % i, host="t%d.acme.lan" % i, group="G"), "deleted": NOW, "from": "local"}
                   for i in range(2000)]
        self.put({"connections": members, "trash": trashed, "groups": {"G": {"credential": "", "settings": {}, "modified": 1}}})
        answer = session.store_op("set-group", {"name": "G", "settings": settings}, self.path)
        self.assertFalse(answer["ok"], answer)
        self.assertIn("too large to show", answer["error"])
        with open(self.path) as f:
            self.assertEqual(json.load(f)["groups"]["G"]["settings"], {})
        # Sync: a peer's group that would take the answer over is left out (reported); the round still
        # writes the rest. (The sign-in fields of a group stay local, in ASCII here: the answer is
        # already large, and what the peer adds is its shared settings in wide characters.)
        local_only = {k: v for k, v in self.at_limits("x").items() if k in session.GROUP_LOCAL_SETTINGS}
        folder = os.path.join(self.tmp.name, "sync")
        os.mkdir(folder)
        self.put({"connections": members, "trash": trashed, "ui": {"sync": {"folder": folder, "system": "here"}},
                  "groups": {"G": {"credential": "", "settings": local_only, "modified": 1}}})
        session.read_store("resolved", self.path)  # fits as it is
        shared = {k: v for k, v in settings.items() if k not in session.GROUP_LOCAL_SETTINGS}
        with open(os.path.join(folder, "laptop.omaremote.json"), "w") as f:
            json.dump(peer(conn("n1", host="new.acme.lan"), groups={"G": {"settings": shared, "modified": 9}}), f)
        result = session.sync_folder(self.path, NOW)
        self.assertTrue(any("too large to show" in e for e in result["report"]["errors"]), result["report"]["errors"])
        self.assertEqual(result["report"]["added"], ["Files"])
        with open(self.path) as f:
            self.assertEqual(json.load(f)["groups"]["G"]["settings"], local_only)
        session.read_store("resolved", self.path)

    def test_connections_that_would_push_the_answer_over_are_left_out_by_sync(self):
        settings = self.at_limits("\u4e2d")
        group = {"G": {"credential": "", "settings": settings, "modified": 1}}
        base = {"connections": [conn("m%d" % i, host="h%d.acme.lan" % i, group="G") for i in range(1500)], "groups": group}
        self.put(base)
        session.read_store("resolved", self.path)  # fits as it is
        more = [conn("n%d" % i, host="n%d.acme.lan" % i, group="G") for i in range(1000)]
        data, report = session.merge(dict(base, trash=[], deleted={}), [peer(*more)], NOW)
        self.assertTrue(any("to show" in e for e in report["errors"]), report["errors"])
        self.assertGreater(len(data["connections"]), 1500)
        self.assertLess(len(data["connections"]), 2500)
        session.store_text(data)  # what is taken in writes

    def test_no_write_can_make_an_answer_over_the_budget(self):
        data = {"connections": [conn("m%d" % i, host="h%d.acme.lan" % i, group="G") for i in range(2000)],
                "trash": [{"connection": conn("t%d" % i, host="t%d.acme.lan" % i, group="G"), "deleted": NOW,
                           "from": "local"} for i in range(2000)],
                "groups": {"G": {"settings": self.at_limits("\u4e2d")}}}
        with self.assertRaises(session.StoreRefused) as caught:
            session.store_text(data)
        self.assertIn("too large to show", str(caught.exception))

    def test_files_full_of_wide_characters_read_resolved_at_the_limit(self):
        # 2-byte (e acute), 3-byte (CJK) and 4-byte (emoji) characters: as many entries as fill the file.
        for char in ("\u00e9", "\u4e2d", "\U0001F600"):
            width = len(char.encode())
            blob = char * (60000 // width)
            n = (session.STORE_FILE_MAX - 200_000) // 60100
            self.put({"connections": [{"id": "c%d" % i, "name": "n", "host": "h%d.acme.lan" % i, "blob": blob}
                                      for i in range(n)]})
            size = os.stat(self.path).st_size
            self.assertGreater(size, session.STORE_FILE_MAX - 400_000, char)
            self.assertLessEqual(size, session.STORE_FILE_MAX, char)
            answer = session.read_store("resolved", self.path)
            text = session.answer_json(answer, session.ANSWER_LIMITS["read"])
            self.assertEqual(len(json.loads(text)["connections"]), n, char)
            # Not escaped to ASCII: the answer is about twice the file (data, and the rows), not six or more.
            self.assertLess(len(text.encode()), 2.2 * size, char)

    def test_an_answer_is_utf8_with_what_json_needs_escaped(self):
        tricky = {"a": "caf\u00e9 \U0001F600", "b": "line\u2028para\u2029end", "c": 'q"\\\n\x01\x7f', "d": "\x85"}
        text = session.answer_json(tricky)
        self.assertEqual(json.loads(text), tricky)
        self.assertIn("caf\u00e9", text)
        for raw in ("\u2028", "\u2029", "\n", "\r", "\x01"):
            self.assertNotIn(raw, text)
        self.assertEqual(len(text.splitlines()), 1)
        self.assertEqual(text.encode("utf-8").decode("utf-8"), text)
        # A lone surrogate cannot be UTF-8: that answer is ASCII-escaped, and still reads.
        lone = {"a": "x\ud800y"}
        text = session.answer_json(lone)
        self.assertTrue(text.isascii())
        self.assertEqual(json.loads(text), lone)
        # The bound counts bytes.
        with self.assertRaises(ValueError):
            session.answer_json({"a": "\U0001F600" * 100}, 300)
        session.answer_json({"a": "\U0001F600" * 10}, 300)


class Newline(Dir):
    def test_an_id_with_a_trailing_newline_is_no_id(self):
        for bad in ("c-1\n", "c-1\r\n", "\n"):
            self.assertIsNone(session.ID_RE.match(bad), repr(bad))
        self.assertIsNone(session.HOST_RE.match("files.acme.lan\n"))
        self.assertIsNone(session.FEATURE_RE.match("liga\n"))
        # a store op
        self.put({"connections": [conn()]})
        answer = session.store_op("upsert", {"connection": dict(session.STORE_VIEW_DEFAULTS, id="c-1\n", host="a.acme.lan")}, self.path)
        self.assertFalse(answer["ok"], answer)
        answer = session.store_op("upsert", {"connection": dict(session.STORE_VIEW_DEFAULTS, id="c-2", host="a.acme.lan\n")}, self.path)
        self.assertFalse(answer["ok"], answer)
        self.assertEqual([c["id"] for c in json.load(open(self.path))["connections"]], ["c1"])

    def test_sync_and_import_skip_an_id_or_host_with_a_newline(self):
        for bad in (conn("c-1\n"), conn("c-2", host="a.acme.lan\n"), conn("c-3", aliases=["x\n"])):
            data, report = session.merge(local(), [peer(bad)], NOW)
            self.assertEqual(data["connections"], [], bad)
            self.assertTrue(any("invalid id or host" in e for e in report["errors"]), bad)
        # import: a file picked by hand goes through the same merge
        path = os.path.join(self.tmp.name, "in.json")
        with open(path, "w") as f:
            json.dump(dict(peer(conn("c-1\n")), format="omaremote-export"), f)
        self.put({"connections": []})
        result = session.import_file(path, self.path, NOW)
        self.assertEqual(result["data"]["connections"], [])


class Folder(Dir):
    def test_the_config_folder_is_not_chmodded_through_a_link(self):
        real = os.path.join(self.tmp.name, "dotfiles")
        os.mkdir(real, 0o755)
        link = os.path.join(self.tmp.name, "linked")
        os.symlink(real, link)
        with session.store_locked(os.path.join(link, "connections.json")):
            pass
        self.assertEqual(stat.S_IMODE(os.stat(real).st_mode), 0o755)
        # a real folder of the user's is made private, as before
        os.mkdir(os.path.join(self.tmp.name, "own"), 0o755)
        with session.store_locked(os.path.join(self.tmp.name, "own", "connections.json")):
            pass
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.tmp.name, "own")).st_mode), 0o700)


class Answers(Dir):
    def test_a_store_answer_goes_through_the_bounded_path(self):
        out = io.StringIO()
        with mock.patch.object(session, "store_op", lambda op, args: {"ok": True, "pad": "x" * (2 << 20)}), \
                contextlib.redirect_stdout(out):
            code = session.store_command("upsert", io.BytesIO(b"{}"))
        answer = json.loads(out.getvalue())
        self.assertEqual(code, 1)
        self.assertFalse(answer["ok"])
        self.assertLess(len(out.getvalue()), session.ANSWER_LIMITS["store"])

    def test_the_fields_an_answer_echoes_are_cut(self):
        self.put({"connections": [dict(conn(), name="n" * 5000, host="h" * 5000, credential="k" * 5000)],
                  "groups": {}})
        answer = session.store_op("move-to-group", {"ids": ["c1"], "name": "G"}, self.path)
        self.assertTrue(answer["ok"], answer)
        self.assertLessEqual(len(answer["only"]["name"]), session.LIMITS["name"])
        self.assertLessEqual(len(answer["only"]["host"]), session.LIMITS["host"])
        self.assertLessEqual(len(answer["only"]["credential"]), session.LIMITS["standard"])


class ImportLock(Dir):
    def test_no_lock_is_held_while_the_sources_are_read(self):
        ssh = os.path.join(self.tmp.name, "ssh")
        os.mkdir(ssh)
        rdp = os.path.join(self.tmp.name, "Files.rdp")
        with open(rdp, "w") as f:
            f.write("full address:s:files.acme.lan\r\n")
        self.put({"connections": []})
        seen = []
        real = session._foreign_entries

        def scanning(sources, ssh_dir):
            try:
                with session.store_locked(self.path, wait=0):  # taken only if nobody holds it
                    seen.append("free")
            except session.StoreRefused:
                seen.append("held")
            return real(sources, ssh_dir)

        with mock.patch.object(session, "_foreign_entries", scanning):
            report = session.import_foreign([rdp], None, self.path, ssh)["report"]
        self.assertEqual(seen, ["free"])
        self.assertEqual(report["added"], ["Files"])

    def test_what_is_new_is_judged_against_the_store_inside_the_lock(self):
        ssh = os.path.join(self.tmp.name, "ssh")
        os.mkdir(ssh)
        rdp = os.path.join(self.tmp.name, "Files.rdp")
        with open(rdp, "w") as f:
            f.write("full address:s:files.acme.lan\r\n")
        self.put({"connections": []})
        real = session._foreign_entries

        def scanning(sources, ssh_dir):
            out = real(sources, ssh_dir)
            # The same server arrives by another edit while the sources are being read.
            session.store_op("upsert", {"connection": dict(session.STORE_VIEW_DEFAULTS, id="c-9", host="files.acme.lan")},
                             self.path)
            return out

        with mock.patch.object(session, "_foreign_entries", scanning):
            report = session.import_foreign([rdp], None, self.path, ssh)["report"]
        self.assertEqual(report["added"], [])
        self.assertEqual(len(json.load(open(self.path))["connections"]), 1)


if __name__ == "__main__":
    unittest.main()
