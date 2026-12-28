"""Provision missing system Astra files without running package service hooks."""
import io
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

from . import astracore, config
from .worker import Worker

ROOT = Path("/")
BUNDLE = Path("/usr")
DATA = BUNDLE / "share/abertisscanner/astra-sm"
ASTRA, DECAP, HELPER = "usr/bin/astra", "usr/bin/t2mi_decap", "etc/astra/scripts/abertis"
INIT, CONF = "etc/init.d/astra-sm", "etc/astra/astra.conf"
FILES = (ASTRA, DECAP, HELPER, INIT, CONF)
ELF = {"arm64": (2, 183), "arm": (1, 40), "mips": (1, 8)}
MINIMAL = b'-- Abertis Scanner\nlog.set({ stdout = false, debug = false, syslog = "astra", })\n'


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


def _ar_members(data):
    """Yield (name, body) from a Debian ar archive without external tools."""
    if not data.startswith(b"!<arch>\n"):
        raise RuntimeError("astra-sm package is not an ar archive")
    pos = 8
    while pos + 60 <= len(data):
        header = data[pos:pos + 60]
        name = header[:16].decode("ascii", "replace").strip().rstrip("/")
        size = int(header[48:58].decode("ascii", "replace").strip() or 0)
        body = data[pos + 60:pos + 60 + size]
        yield name, body
        pos += 60 + size + (size & 1)


def _zstd_decompress(body):
    try:
        from compression import zstd
        return zstd.decompress(body)
    except ImportError:
        pass
    for tool in ("zstd", "unzstd"):
        exe = shutil.which(tool)
        if not exe:
            continue
        result = subprocess.run([exe, "-d", "-c"], input=body,
                                stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, timeout=30)
        if result.returncode == 0:
            return result.stdout
    raise RuntimeError("Cannot decompress data.tar.zst; install zstd")


def extract_ipk(package, stage):
    """Unpack an IPK's data.tar.* into stage, bypassing opkg arch checks."""
    stage = Path(stage)
    for name, body in _ar_members(Path(package).read_bytes()):
        if not name.startswith("data.tar"):
            continue
        if name.endswith(".gz"):
            mode = "r:gz"
        elif name.endswith(".xz"):
            mode = "r:xz"
        elif name.endswith(".bz2"):
            mode = "r:bz2"
        elif name.endswith(".zst"):
            mode = "r:"
            body = _zstd_decompress(body)
        elif name.endswith(".tar"):
            mode = "r:"
        else:
            continue
        with tarfile.open(fileobj=io.BytesIO(body), mode=mode) as tar:
            try:
                tar.extractall(stage, filter="data")
            except TypeError:
                tar.extractall(stage)
        return
    raise RuntimeError("astra-sm package has no data.tar")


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
        # opkg --offline-root refuses packages whose arch is not listed in
        # the empty root, which broke every 32-bit receiver. Unpack the ar
        # archive ourselves; the image feed already matched the arch.
        extract_ipk(packages[0], stage)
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


ARM_RUNTIME = "lib/abertisscanner/arm"
ARM_RUNTIME_FILES = ("astra", "t2mi_decap", "abertis",
                     "libcrypto.so.1.1", "libdvbcsa.so.1", "libaio.so.1")


def _arm_bundle_ready():
    return all((BUNDLE / ARM_RUNTIME / name).is_file()
               for name in ARM_RUNTIME_FILES)


def prepare(tmp, names, arch, stage_cache=None):
    stage_cache = {} if stage_cache is None else stage_cache
    private = BUNDLE / "lib/abertisscanner"
    sources = {INIT: DATA / "arm64/astra-sm",
               HELPER: private / "scripts/abertis" if arch == "arm64" else DATA / arch / "abertis"}
    if arch == "arm64":
        sources.update({ASTRA: private / "astra", DECAP: DATA / "arm64/t2mi_decap"})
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
        missing = set()
        for source in options:
            if source is None:
                if "stage" not in stage_cache:
                    stage_cache["stage"] = feed_binaries(tmp)
                source = stage_cache["stage"] / name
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


class InstallResult(list):
    """Installed file names, with non-fatal per-file warnings attached."""

    def __init__(self, installed=(), warnings=()):
        super().__init__(installed)
        self.warnings = list(warnings)


def install():
    if astracore.scan_active():
        return InstallResult()
    names = []
    unusable = []
    for name in FILES:
        path = ROOT / name
        if not os.path.lexists(path):
            names.append(name)
        elif not path.is_file() or not os.access(path, os.R_OK if name == CONF else os.X_OK):
            unusable.append(path)
    if not names and not unusable:
        return InstallResult()
    arch = architecture()
    if arch == "arm" and _arm_bundle_ready():
        # 32-bit ARM ships a complete private runtime (BISS/T2-MI) in the
        # plugin itself.  The image astra-sm package is an old build without
        # BISS decryption, so skip provisioning it instead of pulling it.
        # Do not inspect image astra-sm files: an old non-executable helper
        # in /etc/astra must not raise a popup on every plugin open.
        return InstallResult()
    if unusable:
        raise RuntimeError("Unusable existing file: " + str(unusable[0]))
    for name in (ASTRA, DECAP, HELPER):
        if name not in names:
            with (ROOT / name).open("rb") as existing:
                if existing.read(2) != b"#!":
                    check_elf(ROOT / name, arch)
    installed, warnings = [], []
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        cache = {}
        for name in names:
            try:
                prepare(tmp, [name], arch, cache)
                if astracore.scan_active():
                    return InstallResult(installed, warnings)
                publish(tmp / Path(name).name, ROOT / name,
                        0o644 if name == CONF else 0o755)
                installed.append(name)
            except Exception as exc:
                warnings.append("%s: %s" % (name, exc))
                try:
                    with open("/tmp/abertisscanner.log", "a", encoding="utf-8") as log:
                        log.write("Astra-SM %s failed: %s\n" % (name, exc))
                except OSError:
                    pass
    return InstallResult(installed, warnings)


def locked_install():
    import fcntl
    if astracore.scan_active():
        return []
    fd = os.open("/tmp/abertisscanner.astra-install.lock",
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
        try:
            if worker.status in ("idle", "running"):
                return
            timer.stop()
            result = worker.result or InstallResult()
            installed = list(result)
            warnings = list(getattr(result, "warnings", []))
            if worker.error:
                message = ("Astra-SM: %s\nInstall manually: opkg install astra-sm"
                           % worker.error)
            elif warnings:
                message = ("Astra-SM partial: %s\nIf TV channels are missing, "
                           "install astra-sm manually: opkg install astra-sm"
                           % "; ".join(warnings))
            elif installed:
                message = "Astra-SM installed: " + ", ".join(installed)
            else:
                return
            try:
                with open(config.LOG, "a", encoding="utf-8") as log:
                    log.write(message.replace("\n", " ") + "\n")
            except OSError:
                print(message)
            if getattr(screen, "execing", True):
                screen.session.open(
                    MessageBox, message,
                    MessageBox.TYPE_ERROR if (worker.error or warnings) else MessageBox.TYPE_INFO,
                    timeout=20 if (worker.error or warnings) else 8)
        except Exception as exc:
            print("[Abertis] Astra-SM message failed:", exc)

    timer.callback.append(done)
    screen.onClose.append(timer.stop)
    worker.start()
    timer.start(300, False)
