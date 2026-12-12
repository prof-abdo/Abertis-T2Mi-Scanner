import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
PKG = REPO / "AbertisScanner"
sys.path.insert(0, str(PKG / "usr" / "lib" / "enigma2" / "python" / "Plugins" / "SystemPlugins"))

from Abertis import astracore, keys  # noqa: E402


class TestOscamExcludes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = self.tmp.name
        self.manifest = os.path.join(self.cfg, "manifest.json")
        self.dvbapi = os.path.join(self.cfg, "oscam.dvbapi")
        with open(self.dvbapi, "w", encoding="utf-8") as f:
            f.write("# user config\n"
                    "P: 2600:000000 ;BISS\n"
                    "A: ::0DC0:09D8 2600:000000:1FFF # Abertis PID 2520 F5\n"
                    "P: 0500:000000\n")

    def tearDown(self):
        self.tmp.cleanup()

    def test_ignore_block_is_first_and_replaces_a_rules(self):
        changed, _msg, path = keys.ensure_oscam_excludes(
            self.cfg, [0xDC0, 0x3F0], self.manifest)
        self.assertTrue(changed)
        self.assertEqual(path, self.dvbapi)
        text = Path(self.dvbapi).read_text(encoding="utf-8")
        self.assertNotIn("Abertis PID 2520", text)
        ignore = text.index("I: 2600:000000:03F0")
        self.assertLess(ignore, text.index("P: 2600:000000"))
        self.assertLess(ignore, text.index("I: 2600:000000:0DC0"))
        self.assertIn("# Abertis Scanner", text)
        self.assertTrue(os.path.exists(self.dvbapi + ".abetris_scan.bak"))

    def test_idempotent_and_preserves_user_rules(self):
        keys.ensure_oscam_excludes(self.cfg, [0xDC0], self.manifest)
        before = Path(self.dvbapi).read_text(encoding="utf-8")
        changed, msg, _path = keys.ensure_oscam_excludes(
            self.cfg, [0xDC0], self.manifest)
        self.assertFalse(changed)
        self.assertIn("already present", msg)
        self.assertEqual(Path(self.dvbapi).read_text(encoding="utf-8"), before)
        self.assertIn("P: 2600:000000", before)
        self.assertIn("P: 0500:000000", before)

    def test_previous_managed_block_is_replaced_without_touching_user_rules(self):
        old = ("# Previous Abertis: outer carriers are descrambled by the private astra;\n"
               "# Previous Abertis: OSCam must ignore them (this block must stay first).\n"
               "I: 2600:000000:AB12 # Previous Abertis\n"
               "I: 2600:000000:1234 # User Abertis\n")
        self.assertEqual(keys._split_dvbapi(old), ["I: 2600:000000:1234 # User Abertis"])

    def test_sync_restarts_only_when_changed(self):
        info = keys.OscamInfo(123, self.cfg, None)
        with mock.patch.object(keys, "active_oscam", return_value=info), \
                mock.patch.object(keys, "restart_oscam") as restart:
            changed, _msg = keys.sync_oscam_excludes([0xDC0], self.manifest)
            self.assertTrue(changed)
            restart.assert_called_once_with(info)
            changed2, _msg = keys.sync_oscam_excludes([0xDC0], self.manifest)
            self.assertFalse(changed2)
            self.assertEqual(restart.call_count, 1)


class TestConfSids(unittest.TestCase):
    def test_extracts_outer_service_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "astra.conf")
            with open(path, "w", encoding="utf-8") as f:
                f.write('"http://localhost:8001/1:0:1:3F0:EA68:0:CE4B127:0:0:0:"\n'
                        '"http://localhost:8001/1:0:1:DC0:EA79:1:CE40000:0:0:0:"\n')
            self.assertEqual(astracore.conf_sids(path), [0x3F0, 0xDC0])


if __name__ == "__main__":
    unittest.main()
