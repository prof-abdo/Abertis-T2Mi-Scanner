import io
import pathlib
import sys
import tarfile
import tempfile
import unittest

try:
    from compression import zstd
except ImportError:
    zstd = None

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "AbertisScanner/usr/lib/enigma2/python/Plugins/SystemPlugins"))

from Abertis import astra_install


def _ar(entries):
    out = [b"!<arch>\n"]
    for name, body in entries:
        header = (name.ljust(16).encode()
                  + b"0".ljust(12)
                  + b"0".ljust(6)
                  + b"0".ljust(6)
                  + b"100644".ljust(8)
                  + str(len(body)).ljust(10).encode()
                  + b"`\n")
        out.append(header)
        out.append(body)
        if len(body) & 1:
            out.append(b"\n")
    return b"".join(out)


class TestIpkExtraction(unittest.TestCase):
    def test_extract_ipk_unpacks_data_tar_gz(self):
        tar_buffer = io.BytesIO()
        with tarfile.open(fileobj=tar_buffer, mode="w:gz") as tar:
            payload = b"\x7fELF" + b"astra" * 10
            info = tarfile.TarInfo("usr/bin/astra")
            info.size = len(payload)
            tar.addfile(info, io.BytesIO(payload))
        package = _ar([("debian-binary", b"2.0\n"),
                       ("data.tar.gz", tar_buffer.getvalue())])
        with tempfile.TemporaryDirectory() as folder:
            ipk = pathlib.Path(folder) / "astra-sm.ipk"
            ipk.write_bytes(package)
            stage = pathlib.Path(folder) / "stage"
            stage.mkdir()
            astra_install.extract_ipk(ipk, stage)
            self.assertEqual((stage / "usr/bin/astra").read_bytes(),
                             b"\x7fELF" + b"astra" * 10)

    def test_extract_ipk_rejects_non_archive(self):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "bad.ipk"
            path.write_bytes(b"not an ipk")
            with self.assertRaises(RuntimeError):
                astra_install.extract_ipk(path, folder)

    @unittest.skipUnless(zstd is not None, "Python lacks compression.zstd")
    def test_extract_ipk_unpacks_data_tar_zst(self):
        raw = io.BytesIO()
        with tarfile.open(fileobj=raw, mode="w") as tar:
            payload = b"\x7fELFzstd"
            info = tarfile.TarInfo("usr/bin/t2mi_decap")
            info.size = len(payload)
            tar.addfile(info, io.BytesIO(payload))
        package = _ar([("debian-binary", b"2.0\n"),
                       ("data.tar.zst", zstd.compress(raw.getvalue()))])
        with tempfile.TemporaryDirectory() as folder:
            ipk = pathlib.Path(folder) / "astra-sm.ipk"
            ipk.write_bytes(package)
            stage = pathlib.Path(folder) / "stage"
            stage.mkdir()
            astra_install.extract_ipk(ipk, stage)
            self.assertEqual((stage / "usr/bin/t2mi_decap").read_bytes(),
                             b"\x7fELFzstd")
