"""The icon's templates for Omarchy's icon sets (`omaremote-session omarchy-icons`) and install.sh's
fallback icon. Everything runs in a temporary HOME with a stand-in `omarchy` on PATH."""
import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.realpath(os.path.join(HERE, ".."))
BIN = os.path.join(REPO, "bin", "omaremote-session")
sys.dont_write_bytecode = True
_loader = importlib.machinery.SourceFileLoader("session", BIN)
_spec = importlib.util.spec_from_loader("session", _loader)
session = importlib.util.module_from_spec(_spec)
_loader.exec_module(session)
SETS = ("papercraft", "arcade")
FALLBACK = os.path.join(REPO, "share", "icons", "hicolor", "scalable", "apps", "omaremote.svg")

# Logs each call. `icons set` links the drawn icon where nothing is, as omarchy-theme-set-icons does.
OMARCHY = """#!/bin/sh
echo "$*" >> "$HOME/calls"
case "$2" in
  current) echo "${ICON_SET:-Papercraft}" ;;
  set)
    case "$FAKE" in
      kill) kill -9 $PPID; exit 1 ;;
      error) exit 1 ;;
      nodraw) exit 0 ;;
    esac
    link="$HOME/.local/share/icons/hicolor/scalable/apps/omaremote.svg"
    mkdir -p "$(dirname "$link")"
    [ -e "$link" ] || ln -sfn "$HOME/drawn.svg" "$link" ;;
esac
"""


def read(path, mode="r"):
    with open(path, mode) as f:
        return f.read()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def template(name):
    return read(os.path.join(REPO, "share", "omarchy-icons", name, "omaremote.svg.tpl"))


class Home(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.home = d.name
        os.makedirs(self.path(".config", "omarchy"))
        write(self.path("bin", "omarchy"), OMARCHY)
        os.chmod(self.path("bin", "omarchy"), 0o755)
        write(self.path("drawn.svg"), "<svg/>")
        self.link = self.path(".local", "share", "icons", "hicolor", "scalable", "apps", "omaremote.svg")

    def path(self, *parts):
        return os.path.join(self.home, *parts)

    def dest(self, name="papercraft"):
        return self.path(".config", "omarchy", "icons", name, "omaremote.svg.tpl")

    def env(self, **extra):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("XDG_", "OMAREMOTE_"))}
        env.update(HOME=self.home, OMAREMOTE_RUNTIME_DIR=self.path("run"),
                   PATH=self.path("bin") + os.pathsep + "/usr/bin:/bin", **extra)
        return env

    def run_icons(self, *args, **env):
        return subprocess.run([BIN, "omarchy-icons", *args], env=self.env(**env), timeout=30,
                              capture_output=True, text=True)

    def ok(self, *args, **env):
        out = self.run_icons(*args, **env)
        self.assertEqual((out.returncode, out.stderr), (0, ""))

    def calls(self):
        try:
            found = read(self.path("calls")).splitlines()
        except FileNotFoundError:
            return []
        os.unlink(self.path("calls"))
        return found

    def state(self):
        return json.loads(read(self.path(".config", "omaremote", "omarchy-icons.json")))


class Templates(Home):
    def test_missing_ones_are_written_and_drawn_once(self):
        self.ok()
        for name in SETS:
            self.assertEqual(read(self.dest(name)), template(name))
        self.assertEqual(self.calls(), ["icons current", "icons set Papercraft"])
        self.assertNotIn("redraw", self.state())
        mode = os.stat(self.path(".config", "omaremote", "omarchy-icons.json")).st_mode
        self.assertEqual(stat.S_IMODE(mode), 0o600)
        self.ok()
        self.assertEqual(self.calls(), [])

    def test_an_identical_one_is_recorded_without_a_redraw(self):
        for name in SETS:
            write(self.dest(name), template(name))
        self.ok()
        self.assertEqual(self.calls(), [])
        self.assertEqual(sorted(self.state()), sorted(SETS))

    def test_our_own_older_copy_is_updated(self):
        import hashlib
        write(self.dest(), "old")
        write(self.path(".config", "omaremote", "omarchy-icons.json"),
              json.dumps({"papercraft": hashlib.sha256(b"old").hexdigest()}))
        self.ok()
        self.assertEqual(read(self.dest()), template("papercraft"))

    def test_the_users_files_are_left_alone(self):
        write(self.dest(), "my own")
        os.makedirs(os.path.dirname(self.dest("arcade")))
        os.symlink(self.path("nowhere"), self.dest("arcade"))
        self.ok()
        self.assertEqual(read(self.dest()), "my own")
        self.assertEqual(os.readlink(self.dest("arcade")), self.path("nowhere"))
        self.assertFalse(os.path.exists(self.path("nowhere")))
        self.assertEqual(self.calls(), [])
        os.unlink(self.dest())
        os.mkfifo(self.dest())
        self.ok()
        self.assertTrue(stat.S_ISFIFO(os.lstat(self.dest()).st_mode))

    def test_a_malformed_state_counts_as_empty(self):
        write(self.path(".config", "omaremote", "omarchy-icons.json"), "[[[[")
        self.ok()
        self.assertEqual(read(self.dest()), template("papercraft"))

    def test_nothing_without_omarchy(self):
        os.unlink(self.path("bin", "omarchy"))
        # A PATH without omarchy: the interpreter is named, for the script would not find it there.
        out = subprocess.run([shutil.which("python3"), BIN, "omarchy-icons"],
                             env=dict(self.env(), PATH=self.path("bin")), timeout=30)
        self.assertEqual(out.returncode, 0)
        self.assertFalse(os.path.exists(self.dest()))

    def test_nothing_without_the_config_folder(self):
        os.rmdir(self.path(".config", "omarchy"))
        self.ok()
        self.assertFalse(os.path.exists(self.path(".config", "omarchy")))
        self.assertEqual(self.calls(), [])

    def test_a_killed_run_redraws_at_the_next_start(self):
        self.assertNotEqual(self.run_icons(FAKE="kill").returncode, 0)
        self.assertTrue(self.state()["redraw"])
        self.calls()
        self.ok()
        self.assertEqual(self.calls(), ["icons current", "icons set Papercraft"])
        self.assertNotIn("redraw", self.state())

    def test_an_error_is_not_asked_again(self):
        self.ok(FAKE="error")
        self.calls()
        self.ok()
        self.assertEqual(self.calls(), [])

    def test_remove_takes_our_own_and_keeps_an_edited_one(self):
        self.ok()
        write(self.dest("arcade"), "edited")
        self.ok("--remove")
        self.assertFalse(os.path.exists(self.dest()))
        self.assertEqual(read(self.dest("arcade")), "edited")

    def test_a_linked_set_folder_gets_nothing(self):
        os.makedirs(self.path("elsewhere"))
        os.makedirs(os.path.dirname(os.path.dirname(self.dest())))
        os.symlink(self.path("elsewhere"), os.path.dirname(self.dest()))
        self.ok()
        self.assertEqual(os.listdir(self.path("elsewhere")), [])
        self.assertEqual(read(self.dest("arcade")), template("arcade"))

    def test_a_linked_icons_folder_gets_nothing(self):
        os.makedirs(self.path("elsewhere"))
        os.symlink(self.path("elsewhere"), self.path(".config", "omarchy", "icons"))
        self.ok()
        self.assertEqual(os.listdir(self.path("elsewhere")), [])
        self.assertEqual(self.calls(), [])

    def test_a_linked_omarchy_folder_is_fine(self):
        os.rmdir(self.path(".config", "omarchy"))
        os.makedirs(self.path("dotfiles"))
        os.symlink(self.path("dotfiles"), self.path(".config", "omarchy"))
        self.ok()
        self.assertEqual(read(self.dest()), template("papercraft"))

    def test_a_cloned_set_gets_nothing(self):
        os.makedirs(os.path.join(os.path.dirname(self.dest()), ".git"))
        self.ok()
        self.assertFalse(os.path.exists(self.dest()))
        self.assertEqual(read(self.dest("arcade")), template("arcade"))

    def test_remove_leaves_a_cloned_set_alone(self):
        os.makedirs(os.path.join(os.path.dirname(self.dest()), ".git"))
        write(self.dest(), template("papercraft"))
        self.ok("--remove")
        self.assertEqual(read(self.dest()), template("papercraft"))


class CheckoutLink(Home):
    """The link install.sh makes from a checkout sits where Omarchy wants its own."""

    def setUp(self):
        super().setUp()
        os.makedirs(os.path.dirname(self.link))
        os.symlink(FALLBACK, self.link)

    def test_it_is_removed_for_omarchys_own(self):
        self.ok()
        self.assertEqual(os.readlink(self.link), self.path("drawn.svg"))
        self.calls()
        self.ok()
        self.assertEqual(self.calls(), [])

    def test_it_is_removed_also_when_no_template_was_written(self):
        for name in SETS:
            write(self.dest(name), template(name))
        self.ok()
        self.assertEqual(os.readlink(self.link), self.path("drawn.svg"))

    def test_it_comes_back_when_nothing_is_drawn_and_is_not_redrawn_every_start(self):
        self.ok(FAKE="nodraw")
        self.assertEqual(os.readlink(self.link), FALLBACK)
        self.calls()
        self.ok(FAKE="nodraw")
        self.assertEqual(self.calls(), ["icons current"])
        # Omarchy has drawn it since: the link is in the way again.
        write(self.path(".local", "state", "omarchy", "current", "icons", "omaremote.svg"), "<svg/>")
        self.ok()
        self.assertEqual(os.readlink(self.link), self.path("drawn.svg"))

    def test_it_comes_back_after_a_killed_run(self):
        self.run_icons(FAKE="kill")
        self.assertFalse(os.path.lexists(self.link))
        self.ok(FAKE="nodraw")
        self.assertEqual(os.readlink(self.link), FALLBACK)

    def test_another_set_keeps_it(self):
        self.ok(ICON_SET="Original")
        self.assertEqual(os.readlink(self.link), FALLBACK)

    def test_a_foreign_link_is_kept(self):
        os.unlink(self.link)
        write(self.path("drawn.svg") + ".mine", "<svg/>")  # Omarchy itself replaces a dangling one
        os.symlink(self.path("drawn.svg") + ".mine", self.link)
        self.ok()
        self.assertEqual(os.readlink(self.link), self.path("drawn.svg") + ".mine")


class InstallScript(Home):
    def link_icon(self):
        script = ('set -euo pipefail; source <(sed -n "/^our_icon_link()/,/^}/p;/^link_icon()/,/^}/p" "$1/install.sh");'
                  ' link_icon "$1" "$2"')
        subprocess.run(["bash", "-c", script, "bash", REPO, os.path.dirname(self.link)], check=True,
                       env=self.env(), timeout=10)

    def test_the_fallback_goes_only_where_nothing_or_our_own_link_is(self):
        os.makedirs(os.path.dirname(self.link))
        self.link_icon()
        self.assertEqual(os.readlink(self.link), FALLBACK)
        os.unlink(self.link)
        os.symlink("/gone/share/icons/hicolor/scalable/apps/omaremote.svg", self.link)
        self.link_icon()
        self.assertEqual(os.readlink(self.link), FALLBACK)
        os.unlink(self.link)
        os.symlink(self.path("drawn.svg"), self.link)
        self.link_icon()
        self.assertEqual(os.readlink(self.link), self.path("drawn.svg"))
        os.unlink(self.link)
        write(self.link, "mine")
        self.link_icon()
        self.assertEqual(read(self.link), "mine")

    def uninstall(self):
        subprocess.run([os.path.join(REPO, "install.sh"), "--uninstall"], env=self.env(), check=True,
                       capture_output=True, timeout=30)

    def relink(self, target):
        os.makedirs(os.path.dirname(self.link), exist_ok=True)
        if os.path.lexists(self.link):
            os.unlink(self.link)
        os.symlink(target, self.link)

    def test_uninstall_keeps_a_link_to_the_users_own_icon(self):
        self.relink(self.path("drawn.svg"))
        self.uninstall()
        self.assertEqual(os.readlink(self.link), self.path("drawn.svg"))

    def test_uninstall_removes_our_link(self):
        for target in (FALLBACK, "/gone/share/icons/hicolor/scalable/apps/omaremote.svg"):
            self.relink(target)
            self.uninstall()
            self.assertFalse(os.path.lexists(self.link), target)

    def test_uninstall_removes_the_link_and_our_templates(self):
        self.ok()
        write(self.dest("arcade"), "edited")
        self.relink(self.path(".local", "state", "omarchy", "current", "icons", "omaremote.svg"))  # Omarchy's
        self.uninstall()
        self.assertFalse(os.path.lexists(self.link))
        self.assertFalse(os.path.exists(self.dest()))
        self.assertEqual(read(self.dest("arcade")), "edited")


class Fallback(unittest.TestCase):
    def test_it_is_the_papercraft_template_in_tokyo_nights_colours(self):
        roles = {"icon_main": "#7aa2f7", "icon_main_end": "#8faef6", "icon_mark": "#bb9af7",
                 "icon_body": "#1a1b26", "icon_edge": "#414868", "icon_shadow": "#0e0e14"}
        filled = re.sub(r"\{\{ (\w+) \}\}", lambda m: roles[m.group(1)], template("papercraft"))
        self.assertEqual(read(FALLBACK), filled)


class IconMark(Home):
    def ask(self, palette):
        for name, body in (("omarchy-theme-color", "exit 0"), ("omarchy-theme-icon-palette", palette)):
            write(self.path("bin", name), "#!/bin/sh\n" + body + "\n")
            os.chmod(self.path("bin", name), 0o755)
        r = subprocess.run([BIN, "icon-mark"], env=self.env(), timeout=30, capture_output=True, text=True)
        return r.returncode, r.stdout.strip()

    def test_omarchys_highlight(self):
        self.assertEqual(self.ask("printf 'icon_main\\t#111111\\nicon_mark\\t#bb9af7\\n'"), (0, "#bb9af7"))

    def test_nothing_for_no_palette_or_an_odd_one(self):
        for palette in ("exit 1", "printf 'icon_mark\\tred\\n'", "printf 'icon_mark\\t#bb9af7;x\\n'"):
            self.assertEqual(self.ask(palette), (0, ""), palette)


class HungOmarchy(unittest.TestCase):
    """An Omarchy tool that never ends is stopped with everything it started: the window asks again
    at every theme switch, and each time would leave one more behind."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name

    def ended(self, pidfile):
        with open(pidfile) as f:
            pid = int(f.read())
        for _ in range(50):
            try:
                with open(f"/proc/{pid}/stat") as f:
                    if f.read().rsplit(")", 1)[1].split()[0] == "Z":
                        return True
            except (FileNotFoundError, ProcessLookupError):
                return True
            time.sleep(0.05)
        os.kill(pid, 9)
        return False

    def test_the_palette(self):
        pidfile = os.path.join(self.dir, "pid")
        hung = f"sleep 60 & echo $! > '{pidfile}'; wait"
        with mock.patch.object(session, "OMARCHY_TIMEOUT", 0.5), mock.patch.object(session, "ICON_PALETTE", hung):
            self.assertEqual(session.icon_mark(), "")
        self.assertTrue(self.ended(pidfile))

    def test_the_redraw(self):
        pidfile = os.path.join(self.dir, "pid")
        omarchy = os.path.join(self.dir, "omarchy")
        write(omarchy, f"#!/bin/sh\n[ $2 = current ] && echo Papercraft && exit\nsleep 60 & echo $! > '{pidfile}'\nwait\n")
        os.chmod(omarchy, 0o755)
        with mock.patch.object(session, "OMARCHY_TIMEOUT", 0.5):
            self.assertFalse(session._redraw_icons(omarchy))  # tried again at the next start
        self.assertTrue(self.ended(pidfile))

    def redraw_a_stubborn_one(self, body):
        """_redraw_icons on a stand-in that runs body; the number it wrote to the pid file is gone."""
        pidfile, leader = os.path.join(self.dir, "pid"), os.path.join(self.dir, "leader")
        omarchy = os.path.join(self.dir, "omarchy")
        write(omarchy, f"#!/bin/sh\n[ $2 = current ] && echo Papercraft && exit\necho $$ > '{leader}'\n"
                       + body.format(pidfile=pidfile))
        os.chmod(omarchy, 0o755)
        answers = []
        with mock.patch.object(session, "OMARCHY_TIMEOUT", 0.5), \
                mock.patch.object(session, "OMARCHY_GRACE", 0.5, create=True):
            call = threading.Thread(target=lambda: answers.append(session._redraw_icons(omarchy)), daemon=True)
            start = time.monotonic()
            call.start()
            call.join(5)
            took = time.monotonic() - start
            if call.is_alive():  # not waited for yet, so the number still names its group
                os.killpg(int(read(leader)), signal.SIGKILL)
                call.join(5)
        gone = self.ended(pidfile)  # also kills what was left
        self.assertLess(took, 5)
        self.assertEqual(answers, [False])
        self.assertTrue(gone)

    def test_a_redraw_that_ignores_term(self):
        self.redraw_a_stubborn_one("trap '' TERM\necho $$ > '{pidfile}'\n"
                                   "i=0\nwhile [ $i -lt 600 ]; do sleep 0.1; i=$((i+1)); done\n")

    def test_a_child_of_the_redraw_that_ignores_term(self):
        self.redraw_a_stubborn_one("sh -c \"trap '' TERM; echo \\$\\$ > '{pidfile}'; exec sleep 60\" &\nwait\n")


if __name__ == "__main__":
    unittest.main()
