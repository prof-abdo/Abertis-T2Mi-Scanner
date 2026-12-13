import ast
import pathlib
import sys
import unittest

BASE = (pathlib.Path(__file__).resolve().parents[1]
        / "AbertisScanner/usr/lib/enigma2/python/Plugins/SystemPlugins/Abertis")
TECHNICAL = {"BISS", "MIS", "T2-MI", "FEC", "Enosat"}


def _used_strings():
    used = set()
    for path in BASE.glob("*.py"):
        if path.name == "language.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
                continue
            if node.func.id != "_" or not node.args:
                continue
            value = node.args[0]
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                used.add(value.value)
    return used


class TestLanguageCoverage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(BASE.parent))
        from Abertis import language
        cls.language = language

    def test_every_interface_string_has_translation(self):
        missing = sorted(_used_strings() - set(self.language.STRINGS) - TECHNICAL)
        self.assertEqual(missing, [])

    def test_arabic_strings_are_complete(self):
        for key, values in self.language.STRINGS.items():
            self.assertEqual(len(values), 3, key)
            for value in values:
                self.assertTrue(value.strip(), key)
            self.assertNotIn("\ufffd", values[1], key)
