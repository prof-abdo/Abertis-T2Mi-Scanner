"""One-time package rename, called by the public installer after verification."""
from pathlib import Path
import re
import subprocess
import sys


def copy_settings(previous, etc=Path("/etc")):
    if not re.fullmatch(r"[a-z0-9-]+abertis", previous):
        raise ValueError("Unexpected scanner directory")
    source = etc / previous
    target = etc / "abertisscanner"
    target.mkdir(exist_ok=True)
    state = etc / "enigma2" / (previous + ".json")
    entries = [(state, etc / "enigma2/abertisscanner.json")]
    entries.extend((p, target / p.name) for p in source.glob("*")
                   if p.name != "scan.conf" and p.is_file() and not p.is_symlink())
    for old, new in entries:
        if new.exists() or not old.is_file() or old.is_symlink():
            continue
        data = old.read_bytes()
        if old.name in ("astra.conf", "manifest.json"):
            data = data.replace(previous.encode(), b"abertisscanner")
        tmp = new.with_name(new.name + ".migrating")
        tmp.write_bytes(data)
        tmp.chmod(old.stat().st_mode & 0o777)
        tmp.replace(new)


def retire(previous):
    owner = "enigma2-plugin-systemplugins-" + previous
    files = subprocess.check_output(["opkg", "files", owner], text=True).splitlines()
    if ("/etc/init.d/astra-" + previous not in files
            or any(path.endswith(("/Abertis/plugin.py", "/Abertis/restore.py")) for path in files)):
        raise RuntimeError("Package ownership transfer incomplete")
    copy_settings(previous)
    if any(Path("/tmp", name + ".scan.lock").exists() for name in (previous, "abertisscanner")):
        raise RuntimeError("Scan in progress")
    # The old prerm imports the newly installed restore module. This is a
    # rename, not an uninstall: never restore the lamedb or remove bouquets.
    subprocess.run(["opkg", "remove", owner], check=True)


if __name__ == "__main__":
    retire(sys.argv[1])
