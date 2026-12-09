"""The window's editors (ui/Body.qml) offscreen: Save pressed twice before the first one is answered
(Enter held, a double click) saves once. Driven through the snapshot hook's actions (Body.debugAction),
which run one after the other without waiting for the backend."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.join(HERE, "..")
QS = shutil.which("qs")
PLUGIN = os.path.join(REPO, "native", "build", "qml")


@unittest.skipUnless(QS and os.path.isdir(os.path.join(PLUGIN, "OMARemote")),
                     "needs quickshell (qs) and the native build (ninja -C native/build)")
class DoubleSave(unittest.TestCase):
    def run_ui(self, *actions):
        with tempfile.TemporaryDirectory() as d:
            cfg = os.path.join(d, "config", "omaremote")
            os.makedirs(cfg, mode=0o700)
            os.makedirs(os.path.join(d, "run"))
            with open(os.path.join(cfg, "connections.json"), "w") as f:
                json.dump({"connections": [{"id": "c-a1", "name": "Alpha", "host": "alpha.example.com"}]}, f)
            env = dict(os.environ, HOME=d, XDG_CONFIG_HOME=os.path.join(d, "config"), XDG_RUNTIME_DIR=d,
                       OMAREMOTE_RUNTIME_DIR=os.path.join(d, "run"), QT_QPA_PLATFORM="offscreen",
                       OMAREMOTE_NO_UPDATE_CHECK="1", OMAREMOTE_NOTIFY="0", OMAREMOTE_VERSION="dev",
                       OMAREMOTE_INSTALL="package", OMAREMOTE_BIN=os.path.join(REPO, "bin", "omaremote-session"),
                       QML_IMPORT_PATH=PLUGIN, OMAREMOTE_SNAPSHOT=os.path.join(d, "s.png"),
                       OMAREMOTE_ACTIONS=" ".join(actions), OMAREMOTE_SNAP_DELAY="2000")
            subprocess.run([QS, "-p", os.path.join(REPO, "ui", "boot")], env=env, capture_output=True, timeout=60)
            with open(os.path.join(cfg, "connections.json")) as f:
                return json.load(f)

    def test_a_new_connection_saved_twice_is_made_once(self):
        data = self.run_ui("create:new.example.com", "save", "save")
        self.assertEqual([c["host"] for c in data["connections"]].count("new.example.com"), 1, data["connections"])

    def test_a_new_credential_set_saved_twice_is_made_once(self):
        data = self.run_ui("edit", "pick:new", "set:username:alice", "save", "save")
        self.assertEqual(len(data["credentials"]), 1, data["credentials"])
        self.assertEqual(data["connections"][0]["credential"], data["credentials"][0]["id"])


if __name__ == "__main__":
    unittest.main()
