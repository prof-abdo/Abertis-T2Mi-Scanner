"""Provision missing system Astra files without running package service hooks."""
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile

from . import astracore, config
from .worker import Worker

ROOT = Path("/")
BUNDLE = Path("/usr")
DATA = BUNDLE / "share/titaniumabertis/astra-sm"
ASTRA, DECAP, HELPER = "usr/bin/astra", "usr/bin/t2mi_decap", "etc/astra/scripts/abertis"
INIT, CONF = "etc/init.d/astra-sm", "etc/astra/astra.conf"
FILES = (ASTRA, DECAP, HELPER, INIT, CONF)
ELF = {"arm64": (2, 183), "arm": (1, 40), "mips": (1, 8)}
MINIMAL = b'-- Titanium Abertis\nlog.set({ stdout = false, debug = false, syslog = "astra", })\n'


def architecture():
    machine = platform.machine().lower()
    if sys.byteorder == "little":
        if machine in ("aarch64", "arm64"):
            return "arm64" if sys.maxsize > 2**32 else "arm"
        if machine.startswith("arm"):
            return "arm"
        if machine.startswith("mips") and sys.maxsize < 2**32:
            return "mips"
    raise RuntimeError("Unsupported receiver ABI: " + machine)


def check_elf(path, arch):
    with path.open("rb") as f:
        h = f.read(20)
    if (len(h) != 20 or h[:4] != b"\x7fELF" or h[5] != 1
            or (h[4], int.from_bytes(h[18:20], "little")) != ELF[arch]):
        raise RuntimeError("Incompatible ELF for %s: %s" % (arch, path))


def run(args, cwd=None):
    result = subprocess.run(args, cwd=cwd, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            timeout=90, env=dict(os.environ, DEBIAN_FRONTEND="noninteractive"))
    if result.returncode:
        raise RuntimeError("%s: %s" % (" ".join(args), result.stdout.decode(errors="replace")[-250:]))


def manager():
    for tool in ("opkg", "apt-get"):
        if shutil.which(tool):
            return tool
    raise RuntimeError("No opkg or apt-get on this image")


def feed_binaries(tmp):
    # Stage the image's own package: a normal install can replace the user's
    # config, start port 9999 and register an unwanted second boot service.
    tool = manager()
    stage = tmp / "stage"
    stage.mkdir()
    try:
        run([tool, "download", "astra-sm"], tmp)
    except RuntimeError:
        run([tool, "update"])
        run([tool, "download", "astra-sm"], tmp)
    ext = ".ipk" if tool == "opkg" else ".deb"
    packages = list(tmp.glob("astra-sm*" + ext))
    if len(packages) != 1:
        raise RuntimeError("Missing or ambiguous astra-sm package")
    if tool == "opkg":
        run([tool, "--offline-root", str(stage), "--nodeps", "install", str(packages[0])])
    else:
        run(["dpkg-deb", "-x", str(packages[0]), str(stage)])
    return stage


def missing_libs(path):
    # Inspect only trusted package assets, never execute a pre-existing file.
    env = dict(os.environ, LD_TRACE_LOADED_OBJECTS="1", LC_ALL="C")
    env.pop("LD_LIBRARY_PATH", None)
    result = subprocess.run([str(path)], env=env, timeout=5, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    text = result.stdout.decode(errors="replace")
    if result.returncode or "=>" not in text:
        raise RuntimeError("Cannot inspect %s: %s" % (path.name, text[:160]))
    return set(re.findall(r"(\S+) => not found", text))


def dependencies(path):
    missing = missing_libs(path)
    known = {"libaio.so.1": "libaio1", "libdvbcsa.so.1": "libdvbcsa1"}
    if missing and missing <= known.keys():
        tool = manager()
        run([tool, "update"])
        run([tool, "install"] + (["-y"] if tool == "apt-get" else []) +
            sorted(known[lib] for lib in missing))
        missing = missing_libs(path)
    return missing


def prepare(tmp, names, arch):
    private = BUNDLE / "lib/titaniumabertis"
    sources = {INIT: DATA / "arm64/astra-sm",
               HELPER: private / "scripts/abertis" if arch == "arm64" else DATA / arch / "abertis"}
    if arch == "arm64":
        sources.update({ASTRA: private / "astra", DECAP: DATA / "arm64/t2mi_decap"})
    stage = None
    for name in names:
        dest = tmp / Path(name).name
        if name == CONF:
            dest.write_bytes(MINIMAL)
            continue
        if name == INIT:
            shutil.copyfile(sources[name], dest)
            continue
        options = [sources[name]] if name in sources else []
        if arch == "arm64" and name in (ASTRA, DECAP):
            options.append(DATA / "arm64" / (dest.name + ".openssl3"))
        if name in (ASTRA, DECAP):
            options.append(None)
        for source in options:
            if source is None:
                stage = stage or feed_binaries(tmp)
                source = stage / name
            check_elf(source, arch)
            shutil.copyfile(source, dest)
            dest.chmod(0o755)
            missing = dependencies(dest)
            if not missing:
                break
        else:
            raise RuntimeError("%s needs %s" % (name, ", ".join(sorted(missing))))


def publish(source, target, mode):
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=str(target.parent), delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(source.read_bytes())
            f.close()
            temp.chmod(mode)
            os.link(temp, target)  # atomic, fails if another installer won
        finally:
            temp.unlink()


def install():
    if astracore.scan_active():
        return []
    names = []
    for name in FILES:
        path = ROOT / name
        if not os.path.lexists(path):
            names.append(name)
        elif not path.is_file() or not os.access(path, os.R_OK if name == CONF else os.X_OK):
            raise RuntimeError("Unusable existing file: " + str(path))
    if not names:
        return []
    arch = architecture()
    for name in (ASTRA, DECAP, HELPER):
        if name not in names:
            with (ROOT / name).open("rb") as existing:
                if existing.read(2) != b"#!":
                    check_elf(ROOT / name, arch)
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        prepare(tmp, names, arch)
        if astracore.scan_active():
            return []
        for name in names:
            publish(tmp / Path(name).name, ROOT / name, 0o644 if name == CONF else 0o755)
    return names


def locked_install():
    import fcntl
    if astracore.scan_active():
        return []
    fd = os.open("/tmp/titaniumabertis.astra-install.lock",
                 os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return []
        return install()


def on_open(screen):
    from enigma import eTimer
    from Screens.MessageBox import MessageBox
    worker = Worker(locked_install)
    timer = eTimer()

    def done():
        if worker.status in ("idle", "running"):
            return
        timer.stop()
        if worker.error:
            message = "Astra-SM: " + worker.error
        elif worker.result:
            message = "Astra-SM installed: " + ", ".join(worker.result)
        else:
            return
        try:
            with open(config.LOG, "a", encoding="utf-8") as log:
                log.write(message + "\n")
        except OSError:
            print(message)
        if screen.execing:
            screen.session.open(MessageBox, message,
                                MessageBox.TYPE_ERROR if worker.error else MessageBox.TYPE_INFO,
                                timeout=8)

    timer.callback.append(done)
    screen.onClose.append(timer.stop)
    worker.start()
    timer.start(300, False)
