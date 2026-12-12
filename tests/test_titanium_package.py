import io
import os
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

import build_ipk_titanium

PKG = REPO / "TitaniumAbertis"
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


class TestTitaniumPackage(unittest.TestCase):
    def test_control(self):
        text = (PKG / "DEBIAN" / "control").read_text(encoding="utf-8")
        self.assertIn("Package: enigma2-plugin-systemplugins-titaniumabertis", text)
        self.assertIn("Depends: enigma2, python3-core", text.splitlines())
        self.assertIn("Version: 1.3.0", text)

    def test_prerm_restores_only_on_removal(self):
        text = (PKG / "DEBIAN" / "prerm").read_text(encoding="utf-8")
        self.assertIn("remove|purge", text)
        self.assertIn("astra-titaniumabertis stop", text)
        self.assertIn("restore.restore", text)

    def test_postinst_copies_titanium_data(self):
        text = (PKG / "DEBIAN" / "postinst").read_text(encoding="utf-8")
        self.assertIn("abertis_transponders.json", text)
        self.assertIn("abertis_pnr.conf", text)
        self.assertIn("rc3.d/S99astra-titaniumabertis", text)

    def test_build_ipk_contents(self):
        names = {name for name, _path, _mode in build_ipk_titanium.gather_entries()}
        self.assertIn(PLUGIN + "/plugin.py", names)
        self.assertIn(PLUGIN + "/scanner_screen.py", names)
        self.assertIn(PLUGIN + "/titaniumabertis.svg", names)
        for asset in ("mark.png", "orbit.png"):
            self.assertIn(PLUGIN + "/" + asset, names)
        self.assertIn("usr/lib/titaniumabertis/astra", names)
        self.assertIn("etc/init.d/astra-titaniumabertis", names)
        self.assertIn("usr/share/titaniumabertis/abertis_transponders.json", names)
        self.assertIn("usr/share/titaniumabertis/abertis_pnr.conf", names)
        self.assertIn("usr/share/titaniumabertis/fallback_feeds.json", names)
        self.assertNotIn("usr/lib/enigma2/python/Plugins/SystemPlugins/Abertis/scanner.so", names)

        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "test.ipk")
            build_ipk_titanium.build(out)
            with open(out, "rb") as f:
                members = _ar_members(f.read())
        self.assertIn("control.tar.gz", members)
        self.assertIn("data.tar.gz", members)
        data_tar = tarfile.open(fileobj=io.BytesIO(members["data.tar.gz"]), mode="r:gz")
        data_names = data_tar.getnames()
        self.assertIn(PLUGIN + "/astra_install.py", data_names)
        self.assertIn(PLUGIN + "/updates.py", data_names)
        self.assertIn(PLUGIN + "/language.py", data_names)
        self.assertIn("usr/lib/titaniumabertis/installer.sh", data_names)
        for name in ("arm64/t2mi_decap", "arm/abertis", "mips/abertis",
                     "arm64/astra-sm", "SOURCE.json"):
            self.assertIn("usr/share/titaniumabertis/astra-sm/" + name, data_names)
        self.assertNotIn("etc/astra/astra.conf", data_names)
        self.assertIn(PLUGIN + "/builder.py", data_names)
        self.assertIn("etc/init.d/astra-titaniumabertis", data_names)
        control_tar = tarfile.open(fileobj=io.BytesIO(members["control.tar.gz"]), mode="r:gz")
        self.assertIn("control", control_tar.getnames())
        self.assertIn("prerm", control_tar.getnames())


if __name__ == "__main__":
    unittest.main()
