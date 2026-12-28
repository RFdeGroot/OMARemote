"""An SSH tab's split panes, as a tree (ui/js/Splits.js): where each pane is drawn, what a split, a
close, a drag and the arrows do."""
import json
import os
import re
import shutil
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
QML = shutil.which("qml6") or shutil.which("qml")


def box(x, y, w, h):
    return {"x": x, "y": y, "width": w, "height": h}


@unittest.skipUnless(QML, "needs qml6")
class Splits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_FORCE_STDERR_LOGGING="1")
        p = subprocess.run([QML, os.path.join(HERE, "qml", "splits.qml")], env=env,
                           capture_output=True, text=True, timeout=30)
        found = re.search(r"RESULT (\{.*\})", p.stderr + p.stdout)
        assert found, p.stderr
        cls.r = json.loads(found.group(1))
        assert "error" not in cls.r, cls.r["error"]

    def test_a_split_puts_the_new_pane_right_or_below(self):
        self.assertEqual(self.r["one"], {"dir": "row", "ratio": 0.5, "a": "a", "b": "b"})
        self.assertEqual(self.r["leaves"], ["a", "b", "c"])
        self.assertEqual(self.r["three"]["b"], {"dir": "column", "ratio": 0.5, "a": "b", "b": "c"})

    def test_the_argument_stays_as_it_was(self):
        self.assertEqual(self.r["oneAfter"], self.r["one"])

    def test_removing_gives_the_sibling_the_place(self):
        self.assertEqual(self.r["withoutA"], {"dir": "column", "ratio": 0.5, "a": "b", "b": "c"})
        self.assertEqual(self.r["withoutB"], {"dir": "row", "ratio": 0.5, "a": "a", "b": "c"})
        self.assertEqual(self.r["last"], None)
        self.assertEqual(self.r["successor"], ["b", "c", "b", ""])

    def test_replace_keeps_the_place(self):
        self.assertEqual(self.r["replaced"], ["a", "z", "c"])

    def test_rects_fill_the_area_on_whole_pixels_but_for_the_dividers(self):
        self.assertEqual(self.r["rects"], {"a": box(0, 0, 500, 601), "b": box(501, 0, 500, 300),
                                           "c": box(501, 301, 500, 300)})
        for w, h, seen in self.r["cover"]:
            # Every pixel once, but the two dividers': one of the whole height, one of the right half.
            self.assertEqual(seen["twice"], 0, (w, h))
            self.assertEqual(seen["bare"], seen["dividers"], (w, h))
            self.assertTrue(seen["whole"], (w, h))

    def test_dividers(self):
        first, second = self.r["dividers"]
        self.assertEqual((first["path"], first["dir"], first["x"], first["width"], first["height"]), ("", "row", 500, 1, 601))
        self.assertEqual((second["path"], second["dir"], second["y"], second["height"]), ("b", "column", 300, 1))
        self.assertEqual(second["area"], box(501, 0, 500, 601))

    def test_a_drag_stops_where_a_pane_would_get_too_small(self):
        self.assertEqual(self.r["dragged"], 0.3)
        self.assertEqual(self.r["widths"], [[100, 900], [900, 100]])  # minWidth either way
        # Two panes side by side on one side of the divider need twice the room.
        self.assertGreaterEqual(min(self.r["nested"].values()), 100)
        self.assertEqual(self.r["noRoom"], 0.5)
        self.assertEqual(self.r["plain"], [0.1, 0.9])

    def test_the_arrows_find_the_pane_beside(self):
        self.assertEqual(self.r["beside"], {"a": ["", "b", "", ""], "b": ["a", "", "", "c"], "c": ["a", "", "b", ""]})

    def test_a_nudge_moves_the_nearest_divider_of_that_axis(self):
        self.assertEqual(self.r["nudged"], {"a": 510, "b": 490, "c": 490})
        self.assertEqual(self.r["back"], 500)
        self.assertEqual(self.r["down"], [310, 290])
        self.assertTrue(self.r["noAxis"])

    def test_unknown_ids(self):
        self.assertTrue(all(self.r["unknown"]), self.r["unknown"])


if __name__ == "__main__":
    unittest.main()
