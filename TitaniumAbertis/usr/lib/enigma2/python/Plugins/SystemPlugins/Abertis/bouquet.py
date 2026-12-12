# -*- coding: utf-8 -*-
"""Titanium per-satellite IPTV bouquet for the parsed Abertis services."""

import os
import re

from . import config, manifest


def _ref_type(ref):
    parts = (ref or "").split(":")
    if len(parts) > 2:
        try:
            return int(parts[2], 16)
        except ValueError:
            return None
    return None


def _entry_rank(name, service_type=None, ref=None, vcodec=""):
    """0=UHD/4K, 1=HD, 2=SD TV, 3=radio, 4=data (dropped)."""
    text = " %s " % (name or "").upper()
    rtype = _ref_type(ref)
    if service_type == 2 or rtype == 2:
        return 3
    if rtype is not None and rtype >= 0xC:
        return 4
    if (" UHD " in text or " 4K " in text or " 8K " in text
            or service_type == 0x1F):
        return 0
    if (service_type in (0x11, 0x19)
            or " HD " in text or text.rstrip().endswith("HD")
            or (vcodec or "").upper() == "HEVC"):
        return 1
    return 2


def _sanitize(name):
    text = re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", name or "").replace(":", "-")
    return " ".join(text.split()).strip()


def _service_name(service, feed=None):
    # Abertis inner feeds often carry PAT/PMT without an SDT; fall back to
    # the native scan name of the outer carrier (e.g. HS127.84) so the
    # extracted entry is never left unnamed.
    name = _sanitize(service.name)
    if not name and feed is not None:
        name = _sanitize(getattr(feed, "scan_name", ""))
    return (name or _sanitize(service.provider)
            or ("Service %X" % service.sid))


def encode_url(url):
    return url.replace(":", "%3a")


def service_ref(service, feed, port=config.ASTRA_PORT):
    kind = 2 if service.service_type == 2 else 1
    url = "http://127.0.0.1:%d/abertis/pid%d" % (port, feed.pid)
    if getattr(feed, "t2mi", False):
        url += "plp%d" % (feed.plp if feed.plp is not None else 0)
    return "1:0:%d:%X:%X:%X:0:0:0:0:%s:%s" % (
        kind, service.sid, service.tsid, service.onid,
        encode_url(url), _service_name(service, feed))


def service_line(service, feed, port=config.ASTRA_PORT):
    return "#SERVICE " + service_ref(service, feed, port=port) + "\n"


def build_bouquet(services, path, port=config.ASTRA_PORT, manifest_path=None,
                  title=None):
    entries = []
    seen = set()
    for service, feed in services:
        kind = 2 if service.service_type == 2 else 1
        identity = (kind, service.sid, service.tsid, service.onid, 0)
        if identity in seen:
            continue
        seen.add(identity)
        name = _service_name(service, feed)
        rank = _entry_rank(name, service.service_type,
                           vcodec=getattr(service, "vcodec", ""))
        if rank >= 4:
            continue
        entries.append((rank, name.casefold(), (
            service_line(service, feed, port=port)
            + "#DESCRIPTION %s\n" % name)))
    entries.sort(key=lambda item: (item[0], item[1]))
    lines = ["#NAME %s\n" % (title or "Abertis Auto")]
    lines.extend(item[2] for item in entries)
    content = "".join(lines).encode("utf-8")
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


def _identity_of_ref(ref):
    parts = (ref or "").split(":")
    if len(parts) < 7:
        return (ref,)
    try:
        return (int(parts[2], 16), int(parts[3], 16), int(parts[4], 16),
                int(parts[5], 16), int(parts[6], 16) if parts[6] else 0)
    except ValueError:
        return (ref,)


def retained_entries(entries, scanned, conf):
    """Only carry forward untouched routes served by the playback config."""
    try:
        with open(conf, encoding="utf-8") as f:
            routes = set(re.findall(r'/abertis/pid\d+(?:plp\d+)?(?=")', f.read()))
    except FileNotFoundError:
        routes = set()
    kept = []
    for name, ref in entries:
        match = re.search(r"/abertis/pid(\d+)(?:plp\d+)?(?=:|$)", ref)
        if match and (int(match[1]) in scanned or match[0] not in routes):
            continue
        kept.append((name, ref))
    return kept


def build_mixed_bouquet(services, native, path, title,
                        port=config.ASTRA_PORT, manifest_path=None):
    """One per-satellite bouquet: astra IPTV refs + native scanned refs.

    Entries are deduped by service identity and stream name within quality
    and sorted UHD/4K, HD, SD TV, radio.  Native data placeholders
    (type >= 0xC) are dropped.
    """
    entries = []
    seen = set()
    channels = set()
    for service, feed in services:
        kind = 2 if service.service_type == 2 else 1
        identity = (kind, service.sid, service.tsid, service.onid, 0)
        if identity in seen:
            continue
        seen.add(identity)
        name = _service_name(service, feed)
        rank = _entry_rank(name, service.service_type,
                           vcodec=getattr(service, "vcodec", ""))
        if rank >= 4:
            continue
        channel = (rank, name.casefold())
        if channel in channels:
            continue
        channels.add(channel)
        entries.append((rank, name.casefold(), (
            service_line(service, feed, port=port)
            + "#DESCRIPTION %s\n" % name)))
    for name, ref in native:
        clean_ref = (ref or "").strip()
        if not clean_ref:
            continue
        if _ref_type(clean_ref) is not None and _ref_type(clean_ref) >= 0xC:
            continue
        identity = _identity_of_ref(clean_ref)
        if identity in seen:
            continue
        seen.add(identity)
        display = _sanitize(name)
        rank = _entry_rank(display, ref=clean_ref)
        if rank >= 4:
            continue
        if "/abertis/pid" in clean_ref:
            channel = (rank, display.casefold())
            if channel in channels:
                continue
            channels.add(channel)
        entries.append((rank, display.casefold(), (
            "#SERVICE %s\n" % clean_ref
            + "#DESCRIPTION %s\n" % display)))
    entries.sort(key=lambda item: (item[0], item[1]))
    lines = ["#NAME %s\n" % title]
    lines.extend(item[2] for item in entries)
    content = "".join(lines).encode("utf-8")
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


def _bouquet_line(name):
    return ('#SERVICE 1:7:1:0:0:0:0:0:0:0:FROM BOUQUET "%s" '
            'ORDER BY bouquet\n' % name)


def register_bouquet(bouquets_tv, name, manifest_path=None):
    try:
        with open(bouquets_tv, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
    except Exception:
        text = ""
    if name in text:
        return False
    content = text
    if content and not content.endswith("\n"):
        content += "\n"
    content += _bouquet_line(name)
    backup = manifest.backup_once(bouquets_tv)
    if manifest_path:
        manifest.record(manifest_path, bouquets_tv, backup)
    manifest.atomic_write(bouquets_tv, content.encode("utf-8"))
    return True


def unregister_bouquet(bouquets_tv, name, manifest_path=None):
    try:
        with open(bouquets_tv, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except Exception:
        return False
    keep = [line for line in lines if 'FROM BOUQUET "%s"' % name not in line]
    if keep == lines:
        return False
    backup = manifest.backup_once(bouquets_tv)
    if manifest_path:
        manifest.record(manifest_path, bouquets_tv, backup)
    manifest.atomic_write(bouquets_tv, "".join(keep).encode("utf-8"))
    return True
