# -*- coding: utf-8 -*-
"""Minimal MPEG-TS SI parser for the decapsulated Abertis stream."""

import time
import urllib.request
from dataclasses import dataclass

VIDEO_TYPES = {0x01, 0x02, 0x1B, 0x24, 0x81}
AUDIO_TYPES = {0x03, 0x04, 0x0F, 0x11, 0x1C}
VIDEO_CODECS = {0x01: "MPEG1", 0x02: "MPEG2", 0x10: "MPEG4",
                0x1B: "H264", 0x24: "HEVC", 0x81: "VIDEO"}
AUDIO_CODECS = {0x03: "MPEG", 0x04: "MPEG", 0x0F: "AAC",
                0x11: "AAC", 0x1C: "AC3"}


@dataclass(frozen=True)
class Service:
    sid: int
    tsid: int
    onid: int
    namespace: int
    service_type: int
    name: str
    provider: str
    vpid: int | None
    apid: int | None
    pmt_pid: int | None
    vcodec: str = ""
    acodec: str = ""


def _iter_packets(data):
    start = 0
    limit = min(len(data), 188 * 3)
    for i in range(0, max(0, limit - 376)):
        if (data[i] == 0x47 and data[i + 188] == 0x47
                and data[i + 376] == 0x47):
            start = i
            break
    for i in range(start, len(data) - 187, 188):
        packet = data[i:i + 188]
        if packet[0] != 0x47:
            continue
        pid = ((packet[1] & 0x1F) << 8) | packet[2]
        pusi = bool(packet[1] & 0x40)
        afc = (packet[3] >> 4) & 3
        off = 4
        if afc in (2, 3):
            if off >= 188:
                continue
            off += 1 + packet[4]
        if afc in (0, 2) or off >= 188:
            continue
        yield pid, pusi, packet[off:]


def _drain(pid, buffer, out):
    while buffer:
        if buffer[0] == 0xFF:
            buffer.clear()
            return
        if len(buffer) < 3:
            return
        length = ((buffer[1] & 0x0F) << 8) | buffer[2]
        total = 3 + length
        if total > 4096:
            buffer.clear()
            return
        if len(buffer) < total:
            return
        out.append((pid, bytes(buffer[:total])))
        del buffer[:total]


def _collect_sections(data, pids, media=None):
    buffers = {pid: bytearray() for pid in pids}
    out = []
    for pid, pusi, payload in _iter_packets(data):
        if media is not None and pusi and payload.startswith(b"\x00\x00\x01"):
            media.add(pid)
        if pid not in pids:
            continue
        buffer = buffers[pid]
        if pusi:
            if not payload:
                continue
            pointer = payload[0]
            start = 1 + pointer
            if buffer:
                buffer.extend(payload[1:start])
                _drain(pid, buffer, out)
                buffer.clear()
            if start < len(payload):
                buffer.extend(payload[start:])
            _drain(pid, buffer, out)
        else:
            buffer.extend(payload)
            _drain(pid, buffer, out)
    return out


def _parse_pat(section):
    if len(section) < 8 or section[0] != 0x00:
        return None
    tsid = (section[3] << 8) | section[4]
    programs = []
    i = 8
    while i + 4 <= len(section) - 4:
        pnr = (section[i] << 8) | section[i + 1]
        pid = ((section[i + 2] & 0x1F) << 8) | section[i + 3]
        if pnr:
            programs.append((pnr, pid))
        i += 4
    return tsid, programs


def _parse_pmt(section):
    if len(section) < 12 or section[0] != 0x02:
        return None
    pnr = (section[3] << 8) | section[4]
    pcr = ((section[8] & 0x1F) << 8) | section[9]
    info_len = ((section[10] & 0x0F) << 8) | section[11]
    i = 12 + info_len
    streams = []
    while i + 5 <= len(section) - 4:
        stype = section[i]
        pid = ((section[i + 1] & 0x1F) << 8) | section[i + 2]
        es_len = ((section[i + 3] & 0x0F) << 8) | section[i + 4]
        streams.append((stype, pid))
        i += 5 + es_len
    return pnr, pcr, streams


def _parse_sdt(section):
    if len(section) < 11 or section[0] not in (0x42, 0x46):
        return None
    tsid = (section[3] << 8) | section[4]
    onid = (section[8] << 8) | section[9]
    services = {}
    i = 11
    while i + 5 <= len(section) - 4:
        sid = (section[i] << 8) | section[i + 1]
        loop_len = ((section[i + 3] & 0x0F) << 8) | section[i + 4]
        j = i + 5
        end = j + loop_len
        while j + 2 <= end and j + 2 <= len(section) - 4:
            tag = section[j]
            length = section[j + 1]
            value = section[j + 2:j + 2 + length]
            if tag == 0x48 and len(value) >= 3:
                stype = value[0]
                plen = value[1]
                provider = value[2:2 + plen]
                nlen = value[2 + plen] if 2 + plen < len(value) else 0
                name = value[3 + plen:3 + plen + nlen]
                services[sid] = (
                    stype,
                    provider.decode("latin-1", "replace").strip(),
                    name.decode("latin-1", "replace").strip(),
                )
            j += 2 + length
        i = end
    return tsid, onid, services


def parse_ts(data, namespace=0, require_media=False):
    media = set() if require_media else None
    sections = _collect_sections(data, {0x00, 0x11}, media)
    pat = None
    tables = {}
    for _pid, section in sections:
        if _pid == 0 and section[0] == 0x00:
            pat = _parse_pat(section)
        elif _pid == 17 and section[0] == 0x42:
            sdt = _parse_sdt(section)
            if sdt:
                tables.setdefault(sdt[0], (sdt[1], {}))[1].update(sdt[2])
    if pat is None:
        return []

    pat_tsid, programs = pat
    pmt_pids = {pid for _pnr, pid in programs}
    pmts = {}
    for pid, section in _collect_sections(data, pmt_pids):
        if section[0] != 0x02:
            continue
        parsed = _parse_pmt(section)
        if parsed is not None:
            pmts[parsed[0]] = (pid, parsed[2])

    sdt_onid, names = tables.get(pat_tsid, (0, {}))

    services = []
    for pnr, _pmt_pid in programs:
        if pnr not in pmts:
            continue
        pmt_pid, streams = pmts[pnr]
        if pmt_pid != _pmt_pid:
            continue
        stype, provider, name = names.get(pnr, (None, "", ""))
        if stype is None:
            stype = 1 if any(s in VIDEO_TYPES for s, _ in streams) else 2
        vpid = next((pid for s, pid in streams if s in VIDEO_TYPES), None)
        apid = next((pid for s, pid in streams if s in AUDIO_TYPES), None)
        if require_media:
            # A regional relay can advertise the whole mux but only carry
            # one programme. Require an actual PES start on this service.
            if stype in (2, 0x0A):
                stype = 2  # Enigma2 radio, including advanced-codec radio
                apid = next((pid for s, pid in streams if pid in media
                             and (s in AUDIO_TYPES or s == 0x06)), None)
                if apid is None:
                    continue
            elif vpid not in media:
                continue
        vtype = next((s for s, pid in streams if pid == vpid), None)
        atype = next((s for s, pid in streams if pid == apid), None)
        services.append(Service(
            sid=pnr,
            tsid=pat_tsid,
            onid=sdt_onid,
            namespace=int(namespace or 0),
            service_type=int(stype),
            name=name,
            provider=provider,
            vpid=vpid,
            apid=apid,
            pmt_pid=pmt_pid,
            vcodec=VIDEO_CODECS.get(vtype, ""),
            acodec=AUDIO_CODECS.get(atype, ""),
        ))
    return sorted(services, key=lambda s: s.sid)


def parse_url(url, timeout=15.0, max_bytes=6_000_000, opener=None,
              deadline=None):
    """Fetch a live TS and parse its SI tables.

    ``deadline`` bounds the total wall-clock time spent reading.  A live HTTP
    stream never reaches EOF, so an unbounded ``read()`` can block for minutes
    even though the socket timeout is short.  The parser only needs the first
    few hundred kilobytes (PAT/PMT/SDT), so stopping early is safe.
    """
    if opener is None:
        def opener(url, timeout):
            return urllib.request.urlopen(url, timeout=timeout)
    response = opener(url, timeout)
    try:
        if deadline is None:
            data = response.read(max_bytes)
        else:
            # The deadline windows the capture once data actually starts
            # flowing (first chunk), not from parse start: tuner/astra
            # startup latency (seconds) must not eat the capture window.
            chunks = []
            total = 0
            end = None
            while total < max_bytes:
                if end is not None and time.monotonic() >= end:
                    break
                chunk = response.read(min(65536, max_bytes - total))
                if not chunk:
                    break
                if end is None:
                    end = time.monotonic() + deadline
                chunks.append(chunk)
                total += len(chunk)
            data = b"".join(chunks)
    finally:
        close = getattr(response, "close", None)
        if close is not None:
            try:
                close()
            except Exception:
                pass
    return parse_ts(data, require_media=True)
