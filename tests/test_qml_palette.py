import os
import re
import unittest

UI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "ui")

# Qt 6.12's QtQuick has a Color singleton of its own, which a bare `Color` resolves to: Omarchy's
# palette then reads undefined and every theme colour comes out transparent (seen on the MacBook,
# Arch Linux ARM). Omarchy (omacom/omarchy#14553) and Flea (#276) use `Commons.Color`; so do we.
BARE_COLOR = re.compile(r"(?<![\w.])Color\s*[.\[]")
COMMONS_IMPORT = re.compile(r"^\s*import\s+qs\.Commons(\s+[\d.]+)?\s+as\s+Commons\s*$", re.M)


def sources():
    for base, dirs, files in os.walk(UI):
        # ui/boot and ui/window link Omarchy's own Commons and Ui: not ours to check.
        dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(base, d))]
        for name in files:
            if name.endswith((".qml", ".js")):
                yield os.path.join(base, name)


# The KDE front end's QML (kde/qml) is held to the same plain-text rule; main has no such folder.
KDE_QML = os.path.join(os.path.dirname(UI), "kde", "qml")


def text_sources():
    """The QML files that show text: ui/, and the KDE front end's when the folder exists."""
    for path in sources():
        if path.endswith(".qml"):
            yield path
    if os.path.isdir(KDE_QML):
        for base, _, files in os.walk(KDE_QML):
            for name in sorted(files):
                if name.endswith(".qml"):
                    yield os.path.join(base, name)


# Every element that shows text and guesses its format (Text and Kirigami's SelectableLabel: AutoText,
# a full rich text; Label and Heading: StyledText).
# ui/ has a Heading of its own (a Text that sets its format inside); only a qualified one, Kirigami's,
# is checked there, and a bare one in kde/qml.
TEXT_BLOCK = re.compile(r"^(\s*)(?:component \w+: )?(?:\w+\.(?:Text|Label|Heading|SelectableLabel)|Text|Label|SelectableLabel) \{\s*(.*)$")
KDE_TEXT_BLOCK = re.compile(r"^(\s*)(?:component \w+: )?(?:\w+\.)?(?:Text|Label|Heading|SelectableLabel) \{\s*(.*)$")


def code(text):
    """The text without comments, so a comment may still mention Color."""
    return re.sub(r"//[^\n]*|/\*.*?\*/", "", text, flags=re.S)


class Palette(unittest.TestCase):
    def test_no_bare_color(self):
        offenders = []
        for path in sources():
            with open(path, encoding="utf-8") as f:
                for n, line in enumerate(code(f.read()).split("\n"), 1):
                    if BARE_COLOR.search(line):
                        offenders.append(f"{os.path.relpath(path, UI)}:{n}: {line.strip()}")
        self.assertEqual(offenders, [], "use Commons.Color (import qs.Commons as Commons)")

    def test_a_file_reading_commons_imports_it_by_that_name(self):
        missing = []
        for path in sources():
            with open(path, encoding="utf-8") as f:
                text = f.read()
            if re.search(r"(?<![\w.])Commons\.", code(text)) and not COMMONS_IMPORT.search(text):
                missing.append(os.path.relpath(path, UI))
        self.assertEqual(missing, [])


# What a root object declares, and what is left out before counting braces.
DECLARED = re.compile(r"^\s*(?:(function|signal)\s+(\w+)"
                      r"|(?:(?:readonly|required|default)\s+)*(property)\s+[\w.<>]+\s+(\w+))")
NOT_CODE = re.compile(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'', re.S)


def root_names(text):
    """[(kind, name)] of the functions, signals and properties of a QML file's root object."""
    depth, names = 0, []
    for line in NOT_CODE.sub(lambda m: "\n" * m.group().count("\n"), text).split("\n"):
        found = DECLARED.match(line) if depth == 1 else None
        if found:
            names.append((found[1] or found[3], found[2] or found[4]))
        depth += line.count("{") - line.count("}")
    assert depth == 0, "braces do not add up"
    return names


def hidden_functions(text):
    names = root_names(text)
    taken = {name for kind, name in names if kind != "function"}
    return sorted({name for kind, name in names if kind == "function" and name in taken})


class Names(unittest.TestCase):
    # A property (or signal) of the same name hides a function: calling it is a TypeError, and only
    # when someone does (the terminal menu's Paste, SessionView's `paste`).
    def test_no_function_is_hidden_by_a_property_or_signal(self):
        offenders = []
        for path in sources():
            if path.endswith(".qml"):
                with open(path, encoding="utf-8") as f:
                    offenders += [f"{os.path.relpath(path, UI)}: {name}" for name in hidden_functions(f.read())]
        self.assertEqual(offenders, [])

    def test_the_check_sees_a_hidden_function(self):
        text = 'Item {\n    function a() { return "}" }\n    property var a: null\n    signal b()\n' \
               '    function b() {}\n    function c() {}\n    Item { property int c }\n}\n'
        self.assertEqual(hidden_functions(text), ["a", "b"])


class PlainText(unittest.TestCase):
    # Connection names, group names and error texts come from other systems through sync, and from
    # remote servers: a Text left to guess its format (AutoText) shows HTML in them, images fetched
    # from the internet included. Every Text says it is plain.
    def test_animations_name_what_they_follow(self):
        # In an animation, a bare `parent` is the file's root item's parent, not the animated
        # item's: `running: parent.visible` ran the connecting pulse in every session tab, unseen,
        # and the window redrew at the screen's refresh rate (0.9.13).
        bare = []
        for path in sources():
            if path.endswith(".qml"):
                with open(path, encoding="utf-8") as f:
                    for n, line in enumerate(f, 1):
                        if re.search(r"\brunning:.*\bparent\.", line):
                            bare.append(f"{os.path.basename(path)}:{n}")
        self.assertEqual(bare, [])

    def test_every_text_is_plain(self):
        missing = []
        for path in text_sources():
            with open(path, encoding="utf-8") as f:
                lines = f.read().split("\n")
            for n, line in enumerate(lines):
                block = (KDE_TEXT_BLOCK if path.startswith(KDE_QML) else TEXT_BLOCK).match(line)
                if not block:
                    continue
                if block.group(2).strip():  # Text { a: b; … } on one line
                    ok = "textFormat:" in line
                else:
                    indent, ok = block.group(1), False
                    for inner in lines[n + 1:]:
                        if re.match("^" + re.escape(indent) + r"\}", inner):
                            break
                        ok = ok or inner.strip().startswith("textFormat:")
                if not ok:
                    missing.append(f"{os.path.relpath(path, os.path.dirname(UI))}:{n + 1}")
        self.assertEqual(missing, [], "add textFormat: Text.PlainText")

    def test_the_check_sees_labels_and_headings(self):
        for line in ("    Label {", "  Kirigami.Heading {", "Controls.Label { text: x }", "    Text {",
                     "    Kirigami.SelectableLabel {", "    component Foo: Label {"):
            self.assertTrue(TEXT_BLOCK.match(line), line)
        self.assertTrue(KDE_TEXT_BLOCK.match("    Heading {"))
        self.assertFalse(TEXT_BLOCK.match("    Heading { text: x }"))
        self.assertTrue(TEXT_BLOCK.match("  Kirigami.Heading { text: x }"))
        for line in ("    TextField {", "    Labelled {", "    LabelButton {", "    HeadingBar {"):
            self.assertFalse(TEXT_BLOCK.match(line), line)


if __name__ == "__main__":
    unittest.main()
