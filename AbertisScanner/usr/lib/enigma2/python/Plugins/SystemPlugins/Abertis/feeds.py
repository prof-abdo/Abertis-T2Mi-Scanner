# -*- coding: utf-8 -*-
"""Idempotent Abertis feed-service handling in the Enigma2 lamedb.

The plugin never renames a Ciefp entry or changes an unrelated service.  It
finds the raw data service from the scan by its SID/namespace/TSID/ONID and
adds (or updates) a type-1 "Abertis PID <pid>" block that the streamserver
and astra can tune.
"""

import re

from . import manifest

SERVICE_RE = re.compile(
    rb"^([0-9a-fA-F]{4}):([0-9a-fA-F]{8}):([0-9a-fA-F]{4}):"
    rb"([0-9a-fA-F]{4}):(\d+):")
NAME_RE = re.compile(rb"^Abertis PID (\d+)$")


def _read_lines(path):
    with open(path, "rb") as f:
        return f.read().splitlines(True)


def _repair_utf8(data):
    try:
        data.decode("utf-8")
        return data, False
    except UnicodeDecodeError:
        pass
    text = data.decode("utf-8", "surrogateescape")
    chars = []
    for char in text:
        code = ord(char)
        if 0xDC80 <= code <= 0xDCFF:
            chars.append(chr(code - 0xDC00))
        else:
            chars.append(char)
    return "".join(chars).encode("utf-8"), True


def repair_lamedb_utf8(path):
    """Convert stray Latin-1 bytes (e.g. 0xB0 degree) to valid UTF-8.

    OpenPLi images can write the transponder provider with a single 0xB0
    byte; plugins reading lamedb as UTF-8 (SetPicon) then crash.  Valid
    UTF-8 files are never touched.
    """
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return False
    fixed, changed = _repair_utf8(data)
    if not changed:
        return False
    manifest.atomic_write(path, fixed)
    return True


def _write_lines(path, lines):
    data, _changed = _repair_utf8(b"".join(lines))
    manifest.atomic_write(path, data)


def _match(line):
    m = SERVICE_RE.match(line.strip())
    if not m:
        return None
    return (int(m.group(1), 16), int(m.group(2), 16),
            int(m.group(3), 16), int(m.group(4), 16), int(m.group(5)))


def _same_service(fields, feed):
    return (fields[0] == feed.sid and fields[1] == feed.namespace
            and fields[2] == feed.tsid and fields[3] == feed.onid)


def _find_type1(lines, feed):
    for i in range(0, len(lines) - 2):
        fields = _match(lines[i])
        if fields is None or fields[4] != 1 or not _same_service(fields, feed):
            continue
        if lines[i + 1].strip() == (b"Abertis PID %d" % feed.pid):
            return i
    return None


def _find_any(lines, feed):
    for i in range(0, len(lines) - 2):
        fields = _match(lines[i])
        if fields is not None and _same_service(fields, feed):
            return i
    return None


def _provider(feed):
    parts = [b"p:ABERTIS", b"c:031fff"]
    if feed.data_pid is not None:
        parts.append(b"c:15%04x" % int(feed.data_pid))
    if feed.pmt_pid is not None:
        parts.append(b"c:19%04x" % int(feed.pmt_pid))
    parts.extend([b"C:2600", b"f:1"])
    return b",".join(parts) + b"\n"


def _new_block(feed):
    return [
        b"%04x:%08x:%04x:%04x:1:0:0\n" % (
            feed.sid, feed.namespace, feed.tsid, feed.onid),
        b"Abertis PID %d\n" % feed.pid,
        _provider(feed),
    ]


def ensure_feed_service(lamedb_path, feed, manifest_path):
    """Return the type-1 service ref for the feed, creating the block if needed."""
    ensure_feed_services(lamedb_path, [feed], manifest_path)
    return feed.ref


def ensure_feed_services(lamedb_path, feeds, manifest_path):
    """Index only scanner-owned blocks and commit one update per mux."""
    repair_lamedb_utf8(lamedb_path)
    lines = _read_lines(lamedb_path)
    indexes = {}
    for i in range(len(lines) - 2):
        name = lines[i + 1].strip()
        if NAME_RE.match(name):
            fields = _match(lines[i])
            if fields and fields[4] == 1:
                indexes.setdefault((fields[:4], name), i)
    additions = {}
    changed = False
    for feed in feeds:
        block = _new_block(feed)
        key = ((feed.sid, feed.namespace, feed.tsid, feed.onid), block[1].strip())
        index = indexes.get(key)
        if index is None:
            additions[key] = block
        elif lines[index + 1:index + 3] != block[1:]:
            lines[index + 1:index + 3] = block[1:]
            changed = True
    if additions:
        insert_at = None
        for i in range(len(lines) - 1, -1, -1):
            if lines[i].strip() == b"end":
                insert_at = i
                break
        if insert_at is None:
            insert_at = len(lines)
        lines[insert_at:insert_at] = [line for block in additions.values() for line in block]
        changed = True

    if changed:
        backup = manifest.backup_once(lamedb_path)
        manifest.record(manifest_path, lamedb_path, backup)
        _write_lines(lamedb_path, lines)


def detect_feed_services(lamedb_path, catalog):
    """Return [(Feed, ref)] for feeds whose outer service is present."""
    lines = _read_lines(lamedb_path)
    found = []
    for feed in catalog.feeds():
        if _find_type1(lines, feed) is not None or _find_any(lines, feed) is not None:
            found.append((feed, feed.ref))
    return found


def outer_data_refs(lamedb_path, tp):
    """Return tuning hints only for an exact, data-only Hispasat mux."""
    if (tp.orb != -300 or tp.kind != "biss" or tp.onid != "0000"
            or not tp.tsid or not tp.pids or tp.pol not in ("H", "V")
            or tp.is_id is not None or tp.t2mi_plp_id is not None):
        return []
    lines = _read_lines(lamedb_path)
    muxes = []
    for i, line in enumerate(lines[:-1]):
        if not line.startswith(b"0ce4"):
            continue
        parts = line.strip().split(b":")
        if len(parts) != 3 or parts[1].lower() != tp.tsid.lower().encode() or parts[2] != b"0000":
            continue
        tuning = lines[i + 1].strip()
        if not tuning.startswith(b"s "):
            continue
        fields = tuning[2:].split(b":")
        if (len(fields) >= 5 and int(fields[0]) == tp.freq_khz and int(fields[1]) == tp.sr
                and int(fields[2]) == ("H", "V").index(tp.pol)
                and int(fields[4]) % 3600 == tp.pos):
            muxes.append(line.strip())
    if len(muxes) != 1:
        return []
    marker = b":" + muxes[0] + b":"
    refs = []
    for i, line in enumerate(lines[:-2]):
        if marker not in line:
            continue
        fields = _match(line)
        if not fields:
            continue
        sid, ns, tsid, onid, kind = fields
        name = lines[i + 1].strip()
        if kind == 12:
            if sid != 0xfffe:
                refs.append(("", "1:0:C:%X:%X:%X:%X:0:0:0:" % (sid, tsid, onid, ns)))
        elif kind != 100 and not (kind == 1 and (NAME_RE.match(name) or b" SID 0x" in name)):
            return []  # A native channel needs the normal Enigma2 scan.
    return refs


def discover_data_services(lamedb_path):
    """Auto-detect mode: Abertis blocks already present in lamedb.

    Returns [(sid, namespace, tsid, onid, type, name, provider_bytes)]
    for type-1 "Abertis PID <n>" blocks and blocks whose provider line
    mentions ABERTIS (automatic detection of lamedb data services).
    """
    try:
        lines = _read_lines(lamedb_path)
    except Exception:
        return []
    found = []
    for i in range(0, len(lines) - 2):
        fields = _match(lines[i])
        if fields is None:
            continue
        name = lines[i + 1].strip().decode("utf-8", "replace")
        provider = lines[i + 2]
        if NAME_RE.match(lines[i + 1].strip()) or b"ABERTIS" in provider:
            found.append((fields[0], fields[1], fields[2], fields[3],
                          fields[4], name, provider.strip()))
    return found
