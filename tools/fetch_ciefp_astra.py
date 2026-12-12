"""Refresh only the pinned runtime assets. Normal IPK builds are offline."""
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
USR = ROOT / "TitaniumAbertis/usr"
DATA = USR / "share/titaniumabertis/astra-sm"
COMMIT = "1ef4477188aa1dc3a14009672ea21ca59b9e0471"
URL = "https://codeload.github.com/ciefp/CiefpSettingsT2miAbertis/tar.gz/" + COMMIT
SHA = "af88e8b91f097c7bf5b29ebf4266edc7ea4cb3a9978fd834fe169511fb22030f"
PREFIX = ("CiefpSettingsT2miAbertis-" + COMMIT +
          "/usr/lib/enigma2/python/Plugins/Extensions/CiefpSettingsT2miAbertis/data/")
PRIVATE = {"arm64/astra": "lib/titaniumabertis/astra",
           "arm64/abertis": "lib/titaniumabertis/scripts/abertis"}
FALLBACK = ROOT / "runtime/arm64/t2mi_decap"


def refresh(raw):
    if hashlib.sha256(raw).hexdigest() != SHA:
        raise ValueError("Unexpected Ciefp source archive checksum")
    files = {}
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tar:
        for name in (*PRIVATE, "arm64/astra-sm", "arm64/t2mi_decap",
                     "arm/abertis", "mips/abertis"):
            data = tar.extractfile(PREFIX + name).read()
            if name in PRIVATE:
                dest = USR / PRIVATE[name]
                if dest.read_bytes() != data:
                    raise ValueError("Private binary differs: " + name)
            else:
                dest = DATA / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
            files[dest.relative_to(USR).as_posix()] = hashlib.sha256(data).hexdigest()
    manifest = dict(url=URL, commit=COMMIT, date="2026-11-28", sha256=SHA, files=files)
    (DATA / "SOURCE.json").write_text(json.dumps(manifest, indent=2) + "\n")


def assets():
    manifest = json.loads((DATA / "SOURCE.json").read_text())
    if manifest["sha256"] != SHA or manifest["commit"] != COMMIT:
        raise ValueError("Unexpected Astra source version")
    for name, digest in manifest["files"].items():
        path = USR / name
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("Astra checksum mismatch: " + name)
        if name not in PRIVATE.values():
            yield "usr/" + name, str(path), 0o644
    base = "usr/share/titaniumabertis/astra-sm/"
    for name, digest in (
            ("astra", "cdddab28def5f5de7ee64d8ffd4926e4e26f2d69f4b1edf0b64e4ccf2941ce05"),
            ("t2mi_decap", "96a53da7df56f1f30658ca74a8de3b3a4f85b86e5890aa84b54422c0534026d1")):
        path = FALLBACK.with_name(name)
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("Unexpected OpenSSL3 binary: " + name)
        yield base + "arm64/" + name + ".openssl3", str(path), 0o644
    yield base + "SOURCE.json", str(DATA / "SOURCE.json"), 0o644


if __name__ == "__main__":
    refresh(Path(sys.argv[1]).read_bytes() if len(sys.argv) > 1
            else urlopen(URL, timeout=60).read())
