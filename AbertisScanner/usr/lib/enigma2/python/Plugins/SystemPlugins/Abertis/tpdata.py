# -*- coding: utf-8 -*-
"""Transponder catalog data for the OpenATV port.

The transponder list (abertis_transponders.json v10) and the inner-service
mapping (abertis_pnr.conf) are copied verbatim from the DreamOS
plugin.  Only the container code is Python 3 / OE-A.
"""

import json
import os
import re
from dataclasses import dataclass, field

from . import config, manifest


def _int_hex(value, default=0):
    try:
        return int(str(value), 16)
    except Exception:
        return default


@dataclass
class Transponder:
    raw: dict = field(default_factory=dict)
    name: str = ""
    orb: int = 0
    freq_khz: int = 0
    pol: str = "H"
    sr: int = 0
    fec: str = "Auto"
    ns: str = ""
    tsid: str = ""
    onid: str = ""
    biss: bool = False
    pids: list = field(default_factory=list)
    mode: str = None
    sys: str = None
    mod: str = None
    rolloff: int = None
    pilot: int = None
    is_id: int = None
    pls_mode: str = None
    pls_code: int = None
    t2mi_plp_id: int = None
    t2mi_pid: int = None

    @classmethod
    def from_dict(cls, data):
        return cls(
            raw=dict(data),
            name=str(data.get("name", "")),
            orb=int(data.get("orb", 0) or 0),
            freq_khz=int(data.get("freq_khz", 0) or 0),
            pol=str(data.get("pol", "H") or "H").upper(),
            sr=int(data.get("sr", 0) or 0),
            fec=str(data.get("fec", "Auto") or "Auto"),
            ns=str(data.get("ns", "") or ""),
            tsid=str(data.get("tsid", "") or ""),
            onid=str(data.get("onid", "") or ""),
            biss=bool(data.get("biss", False)),
            pids=[int(p) for p in data.get("pids", []) or []],
            mode=data.get("mode"),
            sys=data.get("sys"),
            mod=data.get("mod"),
            rolloff=data.get("rolloff"),
            pilot=data.get("pilot"),
            is_id=data.get("is_id"),
            pls_mode=data.get("pls_mode"),
            pls_code=data.get("pls_code"),
            t2mi_plp_id=(int(data["t2mi_plp_id"])
                         if data.get("t2mi_plp_id") is not None else None),
            t2mi_pid=(int(data["t2mi_pid"])
                      if data.get("t2mi_pid") is not None else None),
        )

    def to_dict(self):
        out = dict(self.raw)
        out.update({
            "name": self.name,
            "orb": int(self.orb),
            "freq_khz": int(self.freq_khz),
            "pol": self.pol,
            "sr": int(self.sr),
            "fec": self.fec,
            "ns": self.ns,
            "tsid": self.tsid,
            "onid": self.onid,
            "biss": bool(self.biss),
            "pids": [int(p) for p in self.pids],
        })
        for key in ("mode", "sys", "mod", "rolloff", "pilot", "is_id",
                    "pls_mode", "pls_code", "t2mi_plp_id", "t2mi_pid"):
            value = getattr(self, key)
            if value is None:
                out.pop(key, None)
            else:
                out[key] = value
        return out

    @property
    def pos(self):
        return config.oe_position(self.orb)

    @property
    def orbital_str(self):
        return config.orbital_str(self.orb)

    @property
    def kind(self):
        if self.mode == "mis":
            return "mis"
        if self.mode == "dvb":
            return "dvb"
        return "biss" if self.biss else "t2mi"

    @property
    def title_kind(self):
        return {"mis": "MIS", "t2mi": "T2-MI", "biss": "ABERTIS",
                "dvb": "DVB"}[self.kind]

    def bouquet_title(self):
        return "***** %s | %s *****" % (self.title_kind, self.orbital_str)


def load_transponders(path):
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    version = int(data.get("version", 0) or 0)
    return version, [Transponder.from_dict(item) for item in data.get("transponders", [])]


def save_transponders(path, version, transponders):
    payload = {"version": int(version),
               "transponders": [tp.to_dict() for tp in transponders]}
    manifest.atomic_write(path, (json.dumps(payload, indent=2) + "\n").encode("utf-8"))


SAT_NAMES = {
    -300: "Hispasat",
    -140: "Express AM8",
    -50: "Atlantic Bird 3",
    -8: "Thor",
    48: "Astra 4A",
    90: "Eutelsat 9B",
    160: "Eutelsat 16A",
    235: "Astra 3B",
    260: "Badr",
    330: "Eutelsat 33F",
    390: "Hellas Sat",
    400: "Express AM7",
    530: "Express AM6",
    550: "Yamal 402",
}


def sat_name(orb):
    return SAT_NAMES.get(int(orb), config.orbital_str(orb))


def _receiver_satellites():
    try:
        from Components.NimManager import nimmanager
        if nimmanager.satList:
            return [(sat[0], sat[1]) for sat in nimmanager.satList]
    except (ImportError, AttributeError):
        pass

    from xml.etree import ElementTree
    for path in ("/etc/enigma2/satellites.xml", "/etc/tuxbox/satellites.xml"):
        try:
            sats = ElementTree.parse(path).findall("sat")
        except (OSError, ElementTree.ParseError):
            continue
        if sats:
            return [(sat.get("position"), sat.get("name")) for sat in sats]
    return []


def satellite_choices(transponders, current):
    """Enigma2 selection IDs use the catalog's signed tenths of a degree."""
    names = {orb: "%s %s" % (config.orbital_str(orb), name)
             for orb, name in SAT_NAMES.items()}
    try:
        path = os.path.join(config.SHARE_DIR, "openpli_satellites.json")
        with open(path, encoding="utf-8") as source:
            for position, label in json.load(source)["satellites"].items():
                orb = int(position)
                # OpenPLi uses distinct tuner IDs for some co-located bands.
                # Keep the published label rather than rounding the ID.
                names[orb - 3600 if orb > 1800 else orb] = label
    except (OSError, ValueError, KeyError):
        pass
    for tp in transponders:
        names.setdefault(tp.orb, config.orbital_str(tp.orb))
    names.setdefault(current, config.orbital_str(current))
    for position, label in _receiver_satellites():
        try:
            orb = int(position)
        except (ValueError, TypeError):
            continue
        if not -1800 <= orb < 3600:
            continue
        if orb > 1800:  # Enigma2 represents 7.0W as 3530.
            orb -= 3600
        # Some satellite lists prefix the name with an index and orbit.
        name = re.sub(r"^\s*\(\d+\)\s*", "", label or "").strip()
        if name and not re.match(r"^\d+(?:[.,]\d+)?\s*°?\s*[EW]\b", name, re.I):
            name = "%s %s" % (config.orbital_str(orb), name)
        names[orb] = name or names.get(orb, config.orbital_str(orb))
    return [(str(orb), names[orb]) for orb in sorted(names)]


def tp_key(tp):
    return (int(tp.freq_khz), tp.pol, int(tp.sr))


def group_by_orb(transponders):
    groups = {}
    for tp in transponders:
        groups.setdefault(tp.orb, []).append(tp)
    return [(orb, groups[orb]) for orb in sorted(groups)]


def ensure_data_files():
    """Copy the shipped defaults to /etc/enigma2 when missing (OpenATV paths)."""
    for default, live in ((config.DEFAULT_TP_JSON, config.TP_JSON),
                          (config.DEFAULT_PNR_CONF, config.PNR_CONF)):
        try:
            if not os.path.exists(live) and os.path.exists(default):
                with open(default, "rb") as f:
                    manifest.atomic_write(live, f.read())
        except Exception:
            pass
    try:
        merge_defaults()
    except Exception:
        pass


# Shipped transponders retired by a catalog correction: (orb, kHz, pol).
RETIRED = {(48, 12072000, "H")}


def _catalog_key(tp):
    if tp.kind == "mis":
        # Manual entries often use whole MHz. Keep distinct streams on the
        # same carrier and don't confuse them with co-located T2-MI feeds.
        return (tp.orb, (tp.freq_khz + 500) // 1000, tp.pol, tp.sr, tp.is_id)
    return (tp.orb, tp.freq_khz, tp.pol)


def merge_defaults(live_path=None, default_path=None):
    """Merge new entries and targeted corrections once per catalog upgrade."""
    live_path = live_path or config.TP_JSON
    default_path = default_path or config.DEFAULT_TP_JSON
    try:
        live_version, live = load_transponders(live_path)
        default_version, shipped = load_transponders(default_path)
    except (OSError, ValueError):
        return []
    if live_version >= default_version:
        return []
    live = [tp for tp in live
            if (tp.orb, int(tp.freq_khz), tp.pol) not in RETIRED]
    if live_version < 12 <= default_version:
        # Only update the previous RRT tuning defaults, retaining local metadata.
        for tp in live:
            if (tp.orb == 48 and tp_key(tp) == (12073000, "H", 30000000)
                    and tp.kind == "t2mi" and tp.t2mi_pid == 4096 and tp.t2mi_plp_id == 0
                    and tp.pids == [4096] and tp.is_id == -1 and tp.fec == "2/3"
                    and tp.sys == "DVB-S2" and tp.mod == "8PSK"
                    and (tp.rolloff, tp.pilot) == (0, 2)):
                tp.rolloff, tp.pilot = 1, 1  # 0.20, On
    if live_version < 14 <= default_version:
        old_names = {
            (390, 11761000): ("39.0E 11761 H", "39.0E 11760 H", 11760000, 16515000),
            (390, 11778000): ("39.0E 11778 H", "39.0E 11779 H", 11779000, 16515000),
            (160, 11401000): ("16.0E 11401 V", "16.0E 11402 V", 11402000, 17500000),
        }
        for tp in live:
            target = old_names.get((tp.orb, tp.freq_khz))
            if target is None or tp.pol != ("V" if tp.orb == 160 else "H"):
                continue
            old_prefix, new_prefix, new_freq, new_sr = target
            if tp.orb == 390:
                if (tp.kind != "t2mi" or tp.sr != 16514000 or tp.fec != "5/6"
                        or tp.mod != "8PSK" or tp.is_id != 0
                        or tp.pls_mode != "Gold" or tp.pls_code != 242133
                        or tp.pids != [4096]):
                    continue
            else:
                if (tp.kind != "t2mi" or tp.sr != 17500000 or tp.fec != "3/4"
                        or tp.mod != "8PSK" or tp.pids != [4095]):
                    continue
            if tp.name.startswith(old_prefix):
                suffix = tp.name[len(old_prefix):]
                if tp.name == old_prefix + " - VIDI TV / Dasto T2-MI MIS":
                    tp.name = "16.0E 11402 V - VIDI TV T2-MI (PLP 0)"
                else:
                    tp.name = new_prefix + suffix
            tp.freq_khz, tp.sr = new_freq, new_sr
            tp.rolloff, tp.pilot = 1, 1  # 0.20, On
    if live_version < 17 <= default_version:
        # Eutelsat 5W uses fixed DVB-S2 pilot/roll-off values for these
        # MIS/PLS and radio carriers; auto/unknown can prevent MIS tuners
        # from locking.  Only correct entries matching the shipped catalog.
        five_w = {_catalog_key(tp): (tp.rolloff, tp.pilot)
                  for tp in shipped if tp.orb == -50}
        for tp in live:
            if (tp.orb == -50 and (tp.rolloff, tp.pilot) == (0, 2)
                    and _catalog_key(tp) in five_w):
                tp.rolloff, tp.pilot = five_w[_catalog_key(tp)]
    known = {_catalog_key(tp) for tp in live}
    added = [tp for tp in shipped if _catalog_key(tp) not in known]
    save_transponders(live_path, default_version, live + added)
    return added


def load_fallback_feeds(path=None):
    """Old proven catalog (9 Dec): pid -> feed dict with sid/pmt/key."""
    if path is None:
        path = config.FALLBACK_FEEDS
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return {int(pid): value for pid, value in data.items()}
    except Exception:
        return {}


@dataclass(frozen=True)
class Feed:
    """One outer carrier to decapsulate (BISS data pid or T2-MI pid)."""

    pid: int
    sid: int
    tsid: int
    onid: int
    namespace: int
    data_pid: int
    pmt_pid: int = None
    key: str = None
    alt_key: str = None
    t2mi: bool = False
    plp: int = None
    pnr: int = None
    t2mi_pid: int = None
    tp: object = None
    scan_name: str = ""
    # Extraction mode that actually worked for this feed: False = plain
    # passthrough, True = BISS on the streamserver input, None = not probed.
    use_biss: bool = None
    direct_t2mi: bool = False
    # Optional route token for feeds without Transponder (auto-detect mode).
    route_id: str = None

    @property
    def ref(self):
        return "1:0:1:%X:%X:%X:%X:0:0:0:" % (
            self.sid, self.tsid, self.onid, self.namespace)


# ---------------------------------------------------------------------------
# abertis_pnr.conf: ns:tsid:onid:sid=inner_pnr,biss_sid_hex # Name [data_pid]

_LINE_RE = re.compile(
    r"^([0-9a-fA-F]+):([0-9a-fA-F]+):([0-9a-fA-F]+):([0-9a-fA-F]+)"
    r"=(\d+),([0-9a-fA-F]+)\s*(?:#\s*(.*))?$")
_PID_BRACKET_RE = re.compile(r"\[(\d+)\]\s*$")
_PID_PAREN_RE = re.compile(r"\((\d{3,5})\)\s*$")


@dataclass(frozen=True)
class InnerMapping:
    ns: int
    tsid: int
    onid: int
    sid: int
    inner_pnr: int
    biss_sid: int
    data_pid: int = None
    name: str = ""


def _comment_data_pid(comment):
    if not comment:
        return None
    match = _PID_BRACKET_RE.search(comment) or _PID_PAREN_RE.search(comment)
    if match:
        return int(match.group(1))
    return None


def parse_pnr_conf(text):
    mappings = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = _LINE_RE.match(line)
        if not match:
            continue
        comment = (match.group(7) or "").strip()
        mappings.append(InnerMapping(
            ns=_int_hex(match.group(1)),
            tsid=_int_hex(match.group(2)),
            onid=_int_hex(match.group(3)),
            sid=_int_hex(match.group(4)),
            inner_pnr=int(match.group(5)),
            biss_sid=_int_hex(match.group(6)),
            data_pid=_comment_data_pid(comment),
            name=comment,
        ))
    return mappings


class PnrIndex:
    def __init__(self, mappings):
        self.mappings = list(mappings)
        self._by_key = {}
        self._carrier_pid = {}
        counts = {}
        for mapping in self.mappings:
            self._by_key[(mapping.ns, mapping.tsid, mapping.onid,
                          mapping.sid)] = mapping
            if mapping.data_pid is not None:
                tally = counts.setdefault(mapping.biss_sid, {})
                tally[mapping.data_pid] = tally.get(mapping.data_pid, 0) + 1
        for biss_sid, tally in counts.items():
            self._carrier_pid[biss_sid] = max(
                tally.items(), key=lambda item: item[1])[0]

    @classmethod
    def load(cls, path):
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return cls(parse_pnr_conf(f.read()))

    def mapping(self, ns, tsid, onid, sid):
        return self._by_key.get((int(ns), int(tsid), int(onid), int(sid)))

    def carrier_data_pid(self, biss_sid):
        return self._carrier_pid.get(int(biss_sid))

    def carriers(self):
        return dict(self._carrier_pid)
