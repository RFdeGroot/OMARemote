#!/usr/bin/env python3
"""Run by hand: python3 kde/tests/check-plaintext.py

Text from other systems (names, hosts, server messages) must never render as rich text. Qt Quick's
Label, Heading and Text default to AutoText (StyledText), a TextArea to AutoText, and Kirigami's
internal labels (PromptDialog, InlineMessage, PlaceholderMessage, TabButton, buttons, titles) cannot
be told. So in kde/qml:
  - a Label, Heading, Text, SelectableLabel or TextArea needs `textFormat: ...PlainText`, unless its text
    is a constant string (a qsTr("...") or "..." literal);
  - any other item's text, title, subtitle, explanation, label, displayText or tooltip must be a constant
    or go through Plain.plain(...) (kde/qml/js/Plain.js);
  - an exception is a `// plain-ok: why` comment on the property's line (numbers, own enums).
Exit 1 and a list when something is missing."""
import re
import sys
from pathlib import Path

QML = Path(__file__).resolve().parent.parent / "qml"
TEXT_TYPES = {"Label", "Heading", "Text", "SelectableLabel", "TextArea"}
# Input fields show what is typed; their text is never rich (a TextField is a TextInput).
SKIP_TYPES = {"TextField", "SpinBox", "TextInput", "SearchField", "PasswordField", "Item", "Rectangle",
              # Own components (they hand the text to a Label that is plain) and native window titles.
              "Place", "Fact", "ApplicationWindow", "Window"}
PROPS = ("text", "title", "subtitle", "explanation", "label", "displayText", "toolTip", "placeholderText", "name")
# Also attached and dotted properties: QQC2.ToolTip.text, Kirigami.FormData.label, Accessible.name.
PROP = re.compile(r"^\s*((?:\w+\.)*(?<!icon\.)(?:" + "|".join(PROPS) + r"))\s*:")
# A JS assignment: label.text = value (not ==).
ASSIGN = re.compile(r"\b\w+\.text\s*=(?!=)\s*([^;}]*)")
CONST = re.compile(r'^(qsTr\("(?:[^"\\]|\\.)*"\)|"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\')$')
OPEN = re.compile(r"^\s*(?:[a-z]\w*\s*:\s*)?(?:[A-Za-z0-9]+\.)*([A-Z]\w*)\s*\{")


def strip(line):
    """The line without strings and trailing comments, for counting brackets."""
    out = re.sub(r'"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'', '""', line)
    return re.sub(r"//.*", "", out)


def value_of(lines, i, key):
    """The value of `key:` on line i, joined over following lines while brackets are open."""
    m = re.match(r"^\s*" + re.escape(key) + r"\s*:\s*(.*)$", lines[i])
    if not m:
        return None
    val = m.group(1)
    j = i

    def open_count(v):
        s = strip(v)
        return sum(map(s.count, "([{")) - sum(map(s.count, ")]}"))

    # Continues while brackets are open, the line ends in an operator, or the next one starts with one.
    while j + 1 < len(lines):
        nxt = lines[j + 1].strip()
        if open_count(val) > 0 or re.search(r"[+\-?:|&,.]$", strip(val).rstrip()) or re.match(r"^(\+|\?|:(?!\s*$)|\|\||&&|\.[a-z])", nxt):
            j += 1
            val += " " + nxt
        else:
            break
    return val.split("//")[0].strip().rstrip(";")


def check(path):
    lines = path.read_text().splitlines()
    problems = []
    stack = []
    depth = 0
    for i, raw in enumerate(lines):
        line = strip(raw)
        m = OPEN.match(raw)
        t = m.group(1) if m else None
        if t and "{" in line and line.count("{") == line.count("}") and re.search(r"\{\s*[a-zA-Z.]+\s*:", raw):
            # A block on one line: Type { text: x; wrapMode: y }
            body = raw[raw.index("{") + 1:raw.rindex("}")]
            has_fmt = bool(re.search(r"\btextFormat\s*:", body))
            for part in re.split(r";\s*(?=[a-zA-Z.]+\s*:)", body):
                for key in [PROP.match(part).group(1)] if PROP.match(part) else []:
                    mm = re.match(r"^\s*" + re.escape(key) + r"\s*:\s*(.*?)\s*$", part)
                    if mm and t not in SKIP_TYPES and "plain-ok" not in raw:
                        val = mm.group(1)
                        if CONST.match(val):
                            continue
                        if t in TEXT_TYPES:
                            if key == "text" and not has_fmt:
                                problems.append(f"{path.name}:{i + 1}: {t} text without textFormat: {val[:70]}")
                        elif "Plain.plain(" not in val:
                            problems.append(f"{path.name}:{i + 1}: {t} {key} not constant, not Plain.plain(): {val[:70]}")
            depth += line.count("{") - line.count("}")
            continue
        if t:
            stack.append({"type": t, "depth": depth, "fmt": False, "props": []})
        elif stack and depth == stack[-1]["depth"] + 1:
            top = stack[-1]
            if re.match(r"^\s*textFormat\s*:", raw):
                top["fmt"] = True
            pm = PROP.match(raw)
            if pm:
                key = pm.group(1)
                top["props"].append((key, i + 1, value_of(lines, i, key), "plain-ok" in raw))
        am = ASSIGN.search(line.replace('""', '""')) if "plain-ok" not in raw else None
        if am:
            rm = ASSIGN.search(re.sub(r"//.*", "", raw))
            val = rm.group(1).strip() if rm else ""
            if val and not CONST.match(val) and "Plain.plain(" not in val:
                problems.append(f"{path.name}:{i + 1}: assignment to .text not constant, not Plain.plain(): {val[:70]}")
        depth += line.count("{") - line.count("}")
        while stack and depth <= stack[-1]["depth"]:
            done = stack.pop()
            ty = done["type"]
            if ty in SKIP_TYPES:
                continue
            for key, ln, val, ok in done["props"]:
                if val is None or ok or CONST.match(val):
                    continue
                if ty in TEXT_TYPES:
                    if key == "text" and not done["fmt"]:
                        problems.append(f"{path.name}:{ln}: {ty} text without textFormat: {val[:70]}")
                elif "Plain.plain(" not in val:
                    problems.append(f"{path.name}:{ln}: {ty} {key} not constant, not Plain.plain(): {val[:70]}")
    return problems


def main():
    problems = []
    for path in sorted(QML.glob("*.qml")):
        problems += check(path)
    for p in problems:
        print(p)
    print(f"{len(problems)} problem(s)" if problems else "ok: no unguarded text")
    return 1 if problems else 0


sys.exit(main())
