import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "AbertisScanner/usr/lib/enigma2/python/Plugins/SystemPlugins"))
from Abertis import migrate, restore


class TestMigration(unittest.TestCase):
    def test_routes_preferences_and_backup_paths_survive_rename(self):
        with tempfile.TemporaryDirectory() as tmp:
            etc = Path(tmp)
            old = etc / "previousabertis"
            old.mkdir()
            (etc / "enigma2").mkdir()
            (etc / "enigma2/previousabertis.json").write_text('{"auto":true}')
            (old / "astra.conf").write_text("pipe:///usr/lib/previousabertis/scripts/abertis 8008")
            (old / "manifest.json").write_text('{"backup":"/etc/previousabertis/astra.conf.bak"}')
            (old / "astra.conf.bak").write_text("original")
            (old / "language").write_text("AR")
            (old / "updates.disabled").touch()
            migrate.copy_settings("previousabertis", etc)
            dest = etc / "abertisscanner"
            self.assertIn("/usr/lib/abertisscanner/", (dest / "astra.conf").read_text())
            self.assertIn("/etc/abertisscanner/", (dest / "manifest.json").read_text())
            self.assertEqual((dest / "astra.conf.bak").read_text(), "original")
            self.assertEqual((etc / "enigma2/abertisscanner.json").read_text(), '{"auto":true}')
            self.assertTrue((dest / "updates.disabled").exists())
            self.assertEqual((dest / "language").read_text(), "AR")
            (dest / "language").write_text("DE")
            migrate.copy_settings("previousabertis", etc)
            self.assertEqual((dest / "language").read_text(), "DE")

    def test_old_uninstall_hook_leaves_bouquets_and_manifest_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            bouquet = Path(tmp) / "userbouquet.abertis_30w.tv"
            bouquet.write_text("keep")
            with patch.object(restore.manifest, "restore_all") as rollback, \
                    patch.object(restore.astracore, "stop"):
                restore.restore("manifest", str(Path(tmp) / "bouquets.tv"), "pid", tmp)
                rollback.assert_not_called()
                self.assertTrue(bouquet.exists())
                restore.restore("manifest", str(Path(tmp) / "bouquets.tv"), "pid", tmp, uninstall=True)
                rollback.assert_called_once_with("manifest")
                self.assertFalse(bouquet.exists())
