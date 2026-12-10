import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
QML = shutil.which("qml6") or shutil.which("qml")

# ui/Sync.qml as a plain item, against stub Store, Sessions and Process types (tests/qml/syncround):
# what the user allowed belongs to one round; what is remembered of a chosen file is its folder.


@unittest.skipUnless(QML, "needs qml6")
class SyncRound(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.dir)
        shutil.copytree(os.path.join(HERE, "qml", "syncround"), cls.dir, dirs_exist_ok=True)
        with open(os.path.join(HERE, "..", "ui", "Sync.qml"), encoding="utf-8") as f:
            text = f.read().replace("\nSingleton {", "\nItem {", 1)
        # An Item has an `enabled` of its own: this copy calls Sync's syncEnabled.
        text = re.sub(r"\benabled\b", "syncEnabled", text)
        with open(os.path.join(cls.dir, "Sync.qml"), "w", encoding="utf-8") as f:
            f.write(text)
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_FORCE_STDERR_LOGGING="1",
                   QML_IMPORT_PATH=os.path.join(cls.dir, "imports"))
        p = subprocess.run([QML, os.path.join(cls.dir, "main.qml")], env=env, cwd=cls.dir,
                           capture_output=True, text=True, timeout=60)
        found = re.search(r"RESULT (\{.*\})", p.stderr + p.stdout)
        assert found, p.stderr
        cls.r = json.loads(found.group(1))

    def test_the_harness_ran(self):
        self.assertNotIn("error", self.r)

    def test_an_allowance_belongs_to_one_round(self):
        a1, d1 = {"id": "c1", "key": "k1"}, {"system": "laptop", "ids": ["c1", "c2"]}
        for how in ("answer", "error", "silent", "late"):
            self.assertEqual(self.r["first_" + how], [[d1], [a1]], how)
            self.assertEqual(self.r["next_" + how], [[], []], how)

    def test_an_answer_given_during_a_round_goes_with_the_next_one(self):
        a1, a2 = {"id": "c1", "key": "k1"}, {"id": "c2", "key": "k2"}
        d1, d2 = {"system": "laptop", "ids": ["c1", "c2"]}, {"system": "tablet", "ids": ["c3"]}
        self.assertEqual(self.r["during"], 0)  # no second round starts while one runs
        self.assertEqual(self.r["running"], [[], []])
        self.assertEqual(self.r["deferred"], [[d2], [a1, a2]])
        self.assertEqual(self.r["afterwards"], [[], []])

    def test_accepting_sends_what_was_shown(self):
        self.assertEqual(self.r["accepted"], [[], [{"id": "c1", "key": "k1"}]])

    def test_trashing_sends_the_deletions_that_were_shown(self):
        self.assertEqual(self.r["trashed"], [[{"system": "laptop", "ids": ["c1", "c2"]}], []])

    def test_keeping_withdraws_what_waits(self):
        self.assertEqual(self.r["kept"], [[], [{"id": "c2", "key": "k2"}]])  # only c1 was kept

    def test_what_waits_too_long_is_dropped(self):
        self.assertEqual(self.r["expired"], [[], []])
        self.assertEqual(self.r["cleared"], [0, 0])  # the store broke
        self.assertEqual(self.r["disabled"], [0, 0])  # sync switched off

    def test_only_the_folder_is_remembered(self):
        # In a key of its own: what the user typed in Settings (exportPath) is not overwritten.
        self.assertEqual(self.r["remembered"], [["lastFolder", "/home/user/files"], ["lastFolder", "/home/user/out"],
                                                ["lastFolder", "/"]])
        self.assertNotIn("acme-server", json.dumps(self.r["argv"]))
        # The folder to start in goes in the environment, nothing private on the command line.
        self.assertNotIn("/home/user", json.dumps(self.r["argv"]))
        self.assertNotIn("--current", self.r["argv"])
        self.assertEqual(self.r["pickEnv"], {"OMAREMOTE_PICK_CURRENT": "/home/user/files"})


if __name__ == "__main__":
    unittest.main()
