import io
import os
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

import build_ipk

PKG = REPO / "AbertisScanner"
PLUGIN = "usr/lib/enigma2/python/Plugins/SystemPlugins/Abertis"


def _ar_members(data):
    assert data[:8] == b"!<arch>\n"
    members = {}
    i = 8
    while i + 60 <= len(data):
        header = data[i:i + 60]
        name = header[:16].decode("ascii").strip()
        size = int(header[48:58].decode("ascii").strip())
        members[name] = data[i + 60:i + 60 + size]
        i += 60 + size + (size % 2)
    return members


class TestScannerPackage(unittest.TestCase):
    def test_control(self):
        text = (PKG / "DEBIAN" / "control").read_text(encoding="utf-8")
        self.assertIn("Package: enigma2-plugin-systemplugins-abertisscanner", text)
        self.assertIn("Depends: enigma2, python3-core", text.splitlines())
        self.assertIn("Version: 1.6.12", text)

    def test_prerm_restores_only_on_removal(self):
        text = (PKG / "DEBIAN" / "prerm").read_text(encoding="utf-8")
        self.assertIn("remove|purge", text)
        self.assertIn("astra-abertisscanner stop", text)
        self.assertIn("restore.restore", text)

    def test_postinst_copies_scanner_data(self):
        text = (PKG / "DEBIAN" / "postinst").read_text(encoding="utf-8")
        self.assertIn("abertis_transponders.json", text)
        self.assertIn("abertis_pnr.conf", text)
        self.assertIn("rc3.d/S99astra-abertisscanner", text)
        self.assertIn("/usr/lib/abertisscanner/arm/astra", text)

    def test_init_script_uses_bundled_arm32_runtime(self):
        text = (PKG / "etc/init.d/astra-abertisscanner").read_text(encoding="utf-8")
        self.assertIn("DAEMON=/usr/lib/abertisscanner/arm/astra", text)
        self.assertIn("LD_LIBRARY_PATH=/usr/lib/abertisscanner/arm:", text)

    def test_build_ipk_contents(self):
        names = {name for name, _path, _mode in build_ipk.gather_entries()}
        self.assertIn(PLUGIN + "/plugin.py", names)
        self.assertIn(PLUGIN + "/scanner_screen.py", names)
        self.assertIn(PLUGIN + "/satfinder.py", names)
        self.assertIn(PLUGIN + "/beep.wav", names)
        self.assertIn(PLUGIN + "/dvb_tone.py", names)
        self.assertIn(PLUGIN + "/abertisscanner.svg", names)
        for asset in ("mark.png", "orbit.png", "plugin.png", "plugin-fhd.png", "abertisscanner.svg"):
            self.assertIn(PLUGIN + "/" + asset, names)
        self.assertIn("usr/lib/abertisscanner/astra", names)
        for name in ("astra", "t2mi_decap", "abertis", "libcrypto.so.1.1",
                     "libdvbcsa.so.1", "libaio.so.1"):
            self.assertIn("usr/lib/abertisscanner/arm/" + name, names)
        self.assertIn("usr/share/abertisscanner/astra-sm/OPENVISION-ARM.json", names)
        self.assertIn("etc/init.d/astra-abertisscanner", names)
        self.assertIn("usr/share/abertisscanner/abertis_transponders.json", names)
        self.assertIn("usr/share/abertisscanner/openpli_satellites.json", names)
        self.assertIn("usr/share/abertisscanner/abertis_pnr.conf", names)
        self.assertIn("usr/share/abertisscanner/fallback_feeds.json", names)
        self.assertNotIn("usr/lib/enigma2/python/Plugins/SystemPlugins/Abertis/scanner.so", names)

        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "test.ipk")
            build_ipk.build(out)
            with open(out, "rb") as f:
                members = _ar_members(f.read())
        self.assertIn("control.tar.gz", members)
        self.assertIn("data.tar.gz", members)
        data_tar = tarfile.open(fileobj=io.BytesIO(members["data.tar.gz"]), mode="r:gz")
        data_names = data_tar.getnames()
        self.assertIn(PLUGIN + "/astra_install.py", data_names)
        self.assertIn(PLUGIN + "/updates.py", data_names)
        self.assertIn(PLUGIN + "/language.py", data_names)
        self.assertIn("usr/lib/abertisscanner/installer.sh", data_names)
        for name in ("arm64/t2mi_decap", "arm/abertis", "mips/abertis",
                     "arm64/astra-sm", "SOURCE.json", "OPENVISION-ARM.json"):
            self.assertIn("usr/share/abertisscanner/astra-sm/" + name, data_names)
        for name in ("astra", "t2mi_decap", "abertis", "libcrypto.so.1.1",
                     "libdvbcsa.so.1", "libaio.so.1"):
            self.assertIn("usr/lib/abertisscanner/arm/" + name, data_names)
        self.assertNotIn("etc/astra/astra.conf", data_names)
        self.assertIn(PLUGIN + "/builder.py", data_names)
        self.assertIn("etc/init.d/astra-abertisscanner", data_names)
        control_tar = tarfile.open(fileobj=io.BytesIO(members["control.tar.gz"]), mode="r:gz")
        self.assertIn("control", control_tar.getnames())
        self.assertIn("prerm", control_tar.getnames())


if __name__ == "__main__":
    unittest.main()
