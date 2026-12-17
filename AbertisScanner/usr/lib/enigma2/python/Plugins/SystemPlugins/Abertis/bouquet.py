# -*- coding: utf-8 -*-
"""Per-satellite IPTV bouquet for the parsed Abertis services."""

import os
import re

from . import astracore, config, manifest


# DVB service_type values (ETSI EN 300 468, table 89).  Only 0x0C..0x10
# are data placeholders; 0x11..0x20 are advanced-codec TV services and
# must never be mistaken for data (e.g. 0x19 is the HD TV type used by
# Badr 26.0E MIS:32 for Aflam HD / Al Aoula HD / Arryadia HD / Assadissa HD).
DATA_TYPES = frozenset(range(0x0C, 0x11))
RADIO_TYPES = frozenset((0x02, 0x07, 0x08, 0x09, 0x0A))
TV_TYPES = frozenset((0x01,) + tuple(range(0x11, 0x21)))
CONTENT_TYPES = TV_TYPES | RADIO_TYPES
# 0x1F signals HEVC, not necessarily UHD. 0x20 explicitly signals UHD.
HD_TYPES = frozenset((0x11, 0x19, 0x1F))
UHD_TYPES = frozenset((0x20,))
SECTIONS = ("UHD / 4K", "HD", "SD", "Radio")


def is_marker(ref):
    return (ref or "").startswith("1:64:")


def _previous_sections(path):
    # IPTV refs encode TV as type 1, losing the SDT HD flag on partial scans.
    ranks = {}
    rank = None
    try:
        with open(path, encoding="utf-8", errors="replace") as source:
            for line in source:
                if not line.startswith("#SERVICE "):
                    continue
                ref = line[9:].strip()
                if is_marker(ref):
                    label = ref.rsplit("::", 1)[-1]
                    rank = SECTIONS.index(label) if label in SECTIONS else None
                elif rank is not None and "/abertis/pid" in ref:
                    ranks[ref] = rank
    except FileNotFoundError:
        pass
    return ranks


def _write_bouquet(entries, path, title, manifest_path, markers=True, alphabetic=False,
                   order=None):
    lines = ["#NAME %s\n" % title]
    previous = None

    def sort_key(entry):
        if order is not None:
            ref = entry[2].splitlines()[0][9:]
            return (entry[0], order.get(ref, len(order)), entry[1])
        return (entry[0] == 3, entry[1]) if alphabetic and not markers else entry[:2]

    for rank, _, block in sorted(entries, key=sort_key):
        if markers and rank != previous:
            label = SECTIONS[rank]
            lines.append("#SERVICE 1:64:%X:0:0:0:0:0:0:0::%s\n#DESCRIPTION %s\n"
                         % (0xA01 + rank, label, label))
            previous = rank
        lines.append(block)
    content = "".join(lines).encode("utf-8")
    try:
        with open(path, "rb") as f:
            if f.read() == content:
                return
    except FileNotFoundError:
        pass
    backup = manifest.backup_once(path)
    if manifest_path:
        manifest.record(manifest_path, path, backup)
    manifest.atomic_write(path, content)


def is_data_type(service_type):
    return service_type in DATA_TYPES


def is_content_type(service_type):
    return service_type in CONTENT_TYPES


def _ref_type(ref):
    parts = (ref or "").split(":")
    if len(parts) > 2:
        try:
            return int(parts[2], 16)
        except ValueError:
            return None
    return None


def _entry_rank(name, service_type=None, ref=None, vcodec="", height=0):
    """0=UHD/4K, 1=HD, 2=SD TV, 3=radio, 4=data (dropped)."""
    text = " %s " % (name or "").upper()
    rtype = _ref_type(ref)
    stype = service_type if service_type is not None else rtype
    if stype in RADIO_TYPES or rtype in RADIO_TYPES:
        return 3
    if stype in DATA_TYPES or rtype in DATA_TYPES:
        return 4
    # HDR is presented with UHD/4K even when the stream is 1080p.
    if " HDR " in text:
        return 0
    if height:
        return 0 if height >= 2160 else 1 if height >= 720 else 2
    if (" UHD " in text or " 4K " in text or " 8K " in text
            or stype in UHD_TYPES or rtype in UHD_TYPES):
        return 0
    if (stype in HD_TYPES or rtype in HD_TYPES
            or "HD " in text
            or (vcodec or "").upper() == "HEVC"):
        return 1
    return 2


def _sanitize(name):
    text = re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", name or "").replace(":", "-")
    return " ".join(text.split()).strip()


# Abertis outer muxes publish RNE relay names as R<n>_<CODE>_PRADO.
PRADO_REGIONS = {
    "ALBACE": "Albacete", "ALICAN": "Alicante", "ALMERI": "Almería",
    "ANDALU": "Andalucía", "ARAGON": "Aragón", "ASTURI": "Asturias",
    "AVILA": "Ávila", "BALEAR": "Baleares", "BILBAO": "Bilbao",
    "BURGOS": "Burgos", "CADIZ": "Cádiz", "CANTAB": "Cantabria",
    "CARTAG": "Cartagena", "CASTEL": "Castellón", "CATALU": "Cataluña",
    "CEUTA": "Ceuta", "CLMANC": "Castilla-La Mancha", "CORDOB": "Córdoba",
    "CREAL": "Ciudad Real", "CUENCA": "Cuenca", "CYLEON": "Castilla y León",
    "EXTREM": "Extremadura", "GALICI": "Galicia", "GIJON": "Gijón",
    "GIRONA": "Girona", "GRANAD": "Granada", "GUADAL": "Guadalajara",
    "HUELVA": "Huelva", "HUESCA": "Huesca", "JAEN": "Jaén",
    "LARIOJ": "La Rioja", "LEON": "León", "LLEIDA": "Lleida", "LUGO": "Lugo",
    "MADRID": "Madrid", "MALAGA": "Málaga", "MELILL": "Melilla",
    "MERIDA": "Mérida", "MURCIA": "Murcia", "NAVARR": "Navarra",
    "ORENSE": "Ourense", "PALENC": "Palencia", "PONFER": "Ponferrada",
    "PONTEV": "Pontevedra", "SALAMA": "Salamanca", "SANSEB": "San Sebastián",
    "SANTIA": "Santander", "SEGOV": "Segovia", "SORIA": "Soria",
    "TARRAG": "Tarragona", "TERUEL": "Teruel", "VALENC": "Valencia",
    "VIGO": "Vigo", "VITORI": "Vitoria", "ZAMORA": "Zamora",
}


def pretty_radio_name(name):
    """Turn R1_ALBACE_PRADO into Radio 1 Albacete; leave other names alone."""
    match = re.fullmatch(r"R(\d)_(.+)_PRADO", (name or "").strip())
    if not match:
        return name
    code = match[2].replace("_", "")
    if code == "NACION":
        return "Radio %s" % match[1]
    region = PRADO_REGIONS.get(code)
    if region is None:
        region = " ".join(part.capitalize() for part in code.split())
    return "Radio %s %s" % (match[1], region)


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
    url = "http://127.0.0.1:%d/abertis/%s" % (
        port, astracore.feed_route_path(feed))
    return "1:0:%d:%X:%X:%X:0:0:0:0:%s:%s" % (
        kind, service.sid, service.tsid, service.onid,
        encode_url(url), _service_name(service, feed))


def service_line(service, feed, port=config.ASTRA_PORT):
    return "#SERVICE " + service_ref(service, feed, port=port) + "\n"


def build_bouquet(services, path, port=config.ASTRA_PORT, manifest_path=None,
                  title=None):
    build_mixed_bouquet(services, [], path, title or "Abertis Auto",
                        port=port, manifest_path=manifest_path)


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
    """Only carry forward untouched routes served by the playback config.

    scanned accepts unique route paths (e.g. "/abertis/pid4096_t...plp0")
    and legacy integer PIDs for old callers/bouquets.
    """
    try:
        with open(conf, encoding="utf-8") as f:
            routes = set(re.findall(r'/abertis/[A-Za-z0-9_]+(?=")', f.read()))
    except FileNotFoundError:
        routes = set()
    scanned_pids = set()
    scanned_routes = set()
    for item in scanned or ():
        if isinstance(item, bool):
            continue
        if isinstance(item, int):
            scanned_pids.add(item)
        elif isinstance(item, str):
            value = item.strip()
            if not value:
                continue
            if value.startswith("/abertis/"):
                scanned_routes.add(value)
            elif value.isdigit():
                scanned_pids.add(int(value))
            elif value.startswith("pid"):
                scanned_routes.add("/abertis/" + value)
    kept = []
    for name, ref in entries:
        if is_marker(ref):
            continue
        match = re.search(r"/abertis/([A-Za-z0-9_]+)", ref)
        if match:
            route = "/abertis/" + match.group(1)
            pid_match = re.match(r"pid(\d+)", match.group(1))
            pid = int(pid_match.group(1)) if pid_match else None
            if (pid is not None and pid in scanned_pids) or route in scanned_routes:
                continue
            if route not in routes:
                continue
        kept.append((name, ref))
    return kept


def build_mixed_bouquet(services, native, path, title,
                        port=config.ASTRA_PORT, manifest_path=None, markers=True,
                        alphabetic=False, order=None):
    entries = bouquet_entries(services, native, path, port)
    _write_bouquet(entries, path, title, manifest_path, markers, alphabetic, order)


def bouquet_entries(services, native, path, port=config.ASTRA_PORT):
    """One per-satellite bouquet: astra IPTV refs + native scanned refs.

    Entries are deduped by service identity and stream name within quality
    and sorted UHD/4K, HD, SD TV, radio.  Native data placeholders
    (service type 0x0C..0x10) are dropped.
    """
    entries = []
    seen = set()
    channels = set()
    previous = _previous_sections(path)
    for service, feed in services:
        kind = 2 if service.service_type == 2 else 1
        name = pretty_radio_name(_service_name(service, feed))
        identity = (kind, service.sid, service.tsid, service.onid, 0, name.casefold())
        if identity in seen:
            continue
        seen.add(identity)
        rank = _entry_rank(name, service.service_type,
                           height=getattr(service, "height", 0),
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
        if not clean_ref or is_marker(clean_ref):
            continue
        if is_data_type(_ref_type(clean_ref)):
            continue
        identity = _identity_of_ref(clean_ref)
        display = pretty_radio_name(_sanitize(name))
        if len(identity) == 5 and identity[4] == 0:
            identity += (display.casefold(),)
        if identity in seen:
            continue
        seen.add(identity)
        rank = previous.get(clean_ref, _entry_rank(display, ref=clean_ref))
        if rank >= 4:
            continue
        if "/abertis/pid" in clean_ref or rank == 3:
            # One radio station can be mirrored on several outer muxes.
            channel = (rank, display.casefold())
            if channel in channels:
                continue
            channels.add(channel)
        entries.append((rank, display.casefold(), (
            "#SERVICE %s\n" % clean_ref
            + "#DESCRIPTION %s\n" % display)))
    return entries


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
