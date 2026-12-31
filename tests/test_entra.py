"""RDP to a PC joined to Microsoft Entra ID: its arguments, and the sign-in window, with a made-up
browser that speaks the same private pipe."""
import importlib.machinery
import importlib.util
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.join(HERE, "..", "bin", "omaremote-session")
_loader = importlib.machinery.SourceFileLoader("session", BACKEND)
session = importlib.util.module_from_spec(importlib.util.spec_from_loader("session", _loader))
_loader.exec_module(session)
START = "https://login.microsoftonline.com/common/oauth2/v2.0/authorize?client_id=x&state=s1&redirect_uri="
DONE = "https://login.microsoftonline.com/common/oauth2/nativeclient"
WINDOWS_ONLY = START + "ms-appx-web%3a%2f%2fMicrosoft.AAD.BrokerPlugin%2fx"
START += "https%3A%2F%2Flogin.microsoftonline.com%2Fcommon%2Foauth2%2Fnativeclient"

BROWSER = '''#!/usr/bin/env python3
import json, os, sys, time
with open(os.environ["FAKE_OUT"], "w") as f:
    json.dump({"args": sys.argv[1:], "stdbuf": "LD_PRELOAD" in os.environ, "sid": os.getsid(0) == os.getpid()}, f)
def heard():
    data = b""
    while not data.endswith(b"\\0"):
        chunk = os.read(3, 65536)
        if not chunk:
            sys.exit(0)
        data += chunk
    return json.loads(data[:-1].split(b"\\0")[-1])
assert heard()["method"] == "Target.setDiscoverTargets"
for url in json.loads(os.environ["FAKE_PAGES"]):
    raw = json.dumps({"method": "Target.targetInfoChanged", "params": {"targetInfo": {"type": "page", "url": url}}}).encode() + b"\\0"
    os.write(4, raw[:20]); time.sleep(.02); os.write(4, raw[20:])
if os.environ.get("FAKE_CLOSED"):
    sys.exit(0)
assert heard()["method"] == "Browser.close"
'''


class Arguments(unittest.TestCase):
    def args(self, password=None, **kw):
        return session.build_args(dict({"id": "c1", "name": "PC", "host": "work-pc", "security": "entra"}, **kw), password=password,
                                  tab={"width": 800, "height": 600})

    def test_entra(self):
        args = self.args(password="hunter2", username="me@example.com")
        self.assertIn("/sec:aad", args)
        self.assertIn("/u:me@example.com", args)
        self.assertNotIn("hunter2", "\n".join(args))  # a saved password has no part in it

    def test_not_for_the_others(self):
        self.assertFalse([a for a in self.args(security="auto") if a.startswith("/sec")])
        self.assertFalse(session.is_entra({"protocol": "vnc", "security": "entra"}))

    def test_by_name_only(self):
        self.assertIn("/v:pc.corp.example", self.args(host="pc.corp.example"))
        for ip in ("10.0.0.5", "fe80::1"):
            with self.assertRaisesRegex(ValueError, "name"):
                self.args(host=ip)

    def test_a_synced_address_waits_for_a_yes(self):
        """Its sign-in window signs in by itself: another address from a sync file is asked about."""
        self.assertTrue(session._signs_in_here({"security": "entra", "host": "x"}, {}))


class Window(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d = d.name
        self.browser = os.path.join(self.d, "browser")
        with open(self.browser, "w") as f:
            f.write(BROWSER)
        os.chmod(self.browser, 0o755)
        self.profile = os.path.join(self.d, "data", "sign-in")

    def sign_in(self, pages, url=START, **env):
        env = {"FAKE_PAGES": json.dumps(pages), "FAKE_OUT": os.path.join(self.d, "out"), "LD_PRELOAD": "", **env}
        old = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        try:
            return session.sign_in(url, self.browser, self.profile)
        finally:
            for k, v in old.items():
                os.environ.pop(k) if v is None else os.environ.__setitem__(k, v)

    def test_the_address_with_the_code(self):
        before = len(os.listdir("/proc/self/fd"))
        done = DONE + "?code=SECRET&state=s1"
        self.assertEqual(self.sign_in([START, "https://login.live.com/x?code=no&state=s1", DONE + "?code=other&state=s2", done]), done)
        self.assertEqual(len(os.listdir("/proc/self/fd")), before)
        self.assertEqual(os.stat(self.profile).st_mode & 0o777, 0o700)
        with open(os.path.join(self.d, "out")) as f:
            got = json.load(f)
        self.assertIn("--app=" + START, got["args"])
        self.assertFalse([a for a in got["args"] if "debugging-port" in a])
        self.assertEqual((got["stdbuf"], got["sid"]), (False, True))

    def test_closed(self):
        self.assertIsNone(self.sign_in([START], FAKE_CLOSED="1"))

    def test_refused(self):
        with self.assertRaisesRegex(ValueError, "^access_denied$"):
            self.sign_in([DONE + "?error=access_denied&error_description=who&state=s1"])

    def test_only_microsoft(self):
        for url in ("http://login.microsoftonline.com/x", "https://login.microsoftonline.com.evil.example/x",
                    "https://me@login.microsoftonline.com/x", "file:///etc/passwd", ""):
            with self.assertRaises(ValueError, msg=url):
                self.sign_in([], url=url)

    def test_an_answer_the_window_would_never_see(self):
        with self.assertRaisesRegex(ValueError, "come back"):
            self.sign_in([], url=WINDOWS_ONLY)

    def command(self, pages, **env):
        os.symlink(self.browser, os.path.join(self.d, "microsoft-edge-stable"))
        return subprocess.Popen([sys.executable, BACKEND, "sign-in"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                env=dict(os.environ, PATH=self.d + ":" + os.environ["PATH"], XDG_DATA_HOME=self.d, FAKE_OUT=self.d + "/out",
                                         FAKE_PAGES=json.dumps(pages), **env))

    def test_the_command(self):
        done = DONE + "?code=SECRET&state=s1"
        p = self.command([done])
        out, err = p.communicate(START + "\n", timeout=20)
        self.assertEqual((p.returncode, out, err), (0, done + "\n", ""))

    def test_the_command_closed(self):
        p = self.command([], FAKE_CLOSED="1")
        out, err = p.communicate(START + "\n", timeout=20)
        self.assertEqual((p.returncode, out), (1, ""))
        self.assertIn("closed", err)

    def test_stopped_with_the_session(self):
        """The session ends it: the browser sees its pipe close, and goes."""
        p = self.command([START])
        p.stdin.write(START + "\n"); p.stdin.close()
        out = os.path.join(self.d, "out")
        end = time.monotonic() + 10
        while not (os.path.exists(out) and os.path.getsize(out)) and time.monotonic() < end:
            time.sleep(.05)
        p.send_signal(signal.SIGTERM); p.wait(10); p.stdout.close(); p.stderr.close()
        running = lambda: subprocess.run(["pgrep", "-f", self.d + "/microsoft-edge"], capture_output=True).returncode == 0
        while running() and time.monotonic() < end:
            time.sleep(.05)
        self.assertFalse(running())


if __name__ == "__main__":
    unittest.main()
