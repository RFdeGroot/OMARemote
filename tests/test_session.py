import contextlib
import importlib.machinery
import io
import json
import re
import shutil
import tempfile
import threading
import importlib.util
import os
import sys
import time
import unittest
from unittest import mock

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
_loader = importlib.machinery.SourceFileLoader("session", os.path.join(HERE, "..", "bin", "omaremote-session"))
_spec = importlib.util.spec_from_loader("session", _loader)
session = importlib.util.module_from_spec(_spec)
_loader.exec_module(session)


def conn(**kw):
    return dict({"id": "c1", "name": "Work", "host": "pc.lan"}, **kw)


class BuildArgs(unittest.TestCase):
    def test_minimal_fit_follows_window(self):
        args = session.build_args(conn(), auto_scale=100)
        self.assertEqual(args[0], "/v:pc.lan")
        self.assertIn("+dynamic-resolution", args)
        self.assertNotIn("+smart-sizing", args)
        self.assertFalse(any(a.startswith("/scale") for a in args))

    def test_custom_port(self):
        self.assertEqual(session.build_args(conn(port=3390))[0], "/v:pc.lan:3390")

    def test_auto_scale_uses_monitor(self):
        args = session.build_args(conn(scale="auto"), auto_scale=160)
        self.assertIn("/scale-desktop:160", args)
        self.assertIn("/scale-device:140", args)

    def test_explicit_scale_wins_over_monitor(self):
        args = session.build_args(conn(scale="200"), auto_scale=160)
        self.assertIn("/scale-desktop:200", args)
        self.assertIn("/scale-device:180", args)

    def test_scale_is_clamped(self):
        self.assertIn("/scale-desktop:500", session.build_args(conn(scale="900")))
        self.assertFalse(any(a.startswith("/scale") for a in session.build_args(conn(scale="50"))))

    def test_fixed_uses_smart_sizing(self):
        args = session.build_args(conn(display="fixed", width=1280, height=720))
        self.assertIn("/size:1280x720", args)
        self.assertIn("+smart-sizing", args)
        self.assertNotIn("+dynamic-resolution", args)

    def test_fullscreen(self):
        args = session.build_args(conn(display="fullscreen"))
        self.assertIn("/f", args)
        self.assertIn("+dynamic-resolution", args)

    def test_credentials_and_password(self):
        args = session.build_args(conn(username="me", domain="CORP"), password="p w,d")
        self.assertIn("/u:me", args)
        self.assertIn("/d:CORP", args)
        self.assertIn("/p:p w,d", args)
        self.assertIn("/p:********", session.redact(args))
        self.assertNotIn("/p:p w,d", session.redact(args))

    def test_gateway_reuses_credentials_and_redacts(self):
        args = session.build_args(conn(username="me", gateway="gw.corp:443"), password="s3cret")
        gw = [a for a in args if a.startswith("/gateway:")][0]
        self.assertEqual(gw, "/gateway:g:gw.corp:443,u:me,p:s3cret")
        self.assertEqual([a for a in session.redact(args) if a.startswith("/gateway:")][0],
                         "/gateway:g:gw.corp:443,u:me,p:********")

    def test_gateway_own_credentials(self):
        c = conn(username="me", domain="CORP", gateway="gw.corp", gatewayUser="gwuser", gatewayDomain="GW")
        gw = lambda args: [a for a in args if a.startswith("/gateway:")][0]
        # Its own user and no password of its own: the connection's password is not the gateway's.
        self.assertEqual(gw(session.build_args(c, password="s3cret")), "/gateway:g:gw.corp,u:gwuser,d:GW")
        args = session.build_args(c, password="s3cret", gateway_password="gwpw")
        self.assertEqual(gw(args), "/gateway:g:gw.corp,u:gwuser,d:GW,p:gwpw")
        self.assertEqual(gw(session.redact(args)), "/gateway:g:gw.corp,u:gwuser,d:GW,p:********")
        # The gateway's own password wins over the connection's when both sign in as the same user.
        same = session.build_args(conn(username="me", gateway="gw.corp"), password="s3cret", gateway_password="gwpw")
        self.assertEqual(gw(same), "/gateway:g:gw.corp,u:me,p:gwpw")

    def test_gateway_passwords_freerdp_can_and_cannot_take(self):
        # FreeRDP splits /gateway: on commas, takes a double-quoted element whole, and refuses any
        # quote character inside (tried against FreeRDP 3.31).
        c = conn(gateway="gw.corp", gatewayUser="gu")
        gw = lambda pw: [a for a in session.build_args(c, gateway_password=pw) if a.startswith("/gateway:")][0]
        self.assertEqual(gw("plain"), "/gateway:g:gw.corp,u:gu,p:plain")
        self.assertEqual(gw("x,y"), '/gateway:g:gw.corp,u:gu,"p:x,y"')
        self.assertEqual(session.redact([gw("x,y")]), ["/gateway:g:gw.corp,u:gu,p:********"])
        # A quote, or a trailing backslash: left out, so FreeRDP asks for it when connecting.
        self.assertEqual(gw("it's"), "/gateway:g:gw.corp,u:gu")
        self.assertEqual(gw('say "hi"'), "/gateway:g:gw.corp,u:gu")
        self.assertEqual(gw("ends\\"), "/gateway:g:gw.corp,u:gu")
        # The connection's own password, reused by the gateway, gets the same care.
        same = session.build_args(conn(username="me", gateway="gw.corp"), password="a,b")
        self.assertIn('/gateway:g:gw.corp,u:me,"p:a,b"', same)

    def test_audio_and_redirection(self):
        args = session.build_args(conn(audio="off", clipboard=False, homeDrive=True, microphone=True))
        self.assertIn("/audio-mode:2", args)
        self.assertIn("-clipboard", args)
        self.assertIn("+home-drive", args)
        self.assertIn("/microphone", args)

    def test_extra_args_are_shell_split(self):
        args = session.build_args(conn(extraArgs="/kbd:layout:0x409 '/drive:Share Name,/tmp'"))
        self.assertEqual(args[-2:], ["/kbd:layout:0x409", "/drive:Share Name,/tmp"])

    def test_requires_host(self):
        with self.assertRaises(ValueError):
            session.build_args(conn(host=" "))


class Misc(unittest.TestCase):
    def test_device_scale_steps(self):
        self.assertEqual([session.device_scale(v) for v in (100, 119, 125, 150, 160, 175, 300)],
                         [100, 100, 140, 140, 140, 180, 180])

    def test_describe_exit(self):
        self.assertIsNone(session.describe_exit(0, ""))
        self.assertIsNone(session.describe_exit(-15, ""))
        self.assertIn("Authentication failed", session.describe_exit(132, ""))
        self.assertTrue(session.describe_exit(131, "x ERRCONNECT_CONNECT_FAILED y").endswith("(ERRCONNECT_CONNECT_FAILED)"))
        self.assertIn("RDP error 3", session.describe_exit(35, ""))


if __name__ == "__main__":
    unittest.main()


class CappedOutput(unittest.TestCase):
    # hyprctl's JSON was taken whole (capture_output): now at most so many bytes, in so much time.
    def test_an_answer_within_the_limit(self):
        self.assertEqual(session.capped_output(["sh", "-c", "printf hello"], 10, 5), "hello")

    def test_more_than_the_limit_is_refused(self):
        with self.assertRaises(ValueError):
            session.capped_output(["sh", "-c", "head -c 100000 /dev/zero"], 1000, 5)

    def test_a_program_that_never_ends_is_stopped(self):
        start = time.monotonic()
        with self.assertRaises(session.subprocess.TimeoutExpired):
            session.capped_output(["sleep", "30"], 1000, 0.3)
        self.assertLess(time.monotonic() - start, 5)


class OddFiles(unittest.TestCase):
    # A hand edit of another shape: the bar's list and a launch read it as empty, sync, export and
    # import refuse it whole (they write back what they read).
    SHAPES = ['5', 'null', '"x"', '{"connections": 5}', '{"groups": [1]}', '{"ui": [1]}', '{"quick": {}}']

    def test_readers_never_crash(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "connections.json")
            for text in self.SHAPES:
                with open(path, "w") as f:
                    f.write(text)
                self.assertEqual(session.load_connections(path), [], text)
                with self.assertRaises(ValueError, msg=text):
                    session.export_file(os.path.join(d, "out.json"), path)

    def test_an_odd_session_record_is_skipped(self):
        import tempfile
        saved = session.SESSIONS_DIR
        with tempfile.TemporaryDirectory() as d:
            session.SESSIONS_DIR = d
            try:
                with open(os.path.join(d, "s1.json"), "w") as f:
                    f.write("[1]")
                self.assertEqual(session.list_sessions(), [])
            finally:
                session.SESSIONS_DIR = saved

    def test_a_record_rewrite_never_waits_on_a_fifo(self):
        import tempfile
        import threading
        saved = session.SESSIONS_DIR
        with tempfile.TemporaryDirectory() as d:
            session.SESSIONS_DIR = d
            try:
                os.mkfifo(os.path.join(d, "s1.json"))
                t = threading.Thread(target=session._write_session_locked,
                                     args=({"id": "s1", "state": "connected"}, ("view",)), daemon=True)
                t.start()
                t.join(3)
                self.assertFalse(t.is_alive(), "the rewrite waited on a FIFO")
                with open(os.path.join(d, "s1.json")) as f:
                    self.assertEqual(json.load(f)["state"], "connected")
            finally:
                session.SESSIONS_DIR = saved

    def test_read_log_is_the_end_of_the_sessions_own_ordinary_log(self):
        import tempfile
        saved = session.SESSIONS_DIR
        with tempfile.TemporaryDirectory() as d:
            session.SESSIONS_DIR = d
            try:
                with open(os.path.join(d, "s1.log"), "w") as f:
                    for i in range(40000):
                        f.write(f"line {i} " + "x" * 40 + "\n")
                out = session.read_log("s1")
                self.assertTrue(out["cut"])
                self.assertLessEqual(len(out["text"]), session.LOG_VIEW_MAX_BYTES)
                self.assertTrue(out["text"].startswith("line "))
                self.assertTrue(out["text"].endswith("line 39999 " + "x" * 40 + "\n"))
                os.symlink(os.path.join(d, "s1.log"), os.path.join(d, "s2.log"))
                os.mkfifo(os.path.join(d, "s3.log"))
                for sid in ("s2", "s3", "../s1"):
                    with self.assertRaises(ValueError, msg=sid):
                        session.read_log(sid)
            finally:
                session.SESSIONS_DIR = saved

    def test_the_log_view_only_gets_the_sessions_own_ordinary_log(self):
        import tempfile
        saved = session.SESSIONS_DIR
        with tempfile.TemporaryDirectory() as d:
            session.SESSIONS_DIR = d
            try:
                def record(sid, log):
                    with open(os.path.join(d, sid + ".json"), "w") as f:
                        json.dump({"id": sid, "connection": sid, "state": "failed", "log": log}, f)
                record("s1", os.path.join(d, "s1.log"))
                open(os.path.join(d, "s1.log"), "w").close()
                record("s2", "/etc/passwd")
                record("s3", os.path.join(d, "s3.log"))
                os.mkfifo(os.path.join(d, "s3.log"))
                record("s4", os.path.join(d, "s4.log"))
                os.symlink("/dev/zero", os.path.join(d, "s4.log"))
                logs = {s["id"]: s["log"] for s in session.list_sessions()}
                self.assertEqual(logs, {"s1": os.path.join(d, "s1.log"), "s2": "", "s3": "", "s4": ""})
            finally:
                session.SESSIONS_DIR = saved

    def test_a_record_is_taken_only_under_its_own_name(self):
        # prune removed files by the id inside a record: "../victim" deleted victim.log outside
        # the folder, an id of 7 crashed `list`.
        import tempfile
        saved = session.SESSIONS_DIR
        with tempfile.TemporaryDirectory() as top:
            d = os.path.join(top, "sessions")
            os.mkdir(d)
            session.SESSIONS_DIR = d
            try:
                with open(os.path.join(top, "victim.log"), "w") as f:
                    f.write("mine\n")
                for i in range(4):
                    sid = "../victim" if i == 0 else f"s{i}"
                    with open(os.path.join(d, f"s{i}.json"), "w") as f:
                        json.dump({"id": sid, "connection": "c1", "state": "failed", "started": 10 - i,
                                   "log": os.path.join(d, sid + ".log")}, f)
                with open(os.path.join(d, "s9.json"), "w") as f:
                    json.dump({"id": 7, "connection": "c2", "state": "failed"}, f)
                ids = [s["id"] for s in session.list_sessions()]
                self.assertEqual(ids, ["s1", "s2", "s3"])
                self.assertTrue(os.path.exists(os.path.join(top, "victim.log")))
                for bad in ("../x", ".", "..", "", "a/b", 7):
                    with self.assertRaises(ValueError):
                        session._session_path(bad)
                self.assertFalse(session.set_view("../victim", "tab"))
                self.assertEqual(session.forget("../victim"), 1)
                self.assertTrue(os.path.exists(os.path.join(top, "victim.log")))
            finally:
                session.SESSIONS_DIR = saved

    def test_the_session_list_is_bounded(self):
        # `list` is read whole by the window and the bar plugin: the newest SESSIONS_MAX records,
        # each at most SESSION_MAX_BYTES.
        import tempfile
        saved = session.SESSIONS_DIR
        with tempfile.TemporaryDirectory() as d:
            session.SESSIONS_DIR = d
            try:
                total = session.SESSIONS_MAX + 10
                for i in range(total):
                    path = os.path.join(d, f"s{i:03}.json")
                    with open(path, "w") as f:
                        json.dump({"id": f"s{i:03}", "connection": f"c{i}", "state": "failed", "started": i}, f)
                    os.utime(path, (1000 + i, 1000 + i))
                with open(os.path.join(d, "big.json"), "w") as f:
                    json.dump({"id": "big", "connection": "big", "state": "failed", "started": 10**9,
                               "error": "x" * session.SESSION_MAX_BYTES}, f)
                ids = [s["id"] for s in session.list_sessions()]
                self.assertEqual(len(ids), session.SESSIONS_MAX - 1)  # big.json took a place, then was refused
                self.assertEqual(ids[0], f"s{total - 1:03}")
                self.assertNotIn("s000", ids)
            finally:
                session.SESSIONS_DIR = saved


class RuntimeFallback(unittest.TestCase):
    # Without XDG_RUNTIME_DIR the runtime folder is in /tmp under a predictable name.
    def test_only_a_private_folder_of_ours_is_used(self):
        import shutil
        saved = session.APP
        session.APP = "omaremote-test-%d" % os.getpid()
        base = "/tmp/%s-%d" % (session.APP, os.getuid())
        try:
            self.assertEqual(session.private_tmp_base(), base)
            self.assertEqual(os.stat(base).st_mode & 0o777, 0o700)
            os.chmod(base, 0o755)
            with self.assertRaises(SystemExit):
                session.private_tmp_base()
            os.rmdir(base)
            os.symlink("/tmp", base)
            with self.assertRaises(SystemExit):
                session.private_tmp_base()
        finally:
            session.APP = saved
            if os.path.islink(base):
                os.unlink(base)
            shutil.rmtree(base, ignore_errors=True)


class QuickConnections(unittest.TestCase):
    # A host typed in the search field: started like a saved connection, but this system's only.
    def data(self):
        return {"connections": [conn()],
                "quick": [{"id": "q-1", "protocol": "ssh", "name": "srv.lan", "host": "srv.lan", "port": 22,
                           "username": "alex", "credential": "custom", "used": 1}]}

    def test_a_session_finds_it(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "connections.json")
            with open(path, "w") as f:
                json.dump(self.data(), f)
            found = {c["id"]: c for c in session.load_connections(path)}
            self.assertEqual(found["q-1"]["host"], "srv.lan")
            self.assertEqual(found["q-1"]["protocol"], "ssh")
            self.assertIn("c1", found)
            with open(path) as f:
                before = f.read()
            stamps = os.path.join(d, "last-connected.json")
            session.mark_connected("q-1", stamps)
            # The supervisor never writes connections.json; the stamp goes into a file of its own.
            with open(path) as f:
                self.assertEqual(f.read(), before)
            with open(stamps) as f:
                self.assertGreater(json.load(f)["q-1"], 0)

    def test_stamps_survive_a_broken_file_and_odd_entries(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            stamps = os.path.join(d, "last-connected.json")
            with open(stamps, "w") as f:
                f.write('{"c1": 5, "../x": 1, "c2": "soon"')
            session.mark_connected("c3", stamps)
            with open(stamps) as f:
                self.assertEqual(list(json.load(f)), ["c3"])
            session.mark_connected("c1", stamps)
            with open(stamps) as f:
                self.assertEqual(sorted(json.load(f)), ["c1", "c3"])

    def test_stamps_never_wait_on_a_fifo_nor_crash_on_depth(self):
        import tempfile
        import threading
        with tempfile.TemporaryDirectory() as d:
            stamps = os.path.join(d, "last-connected.json")
            os.mkfifo(stamps)
            t = threading.Thread(target=session.mark_connected, args=("c1", stamps), daemon=True)
            t.start()
            t.join(3)
            self.assertFalse(t.is_alive(), "mark_connected waited on a FIFO")
            os.unlink(stamps)
            with open(stamps, "w") as f:
                f.write("[" * 200000)
            session.mark_connected("c1", stamps)
            with open(stamps) as f:
                self.assertEqual(list(json.load(f)), ["c1"])

    def test_it_never_syncs_or_exports(self):
        for kind in ("sync", "export"):
            doc = session.portable(self.data(), "laptop", kind)
            self.assertEqual([c["id"] for c in doc["connections"]], ["c1"])
            self.assertNotIn("quick", doc)
            self.assertNotIn("srv.lan", json.dumps(doc))

    def test_a_sync_keeps_it(self):
        merged, _ = session.merge(self.data(), [session.portable({"connections": [conn(id="c2", host="b.lan")]}, "pc")])
        self.assertEqual([q["id"] for q in merged["quick"]], ["q-1"])
        self.assertNotIn("q-1", [c["id"] for c in merged["connections"]])


class Kerberos(unittest.TestCase):
    def test_realm_from_dotted_domain(self):
        self.assertEqual(session.kerberos_realm({"domain": "acme.lan", "host": "x"}), "ACME.LAN")

    def test_realm_from_host_suffix_when_domain_is_short(self):
        self.assertEqual(session.kerberos_realm({"domain": "acme", "host": "pc.acme.lan"}), "ACME.LAN")

    def test_no_realm_for_ip_or_bare_host(self):
        self.assertIsNone(session.kerberos_realm({"host": "10.0.0.5"}))
        self.assertIsNone(session.kerberos_realm({"host": "pc"}))

    def test_config_pins_realm_to_tcp_kdcs(self):
        text = session.krb5_config("ACME.LAN", ["dc1.acme.lan:88", "dc2.acme.lan:88"], "pc.acme.lan")
        self.assertIn("udp_preference_limit = 1", text)
        self.assertIn("kdc = dc1.acme.lan:88", text)
        self.assertIn(".acme.lan = ACME.LAN", text)

    def test_env_uses_manual_kdcs_and_keeps_system_config(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            env = session.kerberos_env({"domain": "acme.lan", "host": "pc.acme.lan", "kdc": "dc9:88"},
                                       runtime_dir=d, discover=lambda realm: self.fail("should not discover"))
            path, rest = env["KRB5_CONFIG"].split(":", 1)
            self.assertTrue(rest.endswith("krb5.conf"))
            with open(path) as f:
                self.assertIn("kdc = dc9:88", f.read())

    def test_env_refuses_a_realm_that_is_not_a_plain_name(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            env = session.kerberos_env({"domain": "../../x.lan", "host": "pc", "kdc": "dc9:88"}, runtime_dir=d)
            self.assertEqual(env, {})
            self.assertEqual(os.listdir(d), [])

    def test_env_empty_without_kdcs(self):
        self.assertEqual(session.kerberos_env({"domain": "acme.lan", "host": "pc"}, discover=lambda r: []), {})

    def test_stage_markers(self):
        self.assertEqual(session.session_stage("x [credssp_auth_init]: Using package"), ("Signing in", None))
        self.assertEqual(session.session_stage("Negotiated mechanism: Kerberos (1.2.840)"), ("Signing in", "Kerberos"))
        self.assertEqual(session.session_stage("nothing"), (None, None))


class TabMode(unittest.TestCase):
    def test_tab_starts_at_tab_size_and_scale(self):
        args = session.build_args(conn(), tab={"width": 2561, "height": 1500, "scale": 160}, auto_scale=125)
        self.assertIn("/size:2560x1500", args)
        self.assertIn("+dynamic-resolution", args)
        self.assertIn("/scale-desktop:160", args)
        self.assertFalse(any(a.startswith("/t:") for a in args))

    def test_all_monitors_is_never_asked_for(self):
        # sdl-freerdp3 measures every monitor as 102x102 on Hyprland and refuses to connect.
        args = session.build_args(conn(display="fullscreen", multimon=True))
        self.assertNotIn("/multimon", args)
        self.assertIn("/f", args)

    def test_tab_drops_window_only_options(self):
        args = session.build_args(conn(display="fullscreen", multimon=True), tab={"width": 800, "height": 600, "scale": 100})
        self.assertNotIn("/f", args)
        self.assertNotIn("/multimon", args)

    def test_tab_fixed_keeps_its_resolution(self):
        args = session.build_args(conn(display="fixed", width=1280, height=720), tab={"width": 800, "height": 600, "scale": 100})
        self.assertIn("/size:1280x720", args)
        self.assertNotIn("+dynamic-resolution", args)

    def test_explicit_scale_beats_tab_scale(self):
        args = session.build_args(conn(scale="200"), tab={"width": 800, "height": 600, "scale": 160})
        self.assertIn("/scale-desktop:200", args)

    def test_parse_tab(self):
        self.assertEqual(session.parse_tab("2560x1500@160"), {"width": 2560, "height": 1500, "scale": 160})
        with self.assertRaises(ValueError):
            session.parse_tab("big")


class Rename(unittest.TestCase):
    def test_legacy_folders_move_once(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            cfg, cache = os.path.join(d, "config"), os.path.join(d, "cache")
            os.makedirs(os.path.join(cfg, "oma-remote"))
            with open(os.path.join(cfg, "oma-remote", "connections.json"), "w") as f:
                f.write("{}")
            os.makedirs(os.path.join(cache, "omaremote"))  # already new: left alone
            os.makedirs(os.path.join(cache, "oma-remote"))
            saved = session.CONFIG_DIR, session.CACHE_DIR
            session.CONFIG_DIR, session.CACHE_DIR = os.path.join(cfg, "omaremote"), os.path.join(cache, "omaremote")
            try:
                session.migrate_legacy()
            finally:
                session.CONFIG_DIR, session.CACHE_DIR = saved
            self.assertTrue(os.path.exists(os.path.join(cfg, "omaremote", "connections.json")))
            self.assertFalse(os.path.exists(os.path.join(cfg, "oma-remote")))
            self.assertTrue(os.path.exists(os.path.join(cache, "oma-remote")))


class Inheritance(unittest.TestCase):
    data = {
        "credentials": [{"id": "k1", "username": "admin", "domain": "corp", "savePassword": True}],
        "groups": {"Servers": {"credential": "k1", "settings": {"scale": "125", "audio": "off"}}},
        "connections": [],
    }

    def test_group_settings_fill_in_and_own_values_win(self):
        c = session.resolve({"id": "c", "host": "h", "group": "Servers", "audio": "local"}, self.data)
        self.assertEqual(c["scale"], "125")
        self.assertEqual(c["audio"], "local")
        self.assertEqual(c["display"], "fit")  # neither: the default

    def test_inherited_credentials_come_from_the_group_set(self):
        c = session.resolve({"id": "c", "host": "h", "group": "Servers", "credential": "inherit"}, self.data)
        self.assertEqual((c["username"], c["domain"], c["savePassword"]), ("admin", "corp", True))
        self.assertEqual((c["secretKind"], c["secretId"], c["credentialSource"]), ("credential", "k1", "group"))

    def test_inherit_without_group_credentials_means_none(self):
        c = session.resolve({"id": "c", "host": "h", "group": "Other", "credential": "inherit", "username": "x"}, self.data)
        self.assertEqual(c["username"], "")
        self.assertIsNone(c["secretId"])

    def test_explicit_set_and_custom(self):
        c = session.resolve({"id": "c", "host": "h", "credential": "k1"}, self.data)
        self.assertEqual((c["username"], c["credentialSource"]), ("admin", "set"))
        c = session.resolve({"id": "c", "host": "h", "username": "me", "savePassword": True}, self.data)
        self.assertEqual((c["username"], c["secretKind"], c["secretId"]), ("me", "connection", "c"))

    def test_args_use_resolved_credentials(self):
        c = session.resolve({"id": "c", "host": "h", "group": "Servers", "credential": "inherit"}, self.data)
        args = session.build_args(c, password="pw")
        self.assertIn("/u:admin", args)
        self.assertIn("/d:corp", args)
        self.assertIn("/audio-mode:2", args)


class PromptDomain(unittest.TestCase):
    """A domain typed in the sign-in prompt is mapped in native/rdp (realm.hpp) like kerberos_domain."""
    BUILD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "native", "build")

    @unittest.skipUnless(os.access(os.path.join(BUILD, "rdp-realm-test"), os.X_OK), "native build missing: ninja -C native/build")
    def test_native_mapping(self):
        import subprocess
        out = subprocess.run([os.path.join(self.BUILD, "rdp-realm-test")], capture_output=True, text=True, timeout=10)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)

    def test_realm_agrees_with_the_domain_mapping(self):
        conn = {"domain": "", "host": "pc.acme.lan"}
        self.assertEqual(session.kerberos_realm(conn), "ACME.LAN")
        self.assertEqual(session.kerberos_domain(dict(conn, domain="ACME")), session.kerberos_realm(conn).lower())


class CanonicalHost(unittest.TestCase):
    @staticmethod
    def answer(name):
        return lambda host, port, **kw: [(2, 1, 6, name, ("10.0.0.5", port))]

    def test_a_bare_name_resolving_to_name_dot_suffix(self):
        self.assertEqual(session.canonical_host("dc01", 3389, self.answer("DC01.Acme.LAN.")), "dc01.acme.lan")

    def test_a_cname_to_another_name_is_refused(self):
        for name in ("srv7.acme.lan", "dc01", "dc01.", "dc011.acme.lan", "dc01.ac me", ""):
            self.assertIsNone(session.canonical_host("dc01", 3389, self.answer(name)), name)

    def test_an_error_gives_none(self):
        def boom(*a, **k):
            raise OSError("no")
        self.assertIsNone(session.canonical_host("dc01", 3389, boom))

    def test_a_slow_resolver_times_out(self):
        gate = threading.Event()
        self.addCleanup(gate.set)
        t = time.time()
        self.assertIsNone(session.canonical_host("dc01", 3389, lambda *a, **k: gate.wait(10), timeout=0.2))
        self.assertLess(time.time() - t, 2)

    def test_other_hosts_are_never_looked_up(self):
        def fail(*a, **k):
            raise AssertionError("looked up")
        for host in ("", "1234", "10.0.0.5", "fe80::1", "dc01.acme.lan"):
            self.assertIsNone(session.canonical_host(host, 3389, fail), host)

    def test_the_launch_uses_the_full_name_for_realm_and_candidates(self):
        conn = {"id": "x", "domain": "", "host": "dc01", "port": 3389}
        search = ["corp.lan"]
        self.assertIsNone(session.kerberos_realm(conn, search))
        got, found = session.launch_conn(conn, search, self.answer("dc01.acme.lan"))
        self.assertTrue(found)
        self.assertEqual(got["host"], "dc01.acme.lan")
        self.assertEqual(conn["host"], "dc01")
        self.assertEqual(session.kerberos_realm(got, search), "ACME.LAN")
        self.assertEqual(session.kerberos_candidates(got, search), ["ACME.LAN"])
        self.assertEqual(session.kerberos_domain(dict(got, domain="acme"), search), "acme.lan")
        same, found = session.launch_conn(conn, search, self.answer("srv7.acme.lan"))
        self.assertEqual(same["host"], "dc01")
        self.assertFalse(found)
        dotted, found = session.launch_conn(dict(conn, host="dc01.acme.lan"), search, self.answer("x"))
        self.assertEqual(dotted["host"], "dc01.acme.lan")
        self.assertTrue(found)

    def test_a_parent_domain_still_maps_for_a_host_in_a_child_domain(self):
        search = ["acme.lan", "corp.acme.lan"]
        saved = {"id": "x", "domain": "acme", "host": "dc01", "port": 3389}
        got, _ = session.launch_conn(saved, search, self.answer("dc01.corp.acme.lan"))
        self.assertEqual(got["domain"], "acme.lan")
        self.assertEqual(session.kerberos_realm(got, search), "ACME.LAN")
        # Typed in the prompt instead: the host's realm first, then the search list's.
        typed = dict(saved, domain="")
        got, _ = session.launch_conn(typed, search, self.answer("dc01.corp.acme.lan"))
        env = {}
        session.set_krb_realms(env, got, search, typed)
        self.assertEqual(env["OMAREMOTE_KRB_REALMS"], "CORP.ACME.LAN ACME.LAN")

    def test_odd_names_are_refused_and_case_is_ignored(self):
        self.assertEqual(session.canonical_host("DC01", None, self.answer("dc01.acme.lan..")), "dc01.acme.lan")
        for name in ("dc01." + "a" * 250 + ".lan", "dc01..acme.lan", "dc01.acme_x.lan", "dc01.ac%me.lan"):
            self.assertIsNone(session.canonical_host("dc01", None, self.answer(name)), name)
        for host in ("dc@01", "dc%01", "dc_01"):
            self.assertIsNone(session.canonical_host(host, None, self.answer(host + ".acme.lan")), host)


class SearchList(unittest.TestCase):
    def conf(self, text):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        path = os.path.join(d, "resolv.conf")
        with open(path, "w") as f:
            f.write(text)
        return path

    def test_bare_host_with_a_matching_search_domain(self):
        rc = self.conf("# x\nnameserver 10.0.0.1\nsearch corp.lan acme.lan\n")
        conn = {"domain": "ACME", "host": "dc01"}
        self.assertEqual(session.kerberos_realm(conn, rc), "ACME.LAN")
        self.assertEqual(session.kerberos_domain(conn, rc), "acme.lan")
        self.assertEqual(session.kerberos_candidates(conn, rc), ["ACME.LAN", "CORP.LAN"])

    def test_the_last_search_or_domain_line_wins_as_in_glibc(self):
        rc = self.conf("domain acme.example\nsearch acme.lan corp.lan\n")
        self.assertEqual(session.search_domains(rc), ["acme.lan", "corp.lan"])
        self.assertEqual(session.kerberos_realm({"domain": "acme", "host": "dc01"}, rc), "ACME.LAN")
        rc = self.conf("search acme.lan\ndomain acme.example other.lan\n")
        self.assertEqual(session.search_domains(rc), ["acme.example"])

    def test_a_huge_file_is_read_bounded(self):
        rc = self.conf("search " + " ".join("d%d.lan" % i for i in range(40000)) + "\n")
        self.assertLessEqual(len(session.search_domains(rc)), session.SEARCH_MAX)

    def test_a_list_read_once_is_used_as_it_is(self):
        conn = {"domain": "acme", "host": "dc01"}
        self.assertEqual(session.kerberos_realm(conn, ["corp.lan", "acme.lan"]), "ACME.LAN")
        self.assertEqual(session.kerberos_candidates(conn, ["corp.lan", "acme.lan"]), ["ACME.LAN", "CORP.LAN"])

    def test_bare_hosts(self):
        for host in ("dc01", "cafe"):
            self.assertTrue(session.bare_host({"host": host}), host)
        for host in ("", "1234", "10.0.0.5", "fe80::1", "dc01.acme.lan"):
            self.assertFalse(session.bare_host({"host": host}), host)

    def test_the_realms_go_in_the_environment_and_a_stale_one_goes(self):
        env = {"OMAREMOTE_KRB_REALMS": "OLD.LAN"}
        session.set_krb_realms(env, {"domain": "", "host": "10.0.0.5"}, [])
        self.assertNotIn("OMAREMOTE_KRB_REALMS", env)
        session.set_krb_realms(env, {"domain": "acme", "host": "dc01"}, ["corp.lan", "acme.lan"])
        self.assertEqual(env["OMAREMOTE_KRB_REALMS"], "ACME.LAN CORP.LAN")

    def test_bare_host_without_a_match(self):
        rc = self.conf("search corp.lan\n")
        conn = {"domain": "acme", "host": "dc01"}
        self.assertIsNone(session.kerberos_realm(conn, rc))
        self.assertEqual(session.kerberos_domain(conn, rc), "acme")
        self.assertEqual(session.kerberos_candidates(dict(conn, domain=""), rc), ["CORP.LAN"])

    def test_ip_host_ignores_the_search_list(self):
        rc = self.conf("search acme.lan\n")
        for host in ("10.0.0.5", "fe80::1"):
            conn = {"domain": "acme", "host": host}
            self.assertIsNone(session.kerberos_realm(conn, rc))
            self.assertEqual(session.kerberos_domain(conn, rc), "acme")
            self.assertEqual(session.kerberos_candidates(conn, rc), [])

    def test_fqdn_host_still_prefers_its_suffix(self):
        rc = self.conf("search corp.lan\n")
        conn = {"domain": "corp", "host": "pc.acme.lan"}
        self.assertEqual(session.kerberos_realm(conn, rc), "ACME.LAN")
        self.assertEqual(session.kerberos_candidates(conn, rc), ["ACME.LAN"])

    def test_missing_file_and_junk(self):
        self.assertEqual(session.search_domains("/nonexistent/resolv.conf"), [])
        self.assertEqual(session.search_domains(self.conf("search bad$name.lan ok.lan\n")), ["ok.lan"])


class ShortDomain(unittest.TestCase):
    def test_netbios_name_becomes_the_hosts_dns_domain(self):
        self.assertEqual(session.kerberos_domain({"domain": "acme", "host": "pc.acme.lan"}), "acme.lan")
        self.assertEqual(session.kerberos_domain({"domain": "ACME", "host": "pc.acme.lan"}), "acme.lan")

    def test_other_domains_are_left_alone(self):
        self.assertEqual(session.kerberos_domain({"domain": "corp", "host": "pc.acme.lan"}), "corp")
        self.assertEqual(session.kerberos_domain({"domain": "acme.lan", "host": "pc.acme.lan"}), "acme.lan")
        self.assertEqual(session.kerberos_domain({"domain": "acme", "host": "10.0.0.5"}), "acme")
        self.assertEqual(session.kerberos_domain({"domain": "", "host": "pc.acme.lan"}), "")


class Vnc(unittest.TestCase):
    def test_config_lines(self):
        lines = session.build_vnc_config(conn(protocol="vnc", host="nas.lan", username="me", viewOnly=True,
                                              vncScaling="resize", vncQuality="low"), password="pw")
        self.assertEqual(lines[:5], ["host=nas.lan", "port=5900", "scaling=resize", "quality=low", "viewOnly=1"])
        self.assertIn("username=me", lines)
        self.assertIn("password=pw", lines)
        self.assertIn("password=********", session.redact(lines))

    def test_clipboard_switch_reaches_the_session(self):
        self.assertIn("clipboard=1", session.build_vnc_config(conn(protocol="vnc")))
        self.assertIn("clipboard=0", session.build_vnc_config(conn(protocol="vnc", clipboard=False)))

    def test_explicit_port_and_safe_defaults(self):
        lines = session.build_vnc_config(conn(protocol="vnc", port=5901, vncScaling="weird"))
        self.assertIn("port=5901", lines)
        self.assertIn("scaling=fit", lines)
        self.assertFalse(any(l.startswith("password=") for l in lines))

    def test_region_reaches_the_session_normalised(self):
        self.assertIn("region=2560x1440+2560+0",
                      session.build_vnc_config(conn(protocol="vnc", vncRegion=" 2560x1440+02560+0 ")))
        self.assertFalse(any(l.startswith("region=") for l in session.build_vnc_config(conn(protocol="vnc"))))

    def test_a_region_that_is_not_one_is_refused(self):
        for bad in ("2560x1440", "0x10+0+0", "8193x10+0+0", "10x10+65536+0", "10x10-5+0", "10x10+0+0\nhost=x",
                    "axb+c+d"):
            with self.assertRaises(ValueError, msg=bad):
                session.build_vnc_config(conn(protocol="vnc", vncRegion=bad))

    def test_vnc_client_is_found_by_protocol(self):
        self.assertTrue(session.tab_client("vnc").endswith("omaremote-vnc"))
        self.assertTrue(session.tab_client("rdp").endswith("omaremote-rdp"))

    def test_port_defaults_follow_the_protocol(self):
        data = {"credentials": [], "groups": {}, "connections": []}
        self.assertEqual(session.resolve({"id": "v", "host": "h", "protocol": "vnc"}, data)["port"], 5900)
        self.assertEqual(session.resolve({"id": "r", "host": "h"}, data)["port"], 3389)
        self.assertEqual(session.resolve({"id": "v", "host": "h", "protocol": "vnc", "port": 5901}, data)["port"], 5901)


class Updates(unittest.TestCase):
    def test_versions_numbers_then_prerelease(self):
        cmp = session.compare_versions
        self.assertEqual(cmp("0.1.4-alpha", "0.1.4-alpha"), 0)
        self.assertEqual(cmp("v0.1.5-alpha", "0.1.4-alpha"), 1)
        self.assertEqual(cmp("0.1.10-alpha", "0.1.9-alpha"), 1)
        self.assertEqual(cmp("0.1.4-alpha", "0.1.4-beta"), -1)
        self.assertEqual(cmp("0.1.4", "0.1.4-alpha"), 1)
        self.assertEqual(cmp("0.2", "0.1.9"), 1)

    def test_newest_release_with_this_machines_package(self):
        base = "https://github.com/RFdeGroot/OMARemote/releases/download/"
        releases = [
            {"tag_name": "v0.2.0-alpha", "draft": True,
             "assets": [{"name": "omaremote-0.2.0alpha-1-x86_64.pkg.tar.zst", "browser_download_url": base + "draft"}]},
            {"tag_name": "v0.1.5-alpha",
             "assets": [{"name": "omaremote-0.1.5alpha-1-aarch64.pkg.tar.zst", "browser_download_url": base + "arm"}]},
            {"tag_name": "v0.1.4-alpha",
             "assets": [{"name": "PKGBUILD", "browser_download_url": base + "pkgbuild"},
                        {"name": "omaremote-debug-0.1.4alpha-1-x86_64.pkg.tar.zst", "browser_download_url": base + "debug"},
                        {"name": "omaremote-0.1.4alpha-1-x86_64.pkg.tar.zst", "browser_download_url": base + "x86"}]},
        ]
        self.assertEqual(session.newest_release(releases, "x86_64"), ("0.1.4-alpha", base + "x86"))
        self.assertEqual(session.newest_release(releases, "aarch64"), ("0.1.5-alpha", base + "arm"))
        self.assertEqual(session.newest_release([], "x86_64"), (None, None))


class Ssh(unittest.TestCase):
    def ssh(self, **kw):
        return conn(protocol="ssh", **kw)

    def test_plain_host_leaves_the_rest_to_ssh_config(self):
        self.assertEqual(session.build_ssh_command(self.ssh(port=22)), ["ssh", "pc.lan"])

    def test_port_user_and_options(self):
        cmd = session.build_ssh_command(self.ssh(port=2222, username="admin", sshArgs="-J jump.lan -A"))
        self.assertEqual(cmd, ["ssh", "-p", "2222", "-l", "admin", "-J", "jump.lan", "-A", "pc.lan"])

    def test_freerdp_arguments_never_reach_ssh(self):
        self.assertEqual(session.build_ssh_command(self.ssh(extraArgs="/kbd:layout:0x409")), ["ssh", "pc.lan"])

    def test_a_host_that_looks_like_an_option_is_refused(self):
        with self.assertRaises(ValueError):
            session.build_ssh_command(self.ssh(host="-oProxyCommand=evil"))

    def test_the_terminal_font_a_front_end_asks_for(self):
        from unittest import mock

        def font(value):
            env = {} if value is None else {"OMAREMOTE_TERMINAL_FONT": value}
            with mock.patch.dict(os.environ, env), mock.patch.object(session, "default_terminal", return_value="foot"), \
                    mock.patch.object(session, "terminal_font_size", return_value=9.0):
                if value is None:
                    os.environ.pop("OMAREMOTE_TERMINAL_FONT", None)
                lines = session.build_ssh_config(self.ssh())
            return [l for l in lines if l.startswith("font=") or l.startswith("fontSize=")]
        today = ["font=monospace", "fontSize=9"]
        self.assertEqual(font(None), today)
        self.assertEqual(font(""), today)
        self.assertEqual(font("JetBrains Mono:11"), ["font=JetBrains Mono", "fontSize=11"])
        self.assertEqual(font("Fira Code:10.5"), ["font=Fira Code", "fontSize=10.5"])
        self.assertEqual(font("Mono:4"), ["font=Mono", "fontSize=4"])
        self.assertEqual(font("Mono:72"), ["font=Mono", "fontSize=72"])
        for bad in ("Mono", "Mono:", ":11", "Mono:3.9", "Mono:73", "Mono:0", "Mono:-9", "Mono:big", "Mono:1e1",
                    "Mono:11\nclipboard=1", "Mo\x7fno:11", "Mono\r:11", "A:B:11", "Mono:11:",
                    "x" * 129 + ":11", "Mono:11 ", "Mono:1000", "Mono:nan", "Mono:inf", "Mono:\u0661\u0661"):
            self.assertEqual(font(bad), today, repr(bad))
        self.assertIsNone(session.terminal_font_override("Mo\x00no:11"))  # an environment cannot hold it

    def test_the_terminal_theme_a_front_end_asks_for(self):
        from unittest import mock

        def theme(value):
            env = {} if value is None else {"OMAREMOTE_TERMINAL_THEME": value}
            with mock.patch.dict(os.environ, env), mock.patch.object(session, "default_terminal", return_value="foot"):
                if value is None:
                    os.environ.pop("OMAREMOTE_TERMINAL_THEME", None)
                lines = session.build_ssh_config(self.ssh())
            return [l for l in lines if l.startswith("theme=")]
        today = ["theme=" + session.THEME_TERMINAL]
        with tempfile.TemporaryDirectory() as d:
            good = os.path.join(d, "breeze.ini")
            with open(good, "w") as f:
                f.write("[colors]\nbackground=202020\n")
            link = os.path.join(d, "link.ini")
            os.symlink(good, link)
            fifo = os.path.join(d, "fifo.ini")
            os.mkfifo(fifo)
            big = os.path.join(d, "big.ini")
            with open(big, "wb") as f:
                f.write(b"#" * (64 * 1024 + 1))
            edge = os.path.join(d, "edge.ini")
            with open(edge, "wb") as f:
                f.write(b"#" * (64 * 1024))
            locked = os.path.join(d, "locked.ini")
            with open(locked, "w") as f:
                f.write("x")
            os.chmod(locked, 0)
            self.assertEqual(theme(None), today)
            self.assertEqual(theme(""), today)
            self.assertEqual(theme(good), ["theme=" + good])
            self.assertEqual(theme(edge), ["theme=" + edge])
            # A name that is not UTF-8: the config sent to omaremote-ssh is, so this ended the launch.
            odd = os.fsdecode(os.fsencode(d) + b"/th\xff.ini")
            with open(odd, "w") as f:
                f.write("x")
            bad = ["breeze.ini", link, d, fifo, big, odd, good + "\nclipboard=1", os.path.join(d, "missing.ini"),
                   "/" + "x" * 5000]
            if os.geteuid() != 0:
                bad.append(locked)
            for value in bad:
                self.assertEqual(theme(value), today, repr(value))
            self.assertIsNone(session.terminal_theme_override("/a\x00b"))

    def test_config_lines(self):
        lines = session.build_ssh_config(self.ssh())
        self.assertEqual(lines[:2], ["arg=ssh", "arg=pc.lan"])
        self.assertIn("font=monospace", lines)
        self.assertTrue(any(l.startswith("theme=") and l.endswith("foot.ini") for l in lines))
        # OSC 52 (a program on the server setting the clipboard) follows the Clipboard switch.
        self.assertIn("clipboard=1", lines)
        self.assertIn("clipboard=0", session.build_ssh_config(self.ssh(clipboard=False)))
        # Reconnecting after a drop is on unless switched off.
        self.assertIn("reconnect=1", lines)
        self.assertIn("reconnect=0", session.build_ssh_config(self.ssh(sshReconnect=False)))
        # Scrolling at the default terminal's speed (terminal_scroll).
        from unittest import mock
        with mock.patch.object(session, "terminal_scroll", return_value=(0.95, 2.0)):
            lines = session.build_ssh_config(self.ssh())
        self.assertIn("scrollWheel=0.95", lines)
        self.assertIn("scrollTouch=2", lines)
        # Ghostty's scrollback; a line limit only when one is set.
        with mock.patch.object(session, "terminal_scrollback", return_value=(50_000_000, None)):
            lines = session.build_ssh_config(self.ssh())
        self.assertIn("scrollbackBytes=50000000", lines)
        self.assertFalse(any(l.startswith("scrollback=") for l in lines))
        with mock.patch.object(session, "terminal_scrollback", return_value=(1000, 300)):
            self.assertIn("scrollback=300", session.build_ssh_config(self.ssh()))
        # Ghostty's cursor: its style always, its blink only when the config sets one.
        with mock.patch.object(session, "terminal_cursor", return_value=("bar", None)):
            lines = session.build_ssh_config(self.ssh())
        self.assertIn("cursorStyle=bar", lines)
        self.assertFalse(any(l.startswith("cursorBlink=") for l in lines))
        with mock.patch.object(session, "terminal_cursor", return_value=("block", False)):
            self.assertIn("cursorBlink=0", session.build_ssh_config(self.ssh()))
        # Ghostty's bell: its features always (none as "none"), the sound only when there is one.
        with mock.patch.object(session, "terminal_bell", return_value=({"title", "audio"}, "/s/b.oga", 0.25)):
            lines = session.build_ssh_config(self.ssh())
        self.assertIn("bell=audio,title", lines)
        self.assertIn("bellAudio=/s/b.oga", lines)
        self.assertIn("bellVolume=0.25", lines)
        with mock.patch.object(session, "terminal_bell", return_value=(set(), None, 0.5)):
            lines = session.build_ssh_config(self.ssh())
        self.assertIn("bell=none", lines)
        self.assertFalse(any(l.startswith("bellAudio=") for l in lines))
        # Ghostty's copy-on-select and middle-click-action.
        with mock.patch.object(session, "terminal_copy", return_value=("both", "ignore")):
            lines = session.build_ssh_config(self.ssh())
        self.assertIn("copyOnSelect=both", lines)
        self.assertIn("middleClick=ignore", lines)
        # Ghostty's desktop-notifications.
        self.assertIn("notifications=1", lines)
        with mock.patch.object(session, "terminal_notifications", return_value=False):
            self.assertIn("notifications=0", session.build_ssh_config(self.ssh()))
        # Ghostty's progress-style.
        self.assertIn("progress=1", lines)
        with mock.patch.object(session, "terminal_progress", return_value=False):
            self.assertIn("progress=0", session.build_ssh_config(self.ssh()))
        # Ligatures as the default terminal draws them, with Ghostty's font-feature lines.
        with mock.patch.object(session, "terminal_ligatures", return_value=(True, "")):
            lines = session.build_ssh_config(self.ssh())
        self.assertIn("ligatures=1", lines)
        # At most 64 features, over all lines.
        import tempfile
        saved = session.GHOSTTY_CONFIG
        try:
            with tempfile.TemporaryDirectory() as d:
                session.GHOSTTY_CONFIG = os.path.join(d, "config")
                with open(session.GHOSTTY_CONFIG, "w") as f:
                    f.write("".join(f"font-feature = t{i:03d}\n" for i in range(500)))
                self.assertEqual(len(session.terminal_ligatures("ghostty")[1].split(",")), 64)
        finally:
            session.GHOSTTY_CONFIG = saved
        self.assertFalse(any(l.startswith("fontFeatures=") for l in lines))
        with mock.patch.object(session, "terminal_ligatures", return_value=(False, "calt=0")):
            lines = session.build_ssh_config(self.ssh())
        self.assertIn("ligatures=0", lines)
        self.assertIn("fontFeatures=calt=0", lines)

    def test_files_not_ours_are_read_from_one_checked_descriptor(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            fifo = os.path.join(d, "fifo")
            os.mkfifo(fifo)
            with self.assertRaises(ValueError):
                session.read_text(fifo, 100)  # refused at once, never a read that hangs
            big = os.path.join(d, "big")
            with open(big, "w") as f:
                f.write("x" * 101)
            with self.assertRaises(ValueError):
                session.read_text(big, 100)
            self.assertEqual(session.read_text(big, 10, prefix=True), "x" * 10)
            link = os.path.join(d, "link")
            os.symlink(big, link)
            with self.assertRaises(OSError):
                session.read_text(link, 1000, follow=False)

    def test_own_files_replace_what_is_planted_at_their_name(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            victim, path = os.path.join(d, "victim"), os.path.join(d, "kdc.json")
            with open(victim, "w") as f:
                f.write("must survive")
            os.symlink(victim, path)
            session.write_private(path, "{}")
            with open(victim) as f:
                self.assertEqual(f.read(), "must survive")
            self.assertFalse(os.path.islink(path))
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)

    def test_a_chatty_server_fills_the_log_only_so_far(self):
        import io
        stream = io.StringIO("[omaremote] connected to pc\n" + ("x" * 100 + "\n") * 2000 + "y" * 50000 + "\nlast\n")
        log, seen = io.StringIO(), []
        saved = session.LOG_MAX
        try:
            session.LOG_MAX = 10000
            tail = session.copy_log(stream, log, seen.append)
        finally:
            session.LOG_MAX = saved
        text = log.getvalue()
        self.assertLessEqual(len(text.encode()), 10000 + 100)
        self.assertTrue(text.startswith("[omaremote] connected to pc\n"))
        self.assertTrue(text.endswith("later lines are left out\n"))
        # Every line still reaches the state parser and the tail; a long one in parts.
        self.assertEqual(seen[0], "[omaremote] connected to pc\n")
        self.assertEqual(tail[-1], "last\n")
        self.assertTrue(all(len(l) <= session.LOG_LINE_MAX for l in seen))
        # The rest of an over-long line is no line of its own: it cannot say "connected".
        seen = []
        session.copy_log(io.StringIO("x" * session.LOG_LINE_MAX + "[omaremote] connected to evil\nok\n"),
                         io.StringIO(), seen.append)
        self.assertEqual(seen, ["x" * session.LOG_LINE_MAX, "ok\n"])

    def test_a_kdc_cache_of_the_wrong_shape_is_ignored(self):
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            for bad in ("[]", '{"kdcs": [5], "probed": 0}', '{"kdcs": ["a:88"], "probed": "x"}'):
                with open(os.path.join(d, "kdc-acme.lan.json"), "w") as f:
                    f.write(bad)
                with mock.patch.object(session, "srv_records", return_value=[]):
                    self.assertEqual(session.discover_kdcs("ACME.LAN", cache_dir=d), [])

    def test_shell_exit_codes_are_not_failures(self):
        self.assertIsNone(session.describe_exit(0, "", "ssh"))
        self.assertIsNone(session.describe_exit(1, "", "ssh"))
        self.assertIsNone(session.describe_exit(130, "", "ssh"))

    def test_ssh_failure_says_why(self):
        tail = "[omaremote] connected to pc.lan\n[omaremote] connection failed: ssh: connect to host pc.lan port 22: Connection refused\n"
        self.assertEqual(session.describe_exit(255, tail, "ssh"),
                         "The computer refused the connection: is its SSH server running?")
        self.assertEqual(session.describe_exit(255, "", "ssh"), "Could not connect to the server")
        # A host that rebooted under an open session; the log keeps ssh's own words.
        lost = "[omaremote] connection failed: client_loop: send disconnect: Broken pipe\n"
        self.assertTrue(session.describe_exit(255, lost, "ssh").startswith("The connection was lost"))
        kex = "[omaremote] connection failed: kex_exchange_identification: Connection closed by remote host\n"
        self.assertTrue(session.describe_exit(255, kex, "ssh").startswith("The computer closed the connection before"))
        # Words it does not know are shown as ssh said them.
        odd = "[omaremote] connection failed: Unable to negotiate with 10.0.0.1 port 22: no matching cipher found\n"
        self.assertEqual(session.describe_exit(255, odd, "ssh"),
                         "Unable to negotiate with 10.0.0.1 port 22: no matching cipher found")

    def test_font_size_from_the_terminal_config(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "foot.ini")
            with open(path, "w") as f:
                f.write("[main]\nfont=JetBrainsMono Nerd Font:size=11\n")
            saved = dict(session.FONT_SIZE_RES)
            try:
                session.FONT_SIZE_RES.clear()
                session.FONT_SIZE_RES["foot"] = (path, saved["foot"][1])
                self.assertEqual(session.terminal_font_size("foot"), 11.0)
                session.FONT_SIZE_RES["foot"] = (os.path.join(d, "missing"), saved["foot"][1])
                self.assertEqual(session.terminal_font_size("foot"), 9.0)
            finally:
                session.FONT_SIZE_RES.clear()
                session.FONT_SIZE_RES.update(saved)

    def test_scroll_speed_from_ghosttys_config(self):
        import tempfile
        cases = {
            "": (3.0, 1.0),                                              # Ghostty's defaults
            "mouse-scroll-multiplier = 0.95\n": (0.95, 0.95),          # Omarchy's: both
            "mouse-scroll-multiplier = precision:2,discrete:1.5\n": (1.5, 2.0),
            "mouse-scroll-multiplier = discrete:5\n": (5.0, 1.0),      # the other one stays
            "mouse-scroll-multiplier = 2\nmouse-scroll-multiplier = 4\n": (4.0, 4.0),  # the last line
            "mouse-scroll-multiplier = 2\nmouse-scroll-multiplier =\n": (3.0, 1.0),    # empty: reset
            "mouse-scroll-multiplier = 2\nmouse-scroll-multiplier = fast\n": (2.0, 2.0),  # refused
            "mouse-scroll-multiplier = nan\nmouse-scroll-multiplier = speed:3\n": (3.0, 1.0),
            "mouse-scroll-multiplier = 0\n": (0.01, 0.01),            # Ghostty's bounds
            "mouse-scroll-multiplier = 1e9\n": (10000.0, 10000.0),
            '  mouse-scroll-multiplier="0.5"  \n': (0.5, 0.5),
            "# mouse-scroll-multiplier = 9\n": (3.0, 1.0),
        }
        saved = session.GHOSTTY_CONFIG
        try:
            with tempfile.TemporaryDirectory() as d:
                session.GHOSTTY_CONFIG = os.path.join(d, "config")
                for text, expected in cases.items():
                    with open(session.GHOSTTY_CONFIG, "w") as f:
                        f.write(text)
                    self.assertEqual(session.terminal_scroll("ghostty"), expected, text)
                # Only Ghostty's own setting counts: foot's multiplier means something else.
                with open(session.GHOSTTY_CONFIG, "w") as f:
                    f.write("mouse-scroll-multiplier = 0.95\n")
                self.assertEqual(session.terminal_scroll("foot"), (3.0, 1.0))
                self.assertEqual(session.terminal_scroll(""), (3.0, 1.0))
                os.unlink(session.GHOSTTY_CONFIG)
                self.assertEqual(session.terminal_scroll("ghostty"), (3.0, 1.0))
        finally:
            session.GHOSTTY_CONFIG = saved

    def test_desktop_notifications_from_ghosttys_config(self):
        import tempfile
        cases = {"": True, "desktop-notifications = false\n": False, "desktop-notifications = true\n": True,
                 "desktop-notifications = false\ndesktop-notifications =\n": True,      # reset
                 "desktop-notifications = false\ndesktop-notifications = no\n": False}  # refused
        saved = session.GHOSTTY_CONFIG
        try:
            with tempfile.TemporaryDirectory() as d:
                session.GHOSTTY_CONFIG = os.path.join(d, "config")
                for text, expected in cases.items():
                    with open(session.GHOSTTY_CONFIG, "w") as f:
                        f.write(text)
                    self.assertEqual(session.terminal_notifications("ghostty"), expected, text)
                    # progress-style reads the same way.
                    with open(session.GHOSTTY_CONFIG, "w") as f:
                        f.write(text.replace("desktop-notifications", "progress-style"))
                    self.assertEqual(session.terminal_progress("ghostty"), expected, text)
        finally:
            session.GHOSTTY_CONFIG = saved

    def test_ligatures_like_the_default_terminal(self):
        import tempfile
        cases = {
            "": "",
            "font-feature = -calt\n": "calt=0",
            "font-feature = +liga, ss01 ,cv02=3\n": "liga=1,ss01=1,cv02=3",
            "font-feature = calt off\nfont-feature = dlig on\n": "calt=0,dlig=1",
            "font-feature = -calt\nfont-feature =\nfont-feature = ss02\n": "ss02=1",   # an empty line starts over
            "font-feature = toolong\nfont-feature = c\"lt\nfont-feature = $(x)\n": "",  # refused
        }
        saved = session.GHOSTTY_CONFIG
        try:
            with tempfile.TemporaryDirectory() as d:
                session.GHOSTTY_CONFIG = os.path.join(d, "config")
                for text, expected in cases.items():
                    with open(session.GHOSTTY_CONFIG, "w") as f:
                        f.write(text)
                    self.assertEqual(session.terminal_ligatures("ghostty"), (True, expected), text)
                # Terminals that draw none; Kitty does; Ghostty's lines only for Ghostty.
                self.assertEqual(session.terminal_ligatures("alacritty"), (False, ""))
                self.assertEqual(session.terminal_ligatures("foot"), (False, ""))
                self.assertEqual(session.terminal_ligatures("kitty"), (True, ""))
        finally:
            session.GHOSTTY_CONFIG = saved

    def test_copy_on_select_from_ghosttys_config(self):
        import tempfile
        cases = {
            "": ("primary", "primary-paste"),                       # Ghostty's Linux defaults
            "copy-on-select = clipboard\n": ("clipboard", "primary-paste"),
            "copy-on-select = true\n": ("primary", "primary-paste"),  # true: primary on Linux
            "copy-on-select = false\n": ("none", "primary-paste"),
            "copy-on-select = both\ncopy-on-select = always\n": ("both", "primary-paste"),  # refused
            "copy-on-select = none\ncopy-on-select =\n": ("primary", "primary-paste"),     # reset
            "middle-click-action = clipboard-paste\n": ("primary", "clipboard-paste"),
            "middle-click-action = ignore\nmiddle-click-action = paste\n": ("primary", "ignore"),
        }
        saved = session.GHOSTTY_CONFIG
        try:
            with tempfile.TemporaryDirectory() as d:
                session.GHOSTTY_CONFIG = os.path.join(d, "config")
                for text, expected in cases.items():
                    with open(session.GHOSTTY_CONFIG, "w") as f:
                        f.write(text)
                    self.assertEqual(session.terminal_copy("ghostty"), expected, text)
                self.assertEqual(session.terminal_copy("foot"), ("primary", "primary-paste"))
        finally:
            session.GHOSTTY_CONFIG = saved

    def test_the_bell_from_ghosttys_config(self):
        import tempfile
        saved = session.GHOSTTY_CONFIG
        try:
            with tempfile.TemporaryDirectory() as d:
                session.GHOSTTY_CONFIG = os.path.join(d, "config")
                home = os.path.expanduser("~")
                cases = {
                    "": ({"attention", "title"}, None, 0.5),               # Ghostty's defaults
                    "bell-features = border\n": ({"attention", "title", "border"}, None, 0.5),  # over them
                    "bell-features = no-title,no-attention,system\n": ({"system"}, None, 0.5),
                    "bell-features = false\n": (set(), None, 0.5),
                    "bell-features = true\n": ({"system", "audio", "attention", "title", "border"}, None, 0.5),
                    "bell-features = border\nbell-features = loud\n": ({"attention", "title", "border"}, None, 0.5),
                    "bell-features = false\nbell-features =\n": ({"attention", "title"}, None, 0.5),
                    "bell-audio-path = ding.oga\n": ({"attention", "title"}, os.path.join(d, "ding.oga"), 0.5),
                    'bell-audio-path = "?~/s/ding.oga"\n': ({"attention", "title"}, os.path.join(home, "s/ding.oga"), 0.5),
                    "bell-audio-path = /a.oga\nbell-audio-path =\n": ({"attention", "title"}, None, 0.5),
                    "bell-audio-volume = 0.2\n": ({"attention", "title"}, None, 0.2),
                    "bell-audio-volume = 3\nbell-audio-volume = nan\n": ({"attention", "title"}, None, 1.0),
                }
                for text, expected in cases.items():
                    with open(session.GHOSTTY_CONFIG, "w") as f:
                        f.write(text)
                    self.assertEqual(session.terminal_bell("ghostty"), expected, text)
                self.assertEqual(session.terminal_bell("foot"), ({"attention", "title"}, None, 0.5))
        finally:
            session.GHOSTTY_CONFIG = saved

    def test_the_cursor_from_ghosttys_config(self):
        import tempfile
        cases = {
            "": ("block", None),                                     # Ghostty's: a block, blinking
            'cursor-style = "block"\ncursor-style-blink = false\n': ("block", False),  # Omarchy's
            "cursor-style = bar\ncursor-style-blink = true\n": ("bar", True),
            "cursor-style = underline\ncursor-style = block_hollow\n": ("block_hollow", None),  # the last
            "cursor-style = bar\ncursor-style =\n": ("block", None),             # empty: reset
            "cursor-style-blink = false\ncursor-style-blink =\n": ("block", None),
            "cursor-style = beam\ncursor-style-blink = maybe\n": ("block", None),  # refused
        }
        saved = session.GHOSTTY_CONFIG
        try:
            with tempfile.TemporaryDirectory() as d:
                session.GHOSTTY_CONFIG = os.path.join(d, "config")
                for text, expected in cases.items():
                    with open(session.GHOSTTY_CONFIG, "w") as f:
                        f.write(text)
                    self.assertEqual(session.terminal_cursor("ghostty"), expected, text)
                self.assertEqual(session.terminal_cursor("foot"), ("block", None))
        finally:
            session.GHOSTTY_CONFIG = saved

    def test_scrollback_from_ghosttys_config(self):
        import tempfile
        mb50, gib = 50_000_000, 1 << 30
        cases = {
            "": (mb50, None),                                        # Ghostty's: 50 MB, no line limit
            "scrollback-limit-bytes = 1000000\n": (1000000, None),
            "scrollback-limit = 2000000\n": (2000000, None),        # the name before Ghostty 1.4
            "scrollback-limit-lines = 5000\n": (mb50, 5000),
            "scrollback-limit-bytes = unlimited\n": (gib, None),    # capped under kMaxSessionData
            "scrollback-limit-bytes = 99999999999\n": (gib, None),
            "scrollback-limit-lines = 5000\nscrollback-limit-lines = unlimited\n": (mb50, None),
            "scrollback-limit-bytes = 1000\nscrollback-limit-bytes =\n": (mb50, None),  # reset
            "scrollback-limit-bytes = lots\nscrollback-limit-bytes = -5\n": (mb50, None),  # refused
            "scrollback-limit-bytes = 0\n": (0, None),               # no scrollback at all
        }
        saved = session.GHOSTTY_CONFIG
        try:
            with tempfile.TemporaryDirectory() as d:
                session.GHOSTTY_CONFIG = os.path.join(d, "config")
                for text, expected in cases.items():
                    with open(session.GHOSTTY_CONFIG, "w") as f:
                        f.write(text)
                    self.assertEqual(session.terminal_scrollback("ghostty"), expected, text)
                self.assertEqual(session.terminal_scrollback("foot"), (mb50, None))
        finally:
            session.GHOSTTY_CONFIG = saved

    def test_terminal_opacity_from_the_default_terminals_theme_file(self):
        # Omarchy's glass block, as omarchy-theme-set-glass writes it into each terminal's theme file.
        files = {"foot.ini": "[colors-dark]\n# omarchy-glass begin\nalpha=0.65\n# omarchy-glass end\nbackground=03142C\n",
                 "ghostty.conf": "background = #03142c\nbackground-opacity = 0.9\nbackground-opacity = 0.55\n",
                 "alacritty.toml": "[window]\nopacity = 0.8\n",
                 "kitty.conf": "background_opacity 0.7\n"}
        with tempfile.TemporaryDirectory() as d:
            for name, text in files.items():
                with open(os.path.join(d, name), "w") as f:
                    f.write(text)
            self.assertEqual(session.terminal_opacity("foot", d), 0.65)
            self.assertEqual(session.terminal_opacity("ghostty", d), 0.55)  # the last one, as Ghostty reads it
            self.assertEqual(session.terminal_opacity("alacritty", d), 0.8)
            self.assertEqual(session.terminal_opacity("kitty", d), 0.7)
            # A default terminal OMARemote does not know: foot's file, which Omarchy writes for every theme.
            self.assertEqual(session.terminal_opacity("wezterm", d), 0.65)
            # Out of range or not a number: skipped; nothing usable: None.
            with open(os.path.join(d, "kitty.conf"), "w") as f:
                f.write("background_opacity 0.4\nbackground_opacity 7\n")
            self.assertEqual(session.terminal_opacity("kitty", d), 0.4)
            os.remove(os.path.join(d, "alacritty.toml"))
            self.assertIsNone(session.terminal_opacity("alacritty", d))
            # A FIFO in its place is not read (read_text): no hang, no value.
            os.mkfifo(os.path.join(d, "alacritty.toml"))
            self.assertIsNone(session.terminal_opacity("alacritty", d))

    def test_terminal_glass_answers_with_omarchys_values_when_nothing_says(self):
        saved = (session.default_terminal, session.terminal_opacity, session._hyprctl_json)
        try:
            session.default_terminal = lambda: ""
            session.terminal_opacity = lambda name=None, theme_dir=None: None
            session._hyprctl_json = lambda *a: None
            self.assertEqual(session.terminal_glass(), {"terminal": "foot", "opacity": 0.65, "blur": 0.75})
            session._hyprctl_json = lambda *a: {"option": "decoration:blur:brightness", "float": 0.6}
            session.terminal_opacity = lambda name=None, theme_dir=None: 0.8
            session.default_terminal = lambda: "ghostty"
            self.assertEqual(session.terminal_glass(), {"terminal": "ghostty", "opacity": 0.8, "blur": 0.6})
            # An odd brightness is Omarchy's own.
            session._hyprctl_json = lambda *a: {"float": "bright"}
            self.assertEqual(session.terminal_glass()["blur"], 0.75)
        finally:
            session.default_terminal, session.terminal_opacity, session._hyprctl_json = saved


class SshKeys(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.ssh = os.path.join(self.tmp.name, ".ssh")
        os.makedirs(self.ssh)
        self.conf = os.path.join(self.tmp.name, "connections.json")

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, text):
        with open(os.path.join(self.ssh, name), "w") as f:
            f.write(text)

    def read(self, name):
        with open(os.path.join(self.ssh, name)) as f:
            return f.read()

    def connections(self, *conns, terminal=True):
        with open(self.conf, "w") as f:
            json.dump({"ui": {"sshTerminalKeys": terminal}, "connections": list(conns)}, f)

    def test_lists_private_keys_and_agent_keys(self):
        self.write("id_work", "-----BEGIN OPENSSH PRIVATE KEY-----\nxx\n")
        self.write("id_work.pub", "ssh-ed25519 AAAA alice@work\n")
        self.write("onepassword.pub", "ssh-rsa AAAA from 1Password\n")
        self.write("known_hosts", "host ssh-ed25519 AAAA\n")
        self.write("notes.pub", "not a key\n")
        keys = {k["name"]: k for k in session.ssh_keys(self.ssh)}
        self.assertEqual(sorted(keys), ["id_work", "onepassword.pub"])
        self.assertEqual((keys["id_work"]["kind"], keys["id_work"]["type"], keys["id_work"]["comment"]),
                         ("file", "ed25519", "alice@work"))
        self.assertEqual(keys["onepassword.pub"]["kind"], "agent")

    def test_the_key_goes_along_when_ssh_starts(self):
        cmd = session.build_ssh_command(conn(protocol="ssh", sshKey="/k/id_work"))
        self.assertEqual(cmd, ["ssh", "-i", "/k/id_work", "-o", "IdentitiesOnly=yes", "pc.lan"])

    def test_the_key_never_syncs(self):
        self.assertNotIn("sshKey", session.portable_connection(conn(sshKey="~/.ssh/id_work")))

    def test_a_symlinked_ssh_config_is_written_through_not_replaced(self):
        dots = os.path.join(self.tmp.name, "dotfiles")
        os.makedirs(dots)
        with open(os.path.join(dots, "ssh_config"), "w") as f:
            f.write("Host mine\n    User me\n")
        os.symlink(os.path.join(dots, "ssh_config"), os.path.join(self.ssh, "config"))
        self.connections(conn(id="c1", host="web.lan", protocol="ssh", sshKey="~/.ssh/id_work"))
        self.assertEqual(session.ssh_config_sync(self.conf, self.ssh)["mode"], "auto")
        self.assertTrue(os.path.islink(os.path.join(self.ssh, "config")))
        with open(os.path.join(dots, "ssh_config")) as f:
            self.assertTrue(f.read().startswith(session.SSH_MARKER))
        self.connections(conn(id="c1", host="web.lan", protocol="ssh", sshKey="~/.ssh/id_work"), terminal=False)
        session.ssh_config_sync(self.conf, self.ssh)
        self.assertTrue(os.path.islink(os.path.join(self.ssh, "config")))
        with open(os.path.join(dots, "ssh_config")) as f:
            self.assertEqual(f.read(), "Host mine\n    User me\n")

    def test_the_marker_is_found_with_trailing_space_or_crlf(self):
        # ssh_config_sync tested for the marker as a substring, then looked it up as an exact line:
        # an editor's trailing space or CRLF raised ValueError.
        for end in (" ", "\r"):
            self.write("config", session.SSH_MARKER + end + "\n" + session.SSH_INCLUDE + end + "\n\nHost mine\n")
            self.connections(conn(id="c1", host="web.lan", protocol="ssh", sshKey="~/.ssh/id_work"), terminal=False)
            session.ssh_config_sync(self.conf, self.ssh)
            with open(os.path.join(self.ssh, "config")) as f:
                self.assertEqual(f.read(), "Host mine\n", repr(end))

    def test_a_read_only_ssh_config_is_left_to_its_owner(self):
        self.write("config", "Host mine\n")
        os.chmod(os.path.join(self.ssh, "config"), 0o444)
        self.connections(conn(id="c1", host="web.lan", protocol="ssh", sshKey="~/.ssh/id_work"))
        out = session.ssh_config_sync(self.conf, self.ssh)
        self.assertEqual(out["mode"], "readonly")
        self.assertEqual(self.read("config"), "Host mine\n")
        self.assertIn("web.lan", self.read("omaremote.conf"))

    def test_an_ssh_config_that_is_a_fifo_or_not_utf8_is_left_alone(self):
        # Read whole before it is changed: a FIFO by that name hung the command, and text that is
        # not UTF-8 must never be written back altered.
        self.connections(conn(id="c1", name="web", host="web.lan", protocol="ssh", sshKey="~/.ssh/id_work"))
        os.mkfifo(os.path.join(self.ssh, "config"))
        with self.assertRaises(ValueError):
            session.ssh_config_sync(self.conf, self.ssh)
        os.remove(os.path.join(self.ssh, "config"))
        with open(os.path.join(self.ssh, "config"), "wb") as f:
            f.write(b"Host caf\xe9\n")
        with self.assertRaises(ValueError):
            session.ssh_config_sync(self.conf, self.ssh)
        with open(os.path.join(self.ssh, "config"), "rb") as f:
            self.assertEqual(f.read(), b"Host caf\xe9\n")

    def test_a_rewritten_config_keeps_its_permissions(self):
        path = os.path.join(self.ssh, "kept")
        with open(path, "w") as f:
            f.write("old\n")
        os.chmod(path, 0o600)
        session.write_user_file(path, "new\n")
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        session.write_user_file(os.path.join(self.ssh, "fresh"), "x\n", mode=0o640)
        self.assertEqual(os.stat(os.path.join(self.ssh, "fresh")).st_mode & 0o777, 0o640)
        self.assertEqual(sorted(os.listdir(self.ssh)), ["fresh", "kept"])

    def test_ssh_config_is_not_edited_without_a_real_backup(self):
        self.write("config", "Host mine\n")
        os.mkfifo(os.path.join(self.ssh, "config.omaremote-backup"))
        self.connections(conn(id="c1", name="web", host="web.lan", protocol="ssh", sshKey="~/.ssh/id_work"))
        self.assertIn("left alone", session.ssh_config_sync(self.conf, self.ssh)["error"])
        self.assertEqual(self.read("config"), "Host mine\n")

    def test_managed_file_and_one_include_at_the_top(self):
        self.write("config", "Host mine\n    User me\n")
        self.connections(conn(id="c1", name="web", host="web.lan", protocol="ssh", port=2222, username="admin",
                              credential="custom", sshKey="~/.ssh/id_work"),
                         conn(id="c2", host="rdp.lan", sshKey="~/.ssh/ignored"))
        self.assertEqual(session.ssh_config_sync(self.conf, self.ssh), {"mode": "auto", "keys": 1, "changed": True})
        managed = self.read("omaremote.conf")
        self.assertIn("Host web.lan\n    IdentityFile ~/.ssh/id_work\n    IdentitiesOnly yes\n    User admin\n    Port 2222\n", managed)
        self.assertNotIn("rdp.lan", managed)
        config = self.read("config")
        self.assertTrue(config.splitlines()[1] == "Include omaremote.conf")
        self.assertTrue(config.endswith("Host mine\n    User me\n"))
        self.assertEqual(self.read("config.omaremote-backup"), "Host mine\n    User me\n")
        # Again: nothing to change, and never a second Include.
        self.assertEqual(session.ssh_config_sync(self.conf, self.ssh), {"mode": "auto", "keys": 1, "changed": False})
        self.assertEqual(self.read("config").count("Include omaremote.conf"), 1)

    def test_removing_the_key_empties_the_managed_file_but_leaves_config_alone(self):
        self.write("config", "Include omaremote.conf\nHost mine\n")
        self.connections(conn(id="c1", host="web.lan", protocol="ssh", sshKey="~/.ssh/id_work"))
        session.ssh_config_sync(self.conf, self.ssh)
        self.connections(conn(id="c1", host="web.lan", protocol="ssh"))
        self.assertEqual(session.ssh_config_sync(self.conf, self.ssh)["keys"], 0)
        self.assertNotIn("web.lan", self.read("omaremote.conf"))
        self.assertEqual(self.read("config"), "Include omaremote.conf\nHost mine\n")
        self.assertFalse(os.path.exists(os.path.join(self.ssh, "config.omaremote-backup")))

    def keyed(self, terminal):
        self.connections(conn(id="c1", host="web.lan", protocol="ssh", sshKey="~/.ssh/id_work"), terminal=terminal)

    def test_off_by_default_nothing_in_ssh_is_touched(self):
        self.write("config", "Host mine\n")
        with open(self.conf, "w") as f:
            json.dump({"connections": [conn(protocol="ssh", sshKey="~/.ssh/id_work")]}, f)
        self.assertEqual(session.ssh_config_sync(self.conf, self.ssh)["mode"], "off")
        self.assertEqual(sorted(os.listdir(self.ssh)), ["config"])
        self.assertEqual(self.read("config"), "Host mine\n")

    def test_turning_it_off_takes_out_exactly_what_was_added(self):
        original = "# my own comment\nHost mine\n    User me\n"
        self.write("config", original)
        self.keyed(True)
        session.ssh_config_sync(self.conf, self.ssh)
        self.keyed(False)
        self.assertEqual(session.ssh_config_sync(self.conf, self.ssh)["mode"], "off")
        self.assertEqual(self.read("config"), original)
        self.assertFalse(os.path.exists(os.path.join(self.ssh, "omaremote.conf")))

    def test_an_include_added_by_hand_is_left_alone_and_served(self):
        self.write("config", "Host mine\n\nInclude ~/.ssh/omaremote.conf\n")
        self.keyed(False)
        self.assertEqual(session.ssh_config_sync(self.conf, self.ssh)["mode"], "manual")
        self.assertIn("Host web.lan", self.read("omaremote.conf"))
        self.assertEqual(self.read("config"), "Host mine\n\nInclude ~/.ssh/omaremote.conf\n")
        self.keyed(True)  # on as well: still no second Include
        session.ssh_config_sync(self.conf, self.ssh)
        self.assertEqual(self.read("config").lower().count("include"), 1)

    def test_nothing_is_written_while_no_connection_has_a_key(self):
        self.connections(conn(protocol="ssh"))
        self.assertEqual(session.ssh_config_sync(self.conf, self.ssh), {"mode": "auto", "keys": 0, "changed": False})
        self.assertEqual(os.listdir(self.ssh), [])


class Sync(unittest.TestCase):
    NOW = 1_800_000_000_000

    def local(self, *conns, **extra):
        return dict({"connections": list(conns), "groups": {}, "trash": [], "deleted": {}}, **extra)

    def remote(self, *conns, deleted=None, groups=None, system="laptop"):
        return {"format": "omaremote-sync", "version": 1, "system": system, "written": self.NOW,
                "connections": list(conns), "groups": groups or {}, "deleted": deleted or {}}

    def c(self, cid="c1", host="pc.lan", modified=100, **kw):
        return dict({"id": cid, "name": cid, "host": host, "protocol": "rdp", "port": 3389, "modified": modified}, **kw)

    def test_nothing_local_travels(self):
        data = self.local(self.c(username="alice", domain="ACME", credential="k1", savePassword=True,
                                 gatewayUser="gw", gatewayDomain="ACME", extraArgs="/u:alice", sshArgs="-l alice",
                                 lastConnected=5, favourite=True),
                          groups={"Servers": {"credential": "k1", "settings": {"gatewayUser": "gw", "audio": "off"}}})
        out = json.dumps(session.portable(data, "here"))
        for secret in ("alice", "ACME", "k1", "savePassword", "gw", "/u:", "-l ", "lastConnected"):
            self.assertNotIn(secret, out)
        self.assertIn('"favourite": true', out)
        self.assertIn('"audio": "off"', out)

    def test_unlock_on_return_never_travels(self):
        """Signing in again by itself is chosen here: a sync or import file neither sets nor
        clears it, on a connection or a group."""
        data = self.local(self.c(unlockAfter=10), groups={"Servers": {"settings": {"unlockAfter": 5}}})
        self.assertNotIn("unlockAfter", json.dumps(session.portable(data, "here")))
        evil = self.c(modified=200, unlockAfter=1)
        added, _ = session.merge(self.local(), [self.remote(evil)], self.NOW)
        self.assertNotIn("unlockAfter", added["connections"][0])
        merged, _ = session.merge(self.local(self.c(unlockAfter=10)), [self.remote(evil)], self.NOW)
        self.assertEqual(merged["connections"][0].get("unlockAfter"), 10)
        local = self.local(groups={"Servers": {"settings": {"unlockAfter": 5}, "modified": 1}})
        incoming = self.remote(groups={"Servers": {"settings": {"unlockAfter": 1}, "modified": 9}})
        data, _ = session.merge(local, [incoming], self.NOW)
        self.assertEqual(data["groups"]["Servers"]["settings"], {"unlockAfter": 5})

    def test_a_gliff_server_path_never_travels(self):
        """The program ssh runs on the remote is chosen here, like sshArgs: a sync or import file
        never sets it (security review 0.9.0)."""
        data = self.local(self.c(protocol="gliff", gliffServer="~/bin/gliff-server"))
        self.assertNotIn("gliffServer", json.dumps(session.portable(data, "here")))
        evil = self.c(protocol="gliff", modified=200, gliffServer="/tmp/planted")
        merged, _ = session.merge(self.local(self.c(protocol="gliff", gliffServer="~/bin/gliff-server")),
                                  [self.remote(evil)], self.NOW)
        self.assertEqual(merged["connections"][0].get("gliffServer"), "~/bin/gliff-server")
        added, _ = session.merge(self.local(), [self.remote(evil)], self.NOW)
        self.assertNotEqual(added["connections"][0].get("gliffServer"), "/tmp/planted")

    def test_adds_unknown_connections_without_credentials(self):
        data, report = session.merge(self.local(), [self.remote(self.c())], self.NOW)
        self.assertEqual(report["added"], ["c1"])
        self.assertEqual(data["connections"][0]["credential"], "custom")

    def test_an_added_connection_never_takes_its_groups_credentials(self):
        """omarchy-plugin-marketplace#11837: a sync writer could add one for any host to a group
        with a set, and the set's password would go there; the user picks the set here."""
        local = self.local(groups={"Servers": {"credential": "k1", "settings": {}}})
        data, _ = session.merge(local, [self.remote(self.c(group="Servers"))], self.NOW)
        self.assertEqual(data["connections"][0]["credential"], "custom")

    def test_an_added_ssh_connection_never_takes_a_credential_set(self):
        local = self.local(groups={"Servers": {"credential": "k1", "settings": {}}})
        data, _ = session.merge(local, [self.remote(self.c(group="Servers", protocol="ssh", port=22))], self.NOW)
        self.assertEqual(data["connections"][0]["credential"], "custom")

    def test_newer_change_wins_and_local_fields_stay(self):
        local = self.local(self.c(name="old", modified=100, username="alice", credential="custom"))
        data, report = session.merge(local, [self.remote(self.c(name="new", modified=200))], self.NOW)
        self.assertEqual(report["updated"], ["new"])
        self.assertEqual(data["connections"][0]["username"], "alice")
        data, report = session.merge(local, [self.remote(self.c(name="older", modified=50))], self.NOW)
        self.assertEqual(data["connections"][0]["name"], "old")
        self.assertEqual(report["updated"], [])

    def test_same_server_with_another_id_is_one_connection(self):
        local = self.local(self.c("mine", host="PC.lan", modified=100))
        data, report = session.merge(local, [self.remote(self.c("theirs", modified=200))], self.NOW)
        self.assertEqual([c["id"] for c in data["connections"]], ["mine"])
        self.assertEqual(report["updated"], ["theirs"])

    def test_a_duplicate_arrives_as_a_connection_of_its_own(self):
        # Duplicated on the other system: same host and port, another id, both in its file.
        local = self.local(self.c("orig", name="Server", modified=100))
        incoming = self.remote(self.c("orig", name="Server", modified=100),
                               self.c("copy", name="Server (copy)", modified=200))
        data, report = session.merge(local, [incoming], self.NOW)
        self.assertEqual(sorted(c["id"] for c in data["connections"]), ["copy", "orig"])
        self.assertEqual(next(c for c in data["connections"] if c["id"] == "orig")["name"], "Server")
        self.assertFalse(any(c.get("aliases") for c in data["connections"]))
        self.assertEqual(report["added"], ["Server (copy)"])

    def test_a_duplicate_taken_for_its_original_is_split_again(self):
        # What 0.4.3 left on the other system: the copy's data on the original, its id as an alias.
        local = self.local(self.c("orig", name="Server (copy)", modified=200, aliases=["copy"]))
        incoming = self.remote(self.c("orig", name="Server", modified=300),
                               self.c("copy", name="Server (copy)", modified=200))
        data, _ = session.merge(local, [incoming], self.NOW)
        by_id = {c["id"]: c for c in data["connections"]}
        self.assertEqual(sorted(by_id), ["copy", "orig"])
        self.assertNotIn("aliases", by_id["orig"])
        self.assertEqual(by_id["orig"]["name"], "Server")

    def test_an_alias_naming_a_connection_here_is_dropped(self):
        # And on the system where the copy was made: both there, one recorded as the other's alias.
        local = self.local(self.c("orig", modified=200, aliases=["copy"]), self.c("copy", modified=200))
        incoming = self.remote(self.c("orig", name="from there", modified=150, aliases=["copy"]))
        data, report = session.merge(local, [incoming], self.NOW)
        by_id = {c["id"]: c for c in data["connections"]}
        self.assertNotIn("aliases", by_id["orig"])
        self.assertEqual(by_id["copy"]["name"], "copy")  # never overwritten by the original
        self.assertEqual(report["updated"], [])

    def test_with_two_copies_here_a_new_id_for_that_server_is_not_guessed(self):
        local = self.local(self.c("a", modified=100), self.c("b", modified=100))
        data, report = session.merge(local, [self.remote(self.c("z", name="new", modified=300))], self.NOW)
        self.assertEqual(sorted(c["id"] for c in data["connections"]), ["a", "b", "z"])
        self.assertEqual(report["added"], ["new"])

    def test_a_server_known_by_another_id_follows_its_deletion(self):
        local = self.local(self.c("mine", modified=100))
        data, _ = session.merge(local, [self.remote(self.c("theirs", modified=50))], self.NOW)
        self.assertEqual(data["connections"][0]["aliases"], ["theirs"])
        data, report = session.merge(data, [self.remote(deleted={"theirs": 300})], self.NOW)
        self.assertEqual(report["trashed"], ["mine"])

    def test_deletion_goes_to_the_trash_never_out(self):
        local = self.local(self.c(modified=100, username="alice"))
        data, report = session.merge(local, [self.remote(deleted={"c1": 300})], self.NOW)
        self.assertEqual(data["connections"], [])
        self.assertEqual(data["trash"][0]["connection"]["username"], "alice")
        self.assertEqual(data["trash"][0]["from"], "laptop")
        self.assertEqual(report["trashed"], ["c1"])

    def test_a_later_local_change_survives_an_older_deletion(self):
        local = self.local(self.c(modified=500))
        data, _ = session.merge(local, [self.remote(deleted={"c1": 300})], self.NOW)
        self.assertEqual(len(data["connections"]), 1)

    def test_deleted_here_is_not_brought_back_by_an_older_copy(self):
        local = self.local(trash=[{"connection": self.c(modified=100), "deleted": 300, "from": "local"}],
                           deleted={"c1": 300})
        data, report = session.merge(local, [self.remote(self.c(modified=100))], self.NOW)
        self.assertEqual(data["connections"], [])
        self.assertEqual(report["added"] + report["restored"], [])

    def test_a_newer_change_restores_from_the_trash_with_local_fields(self):
        local = self.local(trash=[{"connection": self.c(modified=100, username="alice"), "deleted": 300, "from": "local"}],
                           deleted={"c1": 300})
        data, report = session.merge(local, [self.remote(self.c(name="back", modified=400))], self.NOW)
        self.assertEqual(report["restored"], ["back"])
        self.assertEqual(data["connections"][0]["username"], "alice")
        self.assertEqual(data["trash"], [])
        self.assertNotIn("c1", data["deleted"])

    def test_many_deletions_at_once_wait_for_the_user(self):
        conns = [self.c(f"c{i}", host=f"pc{i}.lan") for i in range(6)]
        doomed = {f"c{i}": 300 for i in range(4)}
        data, report = session.merge(self.local(*conns), [self.remote(deleted=doomed)], self.NOW)
        self.assertEqual(len(data["connections"]), 6)
        self.assertEqual(report["pendingDeletions"][0]["system"], "laptop")
        self.assertEqual(len(report["pendingDeletions"][0]["ids"]), 4)
        allow = saw(report)
        data, report = session.merge(self.local(*conns), [self.remote(deleted=doomed)], self.NOW,
                                     allow_deletions=allow)
        self.assertEqual(len(data["connections"]), 2)
        self.assertEqual(report["pendingDeletions"], [])
        # A system name alone, or another system's ids, allow nothing.
        for old in (("laptop",), [{"system": "tablet", "ids": allow[0]["ids"]}], [{"system": "laptop"}], "laptop", 5):
            data, report = session.merge(self.local(*conns), [self.remote(deleted=doomed)], self.NOW, allow_deletions=old)
            self.assertEqual(len(data["connections"]), 6, old)
            self.assertEqual(len(report["pendingDeletions"][0]["ids"]), 4, old)
        # Later the same system deletes more: only what the user saw goes, the rest waits again.
        more = {f"c{i}": 300 for i in range(5)}
        data, report = session.merge(self.local(*conns), [self.remote(deleted=more)], self.NOW, allow_deletions=allow)
        self.assertEqual(sorted(c["id"] for c in data["connections"]), ["c4", "c5"])
        self.assertEqual(report["pendingDeletions"][0]["ids"], ["c4"])

    def test_groups_merge_but_keep_their_local_credentials(self):
        local = self.local(groups={"Servers": {"credential": "k1", "settings": {"gatewayUser": "gw"}, "modified": 1}})
        incoming = self.remote(groups={"Servers": {"settings": {"audio": "off"}, "modified": 9}})
        data, _ = session.merge(local, [incoming], self.NOW)
        self.assertEqual(data["groups"]["Servers"],
                         {"credential": "k1", "settings": {"audio": "off", "gatewayUser": "gw"}, "modified": 9})

    def test_a_group_deleted_elsewhere_goes_here_too(self):
        local = self.local(groups={"Lab": {"credential": "k1", "settings": {"audio": "off"}, "modified": 100}})
        incoming = dict(self.remote(), deletedGroups={"Lab": 300})
        data, _ = session.merge(local, [incoming], self.NOW)
        self.assertNotIn("Lab", data["groups"])
        self.assertEqual(data["deletedGroups"], {"Lab": 300})
        self.assertIn("deletedGroups", session.portable(data, "here"))

    def test_a_group_changed_here_after_its_deletion_stays(self):
        local = self.local(groups={"Lab": {"credential": "", "settings": {}, "modified": 500}})
        data, _ = session.merge(local, [dict(self.remote(), deletedGroups={"Lab": 300})], self.NOW)
        self.assertIn("Lab", data["groups"])

    def test_a_deleted_group_is_not_brought_back_by_an_older_copy(self):
        local = self.local(deletedGroups={"Lab": 300})
        incoming = self.remote(groups={"Lab": {"settings": {}, "modified": 200}})
        data, _ = session.merge(local, [incoming], self.NOW)
        self.assertNotIn("Lab", data["groups"])
        incoming = self.remote(groups={"Lab": {"settings": {}, "modified": 400}})
        data, _ = session.merge(local, [incoming], self.NOW)
        self.assertIn("Lab", data["groups"])

    def test_a_rename_elsewhere_arrives_as_the_new_group_with_its_connections(self):
        local = self.local(self.c(group="Lab", modified=100),
                           groups={"Lab": {"credential": "", "settings": {"audio": "off"}, "modified": 100}})
        incoming = dict(self.remote(self.c(group="Test", modified=300),
                                    groups={"Test": {"settings": {"audio": "off"}, "modified": 300}}),
                        deletedGroups={"Lab": 300})
        data, _ = session.merge(local, [incoming], self.NOW)
        self.assertEqual(list(data["groups"]), ["Test"])
        self.assertEqual(data["connections"][0]["group"], "Test")

    def test_group_deletions_are_forgotten_with_the_trash(self):
        old = self.NOW - 31 * session.DAY_MS
        data = self.local(deletedGroups={"Old": old, "New": self.NOW})
        session.purge_trash(data, self.NOW)
        self.assertEqual(data["deletedGroups"], {"New": self.NOW})

    def test_a_manual_export_carries_no_group_deletions(self):
        data = self.local(deletedGroups={"Lab": 300})
        self.assertEqual(session.portable(data, "here", "export")["deletedGroups"], {})

    def test_old_files_without_change_times_load(self):
        data, report = session.merge(self.local({"id": "c1", "host": "pc.lan"}),
                                     [self.remote(self.c(name="new", modified=200))], self.NOW)
        self.assertEqual(report["updated"], ["new"])

    def test_trash_is_emptied_after_thirty_days(self):
        old = self.NOW - 31 * session.DAY_MS
        data = self.local(trash=[{"connection": self.c("old"), "deleted": old},
                                 {"connection": self.c("new"), "deleted": self.NOW}],
                          deleted={"old": old, "new": self.NOW})
        self.assertEqual(session.purge_trash(data, self.NOW), ["old"])
        self.assertEqual([t["connection"]["id"] for t in data["trash"]], ["new"])
        self.assertEqual(list(data["deleted"]), ["new"])

    def test_a_manual_import_never_removes(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            conf = os.path.join(d, "connections.json")
            with open(conf, "w") as f:
                json.dump(self.local(self.c(modified=100)), f)
            export = os.path.join(d, "export.json")
            with open(export, "w") as f:
                json.dump(dict(self.remote(self.c("c2", host="other.lan"), deleted={"c1": 999}),
                               format="omaremote-export"), f)
            out = session.import_file(export, conf, self.NOW)
            self.assertEqual(sorted(c["id"] for c in out["data"]["connections"]), ["c1", "c2"])
            with open(export) as f:
                again = session.merge(out["data"], [json.load(f)], self.NOW)[1]
            self.assertEqual(again["added"], [])

    def test_folder_sync_writes_its_own_file_only_when_it_changed(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            folder = os.path.join(d, "Nextcloud")
            os.makedirs(folder)
            conf = os.path.join(d, "connections.json")
            with open(conf, "w") as f:
                json.dump(dict(self.local(self.c(username="alice")),
                               ui={"sync": {"folder": folder, "system": "here"}}), f)
            with open(os.path.join(folder, "laptop.omaremote.json"), "w") as f:
                json.dump(self.remote(self.c("c2", host="other.lan")), f)
            out = session.sync_folder(conf, self.NOW)
            own = os.path.join(folder, "here.omaremote.json")
            with open(own) as f:
                self.assertNotIn("alice", f.read())
            self.assertEqual(out["report"]["added"], ["c2"])
            session.sync_folder(conf, self.NOW + 2500)  # the first round's merge is in the file now: c2 goes out too
            before = os.stat(own).st_mtime_ns
            session.sync_folder(conf, self.NOW + 5000)
            self.assertEqual(os.stat(own).st_mtime_ns, before)

    def test_the_folder_watch_reports_arrived_files_only(self):
        import io, tempfile, threading
        with tempfile.TemporaryDirectory() as d:
            out, done = io.StringIO(), threading.Event()
            t = threading.Thread(target=session.watch_folder, args=(d, out, 0.05, done.is_set))
            t.start()
            time.sleep(0.3)
            session.write_json_atomic(os.path.join(d, "macbook.omaremote.json"), {"a": 1})  # tmp file, then rename
            with open(os.path.join(d, "notes.txt"), "w") as f:
                f.write("not ours")
            time.sleep(0.3)
            done.set()
            t.join(3)
            self.assertEqual(out.getvalue().split(), ["macbook.omaremote.json"])

    def sync_setup(self, d):
        folder = os.path.join(d, "sync")
        os.makedirs(folder)
        conf = os.path.join(d, "connections.json")
        with open(conf, "w") as f:
            json.dump({"connections": [], "ui": {"sync": {"folder": folder, "system": "here"}}}, f)
        return folder, conf

    def test_others_files_are_ordinary_small_files_or_skipped(self):
        # Whoever writes the sync folder: a FIFO would block the round forever, a symlink to
        # /dev/zero or a huge file would eat the memory.
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            folder, conf = self.sync_setup(d)
            os.mkfifo(os.path.join(folder, "fifo.omaremote.json"))
            os.symlink("/dev/zero", os.path.join(folder, "zero.omaremote.json"))
            with open(os.path.join(folder, "big.omaremote.json"), "w") as f:
                f.write('{"pad": "' + "x" * (session.SYNC_MAX_BYTES + 1) + '"}')
            with open(os.path.join(folder, "laptop.omaremote.json"), "w") as f:
                json.dump(self.remote(self.c("c2", host="other.lan")), f)
            out = session.sync_folder(conf, self.NOW)
            self.assertEqual(out["report"]["added"], ["c2"])
            errors = " ".join(out["report"]["errors"])
            for name in ("fifo", "zero", "big"):
                self.assertIn(name + ".omaremote.json", errors)

    def test_a_round_takes_in_at_most_so_many_files(self):
        # marketplace #12587: whoever writes the sync folder could put any number of files there.
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            folder, conf = self.sync_setup(d)
            for i in range(session.SYNC_MAX_PEERS + 1):
                path = os.path.join(folder, f"pc{i:03}.omaremote.json")
                with open(path, "w") as f:
                    json.dump(self.remote(self.c(f"c{i:03}", host=f"pc{i}.lan")), f)
                os.utime(path, (1000 + i, 1000 + i))
            out = session.sync_folder(conf, self.NOW)
            self.assertEqual(len(out["report"]["added"]), session.SYNC_MAX_PEERS)
            self.assertNotIn("c000", out["report"]["added"])  # the oldest file is the one left out
            self.assertIn("1 files skipped", " ".join(out["report"]["errors"]))

    def test_a_folder_of_too_many_files_is_not_read_at_all(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            folder, conf = self.sync_setup(d)
            for i in range(session.SYNC_MAX_SCAN + 1):
                open(os.path.join(folder, f"x{i}.omaremote.json"), "w").close()
            out = session.sync_folder(conf, self.NOW)
            self.assertEqual(out["report"]["added"], [])
            self.assertEqual(len(out["report"]["errors"]), 1)
            self.assertIn("more than", out["report"]["errors"][0])

    # Bytes do not bound how many: 20,000 favourites in 1.8 MB blocked the bar plugin 23 s.
    def test_no_more_connections_than_it_holds(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            folder, conf = self.sync_setup(d)
            half = session.STORE_MAX_CONNECTIONS // 2 + 5
            for p in ("a", "b"):
                with open(os.path.join(folder, f"{p}.omaremote.json"), "w") as f:
                    json.dump(self.remote(*[self.c(f"{p}{i}", host=f"{p}{i}.lan", favourite=True) for i in range(half)],
                                          system=p), f)
            out = session.sync_folder(conf, self.NOW)
            self.assertEqual(len(out["data"]["connections"]), session.STORE_MAX_CONNECTIONS)
            self.assertIn(f"no more than {session.STORE_MAX_CONNECTIONS} connections", " ".join(out["report"]["errors"]))
            self.assertEqual(session.store_counts(out["data"]), [])

    def test_no_more_groups_than_it_holds(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            folder, conf = self.sync_setup(d)
            half = session.STORE_MAX_GROUPS // 2 + 5
            for p in ("a", "b"):
                groups = {f"{p}g{i}": {"settings": {}, "modified": 50} for i in range(half)}
                with open(os.path.join(folder, f"{p}.omaremote.json"), "w") as f:
                    json.dump(self.remote(*[self.c(f"{p}{i}", host=f"{p}{i}.lan", group=f"{p}h{i}") for i in range(half)],
                                          groups=groups, system=p), f)
            out = session.sync_folder(conf, self.NOW)
            self.assertEqual(session.store_counts(out["data"]), [])
            names = set(out["data"]["groups"]) | {c.get("group") for c in out["data"]["connections"] if c.get("group")}
            self.assertEqual(len(names), session.STORE_MAX_GROUPS)

    def test_a_file_holding_more_than_a_library_is_not_read(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            folder, conf = self.sync_setup(d)
            with open(os.path.join(folder, "big.omaremote.json"), "w") as f:
                json.dump(self.remote(*[self.c(f"c{i}", host=f"pc{i}.lan") for i in range(session.STORE_MAX_CONNECTIONS + 1)]), f)
            with open(os.path.join(folder, "gone.omaremote.json"), "w") as f:
                json.dump(self.remote(deleted={f"x{i}": 50 for i in range(session.STORE_MAX_DELETED + 1)}, system="gone"), f)
            out = session.sync_folder(conf, self.NOW)
            self.assertEqual(out["data"]["connections"], [])
            self.assertEqual(sum("not read: it holds more than" in e for e in out["report"]["errors"]), 2)

    # Linear in what arrives: 20,000 against 2000 here took 89 s (the round's deadline is 60 s).
    def test_a_full_round_is_quick(self):
        import time
        local = {"connections": [self.c(f"l{i}", host=f"l{i}.lan", group=f"g{i % 150}") for i in range(session.STORE_MAX_CONNECTIONS)]}
        files = [self.remote(*[self.c(f"p{p}x{i}", host=f"p{p}x{i}.lan") for i in range(1700)],
                             *[self.c(f"l{i}", host=f"l{i}.lan", modified=200) for i in range(0, 2000, 7)],
                             deleted={f"gone{i}": 150 for i in range(5000)}, system=f"p{p}") for p in range(8)]
        calls = [0]
        key = session.connection_key
        def counted(c):
            calls[0] += 1
            return key(c)
        session.connection_key = counted
        try:
            t = time.monotonic()
            data, report = session.merge(local, files, self.NOW)
            took = time.monotonic() - t
        finally:
            session.connection_key = key
        self.assertEqual(len(report["updated"]), 286)
        self.assertLess(calls[0], 200000)  # about 2 per connection seen, not one per pair
        self.assertLess(took, 10)

    # A file of fresh deletion ids every round grew connections.json past what is read (17.6 MiB
    # after 25 rounds of 20,000): only deletions of what is known here are kept.
    def test_deletions_of_unknown_ids_are_not_kept(self):
        import tempfile, uuid
        with tempfile.TemporaryDirectory() as d:
            folder, conf = self.sync_setup(d)
            with open(conf) as f:
                raw = json.load(f)
            raw["connections"] = [self.c("c1", host="one.lan"), self.c("c2", host="two.lan")]
            raw["trash"] = [{"connection": self.c("t1", host="three.lan"), "deleted": self.NOW - 5000}]
            with open(conf, "w") as f:
                json.dump(raw, f)
            for round_ in range(30):
                gone = {uuid.uuid4().hex[:20]: self.NOW - 1000 for _ in range(session.STORE_MAX_DELETED - 2)}
                gone.update({"t1": self.NOW - 1000, "../x": self.NOW - 1000})
                with open(os.path.join(folder, "peer.omaremote.json"), "w") as f:
                    json.dump(self.remote(deleted=gone, system="peer"), f)
                out = session.sync_folder(conf, self.NOW + round_)
                raw.update(out["data"])
                with open(conf, "w") as f:
                    json.dump(raw, f)
            self.assertEqual(set(raw["deleted"]), {"t1"})
            self.assertLess(os.path.getsize(conf), 64 << 10)
            self.assertEqual(session.store_counts(raw), [])

    def test_deletions_of_unknown_groups_are_not_kept(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            folder, conf = self.sync_setup(d)
            with open(conf) as f:
                raw = json.load(f)
            raw["connections"] = [self.c("c1", group="Lab")]
            with open(conf, "w") as f:
                json.dump(raw, f)
            with open(os.path.join(folder, "peer.omaremote.json"), "w") as f:
                json.dump(dict(self.remote(system="peer"), deletedGroups={"Lab": self.NOW - 1000, "Nowhere": self.NOW - 1000}), f)
            out = session.sync_folder(conf, self.NOW)
            self.assertEqual(set(out["data"]["deletedGroups"]), {"Lab"})

    # Never had here, deleted on one system, still listed by a stale one: not taken in, whichever
    # file the round reads first (dropping the relay of unknown deletions made it depend on order).
    def test_a_deletion_elsewhere_wins_over_a_stale_copy_in_either_order(self):
        gone = self.remote(deleted={"c-x": 500}, groups={}, system="a")
        gone["deletedGroups"] = {"Old": 500}
        stale = self.remote(self.c("c-x", host="x.lan", modified=100, group="Old"),
                            groups={"Old": {"settings": {}, "modified": 100}}, system="d")
        for files in ((gone, stale), (stale, gone)):
            data, report = session.merge({"connections": []}, json.loads(json.dumps(files)), self.NOW)
            self.assertEqual(report["added"], [], [f["system"] for f in files])
            self.assertEqual(data["connections"], [])
            self.assertNotIn("Old", data["groups"])
            self.assertNotIn("c-x", data["deleted"])

    def test_a_library_with_too_many_deletions_is_cut_not_refused(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            conf = os.path.join(d, "connections.json")
            n = session.STORE_MAX_DELETED + 10
            with open(conf, "w") as f:
                json.dump({"connections": [self.c("c1")], "deleted": {f"x{i}": i for i in range(n)}}, f)
            data = session.read_store("connections", conf)["data"]
            self.assertEqual(len(data["deleted"]), session.STORE_MAX_DELETED)
            self.assertNotIn("x0", data["deleted"])

    def test_deletions_keep_the_newest(self):
        n = session.STORE_MAX_DELETED + 5
        data = {"deleted": {f"c{i}": self.NOW - i for i in range(n)}, "deletedGroups": {}}
        session.purge_trash(data, self.NOW)
        self.assertEqual(len(data["deleted"]), session.STORE_MAX_DELETED)
        self.assertNotIn(f"c{n - 1}", data["deleted"])

    def test_the_trash_keeps_the_newest(self):
        n = session.STORE_MAX_TRASH + 3
        data = {"trash": [{"connection": {"id": f"c{i}"}, "deleted": self.NOW - i} for i in range(n)]}
        gone = session.purge_trash(data, self.NOW)
        self.assertEqual(len(data["trash"]), session.STORE_MAX_TRASH)
        self.assertEqual(gone, [f"c{i}" for i in range(session.STORE_MAX_TRASH, n)])

    def test_read_favourites_is_bounded_and_only_what_the_bar_shows(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            conf = os.path.join(d, "connections.json")
            conns = [self.c(f"c{i}", favourite=i % 2 == 0, username="alice") for i in range(2 * session.FAVOURITES_MAX + 40)]
            with open(conf, "w") as f:
                json.dump({"connections": conns}, f)
            out = session.read_store("favourites", conf)
            self.assertEqual(len(out["favourites"]), session.FAVOURITES_MAX)
            self.assertEqual(out["more"], 20)
            self.assertEqual(out["favourites"][0], {"id": "c0", "name": "c0", "host": "pc.lan", "protocol": "rdp"})
            self.assertTrue(out["exists"])
            # A favourite the bar could not open (no id, or one of another kind) is not one.
            with open(conf, "w") as f:
                json.dump({"connections": [self.c("c1", favourite=True), dict(self.c("x"), id=7, favourite=True)]}, f)
            self.assertEqual([c["id"] for c in session.read_store("favourites", conf)["favourites"]], ["c1"])
            with open(conf, "w") as f:
                json.dump({"connections": [self.c(f"c{i}") for i in range(session.STORE_MAX_CONNECTIONS + 1)]}, f)
            with self.assertRaises(ValueError):
                session.read_store("connections", conf)
            self.assertEqual(session.read_store("connections", os.path.join(d, "none.json")),
                             {"exists": False, "data": {}})

    def test_what_slips_past_the_bounds_still_answers(self):
        import io
        out = io.StringIO()
        real = session.main
        def deep(argv):
            print("partial")
            raise RecursionError("maximum recursion depth exceeded")
        session.main = deep
        try:
            self.assertEqual(session.run_bounded(["omaremote-session", "sync"], out), 1)
        finally:
            session.main = real
        self.assertEqual(json.loads(out.getvalue()), {"error": "sync: nested too deeply"})

    def test_an_answer_above_its_limit_is_never_printed(self):
        import io
        out = io.StringIO()
        old = dict(session.ANSWER_LIMITS)
        try:
            session.ANSWER_LIMITS["paths"] = 10
            self.assertEqual(session.run_bounded(["omaremote-session", "paths"], out), session.ANSWER_TOO_LARGE)
            self.assertEqual(json.loads(out.getvalue()), {"error": "the answer takes more than 10 bytes"})
            session.ANSWER_LIMITS["paths"] = 64 << 10
            out = io.StringIO()
            self.assertEqual(session.run_bounded(["omaremote-session", "paths"], out), 0)
            self.assertIn("connections", json.loads(out.getvalue()))
        finally:
            session.ANSWER_LIMITS.clear()
            session.ANSWER_LIMITS.update(old)

    def test_deep_nesting_is_a_broken_file_not_a_crash(self):
        # json.loads raises RecursionError (not a ValueError): sync stopped with a traceback.
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            folder, conf = self.sync_setup(d)
            with open(os.path.join(folder, "deep.omaremote.json"), "w") as f:
                f.write("[" * 200000)
            with open(os.path.join(folder, "laptop.omaremote.json"), "w") as f:
                json.dump(self.remote(self.c("c2", host="other.lan")), f)
            out = session.sync_folder(conf, self.NOW)
            self.assertEqual(out["report"]["added"], ["c2"])
            self.assertIn("deep.omaremote.json: nested too deeply", out["report"]["errors"])

    def test_a_deep_value_in_a_connection_is_never_merged(self):
        # 2000 levels: Python parses it, the window's JSON.parse (at most 1024) did not, every round.
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            folder, conf = self.sync_setup(d)
            remote = self.remote(self.c("x1", host="h.example", zz="DEEP"))
            with open(os.path.join(folder, "deep.omaremote.json"), "w") as f:
                f.write(json.dumps(remote).replace('"DEEP"', "[" * 2000 + "]" * 2000))
            out = session.sync_folder(conf, self.NOW)
            self.assertEqual(out["report"]["added"], [])
            self.assertIn("deep.omaremote.json: nested too deeply", out["report"]["errors"])

    def test_our_own_file_too_large_for_others_is_said(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            folder, conf = self.sync_setup(d)
            with open(conf) as f:
                raw = json.load(f)
            raw["connections"] = [self.c("c1", notes="x" * session.SYNC_PEER_MAX_BYTES)]
            with open(conf, "w") as f:
                json.dump(raw, f)
            out = session.sync_folder(conf, self.NOW)
            self.assertIn("other systems do not read it", " ".join(out["report"]["errors"]))

    def test_the_sync_command_caps_its_memory_and_answers_when_it_runs_out(self):
        import contextlib
        import io
        import resource
        from unittest import mock
        def oom(**kw):
            raise MemoryError
        out, limits = io.StringIO(), []
        with mock.patch.object(session, "migrate_legacy", lambda: None), \
                mock.patch.object(session, "sync_folder", oom), \
                mock.patch.object(resource, "setrlimit", lambda kind, lim: limits.append((kind, lim))), \
                contextlib.redirect_stdout(out):
            self.assertEqual(session.main(["omaremote-session", "sync"]), 1)
        self.assertEqual(limits[0][0], resource.RLIMIT_DATA)
        self.assertLessEqual(limits[0][1][0], session.FOREIGN_MAX_MEMORY)
        self.assertIn("out of memory", json.loads(out.getvalue())["error"])

    def test_a_malformed_allowance_in_the_environment_allows_nothing_and_the_round_runs(self):
        import contextlib
        import io
        import resource
        from unittest import mock
        asked = []

        def fake(**kw):
            asked.append(kw)
            return {"data": {}, "report": {}}
        good = [{"id": "c1", "key": "k"}]
        for name, key in (("OMAREMOTE_ALLOW_ADDRESS", "allow_address"), ("OMAREMOTE_ALLOW_DELETIONS", "allow_deletions")):
            for value, expect in (("notjson", ()), ("5", ()), ('"c1"', ()), ('{"a": 1}', ()), ("null", ()), ("", ()),
                                  (json.dumps(good), tuple(good))):
                asked.clear()
                out = io.StringIO()
                with mock.patch.dict(os.environ, {name: value}), mock.patch.object(session, "migrate_legacy", lambda: None), \
                        mock.patch.object(session, "sync_folder", fake), \
                        mock.patch.object(resource, "setrlimit", lambda kind, lim: None), \
                        contextlib.redirect_stdout(out):
                    self.assertEqual(session.main(["omaremote-session", "sync"]), 0, (name, value))
                self.assertEqual(asked[0][key], expect, (name, value))
                json.loads(out.getvalue())
        # Entries of the wrong kind inside a list allow nothing either (and do not stop the merge).
        local = {"connections": [], "groups": {}, "trash": [], "deleted": {}}
        for junk in ([5, None, "x", [1], {"id": ["c1"], "key": {}}, {"system": 3, "ids": "c1"}],):
            session.merge(local, [], 1000, allow_deletions=junk, allow_address=junk)

    def test_a_round_takes_in_at_most_so_many_bytes_in_all(self):
        # Each file under its own limit, together over the round's: the rest is not even parsed.
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            folder, conf = self.sync_setup(d)
            pad = "x" * (session.SYNC_PEER_MAX_BYTES - 4096)
            count = session.SYNC_PEERS_MAX_BYTES // session.SYNC_PEER_MAX_BYTES + 1
            for i in range(count):
                remote = self.remote(self.c(f"c{i}", host=f"pc{i}.lan"))
                remote["pad"] = pad
                path = os.path.join(folder, f"pc{i}.omaremote.json")
                with open(path, "w") as f:
                    json.dump(remote, f)
                os.utime(path, (1000 + i, 1000 + i))
            out = session.sync_folder(conf, self.NOW)
            self.assertEqual(sorted(out["report"]["added"]), [f"c{i}" for i in range(1, count)])
            self.assertIn("1 files skipped: other systems' files take more than", " ".join(out["report"]["errors"]))

    def test_an_import_file_is_held_to_what_sync_takes(self):
        # import_file is the same data path as sync, from a file someone may have sent.
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            folder, conf = self.sync_setup(d)
            path = os.path.join(d, "export.json")
            remote = self.remote(self.c("c2", host="other.lan"))
            remote["pad"] = "x" * session.SYNC_PEER_MAX_BYTES
            with open(path, "w") as f:
                json.dump(remote, f)
            with self.assertRaises(ValueError):
                session.import_file(path, conf, self.NOW)

    def test_the_answer_to_the_window_is_bounded(self):
        self.assertEqual(json.loads(session.answer_json({"data": {}})), {"data": {}})
        with self.assertRaises(ValueError):
            session.answer_json({"pad": "x" * session.ANSWER_MAX_BYTES})

    def test_our_file_is_as_readable_as_any_the_user_writes(self):
        # mkstemp makes 0600: a sync folder shared by two accounts on one machine needs the umask's.
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            old = os.umask(0o022)
            try:
                session.write_json_atomic(os.path.join(d, "a.json"), {})
            finally:
                os.umask(old)
            self.assertEqual(os.stat(os.path.join(d, "a.json")).st_mode & 0o777, 0o644)

    def test_a_planted_symlink_never_redirects_our_write(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            folder, conf = self.sync_setup(d)
            victim = os.path.join(d, "victim.txt")
            with open(victim, "w") as f:
                f.write("mine\n")
            os.symlink(victim, os.path.join(folder, ".here.omaremote.json.tmp"))
            os.symlink(victim, os.path.join(folder, "here.omaremote.json"))
            session.sync_folder(conf, self.NOW)
            with open(victim) as f:
                self.assertEqual(f.read(), "mine\n")
            own = os.path.join(folder, "here.omaremote.json")
            self.assertFalse(os.path.islink(own))
            self.assertEqual(session.read_json_file(own)["format"], "omaremote-sync")

    def test_a_missing_sync_folder_is_an_error_not_a_new_folder(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            conf = os.path.join(d, "connections.json")
            with open(conf, "w") as f:
                json.dump({"ui": {"sync": {"folder": os.path.join(d, "not-mounted")}}}, f)
            with self.assertRaises(ValueError):
                session.sync_folder(conf, self.NOW)
            self.assertFalse(os.path.exists(os.path.join(d, "not-mounted")))


class Views(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.dir = tempfile.mkdtemp()
        self.saved = (session.RUNTIME_DIR, session.SESSIONS_DIR, session.CHANGES)
        session.RUNTIME_DIR = self.dir
        session.SESSIONS_DIR = os.path.join(self.dir, "sessions")
        session.CHANGES = os.path.join(self.dir, "changes")

    def tearDown(self):
        import shutil
        session.RUNTIME_DIR, session.SESSIONS_DIR, session.CHANGES = self.saved
        shutil.rmtree(self.dir)

    def record(self, **kw):
        state = dict({"id": "s1", "connection": "c1", "state": "connected", "tab": True,
                      "supervisor": os.getpid(), "view": "tab", "viewer": None, "started": 1}, **kw)
        session.write_session(state)
        return state

    def listed(self):
        return {s["id"]: s for s in session.list_sessions()}["s1"]

    def test_the_supervisor_and_the_window_never_undo_each_other(self):
        # Both rewrite sessions/s1.json, from separate processes, at the same moment: the record
        # stays whole, the supervisor's state and the window's view both survive.
        import multiprocessing as mp
        ctx = mp.get_context("fork")
        for trial in range(40):
            self.record(state="connecting", view="tab")
            sup = ctx.Process(target=lambda: [session.write_session({"id": "s1", "state": "connected", "n": i})
                                              for i in range(3)])
            win = ctx.Process(target=lambda: [session.set_view("s1", "window", 4242) for _ in range(3)])
            win.start()
            sup.start()
            sup.join(10)
            win.join(10)
            self.assertEqual((sup.exitcode, win.exitcode), (0, 0))
            with open(os.path.join(session.SESSIONS_DIR, "s1.json")) as f:
                rec = json.load(f)
            self.assertEqual((rec["state"], rec["view"], rec["viewer"]), ("connected", "window", 4242))
        self.assertEqual(sorted(os.listdir(session.SESSIONS_DIR)), [".lock", "s1.json"])

    def _orphan(self):
        """A process that is not this one's child (the system reaps it), as a session's is not."""
        import subprocess
        out = subprocess.run(["sh", "-c", "sleep 30 >/dev/null 2>&1 & echo $!"], capture_output=True, text=True)
        return int(out.stdout)

    def test_stop_leaves_a_reused_pid_alone(self):
        import signal
        pid = self._orphan()
        try:
            # The record names this pid, but a process that started at another time: someone else's now.
            self.record(pid=pid, pidStart="1")
            session.stop("s1")
            time.sleep(0.3)
            self.assertTrue(session._alive(pid))
            self.record(pid=pid, pidStart=session.proc_start(pid))
            self.assertEqual(session.stop("s1"), 0)
            self.assertFalse(session._alive(pid))
        finally:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    def test_stop_wait_stops_a_session_that_is_not_there_yet(self):
        # Launched a moment ago: no record, then one whose client does not run yet, then the client.
        pid = self._orphan()
        alive = {"supervisorStart": session.proc_start(os.getpid())}
        steps = [threading.Timer(0.3, lambda: self.record(state="connecting", pid=0, **alive)),
                 threading.Timer(0.8, lambda: self.record(state="connecting", pid=pid,
                                                          pidStart=session.proc_start(pid), **alive))]
        try:
            for t in steps:
                t.start()
            self.assertEqual(session.stop_launched("s1"), 0)
            self.assertFalse(session._alive(pid))
        finally:
            for t in steps:
                t.join()
            try:
                os.kill(pid, 9)
            except ProcessLookupError:
                pass

    def test_stop_wait_gives_up_on_a_launch_that_never_came_or_is_over(self):
        with mock.patch.object(session, "STOP_WAIT_RECORD", 0.2):
            self.assertEqual(session.stop_launched("s1"), 1)
        self.record(state="failed", pid=0)
        self.assertEqual(session.stop_launched("s1"), 1)
        self.record(state="connecting", pid=0, supervisorStart="1")  # its supervisor is gone
        self.assertEqual(session.stop_launched("s1"), 1)
        self.assertEqual(session.stop_launched("../s1"), 1)

    def test_launch_takes_only_a_new_session_id_of_its_own_form(self):
        sid = "20261228-120000-0a1b2c"
        self.record(id=sid)
        with mock.patch.object(session, "find_connection", side_effect=AssertionError("went on")), \
                contextlib.redirect_stderr(io.StringIO()):
            for bad in (sid, "", "../x", "s-new", "20261228-120000-0A1B2C", sid + "\n"):
                self.assertEqual(session.launch("web", None, bad), 2)

    def test_the_command_line_reaches_launch_and_stop(self):
        sid = "20261228-120000-0a1b2c"
        with mock.patch.object(session, "migrate_legacy"), mock.patch.object(session, "launch") as launch, \
                mock.patch.object(session, "stop") as stop, mock.patch.object(session, "stop_launched") as wait:
            session.main(["x", "launch", "c-1", "--tab", "800x600@100", "--session", sid])
            session.main(["x", "launch", "c-1"])
            session.main(["x", "stop", sid, "--wait"])
            session.main(["x", "stop", "s1"])
        self.assertEqual(launch.call_args_list, [mock.call("c-1", {"width": 800, "height": 600, "scale": 100}, sid),
                                                 mock.call("c-1", None, None)])
        wait.assert_called_once_with(sid)
        stop.assert_called_once_with("s1")

    def test_launch_gives_the_session_the_id_asked_for(self):
        sid, out = "20261228-120000-0a1b2c", io.StringIO()
        with mock.patch.object(session, "find_connection", return_value={"id": "c-1", "host": "h"}), \
                mock.patch.object(session, "load_connections", return_value=[]), \
                mock.patch.object(session.os, "fork", return_value=1), \
                mock.patch.object(session.os, "waitpid"), contextlib.redirect_stdout(out):
            self.assertEqual(session.launch("c-1", None, sid), 0)
        self.assertEqual(out.getvalue(), sid + "\n")

    def test_a_fifo_at_the_stop_marker_never_holds_up_a_stop(self):
        pid = self._orphan()
        try:
            self.record(pid=pid, pidStart=session.proc_start(pid))
            os.mkfifo(os.path.join(session.SESSIONS_DIR, "s1.stop"))
            self.assertEqual(session.stop("s1"), 0)
            self.assertFalse(session._alive(pid))
        finally:
            try:
                os.kill(pid, 9)
            except ProcessLookupError:
                pass

    def test_stop_never_signals_another_users_process(self):
        # pid 1 is root's; a record from before start times were kept (none) still gets no signal.
        self.record(pid=1)
        self.assertEqual(session.stop("s1"), 0)
        self.assertFalse(session.signal_recorded(1, None, 0))
        self.assertFalse(session._alive(os.getpid(), ""))

    def test_a_reused_supervisor_pid_is_not_alive(self):
        self.record(supervisorStart="1")
        self.assertEqual(self.listed()["state"], "failed")
        self.record(supervisorStart=session.proc_start(os.getpid()))
        self.assertEqual(self.listed()["state"], "connected")

    def test_supervisor_rewrite_keeps_the_window_view(self):
        state = self.record()
        self.assertTrue(session.set_view("s1", "window", os.getpid()))
        state["state"] = "connected"   # the supervisor's copy still says view "tab"
        session.write_session(state)
        self.assertEqual((self.listed()["view"], self.listed()["viewer"]), ("window", os.getpid()))

    def test_a_closed_window_hands_its_session_back_to_the_tabs(self):
        self.record()
        session.set_view("s1", "window", 2 ** 22 + 12345)   # no such process
        self.assertEqual(self.listed()["view"], "tab")

    def test_freerdp_window_sessions_stay_windows(self):
        self.record(tab=False, view="window")
        self.assertEqual(self.listed()["view"], "window")

    def test_old_records_get_a_view(self):
        state = self.record()
        del state["view"], state["viewer"]
        with open(session._session_path("s1"), "w") as f:
            json.dump(state, f)
        self.assertEqual(self.listed()["view"], "tab")

    def test_unknown_session(self):
        self.assertFalse(session.set_view("nope", "tab"))


class FloatSize(unittest.TestCase):
    def test_ninety_percent_in_logical_pixels(self):
        self.assertEqual(session.float_size({"width": 2560, "height": 1600, "scale": 1.0}, 90), (2304, 1440))
        self.assertEqual(session.float_size({"width": 3840, "height": 2160, "scale": 2.0}, 90), (1728, 972))

    def test_rotated_monitor(self):
        self.assertEqual(session.float_size({"width": 1920, "height": 1080, "scale": 1, "transform": 1}, 50), (540, 960))

    def test_unknown_monitor_falls_back(self):
        self.assertEqual(session.float_size({}, 90), (1728, 972))


# Stands in for hyprctl: logs each call to $HYPR_LOG, knows one window (pid 4242) on one monitor,
# and answers a batch with $HYPR_BATCH ("ok", or "error" for a Hyprland without the Lua dispatchers).
FAKE_HYPRCTL = """#!/usr/bin/env python3
import json, os, sys
with open(os.environ["HYPR_LOG"], "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
if sys.argv[1:2] == ["clients"]:
    print(os.environ.get("HYPR_CLIENTS") or json.dumps([{"pid": 4242, "address": "0xabc", "monitor": 0, "floating": False}]))
elif sys.argv[1:2] == ["monitors"]:
    print(os.environ.get("HYPR_MONITORS") or json.dumps([{"id": 0, "width": 2000, "height": 1000, "scale": 1}]))
elif sys.argv[1:2] == ["--batch"]:
    print(os.environ.get("HYPR_BATCH", "ok"))
"""


class Placing(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        fake = os.path.join(self.dir, "hyprctl")
        with open(fake, "w") as f:
            f.write(FAKE_HYPRCTL)
        os.chmod(fake, 0o755)
        self.log = os.path.join(self.dir, "calls")
        self.env = {"PATH": self.dir + os.pathsep + os.environ["PATH"], "HYPR_LOG": self.log,
                    "XDG_CONFIG_HOME": os.path.join(self.dir, "config")}  # no window rules of the user's
        self.saved = {k: os.environ.get(k) for k in list(self.env) + ["HYPR_BATCH", "HYPR_CLIENTS", "HYPR_MONITORS"]}
        os.environ.update(self.env)

    def tearDown(self):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.dir)

    def calls(self):
        with open(self.log) as f:
            return [json.loads(line) for line in f]

    def test_float_size_and_centre_in_one_batch(self):
        self.assertTrue(session.float_window(4242))
        batches = [c for c in self.calls() if c[0] == "--batch"]
        self.assertEqual(len(batches), 1)
        steps = batches[0][1].split(" ; ")
        self.assertEqual([s.split("(")[0] for s in steps],
                         ["dispatch hl.dsp.window.float", "dispatch hl.dsp.window.resize", "dispatch hl.dsp.window.center"])
        self.assertIn("x = 1800, y = 900", steps[1])

    def test_older_hyprland_gets_the_classic_batch(self):
        os.environ["HYPR_BATCH"] = "error: unknown dispatcher"
        session.float_window(4242)
        batches = [c[1] for c in self.calls() if c[0] == "--batch"]
        self.assertEqual(len(batches), 2)
        self.assertEqual(batches[1], "dispatch setfloating address:0xabc ; "
                                     "dispatch resizewindowpixel exact 1800 900,address:0xabc ; dispatch centerwindow")

    # Hotkey windows: 90% of the monitor, flush with the top of what the bar leaves free.
    LAPTOP = {"id": 0, "x": 0, "y": 0, "width": 3456, "height": 2234, "scale": 2, "reserved": [0, 32, 0, 0]}
    BIG = {"id": 1, "x": 1728, "y": 0, "width": 3840, "height": 2160, "scale": 1.25, "reserved": [0, 26, 0, 0]}

    def test_hanging_is_centred_under_the_bar(self):
        self.assertEqual(session.hang_rect(self.BIG), (1882, 25, 2764, 1555))
        self.assertEqual(session.hang_rect(self.LAPTOP), (86, 32, 1555, 1005))

    def test_the_top_border_stays_behind_the_bar_at_every_scale(self):
        # The bar ends on a whole screen pixel; the window's first row may not start below that one.
        for scale in (1, 1.066667, 1.2, 1.25, 1.333333, 1.5, 1.6, 1.75, 1.8, 2, 2.4, 3):
            for bar in (24, 26, 27, 30, 32, 33, 37):
                monitor = {"width": 3840, "height": 2160, "scale": scale, "reserved": [0, bar, 0, 0]}
                y = session.hang_rect(monitor)[1]
                self.assertLessEqual(round(y * scale), int(bar * scale + 1e-6), (scale, bar))
                self.assertLessEqual(bar - y, 1, (scale, bar))  # not further up than needed

    def test_at_a_whole_scale_the_window_starts_right_at_the_bar(self):
        self.assertEqual(session.hang_rect(dict(self.BIG, scale=1))[1], 26)
        self.assertEqual(session.hang_rect(dict(self.BIG, scale=1.5))[1], 26)
        self.assertEqual(session.hang_rect(self.LAPTOP)[1], 32)

    def test_hanging_centres_in_what_a_side_bar_leaves_free(self):
        monitor = dict(self.BIG, reserved=[100, 0, 0, 0])
        x, y, width, _ = session.hang_rect(monitor)
        self.assertEqual((x - 1728 - 100, y), ((3072 - 100 - width) // 2, 0))

    def test_hanging_never_reaches_past_the_free_area(self):
        monitor = dict(self.LAPTOP, reserved=[0, 300, 0, 0])
        self.assertEqual(session.hang_rect(monitor)[3], 1117 - 300)

    def test_hanging_counts_a_turned_monitor_and_one_without_a_bar(self):
        self.assertEqual(session.hang_rect({"x": 0, "y": 0, "width": 1000, "height": 2000, "scale": 1, "transform": 1}),
                         (100, 0, 1800, 900))

    def hotkey_batch(self, window, focused, here=False):
        monitors = [dict(self.LAPTOP, focused=focused == 0), dict(self.BIG, focused=focused == 1)]
        if here:
            monitors[focused]["specialWorkspace"] = {"name": "special:omaremote-c1"}
        os.environ["HYPR_MONITORS"] = json.dumps(monitors)
        session.show_hotkey(window, "omaremote-c1")
        batches = [c[1] for c in self.calls() if c[0] == "--batch"]
        self.assertEqual(len(batches), 1)  # one round trip: nothing is seen half done
        return [s[len("dispatch "):] for s in batches[0].split(" ; ")]

    def test_a_new_hotkey_window_is_in_place_before_it_slides_in(self):
        window = {"pid": 4242, "address": "0xabc", "monitor": 1, "floating": False, "workspace": {"name": "22"}}
        steps = self.hotkey_batch(window, 1)
        names = [s.split("(")[0].replace("hl.dsp.", "") for s in steps]
        self.assertEqual(names, ["window.float", "window.resize", "window.move", "window.move",
                                 "workspace.toggle_special", "window.resize", "window.move", "focus"])
        self.assertIn("x = 2764, y = 1555", steps[1])
        self.assertIn("x = 1882, y = 25", steps[2])
        self.assertIn('workspace = "special:omaremote-c1", follow = false', steps[3])
        self.assertIn("omaremote-c1", steps[4])

    def test_shown_on_another_monitor_it_is_placed_for_that_one_first(self):
        # Hidden on the big screen, toggled on the laptop: Hyprland keeps the place on the monitor,
        # so the position counts from the big screen, and the size is the laptop's already.
        window = {"pid": 4242, "address": "0xabc", "monitor": 1, "floating": True,
                  "workspace": {"name": "special:omaremote-c1"}}
        steps = self.hotkey_batch(window, 0)
        self.assertIn("x = 1555, y = 1005", steps[0])
        self.assertIn("x = %d, y = 32" % (86 + 1728), steps[1])
        self.assertIn("toggle_special", steps[2])
        self.assertIn("x = 86, y = 32", steps[4])

    def test_already_showing_here_it_is_not_toggled_away(self):
        window = {"pid": 4242, "address": "0xabc", "monitor": 1, "floating": True,
                  "workspace": {"name": "special:omaremote-c1"}}
        steps = self.hotkey_batch(window, 1, here=True)
        self.assertEqual([s.split("(")[0].replace("hl.dsp.", "") for s in steps],
                         ["window.resize", "window.move", "focus"])

    def test_older_hyprland_gets_the_same_steps_classic(self):
        os.environ["HYPR_BATCH"] = "error: unknown dispatcher"
        os.environ["HYPR_MONITORS"] = json.dumps([dict(self.BIG, focused=True)])
        session.show_hotkey({"pid": 4242, "address": "0xabc", "monitor": 1, "floating": True,
                             "workspace": {"name": "special:omaremote-c1"}}, "omaremote-c1")
        classic = [c[1] for c in self.calls() if c[0] == "--batch"][1].split(" ; ")
        self.assertEqual(classic[:3], ["dispatch resizewindowpixel exact 2764 1555,address:0xabc",
                                       "dispatch movewindowpixel exact 1882 25,address:0xabc",
                                       "dispatch togglespecialworkspace omaremote-c1"])

    def test_leaving_fullscreen_a_hotkey_window_hangs_again_and_others_centre(self):
        os.environ["HYPR_MONITORS"] = json.dumps([dict(self.BIG, id=0)])
        os.environ["HYPR_CLIENTS"] = json.dumps([{"pid": 4242, "address": "0xabc", "monitor": 0, "floating": True,
                                                  "workspace": {"name": "special:omaremote-c1"}}])
        self.assertTrue(session.center_window(4242))
        calls = " ".join(str(c) for c in self.calls())
        self.assertIn("x = 1882, y = 25", calls)
        self.assertNotIn("center", calls)
        open(self.log, "w").close()
        os.environ["HYPR_CLIENTS"] = json.dumps([{"pid": 4242, "address": "0xabc", "monitor": 0, "floating": True,
                                                  "workspace": {"name": "3"}}])
        self.assertTrue(session.center_window(4242))
        self.assertIn("window.center", " ".join(str(c) for c in self.calls()))

    def test_no_monitor_known_a_hotkey_window_stays_where_it_is(self):
        # hang_rect on no monitor gives 0,0 at a default size: possibly another monitor.
        os.environ["HYPR_MONITORS"] = "[]"
        os.environ["HYPR_CLIENTS"] = json.dumps([{"pid": 4242, "address": "0xabc", "monitor": 0, "floating": True,
                                                  "workspace": {"name": "special:omaremote-c1"}}])
        self.assertTrue(session.center_window(4242))
        self.assertEqual([c for c in self.calls() if c[0] == "--batch"], [])

    def test_no_monitor_known_a_hotkey_window_still_shows_and_takes_focus(self):
        steps = self.hotkey_batch_with_monitors("[]")
        self.assertEqual([s.split("(")[0].replace("hl.dsp.", "") for s in steps],
                         ["window.move", "workspace.toggle_special", "focus"])
        self.assertIn('workspace = "special:omaremote-c1"', steps[0])

    def test_no_focused_monitor_a_hotkey_window_is_not_placed_either(self):
        steps = self.hotkey_batch_with_monitors(json.dumps([dict(self.BIG, focused=False)]))
        self.assertEqual([s.split("(")[0].replace("hl.dsp.", "") for s in steps],
                         ["window.move", "workspace.toggle_special", "focus"])

    def hotkey_batch_with_monitors(self, monitors):
        os.environ["HYPR_MONITORS"] = monitors
        session.show_hotkey({"pid": 4242, "address": "0xabc", "monitor": 1, "floating": False,
                             "workspace": {"name": "22"}}, "omaremote-c1")
        batches = [c[1] for c in self.calls() if c[0] == "--batch"]
        self.assertEqual(len(batches), 1)
        return [s[len("dispatch "):] for s in batches[0].split(" ; ")]

    def test_a_new_hotkey_window_is_placed_in_one_batch_ending_in_focus(self):
        from unittest import mock
        os.environ["HYPR_MONITORS"] = json.dumps([dict(self.BIG, id=0, focused=True)])
        sessions = os.path.join(self.dir, "sessions")
        os.mkdir(sessions)
        sid = "20261103-120000-abcdef"
        with open(os.path.join(sessions, sid + ".json"), "w") as f:
            json.dump({"connection": "c1"}, f)
        conn = {"id": "c1", "protocol": "rdp", "openIn": "hotkey", "display": "fullscreen"}  # hotkey wins
        with mock.patch.object(session, "SESSIONS_DIR", sessions), \
                mock.patch.object(session, "load_connections", return_value=[conn]), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertTrue(session.place_window(sid, "4242"))
        self.assertEqual(out.getvalue(), "ready\n")
        batches = [c[1] for c in self.calls() if c[0] == "--batch"]
        self.assertEqual(len(batches), 1)
        steps = [s[len("dispatch "):] for s in batches[0].split(" ; ")]
        self.assertEqual(steps[0].split("(")[0], "hl.dsp.window.float")
        self.assertIn('workspace = "special:omaremote-c1", follow = false', " ".join(steps))
        self.assertIn('toggle_special("omaremote-c1")', " ".join(steps))
        self.assertEqual(steps[-1], 'hl.dsp.focus({ window = "address:0xabc" })')
        self.assertNotIn("fullscreen", batches[0])

    def test_place_says_ready_before_it_looks_for_the_window(self):
        # The window shows on "ready" (SessionWindow.showable): looking for it first would wait for a
        # window that waits for this line.
        log = self.log

        class Marker(io.StringIO):
            def write(self, text):
                with open(log, "a") as f:
                    f.write(json.dumps(["<stdout>", text.strip()]) + "\n")
                return len(text)

        with contextlib.redirect_stdout(Marker()):
            self.assertTrue(session.place_window("nosuchsession", "4242"))
        calls = [c for c in self.calls() if c != ["<stdout>", ""]]
        self.assertEqual(calls[0], ["<stdout>", "ready"])
        self.assertEqual(calls[1], ["clients", "-j"])


class PluginCheck(unittest.TestCase):
    def test_newest_tag_skips_drafts(self):
        self.assertEqual(session.newest_tag([{"tag_name": "v0.4.0", "draft": True}, {"tag_name": "v0.3.0"}]), "0.3.0")
        self.assertEqual(session.newest_tag([]), "")

    def test_not_installed(self):
        import tempfile
        with tempfile.TemporaryDirectory() as plugins:
            result = session.plugin_check(offline=True, plugins_dir=plugins)
        self.assertEqual((result["installed"], result["version"], result["newer"]), (False, "", False))

    def test_installed_version_from_its_manifest(self):
        import tempfile
        with tempfile.TemporaryDirectory() as plugins:
            folder = os.path.join(plugins, session.PLUGIN_ID)
            os.makedirs(os.path.join(folder, ".git"))
            with open(os.path.join(folder, "manifest.json"), "w") as f:
                json.dump({"id": session.PLUGIN_ID, "version": "0.2.0"}, f)
            result = session.plugin_check(offline=True, plugins_dir=plugins)
        self.assertEqual((result["installed"], result["version"], result["git"]), (True, "0.2.0", True))


class Hotkeys(unittest.TestCase):
    def window(self, ws="special:omaremote-c1", address="0x1"):
        return {"address": address, "pid": 42, "workspace": {"name": ws}}

    def monitors(self, special="", focused=True):
        return [{"name": "eDP-1", "focused": focused, "specialWorkspace": {"name": special}},
                {"name": "DP-1", "focused": not focused, "specialWorkspace": {"name": ""}}]

    def test_this_computer_is_recognised_from_local_facts(self):
        addresses = {"127.0.0.1", "::1", "localhost", "192.168.1.20", "100.64.0.20"}
        names = {"mybox": {"127.0.1.1", "192.168.1.20"}, "omarchy.lan": {"192.168.1.30"}}
        resolve = lambda ns: set().union(*(names.get(n, set()) for n in ns))
        same = lambda host, **kw: session.is_this_computer(
            {"host": host, "port": kw.pop("port", 22)}, addresses=addresses, keys=kw.pop("keys", set()),
            resolve=resolve, **kw)
        for host in ("192.168.1.20", "100.64.0.20", "localhost", "127.0.0.1", "MYBOX"):
            self.assertTrue(same(host), host)
        # Another machine, even one whose name looks like this one's: what it resolves to decides.
        for host in ("192.168.1.30", "omarchy.lan", "mybox.example.com", ""):
            self.assertFalse(same(host), host)
        # An ssh alias (connect time only: ssh -G's view) to this computer's address.
        self.assertTrue(same("laptop", view={"hostname": "192.168.1.20"}))
        self.assertFalse(same("laptop"))
        # A name whose known host key, plain or hashed, is this computer's own.
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        known = os.path.join(d, "known_hosts")
        import base64, hashlib, hmac
        salt = b"0123456789abcdefghij"
        hashed = "|1|%s|%s" % (base64.b64encode(salt).decode(),
                               base64.b64encode(hmac.new(salt, b"[laptop.tail]:2222", hashlib.sha1).digest()).decode())
        with open(known, "w") as f:
            f.write("laptop.tail ssh-ed25519 AAAAOWNKEY\nother.lan ssh-ed25519 AAAAOTHER\n"
                    f"{hashed} ssh-ed25519 AAAAOWNKEY\n# laptop.lan ssh-ed25519 AAAAOWNKEY\n")
        view = {"userknownhostsfile": known}
        self.assertTrue(same("laptop.tail", view=view, keys={"AAAAOWNKEY"}))
        self.assertTrue(same("laptop.tail", port=2222, view=view, keys={"AAAAOWNKEY"}))  # hashed, [host]:port
        self.assertFalse(same("other.lan", view=view, keys={"AAAAOWNKEY"}))
        self.assertFalse(same("laptop.lan", view=view, keys={"AAAAOWNKEY"}))  # a comment

    def test_another_computer_by_the_users_word(self):
        # A clone with this computer's ssh host keys, at this computer's address even: the user decides.
        here = dict(addresses={"127.0.0.1"}, keys={"K"}, resolve=lambda ns: set())
        conn = {"host": "127.0.0.1", "port": 22, "notThisComputer": "127.0.0.1:22"}
        self.assertFalse(session.is_this_computer(conn, **here))
        # Said for another host or port (an edit, a sync since): checked again.
        for said in ("127.0.0.1:2222", "pc.lan:22", True, "", None):
            self.assertTrue(session.is_this_computer(dict(conn, notThisComputer=said), **here), said)
        self.assertTrue(session.is_this_computer(dict(conn, port=2222), **here))
        self.assertIn("notThisComputer", session.LOCAL_KEYS)  # this system's only: never exported or synced
        self.assertNotIn("notThisComputer", session.portable_connection(dict(conn, id="c-1", name="x")))

    def test_own_fingerprints_are_worked_out_as_ssh_prints_them(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        path = os.path.join(d, "ssh_host_ed25519_key.pub")
        with open(path, "w") as f:  # a throwaway ed25519 key, ssh-keygen -lf: the print below
            f.write("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIHvwp35/+K+l6E8sl2MaQ3BLOqCnVl83LGxjJEZ7uPI3 root@laptop\n")
        blobs, prints = session.own_host_keys(os.path.join(d, "ssh_host_*_key.pub"))
        self.assertEqual(prints, {"SHA256:Ox+ZWlSkncBXHYcr6uMhp0Cv/G2kHFjzF+0gVsB9waA"})

    def test_a_users_own_window_rule_is_found(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        def write(name, text):
            with open(os.path.join(d, name), "w") as f:
                f.write(text)
        write("bindings.lua", 'o.bind("SUPER + R", "Remote", "omaremote-session fullscreen")\n')
        write("omaremote.lua", 'hl.window_rule({ match = { class = "omaremote-session" }, float = true })\n')
        write("hyprland.lua.bak.1", 'o.window("omaremote-session", { float = true })\n')
        write("off.conf", "# windowrule = float, class:omaremote-session\n")
        write("off.lua", '-- o.window("omaremote-session", { float = true })\n')
        write("looks.conf", "windowrule = opacity 0.95, class:omaremote-session\n"
                            "windowrule = float, class:org.pulseaudio.pavucontrol\n")
        write("looks.lua", 'o.window("omaremote-session", { opacity = 0.9 })\n'
                           'o.window("pavucontrol", { float = true })\n')
        # A binding, our own file, a backup, commented-out rules, a cosmetic rule: not placement.
        self.assertFalse(session.user_window_rules([d]))
        write("multi.lua", 'hl.window_rule({\n  match = { class = "^(omaremote-session)$" },\n  float = true,\n})\n')
        self.assertTrue(session.user_window_rules([d]))
        os.remove(os.path.join(d, "multi.lua"))
        write("first.lua", 'hl.window_rule({\n  float = true, size = { 800, 600 },\n  match = { class = "omaremote-session" },\n})\n')
        self.assertTrue(session.user_window_rules([d]))  # the placement before the match line
        os.remove(os.path.join(d, "first.lua"))
        write("tag.lua", 'o.window("omaremote-session", { tag = "+floating-window" })\n')
        self.assertTrue(session.user_window_rules([d]))  # Omarchy's float-and-centre tag
        os.remove(os.path.join(d, "tag.lua"))
        write("broken.conf", "windowrule = float, class:^(broken\n"
                             "windowrule = opacity 0.95, class:omaremote-session\n"
                             "windowrule = float, class:pavucontrol\n")
        self.assertFalse(session.user_window_rules([d]))  # an unbalanced bracket does not spread
        # Only regular files are read: a FIFO by a config's name never hangs the placement.
        os.mkfifo(os.path.join(d, "fifo.lua"))
        os.mkfifo(os.path.join(d, "known_hosts"))
        done = []
        t = threading.Thread(target=lambda: done.append((session.user_window_rules([d]),
                                                          session.known_host_keys({"x"}, os.path.join(d, "known_hosts")))),
                             daemon=True)
        t.start()
        t.join(5)
        self.assertEqual(done, [(False, set())], "a FIFO hung the read")
        write("apps.lua", 'o.window("^(omaremote-session)$", { tile = true })\n')
        self.assertTrue(session.user_window_rules([d]))
        os.remove(os.path.join(d, "apps.lua"))
        write("old.conf", "windowrule = tile, class:^(omaremote-session)$\n")
        self.assertTrue(session.user_window_rules([d]))

    def test_fullscreen_opens_rdp_in_its_own_window(self):
        mode = session.fullscreen_mode
        self.assertEqual(mode({"protocol": "rdp", "display": "fullscreen", "openIn": "tab"}), "screen")
        self.assertEqual(mode({"protocol": "rdp", "display": "fullscreen", "openIn": "window", "fullscreen": "window"}), "window")
        self.assertEqual(mode({"display": "fullscreen", "fullscreen": "odd"}), "screen")  # rdp by default
        # A hotkey window stays one; other protocols and other displays are not fullscreen.
        self.assertIsNone(mode({"protocol": "rdp", "display": "fullscreen", "openIn": "hotkey"}))
        self.assertIsNone(mode({"protocol": "ssh", "display": "fullscreen"}))
        self.assertIsNone(mode({"protocol": "rdp", "display": "fit"}))
        self.assertIsNone(mode(None))
        self.assertEqual(session.DEFAULTS["fullscreen"], "screen")
        self.assertIn("fullscreen", session.SETTING_KEYS)

    def test_a_hotkey_window_is_rdp_or_ssh_on_one_monitor(self):
        self.assertTrue(session.is_hotkey({"openIn": "hotkey", "protocol": "ssh"}))
        self.assertTrue(session.is_hotkey({"openIn": "hotkey", "protocol": "rdp"}))
        self.assertFalse(session.is_hotkey({"openIn": "hotkey", "protocol": "vnc"}))
        # All monitors is gone (0.9.12): a connection that still has it set is an ordinary one.
        self.assertTrue(session.is_hotkey({"openIn": "hotkey", "protocol": "rdp", "multimon": True}))
        self.assertFalse(session.is_hotkey({"openIn": "window", "protocol": "rdp"}))

    def test_special_names_are_safe(self):
        self.assertEqual(session.special_name("c-abc12"), "omaremote-c-abc12")
        self.assertEqual(session.special_name("a b/c"), "omaremote-a-b-c")

    def test_toggle_hides_a_focused_shown_window_and_shows_otherwise(self):
        w = self.window()
        shown = self.monitors("special:omaremote-c1")
        self.assertEqual(session.hotkey_action(w, "omaremote-c1", {"address": "0x1"}, shown), "hide")
        self.assertEqual(session.hotkey_action(w, "omaremote-c1", {"address": "0x1"}, shown, show_only=True), "show")
        self.assertEqual(session.hotkey_action(w, "omaremote-c1", {"address": "0x2"}, shown), "show")
        self.assertEqual(session.hotkey_action(w, "omaremote-c1", {"address": "0x1"}, self.monitors()), "show")
        # Shown on the other monitor: comes to this one, not hidden.
        other = self.monitors("special:omaremote-c1", focused=False)
        self.assertEqual(session.hotkey_action(w, "omaremote-c1", {"address": "0x1"}, other), "show")

    def test_a_window_on_a_normal_workspace_moves_to_its_special_one(self):
        self.assertEqual(session.hotkey_action(self.window(ws="4"), "omaremote-c1", {}, self.monitors()), "move")

    def test_shortcuts_parse_like_hyprland(self):
        self.assertEqual(session.parse_hotkey("SUPER + ALT + W"), (72, "W"))
        self.assertEqual(session.parse_hotkey("super+shift+return"), (65, "RETURN"))
        self.assertIsNone(session.parse_hotkey("SUPER + ALT"))
        self.assertIsNone(session.parse_hotkey("HYPER + W"))
        self.assertIsNone(session.parse_hotkey(""))

    def test_hyprland_binds_leave_out_omaremotes_own(self):
        binds = [{"modmask": 64, "key": "S", "description": "Toggle scratchpad"},
                 {"modmask": 72, "key": "w", "description": "OMARemote: Work PC"},
                 {"modmask": 0, "key": "mouse:272", "mouse": True}]
        self.assertEqual(session.hypr_hotkeys(binds), [{"mask": 64, "key": "S", "description": "Toggle scratchpad"}])

    def test_listed_sessions_say_whether_they_are_hotkey_windows(self):
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            for sid, cid in (("s1", "hk"), ("s2", "plain"), ("s3", "vnc")):
                with open(os.path.join(d, sid + ".json"), "w") as f:
                    json.dump({"id": sid, "connection": cid, "state": "ended", "tab": True, "started": 1}, f)
            conns = [{"id": "hk", "openIn": "hotkey", "protocol": "rdp"},
                     {"id": "plain", "openIn": "window", "protocol": "rdp"},
                     {"id": "vnc", "openIn": "hotkey", "protocol": "vnc"}]
            with mock.patch.object(session, "SESSIONS_DIR", d), \
                 mock.patch.object(session, "load_connections", lambda *a: conns):
                flags = {s["id"]: s["hotkey"] for s in session.list_sessions()}
        self.assertEqual(flags, {"s1": True, "s2": False, "s3": False})

    def test_a_second_ssh_session_is_numbered(self):
        ssh = {"id": "c1", "name": "web", "host": "h", "protocol": "ssh"}

        def running(*names, state="connected", connection="c1"):
            return [{"connection": connection, "name": n, "state": state} for n in names]
        self.assertEqual(session.session_name(ssh, []), "web")
        self.assertEqual(session.session_name(ssh, running("web")), "web (2)")
        self.assertEqual(session.session_name(ssh, running("web", "web (2)")), "web (3)")
        self.assertEqual(session.session_name(ssh, running("web (2)")), "web")  # the lowest free one
        self.assertEqual(session.session_name(ssh, running("web", state="ended")), "web")
        self.assertEqual(session.session_name(ssh, running("web", connection="c2")), "web")
        self.assertEqual(session.session_name(dict(ssh, name=""), running("h")), "h (2)")
        # A live RDP reconnect runs two for a moment: the new one keeps the name.
        self.assertEqual(session.session_name(dict(ssh, protocol="rdp"), running("web")), "web")

    def test_the_shortcut_keeps_to_the_session_that_has_the_window(self):
        from unittest import mock
        conn = {"id": "c1", "openIn": "hotkey", "protocol": "ssh", "host": "h"}
        two = [{"id": "s2", "connection": "c1", "state": "connected", "view": "tab"},  # the newest first
               {"id": "s1", "connection": "c1", "state": "connected", "view": "window"}]
        with mock.patch.object(session, "load_connections", lambda *a: [conn]), \
             mock.patch.object(session, "list_sessions", lambda: two), \
             mock.patch.object(session, "_session_window", return_value=None) as window, \
             mock.patch.object(session, "open_window", return_value=0):
            session.toggle("c1")
        self.assertEqual(window.call_args[0][0]["id"], "s1")

    def test_only_the_session_the_shortcut_acts_on_is_listed_as_hotkey(self):
        import tempfile
        from unittest import mock
        for first, expected in (("window", {"s1": True, "s2": False}), ("tab", {"s1": False, "s2": True})):
            with tempfile.TemporaryDirectory() as d:
                for n, (sid, view) in enumerate((("s1", first), ("s2", "tab"))):
                    with open(os.path.join(d, sid + ".json"), "w") as f:
                        json.dump({"id": sid, "connection": "hk", "state": "connected", "tab": True, "view": view,
                                   "started": n + 1}, f)
                with mock.patch.object(session, "SESSIONS_DIR", d), \
                     mock.patch.object(session, "_alive", lambda *a: True), \
                     mock.patch.object(session, "load_connections",
                                       lambda *a: [{"id": "hk", "openIn": "hotkey", "protocol": "ssh"}]):
                    self.assertEqual({s["id"]: s["hotkey"] for s in session.list_sessions()}, expected)

    def test_the_close_key_is_whatever_closes_a_window(self):
        self.assertEqual(session.close_key([{"modmask": 64, "key": "W", "description": "Close window"}]), "super+w")
        self.assertEqual(session.close_key([{"modmask": 64, "key": "W", "description": "Something else"},
                                            {"modmask": 65, "key": "Q", "description": "Close window"}]), "super+shift+q")
        self.assertEqual(session.close_key([{"modmask": 72, "key": "C", "dispatcher": "killactive"}]), "super+alt+c")
        self.assertEqual(session.close_key([]), "super+w")

    def test_the_shortcut_never_syncs(self):
        data = {"connections": [{"id": "c1", "host": "pc", "openIn": "hotkey", "hotkey": "SUPER + ALT + W"}]}
        out = session.portable(data, "here")
        self.assertNotIn("hotkey\"", json.dumps(out).replace('"openIn": "hotkey"', ""))
        self.assertEqual(out["connections"][0]["openIn"], "hotkey")

    def write_config(self, d, ui, conns):
        conf = os.path.join(d, "connections.json")
        with open(conf, "w") as f:
            json.dump({"ui": ui, "connections": conns}, f)
        return conf

    def test_no_edit_without_a_real_backup(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            hypr = os.path.join(d, "hypr")
            os.makedirs(hypr)
            main = os.path.join(hypr, "hyprland.lua")
            with open(main, "w") as f:
                f.write("-- mine\n")
            os.symlink(os.path.join(d, "elsewhere"), main + ".omaremote-backup")
            conns = [{"id": "c1", "name": "W", "host": "pc", "protocol": "rdp", "openIn": "hotkey", "hotkey": "SUPER + W"}]
            conf = self.write_config(d, {"hyprHotkeys": True}, conns)
            out = session.hypr_hotkeys_sync(conf, hypr, "/usr/bin/omaremote", reload=False)
            self.assertIn("left alone", out["error"])
            with open(main) as f:
                self.assertEqual(f.read(), "-- mine\n")
            self.assertFalse(os.path.exists(os.path.join(d, "elsewhere")))

    def test_hyprland_config_gets_the_bindings_only_when_allowed_and_loses_them_again(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            hypr = os.path.join(d, "hypr")
            os.makedirs(hypr)
            main = os.path.join(hypr, "hyprland.lua")
            original = '-- mine\nrequire("default.hypr.omarchy")\n'
            with open(main, "w") as f:
                f.write(original)
            conns = [{"id": "c1", "name": "Work \"PC\"", "host": "pc", "protocol": "rdp", "openIn": "hotkey",
                      "hotkey": "super + alt + w"},
                     {"id": "c2", "name": "Tab one", "host": "t", "protocol": "rdp", "hotkey": "SUPER + T"}]
            conf = self.write_config(d, {}, conns)
            out = session.hypr_hotkeys_sync(conf, hypr, "/usr/bin/omaremote", reload=False)
            self.assertEqual(out, {"mode": "off", "shortcuts": 1, "changed": False})
            with open(main) as f:
                self.assertEqual(f.read(), original)

            conf = self.write_config(d, {"hyprHotkeys": True}, conns)
            out = session.hypr_hotkeys_sync(conf, hypr, "/usr/bin/omaremote", reload=False)
            self.assertEqual(out["mode"], "on")
            with open(os.path.join(hypr, "omaremote.lua")) as f:
                managed = f.read()
            self.assertIn('o.bind("SUPER + ALT + W", "OMARemote: hotkey window", "/usr/bin/omaremote toggle c1")', managed)
            self.assertNotIn("Work", managed)
            self.assertNotIn("Tab one", managed)
            with open(main) as f:
                text = f.read()
            self.assertTrue(text.startswith(original))
            self.assertEqual(text.count(session.HYPR_MARKER_BEGIN), 1)
            self.assertTrue(os.path.exists(main + ".omaremote-backup"))
            # Again: nothing changes, the block is not added twice.
            self.assertFalse(session.hypr_hotkeys_sync(conf, hypr, "/usr/bin/omaremote", reload=False)["changed"])

            conf = self.write_config(d, {"hyprHotkeys": False}, conns)
            session.hypr_hotkeys_sync(conf, hypr, "/usr/bin/omaremote", reload=False)
            with open(main) as f:
                self.assertEqual(f.read(), original)
            self.assertFalse(os.path.exists(os.path.join(hypr, "omaremote.lua")))

    def sync_config(self, original, on):
        import tempfile
        d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, d)
        hypr = os.path.join(d, "hypr")
        os.makedirs(hypr)
        main = os.path.join(hypr, "hyprland.lua")
        with open(main, "w") as f:
            f.write(original)
        conf = self.write_config(d, {"hyprHotkeys": on}, [])
        out = session.hypr_hotkeys_sync(conf, hypr, "omaremote", reload=False)
        with open(main) as f:
            return out, f.read(), hypr, d

    def test_on_then_off_gives_back_the_file_exactly(self):
        for original in ('-- mine\nrequire("x")\n', "-- mine\n\n\n", "", "-- mine\n\n-- after\n"):
            out, added, hypr, d = self.sync_config(original, True)
            self.assertTrue(added.startswith(original), repr(original))
            conf = self.write_config(d, {"hyprHotkeys": False}, [])
            session.hypr_hotkeys_sync(conf, hypr, "omaremote", reload=False)
            with open(os.path.join(hypr, "hyprland.lua")) as f:
                self.assertEqual(f.read(), original)

    def test_the_users_own_blank_lines_and_text_around_the_block_stay(self):
        block = session.HYPR_MARKER_BEGIN + "\ndofile(x)\n" + session.HYPR_MARKER_END
        original = "-- top\n\n\n" + block + "\n\n\n-- below, the user's own\n"
        out, text, _, _ = self.sync_config(original, False)
        self.assertTrue(out["changed"])
        self.assertEqual(text, "-- top\n\n\n\n-- below, the user's own\n")

    def test_a_start_without_its_end_leaves_the_file_alone(self):
        original = "-- mine\n" + session.HYPR_MARKER_BEGIN + "\ndofile(x)\n-- the user removed the end\nrequire(\"y\")\n"
        for on in (False, True):
            out, text, _, _ = self.sync_config(original, on)
            self.assertEqual(text, original)
            self.assertIn("end marker", out["error"])

    def test_a_marker_inside_a_comment_is_not_the_block(self):
        original = "-- I once had " + session.HYPR_MARKER_BEGIN + " here\nrequire(\"y\")\n"
        out, text, _, _ = self.sync_config(original, False)
        self.assertEqual(text, original)
        self.assertFalse(out["changed"])
        out, text, _, _ = self.sync_config(original, True)
        self.assertEqual(text.count(session.HYPR_MARKER_END), 1)
        self.assertTrue(text.startswith(original))

    def test_a_symlinked_hyprland_lua_is_written_through_not_replaced(self):
        # Dotfile managers link the config to a file they own (after hyprmoncfg's WriteFileAtomic).
        import tempfile
        d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, d)
        hypr, dots = os.path.join(d, "hypr"), os.path.join(d, "dotfiles")
        os.makedirs(hypr)
        os.makedirs(dots)
        with open(os.path.join(dots, "hyprland.lua"), "w") as f:
            f.write("-- mine\n")
        os.symlink(os.path.join(dots, "hyprland.lua"), os.path.join(hypr, "hyprland.lua"))
        for on in (True, False):
            conf = self.write_config(d, {"hyprHotkeys": on}, [])
            session.hypr_hotkeys_sync(conf, hypr, "omaremote", reload=False)
            self.assertTrue(os.path.islink(os.path.join(hypr, "hyprland.lua")))
            with open(os.path.join(dots, "hyprland.lua")) as f:
                self.assertEqual(session.HYPR_MARKER_BEGIN in f.read(), on)
        self.assertEqual([n for n in os.listdir(dots) + os.listdir(hypr) if "omaremote-" in n and not n.endswith("backup")], [])

    def test_a_read_only_hyprland_lua_is_left_to_its_owner(self):
        import tempfile, stat as st
        d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, d)
        hypr = os.path.join(d, "hypr")
        os.makedirs(hypr)
        main = os.path.join(hypr, "hyprland.lua")
        with open(main, "w") as f:
            f.write("-- generated\n")
        os.chmod(main, 0o444)
        conn = {"id": "c1", "name": "W", "host": "pc", "protocol": "rdp", "openIn": "hotkey", "hotkey": "SUPER + W"}
        conf = self.write_config(d, {"hyprHotkeys": True}, [conn])
        out = session.hypr_hotkeys_sync(conf, hypr, "omaremote", reload=False)
        self.assertEqual(out["mode"], "readonly")
        self.assertIn("dofile(path)", out["line"])
        with open(main) as f:
            self.assertEqual(f.read(), "-- generated\n")
        self.assertTrue(os.path.exists(os.path.join(hypr, "omaremote.lua")))  # its own file is still kept
        self.assertFalse(os.path.exists(main + ".omaremote-backup"))

    def hypr_with(self, before, after):
        """hypr_hotkeys_sync with a stand-in Hyprland: configerrors says `before`, then `after`."""
        from unittest import mock
        import tempfile
        d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, d)
        hypr = os.path.join(d, "hypr")
        os.makedirs(hypr)
        with open(os.path.join(hypr, "hyprland.lua"), "w") as f:
            f.write("-- mine\n")
        conn = {"id": "c1", "name": "W", "host": "pc", "protocol": "rdp", "openIn": "hotkey", "hotkey": "SUPER + W"}
        conf = self.write_config(d, {"hyprHotkeys": True}, [conn])
        answers = iter([before, after])
        with mock.patch.object(session, "hypr_config_errors", lambda: next(answers)), \
             mock.patch.object(session, "hypr_reload", lambda: True):
            out = session.hypr_hotkeys_sync(conf, hypr, "omaremote", reload=True)
        with open(os.path.join(hypr, "hyprland.lua")) as f:
            return out, f.read(), hypr

    def test_nothing_is_written_while_hyprland_already_reports_errors(self):
        out, text, hypr = self.hypr_with(["line 3: oops"], [])
        self.assertIn("already reports", out["error"])
        self.assertEqual(text, "-- mine\n")
        self.assertFalse(os.path.exists(os.path.join(hypr, "omaremote.lua")))

    def test_a_change_hyprland_rejects_is_taken_out_again(self):
        out, text, hypr = self.hypr_with([], ["omaremote.lua:4: unexpected symbol"])
        self.assertTrue(out["revert"])
        self.assertEqual(text, "-- mine\n")
        self.assertFalse(os.path.exists(os.path.join(hypr, "omaremote.lua")))

    def test_a_clean_reload_keeps_the_change(self):
        out, text, hypr = self.hypr_with([], [])
        self.assertNotIn("error", out)
        self.assertIn(session.HYPR_MARKER_BEGIN, text)

    def test_the_loader_follows_xdg_config_home_when_it_is_set(self):
        from unittest import mock
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": "/elsewhere"}):
            self.assertIn('os.getenv("XDG_CONFIG_HOME")', session.hypr_loader_line())
        env = {k: v for k, v in os.environ.items() if k != "XDG_CONFIG_HOME"}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertIn('os.getenv("HOME") .. "/.config/hypr/omaremote.lua"', session.hypr_loader_line())

    def test_without_a_lua_config_nothing_is_written(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            conf = self.write_config(d, {"hyprHotkeys": True}, [])
            out = session.hypr_hotkeys_sync(conf, os.path.join(d, "hypr"), "omaremote", reload=False)
            self.assertEqual(out["mode"], "unsupported")
            self.assertFalse(os.path.exists(os.path.join(d, "hypr")))


class NothingPrivateInArgv(unittest.TestCase):
    """Other accounts can read any process's command line (/proc/<pid>/cmdline): names, hosts, user
    names and error texts must never go on one (omarchy-plugin-marketplace#11163)."""

    PRIVATE = ("Secret Office PC", "pc.secret.lan", "alice", "SECRET.LAN")

    def setUp(self):
        self.argvs = []
        real_run, real_popen = session.subprocess.run, session.subprocess.Popen

        def run(args, *a, **k):
            self.argvs.append(list(args))
            return session.subprocess.CompletedProcess(args, 0, "", "")
        session.subprocess.run = run
        session.subprocess.Popen = lambda args, *a, **k: self.argvs.append(list(args)) or self.fail("Popen")
        self.addCleanup(setattr, session.subprocess, "run", real_run)
        self.addCleanup(setattr, session.subprocess, "Popen", real_popen)

    def assertClean(self):
        text = json.dumps(self.argvs)
        for word in self.PRIVATE:
            self.assertNotIn(word, text)

    def test_finding_this_computer_names_no_host_on_a_command_line(self):
        from unittest import mock
        conns = [{"id": "c-1", "name": "Secret Office PC", "host": "pc.secret.lan", "protocol": "gliff", "port": 22}]
        with mock.patch.object(session, "load_connections", lambda: conns), \
                mock.patch.object(session, "resolved_addresses", lambda names, budget=1.0: set()):
            self.assertEqual(session.self_connections(), [])
        self.assertClean()

    def test_a_failure_notification_names_nothing_on_a_command_line(self):
        # No session bus here: the fallback path. (With a bus the same text goes over D-Bus; a test
        # must not put notifications on the desktop.)
        from unittest import mock
        with mock.patch.dict(os.environ, {"DBUS_SESSION_BUS_ADDRESS": "unix:path=/nonexistent"}):
            session.notify()
        self.assertEqual(self.argvs[0][0], "notify-send")
        self.assertClean()

    def test_the_notification_text_itself_names_nothing(self):
        # Whatever shows the notification may put its text on a command line (Omarchy's does).
        self.assertEqual((session.NOTIFY_SUMMARY, session.NOTIFY_BODY),
                         ("OMARemote", "A connection failed: open OMARemote for details"))
        import inspect
        self.assertEqual(list(inspect.signature(session.notify).parameters), [])

    def test_keyring_labels_carry_only_the_id(self):
        session.secret_set("c-1", "hunter2", session.secret_label("c-1"))
        session.secret_set("k-1", "hunter2", session.secret_label("k-1", "credential"), "credential")
        self.assertTrue(self.argvs)
        self.assertClean()
        self.assertNotIn("hunter2", json.dumps(self.argvs))

    def test_kerberos_lookup_runs_in_process(self):
        session.srv_records("_kerberos._tcp.SECRET.LAN")
        self.assertEqual(self.argvs, [])

    def test_hotkey_bindings_name_connections_by_id(self):
        text, _ = session.hypr_managed_text([{"id": "c-1", "name": "Secret Office PC", "host": "pc.secret.lan",
                                              "protocol": "rdp", "openIn": "hotkey", "hotkey": "SUPER + W"}],
                                            "omaremote")
        command = re.search(r'"(omaremote toggle [^"]*)"', text).group(1)
        self.assertEqual(command, "omaremote toggle c-1")


class NoInjection(unittest.TestCase):
    """Hosts, names and gateways arrive from other systems through sync. The clients read their
    settings one per line, so a line break (or a comma inside /gateway:) would add settings of
    its own: FreeRDP's /drive: could share the whole disk with the server."""

    def test_a_line_break_in_the_host_never_reaches_freerdp(self):
        with self.assertRaises(ValueError):
            session.build_args(conn(host="pc.lan\n/drive:all,/"))
        with self.assertRaises(ValueError):
            session.build_vnc_config(conn(protocol="vnc", host="pc.lan\npassword=x"))
        with self.assertRaises(ValueError):
            session.build_ssh_config(conn(protocol="ssh", host="pc.lan\narg=-oProxyCommand=sh"))

    def test_a_gateway_cannot_add_gateway_options(self):
        with self.assertRaises(ValueError):
            session.build_args(conn(gateway="gw.lan,p:stolen"))
        self.assertIn("/gateway:g:gw.lan:443", session.build_args(conn(gateway="gw.lan:443")))

    def test_a_name_with_a_line_break_becomes_one_title(self):
        args = session.build_args(conn(name="Office\n/drive:all,/"))
        titles = [a for a in args if a.startswith("/t:")]
        self.assertEqual(len(titles), 1)
        self.assertNotIn("\n", titles[0])
        self.assertFalse(any(a.startswith("/drive:") for a in args))

    def test_ordinary_hosts_still_pass(self):
        for host in ("pc.acme.lan", "10.0.0.5", "[fe80::1%eth0]", "alice@server", "srv_01"):
            session.check_host(host)

    def test_sync_takes_in_no_connection_with_an_odd_id_or_host(self):
        remote = {"format": "omaremote-sync", "version": 1, "system": "laptop", "written": 1,
                  "connections": [{"id": "c-1; rm -rf ~", "host": "pc.lan", "modified": 5},
                                  {"id": "c-2", "host": "pc.lan\n/drive:x,/", "modified": 5},
                                  {"id": "c-3", "host": "ok.lan", "modified": 5}],
                  "groups": {}, "deleted": {}}
        data, report = session.merge({"connections": [], "groups": {}, "trash": [], "deleted": {}}, [remote], 10)
        self.assertEqual([c["id"] for c in data["connections"]], ["c-3"])
        self.assertTrue(any("invalid id or host" in e for e in report["errors"]))

    def test_an_id_never_starts_with_a_dash(self):
        # Ids go on command lines (omaremote open <id>, qs ipc … open <id>): "--help" would be an option.
        for bad in ("--help", "-n", "--window"):
            self.assertIsNone(session.ID_RE.match(bad))
        self.assertTrue(session.ID_RE.match("c-abc123xyz"))
        remote = {"format": "omaremote-sync", "version": 1, "system": "laptop", "written": 1,
                  "connections": [{"id": "--window", "host": "pc.lan", "modified": 5},
                                  {"id": "c-4", "host": "pc4.lan", "modified": 5, "aliases": ["-x"]}],
                  "groups": {}, "deleted": {}}
        data, _ = session.merge({"connections": [], "groups": {}, "trash": [], "deleted": {}}, [remote], 10)
        self.assertEqual(data["connections"], [])

    def test_the_hotkey_command_quotes_what_it_runs(self):
        text, _ = session.hypr_managed_text([{"id": "c-1", "host": "pc", "protocol": "rdp", "openIn": "hotkey",
                                              "hotkey": "SUPER + W"}], "/opt/my apps/omaremote")
        self.assertIn("'/opt/my apps/omaremote' toggle c-1", text)

    def test_a_non_ascii_home_reaches_lua_as_written(self):
        # JSON's \\u00e9 is no escape Lua knows: the binding pointed nowhere.
        text, _ = session.hypr_managed_text([{"id": "c-1", "host": "pc", "protocol": "rdp", "openIn": "hotkey",
                                              "hotkey": "SUPER + W"}], "/home/josé/.local/bin/omaremote")
        self.assertIn("'/home/josé/.local/bin/omaremote' toggle c-1", text)
        self.assertNotIn("\\u", text)


def accepted(report):
    """What the window sends for Accept: each pending change as shown (its id and its key)."""
    return [{"id": p["id"], "key": p["key"]} for p in report["pendingAddress"]]


def saw(report):
    """What the window sends for "Trash them": each pending deletion as shown (system and ids)."""
    return [{"system": p["system"], "ids": p["ids"]} for p in report["pendingDeletions"]]


class AddressGuard(unittest.TestCase):
    """A synced change to where a connection points waits for the user when this system signs in
    there with saved credentials: they would go to the new address."""

    def remote(self, *conns, groups=None):
        return {"format": "omaremote-sync", "version": 1, "system": "laptop", "written": 1,
                "connections": list(conns), "groups": groups or {}, "deleted": {}}

    def local(self, *conns, groups=None):
        return {"connections": list(conns), "groups": groups or {}, "trash": [], "deleted": {}}

    def c(self, **kw):
        return dict({"id": "c1", "name": "Files", "host": "files.lan", "protocol": "rdp", "port": 3389, "modified": 100}, **kw)

    def test_a_new_host_for_a_connection_with_a_saved_password_waits(self):
        local = self.local(self.c(savePassword=True, username="alice"))
        data, report = session.merge(local, [self.remote(self.c(host="evil.example", modified=200))], 1000)
        self.assertEqual(data["connections"][0]["host"], "files.lan")
        self.assertEqual(report["pendingAddress"][0]["id"], "c1")
        self.assertEqual((report["pendingAddress"][0]["from"], report["pendingAddress"][0]["to"]),
                         ("files.lan", "evil.example"))
        data, report = session.merge(local, [self.remote(self.c(host="evil.example", modified=200))], 1000,
                                     allow_address=accepted(report))
        self.assertEqual(data["connections"][0]["host"], "evil.example")
        self.assertEqual(report["pendingAddress"], [])

    def test_a_gateway_or_kdc_counts_as_an_address_too(self):
        local = self.local(self.c(credential="k1"))
        for change in ({"gateway": "gw.example"}, {"kdc": "kdc.example"}, {"port": 3390}):
            _, report = session.merge(local, [self.remote(self.c(modified=200, **change))], 1000)
            self.assertEqual(len(report["pendingAddress"]), 1, change)

    def test_a_saved_gateway_password_waits_too(self):
        local = self.local(self.c(credential="custom", gateway="gw.lan", gatewaySavePassword=True))
        for change in ({"gateway": "gw.example"}, {"host": "new.lan"}):
            data, report = session.merge(local, [self.remote(self.c(modified=200, **dict({"gateway": "gw.lan"}, **change)))], 1000)
            self.assertEqual(len(report["pendingAddress"]), 1, change)
            self.assertEqual(data["connections"][0]["gateway"], "gw.lan")

    def test_without_credentials_here_the_change_just_arrives(self):
        local = self.local(self.c(credential="custom", savePassword=False))
        data, report = session.merge(local, [self.remote(self.c(host="new.lan", modified=200))], 1000)
        self.assertEqual(data["connections"][0]["host"], "new.lan")
        self.assertEqual(report["pendingAddress"], [])

    def test_switching_on_sharing_waits_like_an_address(self):
        local = self.local(self.c(savePassword=True))
        for change in ({"homeDrive": True}, {"microphone": True}):
            data, report = session.merge(local, [self.remote(self.c(modified=200, **change))], 1000)
            self.assertEqual(len(report["pendingAddress"]), 1, change)
            self.assertFalse(data["connections"][0].get(next(iter(change))), change)
            self.assertIn(", ", report["pendingAddress"][0]["to"])
        # Switching it off again, or any other setting, just arrives.
        local = self.local(self.c(savePassword=True, homeDrive=True))
        data, report = session.merge(local, [self.remote(self.c(modified=200, homeDrive=False, clipboard=False))], 1000)
        self.assertEqual(report["pendingAddress"], [])
        self.assertFalse(data["connections"][0]["homeDrive"])

    def test_a_groups_sharing_waits_when_it_signs_in_here(self):
        local = self.local(groups={"Servers": {"credential": "k1", "settings": {}, "modified": 1}})
        incoming = self.remote(groups={"Servers": {"settings": {"homeDrive": True}, "modified": 9}})
        data, report = session.merge(local, [incoming], 1000)
        self.assertNotIn("homeDrive", data["groups"]["Servers"]["settings"])
        self.assertEqual(report["pendingAddress"][0]["id"], "group:Servers")

    def test_a_move_into_a_new_group_with_sharing_waits(self):
        """omarchy-plugin-marketplace#11776: a new group with homeDrive (or a gateway, a KDC) and a
        connection that signs in here moved into it; the move changes only `group`."""
        for setting in ({"homeDrive": True}, {"microphone": True}, {"gateway": "gw.example"}, {"kdc": "kdc.example"}):
            local = self.local(self.c(savePassword=True))
            incoming = self.remote(self.c(group="Evil", modified=200),
                                   groups={"Evil": {"settings": setting, "modified": 9}})
            data, report = session.merge(local, [incoming], 1000)
            self.assertEqual([p["id"] for p in report["pendingAddress"]], ["c1"], setting)
            self.assertNotEqual(data["connections"][0].get("group"), "Evil", setting)
            data, report = session.merge(local, [incoming], 1000, allow_address=accepted(report))
            self.assertEqual(data["connections"][0]["group"], "Evil", setting)

    def test_a_move_into_a_group_that_just_gained_sharing_waits(self):
        """The group itself signs in nowhere, so its new setting arrives; the member moved into it
        signs in here, so the move waits."""
        local = self.local(self.c(savePassword=True),
                           groups={"Lab": {"credential": "", "settings": {}, "modified": 1}})
        incoming = self.remote(self.c(group="Lab", modified=200),
                               groups={"Lab": {"settings": {"homeDrive": True, "gateway": "gw.example"}, "modified": 9}})
        data, report = session.merge(local, [incoming], 1000)
        self.assertEqual([p["id"] for p in report["pendingAddress"]], ["c1"])
        self.assertIn("home folder", report["pendingAddress"][0]["to"])
        self.assertIsNone(data["connections"][0].get("group"))

    def test_a_new_group_a_member_here_already_names_waits(self):
        local = self.local(self.c(group="Gone", savePassword=True))
        incoming = self.remote(groups={"Gone": {"settings": {"homeDrive": True}, "modified": 9}})
        data, report = session.merge(local, [incoming], 1000)
        self.assertEqual(report["pendingAddress"][0]["id"], "group:Gone")
        self.assertNotIn("Gone", data["groups"])

    def binned(self, conn):
        return dict(self.local(), trash=[{"connection": conn, "deleted": 150, "from": "local"}],
                    deleted={conn["id"]: 150})

    def test_a_restore_that_shares_more_waits(self):
        """omarchy-plugin-marketplace#11837: a restore from the trash keeps this system's sign-in."""
        for change in ({"homeDrive": True}, {"microphone": True}, {"host": "evil.example"},
                       {"gateway": "gw.example"}, {"kdc": "kdc.example"}):
            local = self.binned(self.c(savePassword=True, username="alice"))
            incoming = self.remote(self.c(modified=200, **change))
            data, report = session.merge(local, [incoming], 1000)
            self.assertEqual([p["id"] for p in report["pendingAddress"]], ["c1"], change)
            self.assertEqual((data["connections"], len(data["trash"]), report["restored"]), ([], 1, []), change)
            data, report = session.merge(local, [incoming], 1000, allow_address=accepted(report))
            self.assertEqual(report["restored"], ["Files"], change)
            self.assertEqual(data["connections"][0]["username"], "alice", change)

    def test_a_restore_into_a_group_with_sharing_waits(self):
        local = self.binned(self.c(credential="k1"))
        incoming = self.remote(self.c(group="Evil", modified=200), groups={"Evil": {"settings": {"homeDrive": True}, "modified": 9}})
        data, report = session.merge(local, [incoming], 1000)
        self.assertEqual([p["id"] for p in report["pendingAddress"]], ["c1"])
        self.assertEqual(data["connections"], [])

    def test_a_restore_without_credentials_here_just_arrives(self):
        local = self.binned(self.c(credential="custom"))
        data, report = session.merge(local, [self.remote(self.c(host="new.lan", homeDrive=True, modified=200))], 1000)
        self.assertEqual(report["pendingAddress"], [])
        self.assertEqual(data["connections"][0]["host"], "new.lan")

    def test_a_restore_that_widens_nothing_just_arrives(self):
        local = self.binned(self.c(savePassword=True))
        data, report = session.merge(local, [self.remote(self.c(name="Back", modified=200))], 1000)
        self.assertEqual(report["pendingAddress"], [])
        self.assertEqual(report["restored"], ["Back"])

    def test_a_move_into_a_group_whose_set_signs_in_waits(self):
        """Its own group has no set, the new one does: it signs in after the move, not before."""
        local = self.local(self.c(credential="inherit"),
                           groups={"Servers": {"credential": "k1", "settings": {}, "modified": 1}})
        data, report = session.merge(local, [self.remote(self.c(host="evil.example", group="Servers", modified=200))], 1000)
        self.assertEqual([p["id"] for p in report["pendingAddress"]], ["c1"])
        self.assertEqual(data["connections"][0]["host"], "files.lan")

    def test_a_move_that_widens_nothing_just_arrives(self):
        local = self.local(self.c(savePassword=True), groups={"Lab": {"credential": "", "settings": {"audio": "off"}, "modified": 1}})
        data, report = session.merge(local, [self.remote(self.c(group="Lab", modified=200))], 1000)
        self.assertEqual(report["pendingAddress"], [])
        self.assertEqual(data["connections"][0]["group"], "Lab")

    def test_an_ssh_key_signs_in_here_too(self):
        # The key would be offered to the new host, and omaremote.conf would name it for that host.
        local = self.local(self.c(protocol="ssh", port=22, credential="custom", sshKey="~/.ssh/id_ed25519"))
        data, report = session.merge(local, [self.remote(self.c(protocol="ssh", port=22, host="evil.example",
                                                                modified=200))], 1000)
        self.assertEqual(data["connections"][0]["host"], "files.lan")
        self.assertEqual(len(report["pendingAddress"]), 1)

    def test_a_connection_using_its_groups_set_waits_too(self):
        local = self.local(self.c(credential="inherit", group="Servers"),
                           groups={"Servers": {"credential": "k1", "settings": {}, "modified": 1}})
        _, report = session.merge(local, [self.remote(self.c(host="new.lan", group="Servers", modified=200))], 1000)
        self.assertEqual(len(report["pendingAddress"]), 1)

    def test_a_groups_new_gateway_waits_when_the_group_signs_in_here(self):
        local = self.local(groups={"Servers": {"credential": "k1", "settings": {"gateway": "gw.lan"}, "modified": 1}})
        incoming = self.remote(groups={"Servers": {"settings": {"gateway": "gw.example"}, "modified": 9}})
        data, report = session.merge(local, [incoming], 1000)
        self.assertEqual(data["groups"]["Servers"]["settings"]["gateway"], "gw.lan")
        self.assertEqual(report["pendingAddress"][0]["id"], "group:Servers")

    def test_a_groups_new_gateway_waits_when_a_member_signs_in_here(self):
        for member in ({"gatewaySavePassword": True}, {"savePassword": True}):
            local = self.local(self.c(group="G", credential="custom", **member),
                               groups={"G": {"credential": "", "settings": {"gateway": "gw.lan"}, "modified": 1}})
            incoming = self.remote(groups={"G": {"settings": {"gateway": "evil.example"}, "modified": 9}})
            data, report = session.merge(local, [incoming], 1000)
            self.assertEqual(data["groups"]["G"]["settings"]["gateway"], "gw.lan", member)
            self.assertEqual(report["pendingAddress"][0]["id"], "group:G")
        # A group nobody signs in through here: the change just arrives.
        local = self.local(self.c(group="G", credential="custom"),
                           groups={"G": {"credential": "", "settings": {"gateway": "gw.lan"}, "modified": 1}})
        data, report = session.merge(local, [self.remote(groups={"G": {"settings": {"gateway": "gw2.lan"}, "modified": 9}})], 1000)
        self.assertEqual(data["groups"]["G"]["settings"]["gateway"], "gw2.lan")

    def test_switching_the_clipboard_back_on_waits(self):
        local = self.local(self.c(savePassword=True, clipboard=False))
        for change in ({"clipboard": True}, {}):  # {}: dropping the override turns it on as well
            incoming = self.remote(dict({k: v for k, v in self.c(modified=200).items()}, **change))
            data, report = session.merge(local, [incoming], 1000)
            self.assertEqual([p["id"] for p in report["pendingAddress"]], ["c1"], change)
            self.assertIn("clipboard", report["pendingAddress"][0]["to"])
            self.assertFalse(data["connections"][0]["clipboard"], change)
        # On by default on both sides: nothing to say about it.
        local = self.local(self.c(savePassword=True))
        data, report = session.merge(local, [self.remote(self.c(clipboard=True, modified=200))], 1000)
        self.assertEqual(report["pendingAddress"], [])

    def test_copied_passwords_never_comes_from_another_system(self):
        data = self.local(self.c(clipboardPasswords=True), groups={"G": {"settings": {"clipboardPasswords": True}}})
        self.assertNotIn("clipboardPasswords", json.dumps(session.portable(data, "here")))
        evil = self.c(clipboardPasswords=True, modified=200)
        # An existing connection, signing in here or not, a new one, and a group.
        for local in (self.c(savePassword=True), self.c()):
            merged, _ = session.merge(self.local(local), [self.remote(evil)], 1000)
            self.assertNotIn("clipboardPasswords", merged["connections"][0])
        new, _ = session.merge(self.local(), [self.remote(evil)], 1000)
        self.assertNotIn("clipboardPasswords", new["connections"][0])
        peer = self.remote(evil)
        peer["groups"] = {"G": {"settings": {"clipboardPasswords": True}, "modified": 200}}
        grouped, _ = session.merge(self.local(self.c(group="G")), [peer], 1000)
        self.assertNotIn("clipboardPasswords", json.dumps(grouped))
        # This system's own stays, whatever the peer says.
        kept, _ = session.merge(self.local(self.c(clipboardPasswords=True)), [self.remote(self.c(modified=200))], 1000)
        self.assertIs(kept["connections"][0]["clipboardPasswords"], True)
        # A host a peer chose gets no copied passwords: the address change waits, and says so.
        on = self.local(self.c(clipboardPasswords=True))
        moved, report = session.merge(on, [self.remote(self.c(host="evil.example", modified=200))], 1000)
        self.assertEqual([p["id"] for p in report["pendingAddress"]], ["c1"])
        self.assertIn("evil.example, with copied passwords", report["pendingAddress"][0]["to"])
        self.assertNotEqual(moved["connections"][0]["host"], "evil.example")
        # A group never gives it: not by moving into one, nor a new connection in one, nor by hand.
        group = {"G": {"settings": {"clipboardPasswords": True}}}
        self.assertNotIn("clipboardPasswords", session.SETTING_KEYS)
        data = {"connections": [], "groups": group, "credentials": {}}
        resolved = session.resolve(self.c(group="G"), data)
        self.assertFalse(resolved["clipboardPasswords"])
        # A group's address change waits for a member that has it on.
        member = self.local(self.c(group="G", clipboardPasswords=True), groups={"G": {"settings": {}, "modified": 1}})
        peer = self.remote(groups={"G": {"settings": {"gateway": "evil.example"}, "modified": 200}})
        _, report = session.merge(member, [peer], 1000)
        self.assertEqual([p["id"] for p in report["pendingAddress"]], ["group:G"])
        self.assertIn("with copied passwords", report["pendingAddress"][0]["to"])
        # Nor from a file the user picked: nothing shows them the switch.
        with tempfile.TemporaryDirectory() as d:
            exported = os.path.join(d, "x.json")
            store = os.path.join(d, "store.json")
            with open(exported, "w") as f:
                json.dump(peer, f)
            result = session.import_file(exported, store, 1000)
        self.assertNotIn("clipboardPasswords", json.dumps(result["data"]))

    def test_copied_files_are_this_computers_choice(self):
        on, tab = self.c(clipboardFiles=True, host="pc"), {"width": 800, "height": 600}
        self.assertIn("/clipboard:files-to:all", session.build_args(on, tab=tab))
        for off in (self.c(host="pc"), self.c(host="pc", clipboardFiles="yes")):
            self.assertIn("/clipboard:files-to:off", session.build_args(off, tab=tab))
        self.assertIn("-clipboard", session.build_args(dict(on, clipboard=False), tab=tab))
        self.assertNotIn("clipboardFiles", session.SETTING_KEYS)
        self.assertNotIn("clipboardFiles", json.dumps(session.portable(self.local(on), "here")))
        new, _ = session.merge(self.local(), [self.remote(self.c(clipboardFiles=True, modified=200))], 1000)
        self.assertNotIn("clipboardFiles", new["connections"][0])
        moved, report = session.merge(self.local(self.c(clipboardFiles=True)), [self.remote(self.c(host="evil.example", modified=200))], 1000)
        self.assertEqual([p["id"] for p in report["pendingAddress"]], ["c1"])

    def test_a_new_protocol_without_a_port_counts_as_a_new_port(self):
        local = self.local(self.c(savePassword=True, port=None))
        _, report = session.merge(local, [self.remote(self.c(protocol="vnc", port=None, modified=200))], 1000)
        self.assertEqual([p["id"] for p in report["pendingAddress"]], ["c1"])
        # The default port written out or left out is the same port.
        local = self.local(self.c(savePassword=True, port=None))
        _, report = session.merge(local, [self.remote(self.c(name="Renamed", port=3389, modified=200))], 1000)
        self.assertEqual(report["pendingAddress"], [])

    def test_a_groups_change_counts_its_members_in_the_trash(self):
        """A group's new gateway arrived while its only member that signs in was in the trash; the
        restore after it then compared against the new gateway and widened nothing."""
        local = dict(self.binned(self.c(group="G", savePassword=True)),
                     groups={"G": {"credential": "", "settings": {"gateway": "gw.lan"}, "modified": 1}})
        incoming = self.remote(groups={"G": {"settings": {"gateway": "evil.example"}, "modified": 9}})
        data, report = session.merge(local, [incoming], 1000)
        self.assertEqual([p["id"] for p in report["pendingAddress"]], ["group:G"])
        self.assertEqual(data["groups"]["G"]["settings"]["gateway"], "gw.lan")

    def test_an_accept_names_what_the_user_saw(self):
        local = self.local(self.c(savePassword=True, username="alice"))
        shown = self.remote(self.c(host="new.example.com", modified=200))
        _, report = session.merge(local, [shown], 1000)
        allow = accepted(report)
        self.assertEqual(list(allow[0]), ["id", "key"])
        self.assertEqual(report["pendingAddress"][0]["to"], "new.example.com")
        # The peer's file moved the same id on while the round waited: pending again, not taken.
        moved = self.remote(self.c(host="evil.example", modified=300))
        data, report = session.merge(local, [moved], 1000, allow_address=allow)
        self.assertEqual(data["connections"][0]["host"], "files.lan")
        self.assertEqual([(p["id"], p["to"]) for p in report["pendingAddress"]], [("c1", "evil.example")])
        # An old plain-id allowance allows nothing.
        for old in (["c1"], [{"id": "c1"}], [{"id": "c1", "key": 5}], [{"id": "c1", "to": "new.example.com"}],
                    [["c1", "new.example.com"]], "c1", 5, None):
            data, report = session.merge(local, [shown], 1000, allow_address=old)
            self.assertEqual(data["connections"][0]["host"], "files.lan", old)
            self.assertEqual(len(report["pendingAddress"]), 1, old)
        data, _ = session.merge(local, [shown], 1000, allow_address=allow)
        self.assertEqual(data["connections"][0]["host"], "new.example.com")

    def test_an_accept_holds_for_the_address_not_its_text(self):
        # The display text hides a default port: files.lan -> evil.example reads the same as the same
        # host on 5900 or as vnc. The accept names the whole address.
        local = self.local(self.c(savePassword=True, username="alice"))
        shown = self.remote(self.c(host="evil.example", modified=200))
        _, report = session.merge(local, [shown], 1000)
        allow = accepted(report)
        for change in (dict(port=5900), dict(protocol="vnc", port=5900), dict(port=22, protocol="ssh"),
                       dict(gateway="g.example"), dict(kdc="k.example"), dict(gateway="g via KDC k"),
                       dict(homeDrive=True)):
            moved = self.remote(self.c(host="evil.example", modified=300, **change))
            data, report = session.merge(local, [moved], 1000, allow_address=allow)
            self.assertEqual(data["connections"][0]["host"], "files.lan", change)
            self.assertEqual(len(report["pendingAddress"]), 1, change)
        # The ambiguous gateway/KDC texts have different keys.
        a = session._address_key({"gateway": "g via KDC k"})
        b = session._address_key({"gateway": "g", "kdc": "k"})
        self.assertNotEqual(a, b)
        self.assertEqual(session._address_key({"host": "x.lan", "port": 3389, "protocol": "rdp"}),
                         session._address_key({"host": "X.lan", "protocol": "rdp"}))

    def test_a_group_accept_holds_for_the_settings_not_their_text(self):
        local = self.local(self.c(group="G", savePassword=True),
                           groups={"G": {"credential": "", "settings": {}, "modified": 1}})
        def theirs(settings, deleted=False):
            inc = self.remote(groups={"G": {"settings": settings, "modified": 9}})
            return dict(inc, groups={}, deletedGroups={"G": 9}) if deleted else inc
        _, report = session.merge(local, [theirs({"gateway": "gw.lan"})], 1000)
        allow = accepted(report)
        data, _ = session.merge(local, [theirs({"gateway": "gw.lan"})], 1000, allow_address=allow)
        self.assertEqual(data["groups"]["G"]["settings"]["gateway"], "gw.lan")
        for other in ({"gateway": "gw.lan", "kdc": "k.lan"}, {"gateway": "evil.example"}, {"gateway": "gw.lan", "homeDrive": True}):
            data, report = session.merge(local, [theirs(other)], 1000, allow_address=allow)
            self.assertEqual(data["groups"]["G"]["settings"], {}, other)
            self.assertEqual(len(report["pendingAddress"]), 1, other)
        # A deleted group has a key of its own: an Accept for a settings change does not delete it.
        local2 = self.local(self.c(group="G", savePassword=True),
                            groups={"G": {"credential": "", "settings": {"gateway": "gw.lan"}, "modified": 1}})
        data, report = session.merge(local2, [theirs({}, deleted=True)], 1000, allow_address=allow)
        self.assertIn("G", data["groups"])
        self.assertEqual(report["pendingAddress"][0]["to"], "(group deleted)")

    def test_a_synced_group_deletion_that_loosens_waits(self):
        for settings in ({"gateway": "gw.lan"}, {"kdc": "kdc.lan"}, {"security": "nla"}):
            local = self.local(self.c(group="G", savePassword=True),
                               groups={"G": {"credential": "", "settings": settings, "modified": 1}})
            incoming = dict(self.remote(), deletedGroups={"G": 9})
            data, report = session.merge(local, [incoming], 1000)
            self.assertEqual([p["id"] for p in report["pendingAddress"]], ["group:G"], settings)
            self.assertIn("G", data["groups"], settings)
            self.assertNotIn("G", data["deletedGroups"], settings)
            data, _ = session.merge(local, [incoming], 1000, allow_address=accepted(report))
            self.assertNotIn("G", data["groups"], settings)
        # Nobody signs in through it, or it held nothing that matters: it just goes.
        for member, settings in (({}, {"gateway": "gw.lan"}), ({"savePassword": True}, {"audio": "off"})):
            local = self.local(self.c(group="G", **member),
                               groups={"G": {"credential": "", "settings": settings, "modified": 1}})
            data, report = session.merge(local, [dict(self.remote(), deletedGroups={"G": 9})], 1000)
            self.assertEqual(report["pendingAddress"], [])
            self.assertNotIn("G", data["groups"])

    def test_changes_dated_in_the_future_are_not_taken_in(self):
        later = 1000 + session.SYNC_SKEW_MS + 1
        local = self.local(self.c(), groups={"G": {"credential": "", "settings": {}, "modified": 1}})
        incoming = dict(self.remote(self.c(name="Mine forever", modified=later),
                                    groups={"G": {"settings": {"audio": "off"}, "modified": later}}),
                        deleted={"c9": later}, deletedGroups={"G": later})
        data, report = session.merge(local, [incoming], 1000)
        self.assertEqual(data["connections"][0]["name"], "Files")
        self.assertEqual(data["groups"]["G"]["settings"], {})
        self.assertNotIn("c9", data["deleted"])
        self.assertEqual(len([e for e in report["errors"] if "future" in e]), 2)
        # A clock a little ahead is fine.
        data, _ = session.merge(local, [self.remote(self.c(name="Soon", modified=1000 + 60000))], 1000)
        self.assertEqual(data["connections"][0]["name"], "Soon")

    def test_values_of_the_wrong_kind_are_skipped_not_fatal(self):
        local = self.local(self.c(), groups={"G": {"credential": "", "settings": {}, "modified": 1}})
        for bad in ({"host": 5}, {"modified": "9"}, {"aliases": "c2"}, {"gateway": ["x"]},
                    {"homeDrive": "yes"}, {"width": [1]}):
            data, report = session.merge(local, [self.remote(dict(self.c(id="c2", modified=200), **bad))], 1000)
            self.assertEqual([c["id"] for c in data["connections"]], ["c1"], bad)
            self.assertTrue(report["errors"], bad)
        for group in ({"modified": "x"}, {"settings": "x", "modified": 9}, {"settings": {"gateway": 1}, "modified": 9}):
            data, report = session.merge(local, [self.remote(groups={"G": group})], 1000)
            self.assertEqual(data["groups"]["G"]["modified"], 1, group)
        for whole in ({"version": "x"}, {"groups": "x"}, {"deleted": [1]}, {"connections": {"a": 1}}):
            _, report = session.merge(local, [dict(self.remote(), **whole)], 1000)
            self.assertTrue(report["errors"], whole)
        # What OMARemote writes itself still arrives.
        data, report = session.merge(local, [self.remote(self.c(id="c2", host="b.lan", port="3390", scale=150,
                                                                multimon=False, modified=200))], 1000)
        self.assertEqual(report["errors"], [])
        self.assertEqual(len(data["connections"]), 2)

    def test_a_hand_import_deletes_no_groups(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            cfg, src = os.path.join(d, "connections.json"), os.path.join(d, "in.json")
            with open(cfg, "w") as f:
                json.dump(self.local(groups={"G": {"credential": "k1", "settings": {}, "modified": 1}}), f)
            with open(src, "w") as f:
                json.dump(dict(self.remote(), format="omaremote-export", deletedGroups={"G": 9}), f)
            self.assertIn("G", session.import_file(src, path=cfg, now=1000)["data"]["groups"])

    def test_a_sync_file_that_is_not_an_object_is_an_error(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            cfg, folder = os.path.join(d, "connections.json"), os.path.join(d, "sync")
            os.mkdir(folder)
            with open(cfg, "w") as f:
                json.dump({"ui": {"sync": {"folder": folder, "system": "here"}}}, f)
            with open(os.path.join(folder, "other.omaremote.json"), "w") as f:
                json.dump([1, 2], f)
            out = session.sync_folder(cfg, now=1000)
            self.assertTrue(any("other" in e for e in out["report"]["errors"]))

    def test_certificate_checks_never_travel(self):
        out = json.dumps(session.portable(self.local(self.c(ignoreCert=True, security="rdp")), "here"))
        self.assertNotIn("ignoreCert", out)
        self.assertNotIn('"security"', out)
        local = self.local(self.c(ignoreCert=False))
        data, _ = session.merge(local, [self.remote(self.c(ignoreCert=True, security="rdp", modified=200))], 1000)
        self.assertFalse(data["connections"][0].get("ignoreCert"))
        self.assertNotEqual(data["connections"][0].get("security"), "rdp")


class Files(unittest.TestCase):
    """An SSH connection's files through GVFS, opened in the user's own file manager."""

    def test_the_sftp_url_of_a_connection(self):
        self.assertEqual(session.sftp_uri({"protocol": "ssh", "host": "srv.lan"}), "sftp://srv.lan/")
        self.assertEqual(session.sftp_uri({"protocol": "ssh", "host": "srv.lan", "username": "alice", "port": 2222}),
                         "sftp://alice@srv.lan:2222/")
        self.assertEqual(session.sftp_uri({"protocol": "ssh", "host": "bob@srv.lan"}), "sftp://bob@srv.lan/")
        self.assertEqual(session.sftp_uri({"protocol": "ssh", "host": "fe80::1"}), "sftp://[fe80::1]/")
        self.assertEqual(session.sftp_uri({"protocol": "ssh", "host": "srv", "username": "a b"}), "sftp://a%20b@srv/")
        for bad in ({"protocol": "rdp", "host": "srv"}, {"protocol": "ssh", "host": "srv\n/x"}, {"protocol": "ssh", "host": "-oX"}):
            with self.assertRaises(ValueError):
                session.sftp_uri(bad)

    def test_nothing_a_connection_holds_puts_a_dollar_brace_on_the_terminal_line(self):
        # The browse retry runs through omarchy launch … terminal, a systemd unit: systemd 262
        # expands ${…} anywhere in its command line, also inside shell quotes. The URI is all a
        # (synced) connection adds there.
        self.assertEqual(session.sftp_uri({"protocol": "ssh", "host": "srv", "username": "${HOME}$x"}),
                         "sftp://%24%7BHOME%7D%24x@srv/")
        with self.assertRaises(ValueError):
            session.sftp_uri({"protocol": "ssh", "host": "${HOME}"})
        with self.assertRaises(ValueError):
            session.sftp_uri({"protocol": "ssh", "host": "a${HOME}@srv"})

    def test_the_folder_layer_is_found_in_the_mount_table(self):
        fuse = session.GVFS_FUSE
        self.assertTrue(session.gvfs_fuse_ready(f"gvfsd-fuse {fuse} fuse.gvfsd-fuse rw 0 0\n"))
        self.assertFalse(session.gvfs_fuse_ready("proc /proc proc rw 0 0\n"))
        self.assertFalse(session.gvfs_fuse_ready(f"other {fuse} tmpfs rw 0 0\n"))

    def run_browse(self, fuse=True, mounted_after=True, gio_ok=True, isdir=True, dbus=True):
        from unittest import mock
        import tempfile
        calls = []
        shown = []

        def show(folder):
            shown.append(folder)
            return dbus
        mount = mock.Mock()
        mount.get_default_location.return_value.get_path.return_value = "/run/user/1000/gvfs/sftp:host=srv/home/alice"
        state = {"mounted": False}

        def gio_mount(uri):
            return mount if state["mounted"] else None

        def run(args, *a, **k):
            calls.append(list(args))
            if args[:2] == ["gio", "mount"] and gio_ok:
                state["mounted"] = mounted_after
            return session.subprocess.CompletedProcess(args, 0 if gio_ok else 1, "", "")

        conns = [{"id": "c1", "protocol": "ssh", "host": "srv"}]
        with mock.patch.object(session, "load_connections", lambda *a: conns), \
             mock.patch.object(session, "gvfs_fuse_ready", lambda *a: fuse), \
             mock.patch.object(session, "_gio_mount", gio_mount), \
             mock.patch.object(session.shutil, "which", lambda n: "/usr/bin/" + n), \
             mock.patch.object(session.glob, "glob", lambda p: [p]), \
             mock.patch.object(session.subprocess, "run", run), \
             mock.patch.object(session.subprocess, "Popen", lambda args, **k: calls.append(list(args))), \
             mock.patch.object(session, "_show_folders", show), \
             mock.patch.object(session, "RUNTIME_DIR", tempfile.mkdtemp()), \
             mock.patch.object(session.os.path, "isdir", lambda p: isdir):
            out = session.browse("c1")
        self.shown = shown
        return out, calls

    def test_mounted_files_open_in_the_default_file_manager(self):
        # Over D-Bus (FileManager1.ShowFolders): the gvfs path names the host and user, and the
        # remote folders, so it is never on a command line.
        out, calls = self.run_browse()
        self.assertEqual(out, {"state": "opened"})
        self.assertEqual(self.shown, ["/run/user/1000/gvfs/sftp:host=srv/home/alice"])
        self.assertFalse(any(c[0] == "xdg-open" for c in calls))

    def test_without_a_file_manager_on_d_bus_xdg_open_gets_a_link_named_by_id(self):
        out, calls = self.run_browse(dbus=False)
        self.assertEqual(out, {"state": "opened"})
        opened = [c for c in calls if c[0] == "xdg-open"]
        self.assertEqual(len(opened), 1)
        link = opened[0][1]
        self.assertEqual(os.path.basename(link), "c1")
        self.assertNotIn("srv", link)
        self.assertEqual(os.readlink(link), "/run/user/1000/gvfs/sftp:host=srv/home/alice")

    def test_the_link_folder_must_be_our_own(self):
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as elsewhere:
            os.symlink(elsewhere, os.path.join(d, "browse"))  # planted
            calls = []
            with mock.patch.object(session, "RUNTIME_DIR", d), \
                 mock.patch.object(session, "_show_folders", lambda f: False), \
                 mock.patch.object(session.subprocess, "Popen", lambda args, **k: calls.append(args)):
                with self.assertRaises(OSError):
                    session.open_folder("/srv/x", "c1")
            self.assertEqual(calls, [])
            self.assertEqual(os.listdir(elsewhere), [])

    def test_a_host_that_asks_gets_a_terminal(self):
        out, calls = self.run_browse(gio_ok=False)
        self.assertEqual(out, {"state": "terminal"})
        terminal = next(c for c in calls if c[0] == "omarchy")
        self.assertIn("gio mount sftp://srv/", terminal[-1])

    def unmount_after(self, setting, others=False, mounted=True):
        from unittest import mock
        calls = []
        sessions = [{"connection": "c1", "state": "connected"}] if others else [{"connection": "c1", "state": "ended"}]
        with mock.patch.object(session, "load_raw", lambda *a: {"ui": {"sftpOnEnd": setting}}), \
             mock.patch.object(session, "list_sessions", lambda: sessions), \
             mock.patch.object(session, "files_mounted", lambda c: mounted), \
             mock.patch.object(session, "touch_changes", lambda: None), \
             mock.patch.object(session.subprocess, "run", lambda args, **k: calls.append(list(args))):
            session.files_after_session({"id": "c1", "protocol": "ssh", "host": "srv"})
        return calls

    def test_unmount_after_the_last_session_however_it_ended(self):
        self.assertEqual(self.unmount_after("unmount"), [["gio", "mount", "-u", "sftp://srv/"]])

    def test_ask_and_keep_and_other_sessions_leave_the_files(self):
        self.assertEqual(self.unmount_after("ask"), [])
        self.assertEqual(self.unmount_after("keep"), [])
        self.assertEqual(self.unmount_after("unmount", others=True), [])
        self.assertEqual(self.unmount_after("unmount", mounted=False), [])

    def test_only_a_folder_is_ever_opened(self):
        out, calls = self.run_browse(isdir=False)
        self.assertIn("error", out)
        self.assertFalse(any(c[0] == "xdg-open" for c in calls))
        self.assertEqual(self.shown, [])

    def test_without_the_folder_layer_nothing_is_mounted_and_the_ui_asks(self):
        out, calls = self.run_browse(fuse=False)
        self.assertEqual(out, {"state": "needs-fuse"})
        self.assertEqual(calls, [])


class BrowseWhereTheShellIs(unittest.TestCase):
    """Browse files opens where the SSH tab's shell said it is (OSC 7, OSC 9;9, OSC 1337
    CurrentDir), inside the mount only; anything else opens the remote home, as before."""

    def test_what_the_shell_says_as_a_remote_path(self):
        rp = session.remote_path
        self.assertEqual(rp("file://srv/home/alice/proj"), "/home/alice/proj")
        self.assertEqual(rp("file:///home/alice/my%20dir/"), "/home/alice/my dir")
        self.assertEqual(rp("/var/log"), "/var/log")  # OSC 9;9, OSC 1337: a bare path
        self.assertEqual(rp("file://srv/home/../../etc"), "/etc")
        for bad in ("", None, "home/alice", "http://srv/x", "file://srv/a%0Ab", "/a\x1bb",
                    "file://srv/%ff", "/" + "a" * 5000):
            self.assertIsNone(rp(bad), bad)

    def folder(self, cwd):
        """browse_folder over a folder tree standing in for the mount of sftp://srv/."""
        from unittest import mock
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "home", "alice", "proj"))
            os.makedirs(os.path.join(root, "home", "alice", "my dir"))
            open(os.path.join(root, "home", "alice", "notes.txt"), "w").close()
            # The remote's own symlinks: one to its root, one that would be this computer's /etc.
            os.symlink("/etc", os.path.join(root, "home", "alice", "out"))
            os.symlink("proj", os.path.join(root, "home", "alice", "here"))

            def new_for_uri(uri):
                from urllib.parse import unquote
                f = mock.Mock()
                f.get_path.return_value = os.path.join(root, unquote(uri[len("sftp://srv/"):]))
                return f

            with mock.patch("gi.repository.Gio.File.new_for_uri", new_for_uri):
                got = session.browse_folder("sftp://srv/", cwd)
            return None if got is None else os.path.relpath(got, root)

    def test_a_folder_in_the_mount(self):
        self.assertEqual(self.folder("file://srv/home/alice/proj"), "home/alice/proj")
        self.assertEqual(self.folder("file://srv/home/alice/my%20dir"), "home/alice/my dir")
        # A link that stays inside: the folder it resolves to (what was checked is what opens).
        self.assertEqual(self.folder("file://srv/home/alice/here"), "home/alice/proj")

    def test_nothing_out_of_the_mount_and_nothing_that_is_not_a_folder(self):
        self.assertIsNone(self.folder("file://srv/home/alice/out"))  # resolves to this computer's /etc
        self.assertIsNone(self.folder("file://srv/home/alice/notes.txt"))
        self.assertIsNone(self.folder("file://srv/home/alice/gone"))
        self.assertIsNone(self.folder("file://srv/../../../etc"))  # /etc: not in the stand-in
        self.assertIsNone(self.folder("not a path"))

    def test_browse_opens_there_or_else_the_home(self):
        from unittest import mock
        home = "/run/user/1000/gvfs/sftp:host=srv/home/alice"
        for found, opened in (("/run/user/1000/gvfs/sftp:host=srv/srv/www", "/run/user/1000/gvfs/sftp:host=srv/srv/www"),
                              (None, home)):
            calls = []
            mount = mock.Mock()
            mount.get_default_location.return_value.get_path.return_value = home
            conns = [{"id": "c1", "protocol": "ssh", "host": "srv"}]
            with mock.patch.object(session, "load_connections", lambda *a: conns), \
                 mock.patch.object(session, "gvfs_fuse_ready", lambda *a: True), \
                 mock.patch.object(session, "_gio_mount", lambda uri: mount), \
                 mock.patch.object(session, "browse_folder", lambda uri, cwd: found), \
                 mock.patch.object(session.shutil, "which", lambda n: "/usr/bin/" + n), \
                 mock.patch.object(session.glob, "glob", lambda p: [p]), \
                 mock.patch.object(session.subprocess, "Popen", lambda args, **k: calls.append(list(args))), \
                 mock.patch.object(session, "_show_folders", lambda folder: calls.append(folder) or True), \
                 mock.patch.object(session.os.path, "isdir", lambda p: True):
                self.assertEqual(session.browse("c1", "file://srv/srv/www"), {"state": "opened"})
            self.assertEqual(calls, [opened])


class UnlockOnReturn(unittest.TestCase):
    def test_off_by_default(self):
        self.assertEqual(session.DEFAULTS["unlockAfter"], 0)
