import base64
import importlib.machinery
import json
import re
import shutil
import socket
import importlib.util
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
_loader = importlib.machinery.SourceFileLoader("session", os.path.join(HERE, "..", "bin", "omaremote-session"))
_spec = importlib.util.spec_from_loader("session", _loader)
session = importlib.util.module_from_spec(_spec)
_loader.exec_module(session)

PROTO_TEST = os.path.join(HERE, "..", "native", "build", "gliff-proto-test")


def gliff(**kw):
    return dict({"id": "g1", "name": "PC", "host": "pc.lan", "protocol": "gliff"}, **kw)


class Protocol(unittest.TestCase):
    @unittest.skipUnless(os.access(PROTO_TEST, os.X_OK), "native build missing: ninja -C native/build")
    def test_encodings_match_gliff_proto(self):
        """native/gliff/msg.hpp against gliff-proto's own fixtures, and hostile bodies."""
        out = subprocess.run([PROTO_TEST], capture_output=True, text=True, timeout=10)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)

    @unittest.skipUnless(os.access(PROTO_TEST, os.X_OK), "native build missing: ninja -C native/build")
    def test_a_servers_text_cannot_forge_log_lines(self):
        """The supervisor reads the session log line by line; a server's error message with line breaks
        must not add "connected to" or "connection failed" lines (security review 0.9.0)."""
        out = subprocess.run([PROTO_TEST], capture_output=True, text=True, timeout=10).stdout
        lines = out.splitlines()
        self.assertTrue(any(l.startswith("[omaremote] server error 1: x ") for l in lines), out)
        self.assertFalse(any(l.startswith("[omaremote] connected to") for l in lines))
        self.assertEqual(session.SSH_FAILED_RE.findall(out), [])


class Capture(unittest.TestCase):
    def test_shortcuts_are_captured_only_while_connected(self):
        """Gliff#142: while connecting, reconnecting or ended the compositor keeps its shortcuts, so a
        session that does not answer can be left with them. (No offscreen harness loads SessionView.)"""
        with open(os.path.join(HERE, "..", "ui", "SessionView.qml"), encoding="utf-8") as f:
            source = f.read()
        self.assertRegex(source, r'captureShortcuts: !!root\.session && root\.session\.protocol === "gliff" && root\.showDesktop\n')
        self.assertIn('readonly property bool showDesktop: view.state === "connected" && live', source)


class Reconnect(unittest.TestCase):
    def test_a_new_clipboard_gets_what_the_one_before_it_knew(self):
        """gliff-proto-test covers Clipboard's handover; this that start_server hands it on."""
        with open(os.path.join(HERE, "..", "native", "gliff", "main.cpp")) as f:
            source = f.read()
        self.assertIn("g.clip->handover()", source)
        self.assertRegex(source, r"make_unique<gliff::Clipboard>\(.*\n.*\n.*, before\);")


class Command(unittest.TestCase):
    def test_ssh_as_gliff_runs_it(self):
        """Mirroring the main screen by default, as Gliff's own client does without arguments."""
        self.assertEqual(session.build_gliff_command(gliff()),
                         ["ssh", "-T", "-o", "Compression=no", "-o", "IPQoS=lowdelay", "--", "pc.lan",
                          "gliff-server", "--stdio", "--output", "auto"])

    def test_user_key_and_options_go_before_the_host(self):
        cmd = session.build_gliff_command(gliff(port=2222, username="me", sshKey="~/.ssh/id_x", sshArgs="-J jump.lan"))
        host = cmd.index("pc.lan")
        self.assertEqual(cmd[host - 1], "--")
        for word in ("-p", "2222", "-l", "me", "-J", "jump.lan", "IdentitiesOnly=yes"):
            self.assertLess(cmd.index(word), host)

    def test_the_remote_command_is_fixed_words(self):
        """ssh hands the remote command to the remote shell: nothing of the connection goes into it."""
        cmd = session.build_gliff_command(gliff(sshArgs="-A", gliffScreen="private; touch /tmp/x", name="$(x)"))
        self.assertEqual(cmd[cmd.index("pc.lan") + 1:], ["gliff-server", "--stdio", "--output", "auto"])
        cmd = session.build_gliff_command(gliff(gliffScreen="private"))
        self.assertEqual(cmd[cmd.index("pc.lan") + 1:], ["gliff-server", "--stdio", "--headless"])

    def test_server_options_are_fixed_words(self):
        cmd = session.build_gliff_command(gliff(gliffOutput="DP-1", gliffColour="low", gliffCapture="shm"))
        self.assertEqual(cmd[cmd.index("pc.lan") + 1:],
                         ["gliff-server", "--stdio", "--output", "DP-1", "--low-bandwidth", "--capture", "shm"])
        cmd = session.build_gliff_command(gliff(gliffColour="full", gliffCapture="weird", gliffServer="~/bin/gliff-server"))
        self.assertEqual(cmd[cmd.index("pc.lan") + 1:], ["~/bin/gliff-server", "--stdio", "--output", "auto", "--full-chroma"])
        # A private screen names no output, whatever is stored.
        cmd = session.build_gliff_command(gliff(gliffScreen="private", gliffOutput="DP-1"))
        self.assertEqual(cmd[cmd.index("pc.lan") + 1:], ["gliff-server", "--stdio", "--headless"])

    def test_shell_characters_never_reach_the_remote_command(self):
        """A synced screen name or server path could carry a command for the remote shell."""
        for bad in ("DP-1; rm -rf ~", "$(id)", "`id`", "a b", "-oFoo", "x|y", "a\nb", "DP-1&"):
            with self.assertRaises(ValueError, msg=bad):
                session.build_gliff_command(gliff(gliffOutput=bad))
        for bad in ("gliff-server; id", "$(id)", "-x", "a b", "env FOO=1 gliff-server", "x>y"):
            with self.assertRaises(ValueError, msg=bad):
                session.build_gliff_command(gliff(gliffServer=bad))

    def test_decoding_choice(self):
        self.assertIn("video=auto", session.build_gliff_config(gliff()))
        self.assertIn("video=cpu", session.build_gliff_config(gliff(gliffVideo="cpu")))
        self.assertIn("video=auto", session.build_gliff_config(gliff(gliffVideo="gpu; x")))

    def test_a_host_that_looks_like_an_option_is_refused(self):
        with self.assertRaises(ValueError):
            session.build_gliff_command(gliff(host="-oProxyCommand=evil"))

    def test_config_lines(self):
        lines = session.build_gliff_config(gliff())
        self.assertIn("host=pc.lan", lines)
        self.assertIn("headless=0", lines)
        self.assertIn("arg=gliff-server", lines)
        self.assertIn("headless=1", session.build_gliff_config(gliff(gliffScreen="private")))
        self.assertIn("clipboard=1", lines)
        self.assertIn("clipboard=0", session.build_gliff_config(gliff(clipboard=False)))
        self.assertIn("clipboardPasswords=0", lines)
        self.assertIn("clipboardPasswords=1", session.build_gliff_config(gliff(clipboardPasswords=True)))
        self.assertIn("clipboardPasswords=0", session.build_gliff_config(gliff(clipboardPasswords=1)))  # as VNC reads it

    def test_default_port(self):
        data = {"credentials": [], "groups": {}, "connections": []}
        self.assertEqual(session.resolve(gliff(), data)["port"], 22)


QML = shutil.which("qml6") or shutil.which("qml")


@unittest.skipUnless(QML, "needs qml6")
class Stats(unittest.TestCase):
    """The stats line in the bottom bar: Format.parseStats, statsParts (most important first, the
    bar drops from the end) and statsRows (the card), through tests/qml/format.qml."""

    @classmethod
    def setUpClass(cls):
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_FORCE_STDERR_LOGGING="1")
        p = subprocess.run([QML, os.path.join(HERE, "qml", "format.qml")], env=env,
                           capture_output=True, text=True, timeout=30)
        found = re.search(r"RESULT (\{.*\})", p.stderr + p.stdout)
        assert found, p.stderr
        cls.r = json.loads(found.group(1))
        assert "error" not in cls.r, cls.r["error"]

    def test_a_good_link_starts_with_fps(self):
        self.assertEqual(self.r["okParts"], ["60 fps", "4 ms ping", "42.3 Mbit/s", "decode 6.1 ms (VA-API)",
                                             "3668×2064 4:4:4", "server GPU"])
        self.assertEqual(self.r["okRows"][0], ["Connection", "good"])

    def test_a_warning_names_its_reason_first(self):
        self.assertEqual(self.r["warnParts"][:2], ["congested, at most 15 fps", "3 fps"])
        # No round trip measured yet: no ping fact.
        self.assertNotIn("-1 ms ping", self.r["warnParts"])

    def test_reconnecting_has_only_the_reason(self):
        self.assertEqual(self.r["reconnecting"], ["reconnecting"])

    def test_unknown_health_is_ok_and_empty_is_nothing(self):
        self.assertEqual(self.r["odd"], "ok")
        self.assertIsNone(self.r["noStats"])


class Exit(unittest.TestCase):
    def test_a_disconnect_is_no_error(self):
        for code in (0, 11, -15):
            self.assertIsNone(session.describe_exit(code, "", "gliff"))

    def test_the_session_says_why(self):
        tail = "[omaremote] connection failed: No gliff-server on pc.lan: install it there with omarchy pkg add gliff\n"
        self.assertEqual(session.describe_exit(131, tail, "gliff"),
                         "No gliff-server on pc.lan: install it there with omarchy pkg add gliff")

    def test_otherwise_the_code(self):
        self.assertEqual(session.describe_exit(147, "", "gliff"), "The connection was lost")


# A fake gliff-server on the helper's stdin/stdout: HelloAck, one StreamConfig of the given size,
# then one keyframe (an Annex B H.264 picture made by ffmpeg) of its own size.
FAKE_SERVER = r'''
import json, struct, sys, time

def head(major, n):
    if n < 24:
        return bytes([major << 5 | n])
    for extra, fmt in ((24, ">B"), (25, ">H"), (26, ">I"), (27, ">Q")):
        if n < 1 << (8 * struct.calcsize(fmt)):
            return bytes([major << 5 | extra]) + struct.pack(fmt, n)

def cbor(v):
    if v is None:
        return b"\xf6"
    if isinstance(v, bool):
        return b"\xf5" if v else b"\xf4"
    if isinstance(v, int):
        return head(0, v)
    if isinstance(v, bytes):
        return head(2, len(v)) + v
    if isinstance(v, str):
        return head(3, len(v.encode())) + v.encode()
    return head(4, len(v)) + b"".join(cbor(x) for x in v)

def send(variant, fields, payload=b""):
    body = cbor([variant, fields])
    sys.stdout.buffer.write(struct.pack("<II", len(body), len(payload)) + body + payload)
    sys.stdout.buffer.flush()

width, height, picture = int(sys.argv[1]), int(sys.argv[2]), open(sys.argv[3], "rb").read()
import os
send(0, [1, [False, "DP-1"], [["DP-1", width, height, 1000]], json.loads(os.environ.get("FAKE_FEATURES", "[]"))])
send(1, [1, 2, None, width, height, 1000, b"", None, width, height, 60])
# FAKE_ERROR_FIRST: the host ends the session before the first picture.
if os.environ.get("FAKE_ERROR_FIRST"):
    send(9, [257, os.environ.get("FAKE_ERROR_TEXT", ""), None])
    sys.exit(1)
send(2, [1, 0, True, [[0, 0, width, height]], len(picture), 0], picture)
# FAKE_ERROR: the code the host ends the session with (a message of 257 is "ended by the host").
if os.environ.get("FAKE_ERROR"):
    time.sleep(0.3)
    send(9, [int(os.environ["FAKE_ERROR"]), os.environ.get("FAKE_ERROR_TEXT", ""), None])
    sys.exit(1)

# The client's scroll messages (PointerAxis), one line each into argv[4] when it is given.
def item(b, i):
    major, n = b[i] >> 5, b[i] & 31
    i += 1
    if major == 7:
        if n == 27:
            return struct.unpack(">d", b[i:i + 8])[0], i + 8
        if n == 26:
            return struct.unpack(">f", b[i:i + 4])[0], i + 4
        return {20: False, 21: True, 22: None}.get(n), i
    if n >= 24:
        size = 1 << (n - 24)
        n, i = int.from_bytes(b[i:i + size], "big"), i + size
    if major == 0:
        return n, i
    if major == 1:
        return -1 - n, i
    if major in (2, 3):
        return b[i:i + n], i + n
    out = []
    for _ in range(n * (2 if major == 5 else 1)):
        v, i = item(b, i)
        out.append(v)
    return out, i

def exact(n):
    data = b""
    while len(data) < n:
        more = sys.stdin.buffer.read(n - len(data))
        if not more:
            sys.exit(0)
        data += more
    return data

axes = open(sys.argv[4], "w", buffering=1) if len(sys.argv) > 4 else None
# FAKE_LOG: every message of the client, one JSON line each.
log = open(os.environ["FAKE_LOG"], "w", buffering=1) if os.environ.get("FAKE_LOG") else None
while True:
    blen, plen = struct.unpack("<II", exact(8))
    body = exact(blen)
    exact(plen)
    msg, _ = item(body, 0)
    if log and msg[0] != 6:
        log.write(json.dumps(msg, default=lambda b: b.decode("latin-1")) + "\n")
    if axes and msg[0] == 5:
        axes.write(json.dumps(msg[1]) + "\n")
'''

GLIFF = os.path.join(HERE, "..", "native", "build", "omaremote-gliff")


@unittest.skipUnless(os.path.exists(GLIFF), "needs the native build (ninja -C native/build)")
@unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg with libx264 to make a test picture")
class Decoder(unittest.TestCase):
    """A server sizes the decoder: its stream may not pass what Hello asked for (3840x2160), and its
    pictures not their StreamConfig, or FFmpeg allocates for them before anything is shown
    (omarchy-plugin-marketplace#12352)."""

    def picture(self, d, size):
        path = os.path.join(d, size + ".h264")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=black:s={size}:r=25",
                        "-frames:v", "1", "-c:v", "libx264", "-preset", "ultrafast", "-f", "h264", path], check=True)
        return path

    def run_session(self, stream, picture, extra=(), env=None):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        self.dir = d
        server = os.path.join(d, "server.py")
        with open(server, "w") as f:
            f.write(FAKE_SERVER)
        w, h = stream
        args = [sys.executable, "-I", server, str(w), str(h), self.picture(d, picture), *extra]
        p = subprocess.Popen([GLIFF], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             env=dict(os.environ, OMAREMOTE_SOCKET=os.path.join(d, "s"), **(env or {})), text=True)
        self.addCleanup(p.stdout.close)
        self.addCleanup(lambda: p.poll() is None and p.kill())
        p.stdin.write("host=pc.lan\nvideo=cpu\nclipboard=0\n" + "".join(f"arg={a}\n" for a in args))
        p.stdin.close()
        return p

    def test_a_picture_of_its_stream_size_is_shown(self):
        p = self.run_session((64, 40), "64x40")
        lines = []
        reader = threading.Thread(target=lambda: lines.extend(p.stdout), daemon=True)
        reader.start()
        deadline = time.monotonic() + 10
        while not any("desktop is 64x40" in l for l in lines) and time.monotonic() < deadline and p.poll() is None:
            time.sleep(0.02)
        p.terminate()
        rc = p.wait(5)
        reader.join(5)
        self.assertIn("desktop is 64x40", "".join(lines))
        self.assertEqual(rc, 11, "".join(lines))

    def test_a_trackpad_scrolls_smoothly_and_a_wheel_in_notches(self):
        """A trackpad's pixels go as they are with no notch (gliff#70: a notch per tiny event scrolled
        many times too far); a wheel keeps its notches; the end of a swipe stops both axes."""
        axes = os.path.join(tempfile.mkdtemp(), "axes")
        self.addCleanup(shutil.rmtree, os.path.dirname(axes))
        p = self.run_session((64, 40), "64x40", (axes,))
        lines = []
        threading.Thread(target=lambda: lines.extend(p.stdout), daemon=True).start()
        deadline = time.monotonic() + 10
        while not any("desktop is 64x40" in l for l in lines):
            self.assertTrue(time.monotonic() < deadline and p.poll() is None, "".join(lines))
            time.sleep(0.02)
        ui = socket.socket(socket.AF_UNIX)
        self.addCleanup(ui.close)
        ui.connect(os.path.join(self.dir, "s"))
        ui.sendall(b"wheel 120 0 10 10\nwheel 16 0 10 10 2 0\nwheel 0 -8 10 10 0 -1\nwheel-end\n")
        want = [[0, -15.0, -1, False], [0, -2.0, None, False], [1, 1.0, None, False],
                [0, 0.0, None, True], [1, 0.0, None, True]]
        got = []
        while len(got) < len(want) and time.monotonic() < deadline:
            time.sleep(0.02)
            with open(axes) as f:
                got = [json.loads(l) for l in f]
        p.terminate()
        p.wait(5)
        self.assertEqual(got, want)

    def connected(self, p):
        """The session's log lines, read in the background, once it shows its first picture."""
        lines = []
        threading.Thread(target=lambda: lines.extend(p.stdout), daemon=True).start()
        deadline = time.monotonic() + 10
        while not any("desktop is" in l for l in lines):
            self.assertTrue(time.monotonic() < deadline and p.poll() is None, "".join(lines))
            time.sleep(0.02)
        return lines

    def sent(self, path, variant, count=1, timeout=5):
        """What the client sent of a message number (the fake server's FAKE_LOG), once there are count."""
        deadline = time.monotonic() + timeout
        while True:
            try:
                with open(path) as f:
                    got = [m[1] for m in map(json.loads, f) if m[0] == variant]
            except FileNotFoundError:
                got = []
            if len(got) >= count or time.monotonic() > deadline:
                return got
            time.sleep(0.02)

    def leds(self, caps, num):
        """A /sys/class/leds of its own (OMAREMOTE_LEDS) with one keyboard's Caps and Num Lock."""
        d = os.path.join(tempfile.mkdtemp(), "leds")
        self.addCleanup(shutil.rmtree, os.path.dirname(d))
        for name, on in (("capslock", caps), ("numlock", num), ("scrolllock", True)):
            os.makedirs(os.path.join(d, f"input9::{name}"))
            with open(os.path.join(d, f"input9::{name}", "brightness"), "w") as f:
                f.write("1\n" if on else "0\n")
        return d

    def test_the_host_ending_the_session_is_not_reconnected(self):
        """Error 257 (gliff#87): the host ended it on purpose. A dropped link is tried again, this is not;
        a session that was up ends with exit 0, and the tab says why, as for RDP's server end (not the
        host's own words: those are only in the log)."""
        p = self.run_session((64, 40), "64x40", env={"FAKE_ERROR": "257", "FAKE_ERROR_TEXT": "closed on the host"})
        rc = p.wait(15)
        log = p.stdout.read()
        self.assertIn("Disconnected by the host: closed on the host", log)
        self.assertNotIn("reconnecting", log)
        self.assertNotIn("connection failed", log)
        self.assertEqual(rc, 0, log)
        self.assertEqual(session.describe_exit(rc, log, "gliff"), "Disconnected by the host")
        self.assertIsNone(session.describe_exit(0, "[omaremote] session ended\n", "gliff"))

    def test_the_host_ending_it_before_the_first_picture_says_why(self):
        """257 before any picture: still not retried, but a failure the tab shows, with the host's words."""
        p = self.run_session((64, 40), "64x40", env={"FAKE_ERROR_FIRST": "1", "FAKE_ERROR_TEXT": "é" * 150})
        rc = p.wait(15)
        log = p.stdout.read()
        self.assertNotIn("reconnecting", log)
        self.assertNotEqual(rc, 0, log)
        self.assertIn("Disconnected by the host: " + "é" * 100, session.describe_exit(rc, log, "gliff") or "")

    def test_another_error_after_the_picture_is_still_retried(self):
        """256 (setup failed) is no end: the connection is tried again, as before 257 existed."""
        p = self.run_session((64, 40), "64x40", env={"FAKE_ERROR": "256", "FAKE_ERROR_TEXT": "setup"})
        lines = []
        threading.Thread(target=lambda: lines.extend(p.stdout), daemon=True).start()
        deadline = time.monotonic() + 10
        while not any("reconnecting" in l for l in lines) and time.monotonic() < deadline and p.poll() is None:
            time.sleep(0.02)
        p.terminate()
        p.wait(5)
        self.assertTrue(any("reconnecting" in l for l in lines), "".join(lines))

    def test_hello_lists_lock_state_and_locks_go_to_a_server_that_lists_it(self):
        """Caps and Num Lock (gliff#143): Hello lists "lock-state"; with a server that lists it too, Locks goes
        once the first picture is up and again whenever the view takes the keyboard."""
        log = os.path.join(tempfile.mkdtemp(), "log")
        self.addCleanup(shutil.rmtree, os.path.dirname(log))
        p = self.run_session((64, 40), "64x40", env={"FAKE_FEATURES": '["lock-state"]', "FAKE_LOG": log,
                                                     "OMAREMOTE_LEDS": self.leds(False, True)})
        self.connected(p)
        hello = self.sent(log, 0)
        self.assertEqual(hello[0][2][4], ["lock-state", "client-repeat"])
        self.assertEqual(self.sent(log, 17), [[False, True]])
        ui = socket.socket(socket.AF_UNIX)
        self.addCleanup(ui.close)
        ui.connect(os.path.join(self.dir, "s"))
        ui.sendall(b"blur\nfocus\n")
        self.assertEqual(self.sent(log, 17, 2), [[False, True], [False, True]])
        p.terminate()
        p.wait(5)

    def test_a_server_without_lock_state_gets_no_locks(self):
        log = os.path.join(tempfile.mkdtemp(), "log")
        self.addCleanup(shutil.rmtree, os.path.dirname(log))
        p = self.run_session((64, 40), "64x40", env={"FAKE_LOG": log, "OMAREMOTE_LEDS": self.leds(True, True)})
        self.connected(p)
        ui = socket.socket(socket.AF_UNIX)
        self.addCleanup(ui.close)
        ui.connect(os.path.join(self.dir, "s"))
        ui.sendall(b"focus\nkey 1 30\nkey 0 30\n")  # a key after the focus: everything before it was read
        self.assertEqual(len(self.sent(log, 2, 2)), 2)
        self.assertEqual(self.sent(log, 17, 1, timeout=0.3), [])
        p.terminate()
        p.wait(5)

    def keys_sent(self, features, count):
        """The Key messages a server with these features gets for a key held through two repeats; another
        key after it shows that everything before was read."""
        log = os.path.join(tempfile.mkdtemp(), "log")
        self.addCleanup(shutil.rmtree, os.path.dirname(log))
        p = self.run_session((64, 40), "64x40", env={"FAKE_FEATURES": features, "FAKE_LOG": log})
        self.connected(p)
        ui = socket.socket(socket.AF_UNIX)
        self.addCleanup(ui.close)
        ui.connect(os.path.join(self.dir, "s"))
        ui.sendall(b"key 1 30\nkey 1 30\nkey 1 30\nkey 0 30\nkey 1 31\nkey 0 31\n")
        got = self.sent(log, 2, count)
        p.terminate()
        p.wait(5)
        return got

    def test_key_repeats_go_to_a_server_that_lists_client_repeat(self):
        """"client-repeat" (Gliff 0.5.2): the server does not repeat by itself, our repeated presses do."""
        self.assertEqual(self.keys_sent('["client-repeat"]', 6),
                         [[30, True], [30, True], [30, True], [30, False], [31, True], [31, False]])

    def test_an_older_server_gets_no_key_repeats(self):
        """It repeats by itself: a second press of a key already down is not sent."""
        self.assertEqual(self.keys_sent("[]", 4), [[30, True], [30, False], [31, True], [31, False]])

    def test_a_stream_larger_than_asked_for_ends_the_session(self):
        p = self.run_session((12000, 12000), "64x40")
        rc = p.wait(15)
        log = p.stdout.read()
        self.assertIn("larger than this client asked for", log)
        self.assertNotIn("desktop is", log)
        self.assertEqual(rc, 147, log)

    def test_a_picture_larger_than_its_stream_is_refused_before_decoding(self):
        p = self.run_session((64, 40), "1280x720")
        rc = p.wait(15)
        log = p.stdout.read()
        self.assertIn("pictures larger than its stream", log)
        self.assertNotIn("desktop is", log)
        self.assertEqual(rc, 147, log)



# A fake ssh for a host never seen before: it asks its askpass (OMARemote) as ssh does, then runs
# the fake gliff-server on a yes, or fails as ssh fails.
FAKE_SSH = r'''
import os, subprocess, sys
assert os.environ.get("SSH_ASKPASS_REQUIRE") == "force"
question = ("The authenticity of host 'pc.lan (127.0.0.1)' can't be established.\n"
            "ED25519 key fingerprint is: SHA256:testkey\n"
            "Are you sure you want to continue connecting (yes/no/[fingerprint])? ")
answer = subprocess.run([os.environ["SSH_ASKPASS"], question], capture_output=True, text=True)
if answer.returncode != 0 or answer.stdout.strip() != "yes":
    sys.stderr.write("Host key verification failed.\n")
    sys.exit(255)
os.execv(sys.executable, [sys.executable, "-I"] + sys.argv[1:])
'''


@unittest.skipUnless(os.path.exists(GLIFF), "needs the native build (ninja -C native/build)")
@unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg with libx264 to make a test picture")
class HostKey(unittest.TestCase):
    """A host this computer never connected to: ssh asks through OMARemote, shown in the session."""

    def run_session(self, answer):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        server, ssh = os.path.join(d, "server.py"), os.path.join(d, "ssh.py")
        with open(server, "w") as f:
            f.write(FAKE_SERVER)
        with open(ssh, "w") as f:
            f.write(FAKE_SSH)
        picture = Decoder.picture(self, d, "64x40")
        args = [sys.executable, "-I", ssh, server, "64", "40", picture]
        sock = os.path.join(d, "s")
        p = subprocess.Popen([GLIFF], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             env=dict(os.environ, OMAREMOTE_SOCKET=sock), text=True)
        self.addCleanup(p.stdout.close)
        self.addCleanup(lambda: p.poll() is None and p.kill())
        p.stdin.write("host=pc.lan\nvideo=cpu\nclipboard=0\n" + "".join(f"arg={a}\n" for a in args))
        p.stdin.close()
        lines = []
        threading.Thread(target=lambda: lines.extend(p.stdout), daemon=True).start()
        ui = socket.socket(socket.AF_UNIX)
        self.addCleanup(ui.close)
        deadline = time.monotonic() + 10
        while True:
            try:
                ui.connect(sock)
                break
            except (FileNotFoundError, ConnectionRefusedError):
                self.assertLess(time.monotonic(), deadline, "no session socket")
                time.sleep(0.02)
        ui.settimeout(10)
        received = b""
        while b"\nhostkey " not in b"\n" + received:
            data = ui.recv(65536)
            self.assertTrue(data, "the session ended without asking")
            received += data
        line = (b"\n" + received).split(b"\nhostkey ", 1)[1].split(b"\n", 1)[0].decode()
        host, key, details, warn = line.split()
        self.assertEqual(base64.b64decode(host).decode(), "pc.lan (127.0.0.1)")
        self.assertEqual(base64.b64decode(key).decode(), "ED25519 key fingerprint is: SHA256:testkey")
        self.assertTrue(base64.b64decode(details).decode().startswith("The authenticity of host"))
        self.assertEqual(warn, "0")
        ui.sendall(answer.encode() + b"\n")
        return p, lines

    def test_this_computers_own_key_is_refused_without_asking(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        ssh = os.path.join(d, "ssh.py")
        with open(ssh, "w") as f:
            f.write(FAKE_SSH)
        p = subprocess.Popen([GLIFF], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             env=dict(os.environ, OMAREMOTE_SOCKET=os.path.join(d, "s")), text=True)
        self.addCleanup(p.stdout.close)
        self.addCleanup(lambda: p.poll() is None and p.kill())
        p.stdin.write("host=pc.lan\nvideo=cpu\nclipboard=0\nselfkey=SHA256:other\nselfkey=SHA256:testkey\n"
                      + "".join(f"arg={a}\n" for a in [sys.executable, "-I", ssh, "-c", "pass"]))
        p.stdin.close()
        rc = p.wait(15)
        log = p.stdout.read()
        self.assertIn("offers this computer's own host key", log)
        self.assertIn("This is this computer", log)
        self.assertNotIn("ssh asks whether to trust", log)
        self.assertNotEqual(rc, 0)

    def wait_for(self, p, lines, text):
        deadline = time.monotonic() + 10
        while not any(text in l for l in lines) and time.monotonic() < deadline and p.poll() is None:
            time.sleep(0.02)
        return "".join(lines)

    def test_trusted_it_connects(self):
        p, lines = self.run_session("cert-answer 1")
        log = self.wait_for(p, lines, "desktop is 64x40")
        self.assertIn("host key trusted", log)
        self.assertIn("desktop is 64x40", log)
        p.terminate()
        self.assertEqual(p.wait(5), 11)

    def test_not_trusted_says_so(self):
        p, lines = self.run_session("cancel")
        rc = p.wait(15)
        time.sleep(0.2)
        log = "".join(lines)
        self.assertIn("the host key of pc.lan was not trusted", log)
        self.assertNotIn("desktop is", log)
        self.assertNotEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
