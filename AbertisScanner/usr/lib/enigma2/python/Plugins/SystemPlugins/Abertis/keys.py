# -*- coding: utf-8 -*-
"""OSCam key/A-rule provisioning for Abertis feeds.

Only missing lines are appended, the active config is backed up once and the
plugin never restarts OSCam unless a rule or key actually changed.
"""

import os
import re
import subprocess
from dataclasses import dataclass

from . import manifest

KEY_RE = re.compile(
    r"F\s+([0-9A-Fa-f]+)\s+\S+\s+([0-9A-Fa-f]{16})\s*;.*ABERTIS\s+(\d+)",
    re.I)
READER_RE = re.compile(r"^\s*\[reader\]\s*$", re.I)
PROTOCOL_RE = re.compile(r"^\s*protocol\s*=\s*(\S+)", re.I)
DEVICE_RE = re.compile(r"^\s*device\s*=\s*(\S+)", re.I)


@dataclass(frozen=True)
class OscamInfo:
    pid: int
    config_dir: str
    init_script: str | None


def parse_keys(text):
    out = {}
    for line in text.splitlines():
        match = KEY_RE.search(line.replace("\ufeff", ""))
        if match:
            out[int(match.group(3))] = match.group(2).upper()
    return out


_KEY_ID_RE = re.compile(
    r"^\s*F\s+([0-9A-Fa-f]{4})([0-9A-Fa-f]{4})\s+\S+\s+([0-9A-Fa-f]{16})\b", re.I)


def parse_keys_by_sid(text, carrier_pids=None):
    """For known carriers reject unrelated SID collisions, preferring exact PIDs."""
    out = {}
    exact = set()
    for line in text.splitlines():
        match = _KEY_ID_RE.search(line.replace("\ufeff", ""))
        if not match:
            continue
        sid, pid = int(match[1], 16), int(match[2], 16)
        expected = (carrier_pids or {}).get(sid)
        if expected:
            if pid in expected:
                exact.add(sid)
            elif sid in exact or pid not in (0, 0x1FFF, 0xFFFF):
                continue
        out[sid] = match[3].upper()
    return out


SOFTCAM_DIRS = (
    "/etc/tuxbox/config",
    "/etc/tuxbox/config/oscam-emu",
    "/var/keys",
    "/usr/keys",
)


def read_softcam_keys(config_dir=None):
    """Best-effort {carrier_sid: CW} from every known SoftCam.Key path.

    The DreamOS plugin scans the same locations; merging them (first
    hit wins) means the private astra still finds a CW when OSCam is not
    installed and the key only lives in /var/keys or oscam-emu.
    """
    from .tpdata import load_fallback_feeds
    # RRT on Astra 4A is a direct T2-MI input, outside the fallback table.
    carrier_pids = {800: {4096}}
    for pid, item in load_fallback_feeds().items():
        if item.get("sid") is not None:
            carrier_pids.setdefault(int(item["sid"]), set()).add(pid)
    dirs = []
    info = active_oscam()
    if info is not None:
        dirs.append(info.config_dir)
    if config_dir:
        dirs.append(config_dir)
    dirs.extend(SOFTCAM_DIRS)
    merged = {}
    for directory in dirs:
        try:
            server_path = os.path.join(directory, "oscam.server")
            with open(server_path, "r", encoding="utf-8", errors="replace") as f:
                server_text = f.read()
        except Exception:
            server_text = ""
        path = _key_file(directory, server_text)
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                text = f.read()
        except Exception:
            continue
        for sid, cw in parse_keys_by_sid(text, carrier_pids).items():
            merged.setdefault(sid, cw)
    return merged


def active_oscam(ps_output=None):
    if ps_output is None:
        try:
            ps_output = subprocess.check_output(["ps", "-ef"]).decode(
                "utf-8", "replace")
        except Exception:
            return None
    for line in ps_output.splitlines():
        if "oscam" not in line.lower():
            continue
        tokens = line.split()
        pid = None
        for token in tokens:
            if token.isdigit():
                pid = int(token)
                break
        if pid is None:
            continue
        for i, token in enumerate(tokens):
            if token == "--config-dir" and i + 1 < len(tokens):
                return OscamInfo(pid, tokens[i + 1], "/etc/init.d/softcam")
            if token.startswith("--config-dir="):
                return OscamInfo(pid, token.split("=", 1)[1],
                                 "/etc/init.d/softcam")
            if token == "-c" and i + 1 < len(tokens):
                return OscamInfo(pid, tokens[i + 1], "/etc/init.d/softcam")
        return OscamInfo(pid, "/etc/tuxbox/config", "/etc/init.d/softcam")
    return None


def _key_file(config_dir, server_text):
    """Resolve the emu key file from oscam.server, with safe fallbacks."""
    device = None
    in_reader = False
    protocol = None
    for line in server_text.splitlines():
        if READER_RE.match(line):
            if in_reader and protocol == "emu" and device and os.path.exists(device):
                return device
            in_reader = True
            protocol = None
            device = None
            continue
        if not in_reader:
            continue
        match = PROTOCOL_RE.match(line)
        if match:
            protocol = match.group(1).lower()
        match = DEVICE_RE.match(line)
        if match:
            device = match.group(1)
    if in_reader and protocol == "emu" and device and os.path.exists(device):
        return device
    candidates = [os.path.join(config_dir, "SoftCam.Key"),
                  "/etc/tuxbox/config/SoftCam.Key"]
    for candidate in candidates:
        if os.path.exists(candidate):
            return candidate
    return candidates[0]


def _ensure_missing(path, lines, manifest_path):
    try:
        with open(path, "rb") as f:
            original = f.read()
    except Exception:
        original = b""
    text = original.decode("utf-8", "replace")
    have = set()
    for line in text.splitlines():
        normalized = " ".join(line.split("#")[0].split())
        if normalized:
            have.add(normalized.upper())
    missing = []
    for line in lines:
        normalized = " ".join(line.split("#")[0].split())
        if normalized and normalized.upper() not in have:
            missing.append(line)
            have.add(normalized.upper())
    if not missing:
        return False, "already present", path
    backup = manifest.backup_once(path)
    manifest.record(manifest_path, path, backup)
    out = original
    if out and not out.endswith(b"\n"):
        out += b"\n"
    if missing:
        out += ("\n".join(missing) + "\n").encode("utf-8")
    manifest.atomic_write(path, out)
    return True, "added %d line(s)" % len(missing), path


def ensure_a_rules(config_dir, feeds, manifest_path):
    rules = []
    for feed in feeds:
        rules.append(
            "A: ::%04X:%04X 2600:000000:1FFF # Abertis PID %d F5" % (
                feed.sid, feed.data_pid, feed.pid))
    path = os.path.join(config_dir, "oscam.dvbapi")
    changed, msg, _ = _ensure_missing(path, rules, manifest_path)
    return changed, "%s: %s" % (path, msg)


DVBAPI_IGNORE_MARKER = "# Abertis Scanner"


def _split_dvbapi(text):
    """Drop the Abertis A rules and previous ignore block."""
    kept = []
    previous = None
    for line in text.replace("\ufeff", "").splitlines():
        lower = line.lower()
        if lower.startswith("# ") and lower.endswith(" abertis: outer carriers are descrambled by the private astra;"):
            previous = line.split(":", 1)[0]
            continue
        if previous and (line.startswith(previous + ": OSCam must ignore them")
                         or (line.startswith("I: 2600:000000:") and line.endswith(" " + previous))):
            continue
        if "# abertis pid" in lower:
            continue
        if DVBAPI_IGNORE_MARKER.lower() in lower:
            continue
        kept.append(line)
    return kept


def ensure_oscam_excludes(config_dir, sids, manifest_path):
    """Make OSCam ignore the Abertis outer carriers (first match wins).

    The private astra descrambles those carriers with its embedded BISS
    emulator before running the Abertis pipe.  If OSCam answered the CA
    PMT for the same service, enigma2's streamserver would hand astra an
    already-clear stream and astra would scramble it a second time (live:
    every Abertis channel black with OSCam running).

    ``I:`` lines only win when they precede the generic ``P: 2600`` rule,
    so the managed block is always kept at the very top of the file.
    """
    wanted = set()
    for sid in sids:
        try:
            value = int(sid)
        except Exception:
            continue
        if 0 < value <= 0xFFFF:
            wanted.add(value)
    wanted = sorted(wanted)
    path = os.path.join(config_dir, "oscam.dvbapi")
    try:
        with open(path, "rb") as f:
            original = f.read()
    except Exception:
        original = b""
    text = original.decode("utf-8", "replace")
    lines = _split_dvbapi(text)
    header = [
        "# Abertis Scanner: outer carriers are descrambled by the private astra;",
        "# Abertis Scanner: OSCam must ignore them (this block must stay first).",
    ]
    block = ["I: 2600:000000:%04X %s" % (sid, DVBAPI_IGNORE_MARKER)
             for sid in wanted]
    new_text = "\n".join(header + block + lines).rstrip("\n") + "\n"
    if new_text == text:
        return False, "%s: already present" % path, path
    backup = manifest.backup_once(path)
    if manifest_path:
        manifest.record(manifest_path, path, backup)
    manifest.atomic_write(path, new_text.encode("utf-8"))
    return (True, "%s: %d Abertis SID(s) ignored by OSCam" % (
        path, len(wanted)), path)


def sync_oscam_excludes(sids, manifest_path=None):
    """Apply the ignore block to the active config and restart if changed."""
    info = active_oscam()
    dirs = []
    if info is not None:
        dirs.append(info.config_dir)
    else:
        for candidate in ("/etc/tuxbox/config/oscam-emu",
                          "/etc/tuxbox/config"):
            if os.path.isdir(candidate):
                dirs.append(candidate)
                break
    changed = False
    messages = []
    for directory in dirs:
        try:
            did, msg, _path = ensure_oscam_excludes(
                directory, sids, manifest_path)
            changed = changed or did
            messages.append(msg)
        except Exception as exc:
            messages.append("%s: %s" % (directory, exc))
    if changed and info is not None:
        restart_oscam(info)
        messages.append("oscam restarted")
    return changed, "; ".join(messages)


def ensure_keys(config_dir, feeds, manifest_path):
    server_path = os.path.join(config_dir, "oscam.server")
    try:
        with open(server_path, "r", encoding="utf-8", errors="replace") as f:
            server_text = f.read()
    except Exception:
        server_text = ""
    key_path = _key_file(config_dir, server_text)
    lines = []
    for feed in feeds:
        if not feed.key:
            continue
        lines.append(
            "F %04X1FFF 00000000 %s ;ABERTIS %d (30.0W)" % (
                feed.sid, feed.key, feed.pid))
    changed, msg, _ = _ensure_missing(key_path, lines, manifest_path)
    pids = ", ".join(str(feed.pid) for feed in feeds if feed.key)
    return changed, "%s: %s (%s)" % (key_path, msg, pids)


def restart_oscam(info):
    script = (info.init_script if info else None) or "/etc/init.d/softcam"
    if not os.path.exists(script):
        return False
    try:
        return subprocess.call([script, "restart"]) == 0
    except Exception:
        return False
