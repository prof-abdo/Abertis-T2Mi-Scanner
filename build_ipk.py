# -*- coding: utf-8 -*-
"""Build enigma2-plugin-systemplugins-abertisscanner_<version>_all.ipk.

The package owns only the plugin (SystemPlugins/Abertis, same layout as the
DreamOS original), the private astra runtimes (arm64 and armhf) used on
OpenATV and the scanner data files.  It never ships or overwrites
/etc/astra, /usr/bin/astra or a Ciefp bouquet at package-install time.
"""

import argparse
import io
import os
import tarfile
import time
from tools.fetch_ciefp_astra import assets

ROOT = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.join(ROOT, "AbertisScanner")
PLUGIN_REL = "usr/lib/enigma2/python/Plugins/SystemPlugins/Abertis"
PLUGIN_DIR = os.path.join(PKG, "usr", "lib", "enigma2", "python", "Plugins",
                          "SystemPlugins", "Abertis")
DEBIAN = os.path.join(PKG, "DEBIAN")


def control_version():
    with io.open(os.path.join(DEBIAN, "control"), "r", encoding="utf-8") as f:
        for line in f:
            if line.lower().startswith("version:"):
                return line.split(":", 1)[1].strip()
    return "0.0.0"


def gather_entries():
    entries = list(assets())
    for name in sorted(os.listdir(PLUGIN_DIR)):
        path = os.path.join(PLUGIN_DIR, name)
        if os.path.isfile(path) and name.endswith((".py", ".svg", ".png", ".wav")):
            entries.append((PLUGIN_REL + "/" + name, path, 0o644))

    private = (
        ("usr/lib/abertisscanner/installer.sh",
         os.path.join(ROOT, "installer.sh"), 0o644),
        ("usr/lib/abertisscanner/astra",
         os.path.join(PKG, "usr", "lib", "abertisscanner", "astra"), 0o755),
        ("usr/lib/abertisscanner/scripts/abertis",
         os.path.join(PKG, "usr", "lib", "abertisscanner", "scripts", "abertis"), 0o755),
        ("usr/lib/abertisscanner/libcrypto.so.3",
         os.path.join(PKG, "usr", "lib", "abertisscanner", "libcrypto.so.3"), 0o644),
        ("usr/lib/abertisscanner/arm/astra",
         os.path.join(PKG, "usr", "lib", "abertisscanner", "arm", "astra"), 0o755),
        ("usr/lib/abertisscanner/arm/t2mi_decap",
         os.path.join(PKG, "usr", "lib", "abertisscanner", "arm", "t2mi_decap"), 0o755),
        ("usr/lib/abertisscanner/arm/abertis",
         os.path.join(PKG, "usr", "lib", "abertisscanner", "arm", "abertis"), 0o755),
        ("usr/lib/abertisscanner/arm/libcrypto.so.1.1",
         os.path.join(PKG, "usr", "lib", "abertisscanner", "arm", "libcrypto.so.1.1"), 0o644),
        ("usr/lib/abertisscanner/arm/libdvbcsa.so.1",
         os.path.join(PKG, "usr", "lib", "abertisscanner", "arm", "libdvbcsa.so.1"), 0o644),
        ("usr/lib/abertisscanner/arm/libaio.so.1",
         os.path.join(PKG, "usr", "lib", "abertisscanner", "arm", "libaio.so.1"), 0o644),
        ("usr/share/abertisscanner/astra-sm/OPENVISION-ARM.json",
         os.path.join(PKG, "usr", "share", "abertisscanner", "astra-sm",
                      "OPENVISION-ARM.json"), 0o644),
        ("etc/init.d/astra-abertisscanner",
         os.path.join(PKG, "etc", "init.d", "astra-abertisscanner"), 0o755),
        ("etc/sysctl.d/99-abertis-auto.conf",
         os.path.join(PKG, "etc", "sysctl.d", "99-abertis-auto.conf"), 0o644),
        ("usr/share/abertisscanner/abertis_transponders.json",
         os.path.join(PKG, "usr", "share", "abertisscanner", "abertis_transponders.json"), 0o644),
        ("usr/share/abertisscanner/openpli_satellites.json",
         os.path.join(PKG, "usr", "share", "abertisscanner", "openpli_satellites.json"), 0o644),
        ("usr/share/abertisscanner/openpli_satellites.LICENSE",
         os.path.join(PKG, "usr", "share", "abertisscanner", "openpli_satellites.LICENSE"), 0o644),
        ("usr/share/abertisscanner/abertis_pnr.conf",
         os.path.join(PKG, "usr", "share", "abertisscanner", "abertis_pnr.conf"), 0o644),
        ("usr/share/abertisscanner/fallback_feeds.json",
         os.path.join(PKG, "usr", "share", "abertisscanner", "fallback_feeds.json"), 0o644),
    )
    for name, path, mode in private:
        if os.path.exists(path):
            entries.append((name, path, mode))
    return entries


def _tar_gz(entries, dirs=()):
    buf = io.BytesIO()
    tar = tarfile.open(fileobj=buf, mode="w:gz", format=tarfile.GNU_FORMAT)
    for name in dirs:
        info = tarfile.TarInfo(name)
        info.type = tarfile.DIRTYPE
        info.mode = 0o755
        info.uid = 0
        info.gid = 0
        info.uname = "root"
        info.gname = "root"
        info.mtime = int(time.time())
        tar.addfile(info)
    for name, path, mode in entries:
        with open(path, "rb") as f:
            data = f.read()
        info = tarfile.TarInfo(name)
        info.size = len(data)
        info.mode = mode
        info.uid = 0
        info.gid = 0
        info.uname = "root"
        info.gname = "root"
        info.mtime = int(time.time())
        tar.addfile(info, io.BytesIO(data))
    tar.close()
    return buf.getvalue()


def _dir_names(entries):
    dirs = set()
    for name, _path, _mode in entries:
        parts = name.split("/")
        for i in range(1, len(parts)):
            dirs.add("/".join(parts[:i]) + "/")
    return sorted(dirs)


def _ar_member(name, body):
    header = "%-16s%-12d%-6d%-6d%-8s%-10d`\n" % (
        name, 0, 0, 0, "100644", len(body))
    out = header.encode("ascii") + body
    if len(body) % 2:
        out += b"\n"
    return out


def build(out_path=None):
    version = control_version()
    if out_path is None:
        out_path = os.path.join(
            ROOT, "enigma2-plugin-systemplugins-abertisscanner_%s_all.ipk" % version)
    data_entries = gather_entries()
    control_entries = [
        ("control", os.path.join(DEBIAN, "control"), 0o644),
        ("postinst", os.path.join(DEBIAN, "postinst"), 0o755),
        ("prerm", os.path.join(DEBIAN, "prerm"), 0o755),
    ]
    control_tar = _tar_gz(control_entries)
    data_tar = _tar_gz(data_entries, _dir_names(data_entries))
    out = b"!<arch>\n"
    out += _ar_member("debian-binary", b"2.0\n")
    out += _ar_member("control.tar.gz", control_tar)
    out += _ar_member("data.tar.gz", data_tar)
    with open(out_path, "wb") as f:
        f.write(out)
    return out_path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=None)
    args = parser.parse_args()
    path = build(args.out)
    print("built %s (%d bytes)" % (path, os.path.getsize(path)))


if __name__ == "__main__":
    main()
