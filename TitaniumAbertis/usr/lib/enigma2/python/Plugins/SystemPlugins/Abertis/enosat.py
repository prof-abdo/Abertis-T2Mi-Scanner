# -*- coding: utf-8 -*-
"""Enosat online transponder sync (http://enosat.euweb.cz/abertis30w.htm).

The page is a FlySat-style chart: one header row per transponder
(freq/pol, SR-FEC, ONID/NID/TID), then "Stream NNNN" rows for the data
carriers, then the inner channel rows.  This mirrors the Titanium
plugin's parse_enosat_t2mi_html / sync_transponders_from_enosat.
"""

import re
import urllib.request
from html.parser import HTMLParser

from . import config
from .tpdata import Transponder

_FREQ_RE = re.compile(r"(\d{4,6})\.\s*(\d{2})\s*([HV])(?:DVB|\s|$|/)")
_SR_RE = re.compile(r"(\d{4,6})\s+(\d/\d|Auto)\b")
_ONID_RE = re.compile(r"^(\d+)/(\d+)/(\d+)$")
_STREAM_RE = re.compile(r"Stream\s+(\d+)")


class _RowParser(HTMLParser):
    def __init__(self):
        HTMLParser.__init__(self, convert_charrefs=True)
        self.rows = []
        self._row = None
        self._cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._row:
                self.rows.append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def _header_from_row(row):
    freq = pol = sr = fec = onid = tsid = system = modulation = None
    for cell in row:
        match = _FREQ_RE.search(cell)
        if match and freq is None:
            freq = int(match.group(1)) * 1000 + int(match.group(2)) * 10
            pol = match.group(3)
            continue
        match = _SR_RE.search(cell)
        if match and sr is None:
            sr = int(match.group(1)) * 1000
            fec = match.group(2)
            continue
        match = _ONID_RE.match(cell.strip())
        if match and onid is None:
            onid = int(match.group(1))
            tsid = int(match.group(3))
            continue
        if "DVB-" in cell and system is None:
            match = re.search(r"(DVB-[A-Z0-9]+)(?:/([A-Za-z0-9]+))?", cell)
            if match:
                system = match.group(1)
                modulation = match.group(2)
    if freq is None or sr is None:
        return None
    return {
        "freq_khz": freq,
        "pol": pol or "H",
        "sr": sr,
        "fec": fec or "Auto",
        "onid": "%04x" % onid if onid is not None else "",
        "tsid": "%04x" % tsid if tsid is not None else "",
        "sys": system or "DVB-S2",
        "mod": modulation or "8PSK",
    }


def parse_enosat_html(html):
    """Return [Transponder] for orb -300 (the Enosat Abertis chart)."""
    parser = _RowParser()
    parser.feed(html)
    transponders = []
    current = None
    for row in parser.rows:
        header = _header_from_row(row)
        if header is not None:
            current = Transponder.from_dict({
                "name": "30.0W %.2f %s - Enosat sync" % (
                    header["freq_khz"] / 1000.0, header["pol"]),
                "orb": -300,
                "freq_khz": header["freq_khz"],
                "pol": header["pol"],
                "sr": header["sr"],
                "fec": header["fec"],
                "ns": "",
                "tsid": header["tsid"],
                "onid": header["onid"],
                "biss": False,
                "pids": [],
                "sys": header["sys"],
                "mod": header["mod"],
            })
            transponders.append(current)
            continue
        if current is None:
            continue
        text = " ".join(row)
        match = _STREAM_RE.search(text)
        if match:
            pid = int(match.group(1))
            if pid not in current.pids:
                current.pids.append(pid)
            if "BISS" in text:
                current.biss = True
    return transponders


def fetch_enosat(url=None, opener=None, timeout=20):
    if url is None:
        url = config.ENOSAT_URL
    if opener is None:
        def opener(u, timeout):
            return urllib.request.urlopen(u, timeout=timeout)
    response = opener(url, timeout)
    try:
        data = response.read()
    finally:
        close = getattr(response, "close", None)
        if close is not None:
            try:
                close()
            except Exception:
                pass
    if isinstance(data, bytes):
        return data.decode("utf-8", "replace")
    return data


def sync_enosat(transponders, url=None, opener=None):
    """Merge the Enosat chart into transponders (in place + returned).

    Returns (added, updated, parsed_count).
    """
    parsed = parse_enosat_html(fetch_enosat(url=url, opener=opener))
    added = 0
    updated = 0
    by_key = {}
    for tp in transponders:
        by_key[(tp.freq_khz, tp.pol, tp.sr)] = tp
    for new in parsed:
        if not new.pids:
            continue
        key = (new.freq_khz, new.pol, new.sr)
        existing = by_key.get(key)
        if existing is None:
            transponders.append(new)
            by_key[key] = new
            added += 1
            continue
        changed = False
        for pid in new.pids:
            if pid not in existing.pids:
                existing.pids.append(pid)
                changed = True
        if new.biss and not existing.biss:
            existing.biss = True
            changed = True
        if not existing.tsid and new.tsid:
            existing.tsid = new.tsid
            changed = True
        if not existing.onid and new.onid:
            existing.onid = new.onid
            changed = True
        if changed:
            updated += 1
    return added, updated, len(parsed)
