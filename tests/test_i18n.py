"""Catalogue parity: every translatable source string has a Polish entry, and no entry is stale."""
import json
import os
import re
import string
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from aitrack import dashboard, i18n

PKG = Path(i18n.__file__).parent
PL = json.loads((PKG / "data" / "locales" / "pl.json").read_text(encoding="utf-8"))
PY_CALL = re.compile(r"""\b(?:tr|trn|_)\(\s*(?:f?)(["'])((?:(?!\1)[^\\]|\\.)*)\1""", re.S)
JS_CALL = re.compile(r"""\b_\(\s*(['"])((?:(?!\1)[^\\\n]|\\.)*)\1""")
TOKENS = re.compile(r">([^<>]+)<|(?:title|placeholder|aria-label)=\"([^\"]*)\"")


def fields(text):
    return {n for _, n, _, _ in string.Formatter().parse(text) if n}


def python_keys():
    keys = set()
    for path in PKG.glob("*.py"):
        if path.name == "i18n.py":
            continue
        for m in PY_CALL.finditer(path.read_text(encoding="utf-8")):
            keys.add(m.group(2).encode().decode("unicode_escape") if "\\" in m.group(2) else m.group(2))
        # trn("singular", "plural", n): the plural form is also a source text
    return keys


def panel_keys():
    page = (PKG / "data" / "panel.html").read_text(encoding="utf-8")
    head, _, script = page.partition("<script>")
    title = re.search(r"<title>([^<]*)</title>", head).group(1)
    head = "<title>" + title + "</title>" + head.partition("</style>")[2]
    keys = {m.group(2).replace("\\'", "'") for m in JS_CALL.finditer(script)}
    html = {(a or b).strip() for a, b in TOKENS.findall(head)}
    return keys, {t for t in html if re.search(r"[A-Za-z]", t) and not re.fullmatch(r"[\W\d_]*(?:USD|CSV)?[\W\d_]*", t) and not re.match(r"\d{4}-", t)}


class Catalogue(TestCase):
    def test_placeholders_match(self):
        for key, value in PL.items():
            if isinstance(value, list):
                for form in value:  # {n} is supplied by trn() itself
                    self.assertEqual(fields(key) - {"n"}, fields(form) - {"n"}, key)
            else:
                self.assertEqual(fields(key), fields(value), key)

    def test_plural_entries_have_three_forms(self):
        for key, value in PL.items():
            if isinstance(value, list):
                self.assertEqual(len(value), 3, key)

    def test_panel_javascript_strings_are_translated(self):
        js, _ = panel_keys()
        missing = sorted(k for k in js if k not in PL)
        self.assertEqual(missing, [])

    def test_panel_static_html_is_translated(self):
        _, html = panel_keys()
        # strings that are the same in both languages (names, units) need no entry
        missing = sorted(t for t in html if t not in PL and t not in {"Model", "Milestone", "Effort", "Codex", "Claude Code", "OpenCode", "Status"})
        self.assertEqual(missing, [])

    def test_python_strings_are_translated(self):
        missing = sorted(k for k in python_keys() if k not in PL and k.strip())
        self.assertEqual(missing, [])

    def test_no_stale_entries(self):
        js, html = panel_keys()
        used = python_keys() | js | html
        stale = sorted(k for k in PL if k not in used)
        self.assertEqual(stale, [], "entries nothing refers to")

    def test_polish_plural_rules(self):
        self.assertEqual([i18n.plural_index(n, "pl") for n in (1, 2, 5, 12, 22, 25)], [0, 1, 2, 2, 1, 2])


class Rendering(TestCase):
    def test_report_has_no_foreign_text(self):
        page = (PKG / "data" / "panel.html").read_text(encoding="utf-8")
        for code in ("en", "pl"):
            with patch.dict(os.environ, {"AITRACK_LANG": code}):
                i18n.reset()
                out = dashboard.render(page, {"__CARDS__": "{}", "__DATE__": "x", "__KW__": "[]", "__DATA__": "[[],[]]"})
            i18n.reset()
            self.assertNotIn("__LB__", out)
            self.assertNotIn("__LG__", out)
            self.assertNotIn("__DICT__", out)
            self.assertIn(f'lang="{code}"', out)
            has_polish = bool(re.search(r"[ąćęłńóśźż]", out.partition("<script>")[0]))
            self.assertEqual(has_polish, code == "pl")
