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


def _write_lines(path, lines):
    manifest.atomic_write(path, b"".join(lines))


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
    lines = _read_lines(lamedb_path)
    name = b"Abertis PID %d\n" % feed.pid
    provider = _provider(feed)
    index = _find_type1(lines, feed)
    changed = False
    if index is not None:
        if lines[index + 1] != name:
            lines[index + 1] = name
            changed = True
        if lines[index + 2] != provider:
            lines[index + 2] = provider
            changed = True
    else:
        insert_at = None
        for i in range(len(lines) - 1, -1, -1):
            if lines[i].strip() == b"end":
                insert_at = i
                break
        if insert_at is None:
            insert_at = len(lines)
        lines[insert_at:insert_at] = _new_block(feed)
        changed = True

    if changed:
        backup = manifest.backup_once(lamedb_path)
        manifest.record(manifest_path, lamedb_path, backup)
        _write_lines(lamedb_path, lines)
    return feed.ref


def detect_feed_services(lamedb_path, catalog):
    """Return [(Feed, ref)] for feeds whose outer service is present."""
    lines = _read_lines(lamedb_path)
    found = []
    for feed in catalog.feeds():
        if _find_type1(lines, feed) is not None or _find_any(lines, feed) is not None:
            found.append((feed, feed.ref))
    return found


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
