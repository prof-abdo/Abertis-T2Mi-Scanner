import sys
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

PKG = Path(__file__).resolve().parents[1] / "AbertisScanner"
sys.path.insert(0, str(PKG / "usr/lib/enigma2/python/Plugins/SystemPlugins"))
from Abertis import astra_install as setup
sys.path.insert(0, str(PKG.parent))
from tools.fetch_ciefp_astra import assets


class TestInstall(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "receiver"
        self.root.mkdir()
        for name, path, _ in assets():
            dest = Path(tmp.name) / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, dest)
        self.data = Path(tmp.name) / "usr/share/abertisscanner/astra-sm"
        for name, value in (("ROOT", self.root), ("BUNDLE", PKG / "usr"),
                            ("DATA", self.data),
                            ("architecture", lambda: "arm64"),
                            ("missing_libs", lambda path: set())):
            ctx = patch.object(setup, name, value)
            ctx.start()
            self.addCleanup(ctx.stop)
        ctx = patch.object(setup.astracore, "scan_active", return_value=False)
        self.scan = ctx.start()
        self.addCleanup(ctx.stop)

    def test_clean_install_then_only_missing_file(self):
        with patch.object(setup.subprocess, "run", side_effect=AssertionError):
            self.assertEqual(len(setup.install()), 5)
            conf = self.root / "etc/astra/astra.conf"
            self.assertNotIn("9999", conf.read_text())
            conf.write_text("my config")
            self.assertFalse(setup.install())
            for name in setup.FILES:
                if name.endswith(".conf"):
                    continue
                target = self.root / name
                data = target.read_bytes()
                target.unlink()
                self.assertEqual(setup.install(), [name])
                self.assertEqual(target.read_bytes(), data)
                self.assertEqual(conf.read_text(), "my config")

    def test_active_scan_skips(self):
        self.scan.return_value = True
        self.assertFalse(setup.install())
        self.assertFalse(list(self.root.iterdir()))

    def test_complete_wrapper_install_needs_no_detection(self):
        for name in setup.FILES:
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"#!/bin/sh\n")
            target.chmod(0o755)
        with patch.object(setup, "architecture", side_effect=AssertionError):
            self.assertFalse(setup.install())

    def test_openssl3_image_can_install_without_feed(self):
        with patch.object(setup, "missing_libs", lambda p: {"libcrypto.so.1.0.2"}
                          if b"libcrypto.so.1.0.2" in p.read_bytes() else set()), \
                patch.object(setup, "feed_binaries", side_effect=AssertionError):
            setup.install()
        self.assertIn(b"libcrypto.so.3", (self.root / setup.ASTRA).read_bytes())

    def test_wrong_arch_preserved(self):
        target = self.root / "usr/bin/astra"
        target.parent.mkdir(parents=True)
        target.write_bytes((setup.DATA / "arm/abertis").read_bytes())
        target.chmod(0o755)
        with self.assertRaisesRegex(RuntimeError, "ELF"):
            setup.install()
        self.assertEqual(target.read_bytes(), (setup.DATA / "arm/abertis").read_bytes())

    def test_missing_libcheck_uses_compatible_decap(self):
        with patch.object(setup, "missing_libs", lambda p: {"libcheck.so.0"}
                          if b"libcheck.so.0" in p.read_bytes() else set()):
            setup.install()
        self.assertEqual((self.root / "usr/bin/t2mi_decap").read_bytes(),
                         (setup.DATA / "arm64/t2mi_decap.openssl3").read_bytes())

    def test_feed_failure_still_installs_helper_and_warns(self):
        with patch.object(setup, "architecture", return_value="mips"), \
                patch.object(setup, "feed_binaries", side_effect=RuntimeError("feed")):
            result = setup.install()
        self.assertEqual(list(result), [setup.HELPER, setup.INIT, setup.CONF])
        self.assertTrue(result.warnings)
        self.assertTrue((self.root / setup.HELPER).exists())
        self.assertTrue((self.root / setup.INIT).exists())
        self.assertTrue((self.root / setup.CONF).exists())
        self.assertFalse((self.root / setup.ASTRA).exists())

    def test_native_feed_install_preserves_init_and_selects_helper(self):
        init = self.root / setup.INIT
        init.parent.mkdir(parents=True)
        init.write_text("existing init")
        init.chmod(0o755)
        for arch in ("mips",):
            helper = self.data / arch / "abertis"
            stage = self.root / ("package-" + arch)
            (stage / "usr/bin").mkdir(parents=True)
            for binary in (setup.ASTRA, setup.DECAP):
                shutil.copyfile(helper, stage / binary)
            with patch.object(setup, "architecture", return_value=arch), \
                    patch.object(setup, "feed_binaries", return_value=stage):
                setup.install()
                self.assertEqual(init.read_text(), "existing init")
                self.assertEqual((self.root / setup.HELPER).read_bytes(), helper.read_bytes())
                for binary in (setup.ASTRA, setup.DECAP, setup.HELPER):
                    (self.root / binary).unlink()

    def test_arm32_uses_bundled_runtime_with_private_libs(self):
        import runpy
        with patch.object(sys, "maxsize", 2147483647), \
                patch("platform.machine", return_value="armv7l"):
            cfg = runpy.run_path(setup.config.__file__)
        self.assertEqual(cfg["ASTRA_BIN"], "/usr/lib/abertisscanner/arm/astra")
        self.assertEqual(cfg["ABERTIS_TOOL"], "/usr/lib/abertisscanner/arm/abertis")
        self.assertEqual(cfg["ASTRA_PORT"], 9997)

    def test_mips32_keeps_image_tools_and_private_config(self):
        import runpy
        with patch.object(sys, "maxsize", 2147483647), \
                patch("platform.machine", return_value="mips"):
            cfg = runpy.run_path(setup.config.__file__)
        self.assertEqual(cfg["ASTRA_BIN"], "/usr/bin/astra")
        self.assertEqual(cfg["ABERTIS_TOOL"], "/etc/astra/scripts/abertis")
        self.assertEqual(cfg["ASTRA_PORT"], 9997)

    def test_arm32_bundle_skips_feed_provisioning(self):
        with patch.object(setup, "architecture", return_value="arm"), \
                patch.object(setup, "feed_binaries", side_effect=AssertionError):
            result = setup.install()
        self.assertFalse(result)
        self.assertFalse(result.warnings)
        self.assertFalse(list(self.root.iterdir()))

    def test_arm32_bundle_ignores_unusable_system_files(self):
        helper = self.root / setup.HELPER
        helper.mkdir(parents=True)
        with patch.object(setup, "architecture", return_value="arm"), \
                patch.object(setup, "feed_binaries",
                             side_effect=AssertionError):
            result = setup.install()
        self.assertFalse(result)
        self.assertFalse(result.warnings)
        self.assertTrue(helper.is_dir())

    def test_arm64_keeps_private_runtime_paths(self):
        import runpy
        with patch.object(sys, "maxsize", 9223372036854775807), \
                patch("platform.machine", return_value="aarch64"), \
                patch.object(setup.config.os.path, "isfile", return_value=True):
            cfg = runpy.run_path(setup.config.__file__)
        self.assertEqual(cfg["ASTRA_BIN"], "/usr/lib/abertisscanner/astra")
        self.assertEqual(cfg["ABERTIS_TOOL"],
                         "/usr/lib/abertisscanner/scripts/abertis")

    def test_bundled_arm_runtime_is_valid_armhf_elf(self):
        base = setup.BUNDLE / setup.ARM_RUNTIME
        for name in setup.ARM_RUNTIME_FILES:
            path = base / name
            self.assertTrue(path.is_file(), name)
            setup.check_elf(path, "arm")
