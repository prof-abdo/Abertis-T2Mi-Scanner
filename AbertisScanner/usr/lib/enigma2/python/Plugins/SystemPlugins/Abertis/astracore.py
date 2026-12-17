# -*- coding: utf-8 -*-
"""Private astra-sm instance for the Abertis Scanner port (port 9997).

OpenATV has no native c:15 decapsulation, so playback/extraction goes
through this private astra (BISS clear chain + T2-MI decap), exactly like
the proven 9 Dec engine.  The image astra on 9999 is never a write target.
"""

import os
import re
import signal
import socket
import subprocess
import threading
import time

from . import config, manifest

_CONF_SID_RE = re.compile(r"8001/1:0:1:([0-9A-Fa-f]+):")
_PRESERVE_START_RE = re.compile(
    r'^make_channel\(\{\s*name = "Abertis PID (\d+)[^"]*",'
    r'|^f(\d+)(?:_[A-Za-z0-9]+)*_?plp\d+ = make_t2mi_decap\(\{\s*'
    r'name = "[^"]+",\s*input = "http://localhost:8001/',
    re.M)
_ROUTE_NAME_RE = re.compile(r"/abertis/([A-Za-z0-9_]+)")
_LEGACY_ROUTE_RE = re.compile(r"pid\d+(?:plp\d+)?")
_LOCAL_FEED_RE = re.compile(r'http://localhost:8001/([^"#\s]+)')

HEADER = """-- Abertis Scanner - private astra instance on port %d
log.set({ stdout = false, debug = false, syslog = "astra-abertisscanner", })

"""


def _route_int(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip():
        try:
            return int(value.strip(), 10)
        except ValueError:
            return None
    return None


def feed_route_token(feed):
    """Stable token identifying the feed's transponder, or '' for tests."""
    route_id = getattr(feed, "route_id", None)
    if isinstance(route_id, str) and route_id.strip():
        return route_id.strip()
    tp = getattr(feed, "tp", None)
    if tp is None:
        return ""
    orb = _route_int(getattr(tp, "orb", None))
    freq = _route_int(getattr(tp, "freq_khz", None))
    pol = getattr(tp, "pol", None)
    if orb is None or freq is None or not isinstance(pol, str) or not pol.strip():
        return ""
    token = "t%d%s_%d_%s" % (
        abs(orb), "w" if orb < 0 else "e", freq, pol.strip().upper())
    is_id = _route_int(getattr(tp, "is_id", None))
    if is_id is not None and is_id > 0:
        token += "_i%d" % is_id
    return token


def feed_route_base(feed):
    pid = _route_int(getattr(feed, "pid", None))
    if pid is None:
        pid = 0
    token = feed_route_token(feed)
    if token:
        return "pid%d_%s" % (pid, token)
    return "pid%d" % pid


def feed_route_path(feed):
    path = feed_route_base(feed)
    if getattr(feed, "t2mi", False) is True:
        plp = _route_int(getattr(feed, "plp", None))
        path += "plp%d" % (0 if plp is None else plp)
    return path


def feed_blocks(feed, port=config.ASTRA_PORT, tool=config.ABERTIS_TOOL,
                biss=None, source_url=None):
    blocks = []
    pid = feed.pid
    token = feed_route_token(feed)
    route_base = feed_route_base(feed)
    route_path = feed_route_path(feed)
    pipe_name = ("Abertis PID %d" % pid if not token
                 else "Abertis PID %d %s" % (pid, token))
    if not feed.t2mi:
        # Proven live chain (1.0.28): BISS-decrypt the streamserver
        # input first, then let the Abertis decapsulator extract the
        # inner T2-MI services.  This is what yields the real SDT names
        # (e.g. Canal Extremadura TV); parsing the plain carrier or
        # applying BISS after the pipe only returns carrier placeholders.
        use_biss = feed.use_biss if biss is None else biss
        if use_biss is None:
            use_biss = bool(feed.key)
        use_biss = bool(use_biss) and bool(feed.key)
        source = source_url or ("http://localhost:8001/%s" % feed.ref)
        if use_biss:
            source += "#biss=%s" % feed.key
        blocks.append(
            'make_channel({\n'
            '  name = "%s",\n'
            '  input = {\n'
            '    "%s",\n'
            '  },\n'
            '  transform = {{\n'
            '    format = "pipe",\n'
            '    command = "%s %d",\n'
            '  }},\n'
            '  output = {\n'
            '    "http://0.0.0.0:%d/abertis/%s",\n'
            '  },\n'
            '})\n' % (pipe_name, source, tool, pid, port, route_base))
    if feed.t2mi:
        raw_output = "http://0.0.0.0:%d/abertis/%s" % (port, route_base)
        t2mi_source = source_url or ("http://localhost:8001/%s" % feed.ref)
        if feed.key and (biss is None or biss):
            t2mi_source += "#biss=%s" % feed.key
        if (feed.direct_t2mi or (
                getattr(feed, "tp", None) is not None
                and getattr(feed.tp, "kind", None) == "t2mi")):
            # Standard DVB-S2 T2-MI carriers (Dasto/Vidi 16E, Cyprus 39E,
            # RRT 4.8E, ...) already carry T2-MI on the data PID. Feed the
            # streamserver TS directly to make_t2mi_decap.
            raw_output = t2mi_source
        else:
            # Abertis-encapsulated T2-MI carriers (e.g. 12583 V RGE2 UHD)
            # need the abertis pipe first: it strips the outer TS headers
            # and recovers the inner TS that make_t2mi_decap then reads.
            blocks.append(
                'make_channel({\n'
                '  name = "%s",\n'
                '  input = {\n'
                '    "%s",\n'
                '  },\n'
                '  transform = {{\n'
                '    format = "pipe",\n'
                '    command = "%s %d",\n'
                '  }},\n'
                '  output = {\n'
                '    "%s",\n'
                '  },\n'
                '})\n' % (pipe_name, t2mi_source, tool, pid, raw_output))
        plp = feed.plp if feed.plp is not None else 0
        pnr = feed.pnr if feed.pnr is not None else 0
        tpid = feed.t2mi_pid if feed.t2mi_pid is not None else 4096
        if token:
            var = "f%d_%s_plp%d" % (pid, token, plp)
            chan_name = "%d_%s_plp%d" % (pid, token, plp)
            decap_name = "Abertis PID %d T2-MI %s" % (pid, token)
        else:
            var = "f%dplp%d" % (pid, plp)
            chan_name = "%dplp%d" % (pid, plp)
            decap_name = "Abertis PID %d T2-MI" % pid
        blocks.append(
            '%s = make_t2mi_decap({\n'
            '  name = "%s",\n'
            '  input = "%s",\n'
            '  plp = %d,\n'
            '  pnr = %d,\n'
            '  pid = %d,\n'
            '})\n'
            '\n'
            'make_channel({\n'
            '  name = "%s",\n'
            '  input = { "t2mi://%s" },\n'
            '  output = { "http://0.0.0.0:%d/abertis/%s" },\n'
            '})\n' % (var, decap_name, raw_output, plp, pnr, tpid,
                      chan_name, var, port, route_path))
    return "\n".join(blocks)


def raw_input_block(ref, port=config.ASTRA_PORT, name="batchmux"):
    """One streamserver input per TP, shared by all feeds of the batch."""
    return (
        'make_channel({\n'
        '  name = "%s",\n'
        '  input = {\n'
        '    "http://localhost:8001/%s",\n'
        '  },\n'
        '  output = {\n'
        '    "http://0.0.0.0:%d/abertis/%s",\n'
        '  },\n'
        '})\n' % (name, ref, port, name))


def write_conf_text(path, text, manifest_path=None):
    content = text.encode("utf-8")
    if path == config.SCAN_CONF:
        manifest.atomic_write(path, content, mode=0o600)
        return
    try:
        with open(path, "rb") as f:
            if f.read() == content:
                return
    except Exception:
        pass
    backup = manifest.backup_once(path)
    if manifest_path:
        manifest.record(manifest_path, path, backup)
    manifest.atomic_write(path, content)


def build_conf(feeds, port=config.ASTRA_PORT, tool=config.ABERTIS_TOOL,
               biss=None):
    out = [HEADER % port]
    for feed in feeds:
        out.append(feed_blocks(feed, port=port, tool=tool, biss=biss))
    return "\n".join(out)


def write_conf(path, feeds, port=config.ASTRA_PORT, manifest_path=None,
               biss=None):
    """Replace each updated PID's entire chain, keeping other TPs playable."""
    feeds = list(feeds)
    text = build_conf(feeds, port=port, biss=biss)
    try:
        with open(path, encoding="utf-8") as f:
            previous = f.read()
    except FileNotFoundError:
        previous = ""
    if previous.startswith(HEADER % port):
        new_routes = set(_ROUTE_NAME_RE.findall(text))
        new_keys = set()
        for feed in feeds:
            try:
                new_keys.add((str(feed.ref), int(feed.pid)))
            except Exception:
                pass
        # Direct PLPs start with a decap reading Enigma2 on 8001. Nested
        # PLPs read the private relay and belong to the preceding channel.
        starts = list(_PRESERVE_START_RE.finditer(previous))
        for index, match in enumerate(starts):
            old_pid = int(match.group(1) or match.group(2))
            end = starts[index + 1].start() if index + 1 < len(starts) else len(previous)
            block = previous[match.start():end]
            old_routes = set(_ROUTE_NAME_RE.findall(block))
            if old_routes & new_routes:
                continue
            # Upgrade from PID-only routes: replace the legacy block for the
            # same feed (matching outer ref + PID) but keep a legacy block
            # belonging to another transponder that shared the PID.
            legacy_routes = bool(old_routes) and all(
                _LEGACY_ROUTE_RE.fullmatch(route) for route in old_routes)
            if legacy_routes:
                refs = set(_LOCAL_FEED_RE.findall(block))
                if any((ref, old_pid) in new_keys for ref in refs):
                    continue
            text += "\n" + block.rstrip() + "\n"
    write_conf_text(path, text, manifest_path)


def init_script(bin_path, conf_path, pidfile, log):
    lib_path = os.path.dirname(bin_path)
    return """#!/bin/sh
### BEGIN INIT INFO
# Provides:          astra-abertisscanner
# Required-Start:    $network $local_fs
# Required-Stop:     $network $local_fs
# Default-Start:     3
# Default-Stop:      0 1 6
### END INIT INFO

DAEMON=%(bin)s
CONF=%(conf)s
PIDFILE=%(pid)s
LOGFILE=%(log)s
export LD_LIBRARY_PATH=%(lib)s:$LD_LIBRARY_PATH

usage() {
    echo "Usage: $0 {start|stop|restart|status}"
    exit 2
}

is_running() {
    [ -f "$PIDFILE" ] || return 1
    kill -0 "$(cat "$PIDFILE")" 2>/dev/null
}

case "$1" in
    start)
        if is_running; then
            echo "astra-abertisscanner already running"
            exit 0
        fi
        ulimit -n 65536
        [ -f "$CONF" ] || { echo "astra-abertisscanner config missing"; exit 0; }
        rm -f "$PIDFILE"
        nohup "$DAEMON" --pid "$PIDFILE" --log "$LOGFILE" "$CONF" >/dev/null 2>&1 &
        sleep 1
        if is_running; then
            echo "astra-abertisscanner started"
            exit 0
        fi
        echo "astra-abertisscanner failed to start"
        exit 1
        ;;
    stop)
        if is_running; then
            kill "$(cat "$PIDFILE")" 2>/dev/null
        fi
        rm -f "$PIDFILE"
        echo "astra-abertisscanner stopped"
        ;;
    restart)
        "$0" stop
        sleep 1
        "$0" start
        ;;
    status)
        if is_running; then
            echo "astra-abertisscanner running (pid $(cat "$PIDFILE"))"
            exit 0
        fi
        echo "astra-abertisscanner stopped"
        exit 3
        ;;
    *)
        usage
        ;;
esac
exit 0
""" % {"bin": bin_path, "conf": conf_path, "pid": pidfile, "log": log,
       "lib": lib_path}


def running(pidfile):
    try:
        with open(pidfile, "r") as f:
            pid = int(f.read().strip())
        os.kill(pid, 0)
        return True
    except Exception:
        return False


def start(bin_path, conf_path, pidfile, log):
    if running(pidfile):
        return 0
    try:
        env = dict(os.environ)
        # The 32-bit ARM runtime keeps its private OpenSSL/libdvbcsa/libaio
        # next to the astra binary; the arm64 OpenSSL3 fallback keeps its
        # libcrypto.so.3 in /usr/lib/abertisscanner.
        lib_paths = [os.path.dirname(bin_path)]
        private = "/usr/lib/abertisscanner"
        if bin_path.startswith("/usr/bin/") and os.path.isdir(private):
            lib_paths.append(private)
        old_libs = env.get("LD_LIBRARY_PATH", "")
        if old_libs:
            lib_paths.append(old_libs)
        env["LD_LIBRARY_PATH"] = ":".join(lib_paths)
        subprocess.Popen(
            [bin_path, "--pid", pidfile, "--log", log, conf_path],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            close_fds=True, env=env)
        return 0
    except Exception:
        return 1


def _pids_matching(fragment):
    pids = []
    if not fragment:
        return pids
    try:
        names = os.listdir("/proc")
    except Exception:
        return pids
    for name in names:
        if not name.isdigit():
            continue
        try:
            with open("/proc/%s/cmdline" % name, "rb") as f:
                cmdline = f.read().replace(b"\x00", b" ").decode("utf-8", "replace")
            if fragment in cmdline:
                pids.append(int(name))
        except Exception:
            continue
    return pids


def _pids_for_conf(conf_path):
    return _pids_matching(conf_path)


def wait_ready(port, timeout=6.0):
    """Wait until the private astra HTTP server accepts connections."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            with socket.create_connection(("127.0.0.1", port), 0.5):
                return True
        except OSError:
            time.sleep(0.2)
    return False


def conf_sids(conf_path=None):
    """Outer streamserver service IDs referenced by a private astra config."""
    if conf_path is None:
        conf_path = config.ASTRA_CONF
    try:
        with open(conf_path, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
    except Exception:
        return []
    sids = set()
    for value in _CONF_SID_RE.findall(text):
        try:
            sid = int(value, 16)
        except ValueError:
            continue
        if 0 < sid <= 0xFFFF:
            sids.add(sid)
    return sorted(sids)


def touch_scan_lock():
    """Mark a scan/extraction in progress so the watchdog stays away."""
    try:
        with open(config.SCAN_LOCK, "w", encoding="utf-8") as f:
            f.write("%d\n" % os.getpid())
    except Exception:
        pass


def clear_scan_lock():
    try:
        os.remove(config.SCAN_LOCK)
    except Exception:
        pass


def scan_active(max_age=1800.0):
    try:
        age = time.time() - os.path.getmtime(config.SCAN_LOCK)
    except Exception:
        return False
    return age < max_age


_WATCHDOG = None
_WATCHDOG_LOCK = threading.Lock()


def start_watchdog(interval=30.0):
    """Keep the private playback astra alive (never during a scan)."""
    global _WATCHDOG
    with _WATCHDOG_LOCK:
        if _WATCHDOG is not None and _WATCHDOG.is_alive():
            return _WATCHDOG
        thread = threading.Thread(
            target=_watchdog_loop, args=(interval,),
            name="AbertisScannerWatchdog", daemon=True)
        _WATCHDOG = thread
        thread.start()
        return thread


def _watchdog_loop(interval):
    from . import keys

    tick = 0
    while True:
        time.sleep(interval)
        tick += 1
        try:
            if scan_active():
                continue
            if not os.path.exists(config.ASTRA_CONF):
                continue
            if (not running(config.ASTRA_PID)
                    and not wait_ready(config.ASTRA_PORT, timeout=0.3)):
                start(config.ASTRA_BIN, config.ASTRA_CONF,
                      config.ASTRA_PID, config.ASTRA_LOG)
            # OSCam may start after enigma2 at boot.  Re-check the ignore
            # rules periodically; they are only rewritten when missing.
            if tick % 10 == 1:
                sids = conf_sids(config.ASTRA_CONF)
                if sids:
                    keys.sync_oscam_excludes(sids, config.MANIFEST)
        except Exception:
            pass


def _pids_by_comm(name):
    """Find processes by /proc/<pid>/comm (e.g. all decapsulator helpers)."""
    pids = []
    try:
        names = os.listdir("/proc")
    except Exception:
        return pids
    for entry in names:
        if not entry.isdigit():
            continue
        try:
            with open("/proc/%s/comm" % entry, "r") as f:
                if f.read().strip() == name:
                    pids.append(int(entry))
        except Exception:
            continue
    return pids


IMAGE_ASTRA_CONF = "/etc/astra/astra.conf"


def stop_image():
    """Stop the image astra (port 9999) and its Abertis pipe helpers.

    The image config eagerly starts its Abertis channels, so its helpers
    keep the single tuner busy and eComponentScan.start returns -1.  The
    Scanner extraction uses the private astra on 9997 instead.
    """
    pids = set(_pids_matching(IMAGE_ASTRA_CONF))
    pids.update(_pids_by_comm("abertis"))
    pids.discard(os.getpid())
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except Exception:
            pass
    for pid in pids:
        for _ in range(5):
            try:
                os.kill(pid, 0)
            except Exception:
                break
            time.sleep(0.1)
        else:
            try:
                os.kill(pid, signal.SIGKILL)
            except Exception:
                pass
    return sorted(pids)


def stop(pidfile, conf_path=None):
    if conf_path is None:
        conf_path = config.ASTRA_CONF
    pids = set(_pids_for_conf(conf_path))
    # The pipe transform spawns a small helper per feed.  Orphaned helpers
    # (ours OR the image astra's) keep the streamserver/tuner busy and make
    # eComponentScan.start return -1.  Kill every decapsulator helper, not
    # just the ones matching our private tool path.
    pids.update(_pids_matching(config.ABERTIS_TOOL))
    pids.update(_pids_by_comm("abertis"))
    try:
        with open(pidfile, "r") as f:
            pids.add(int(f.read().strip()))
    except Exception:
        pass
    pids.discard(os.getpid())
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except Exception:
            pass
    for pid in pids:
        for _ in range(5):
            try:
                os.kill(pid, 0)
            except Exception:
                break
            time.sleep(0.1)
        else:
            try:
                os.kill(pid, signal.SIGKILL)
            except Exception:
                pass
    try:
        os.remove(pidfile)
    except Exception:
        pass
