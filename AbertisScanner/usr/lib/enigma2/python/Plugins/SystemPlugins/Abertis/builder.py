# -*- coding: utf-8 -*-
"""Extraction engine for one transponder (or auto-detected feeds).

Scan flow: the native scan (scanctrl) delivers the outer services;
this engine clones type-1 carrier services into lamedb, decapsulates each
carrier with the private astra (BISS two-stage or T2-MI chain, both proven
on OpenATV), parses the inner SI tables for the real names and returns
(service, feed) pairs for the per-satellite bouquet.  Native inner
services delivered directly by an OE-A T2-MI/MIS scan are passed through.
"""

import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field, replace

from . import astracore as astra_mod
from . import bouquet as bouquet_mod
from . import config
from . import e2 as e2_mod
from . import feeds as feeds_mod
from . import keys as keys_mod
from . import parser as parser_mod
from .tpdata import Feed


@dataclass
class ExtractResult:
    services: list = field(default_factory=list)   # [(Service, Feed)]
    native: list = field(default_factory=list)     # [(name, ref)]
    feeds_ok: list = field(default_factory=list)   # pids
    ok_feeds: list = field(default_factory=list)   # working Feed objects
    feeds_failed: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    feeds: list = field(default_factory=list)
    blocked: str = ""


def _log(message):
    try:
        with open(config.LOG, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), message))
    except Exception:
        pass


def parse_ref(ref):
    """Parse '1:0:C:CC6:EA76:1:CE40000:0:0:0:' -> dict or None."""
    parts = (ref or "").split(":")
    if len(parts) < 7:
        return None
    try:
        return {
            "type": int(parts[2], 16),
            "sid": int(parts[3], 16),
            "tsid": int(parts[4], 16),
            "onid": int(parts[5], 16),
            "namespace": int(parts[6], 16) if parts[6] else 0,
        }
    except ValueError:
        return None


def _is_data_service(parsed):
    return parsed is not None and bouquet_mod.is_data_type(parsed["type"])


def _fallback_indexes(fallback):
    by_sid = {}
    for pid, data in (fallback or {}).items():
        if data.get("sid") is not None:
            by_sid[int(data["sid"])] = data
    return by_sid


def _make_feed(tp, parsed, pid, name, cw_by_sid, fallback):
    fb = (fallback or {}).get(int(pid), {})
    sid = parsed["sid"]
    key = None
    if cw_by_sid and sid in cw_by_sid:
        key = cw_by_sid[sid]
    alt_key = None
    if not key and fb.get("key"):
        key = fb["key"]
    elif key and fb.get("key") and fb["key"].upper() != key.upper():
        alt_key = fb["key"]
    t2mi = bool(fb.get("t2mi")) or (tp is not None and tp.kind == "t2mi")
    route_id = None
    if tp is None:
        route_id = "n%08X_%04X_%04X_%04X" % (
            int(parsed["namespace"]) & 0xFFFFFFFF,
            int(parsed["tsid"]) & 0xFFFF,
            int(parsed["onid"]) & 0xFFFF,
            int(parsed["sid"]) & 0xFFFF)
    return Feed(
        pid=int(pid),
        sid=sid,
        tsid=parsed["tsid"],
        onid=parsed["onid"],
        namespace=parsed["namespace"],
        data_pid=int(pid),
        pmt_pid=fb.get("pmt_pid"),
        key=key,
        alt_key=alt_key,
        t2mi=t2mi,
        plp=fb.get("plp") if fb.get("plp") is not None else (0 if t2mi else None),
        pnr=fb.get("pnr") if fb.get("pnr") is not None else (0 if t2mi else None),
        t2mi_pid=fb.get("t2mi_pid") if fb.get("t2mi_pid") is not None else (
            int(pid) if t2mi else None),
        tp=tp,
        scan_name=name or "",
        route_id=route_id,
    )


def build_feeds_for_tp(tp, scanned, pnr, fallback, cw_by_sid):
    """Split scanned [(name, ref)] into (feeds, native, carriers)."""
    fallback_by_sid = _fallback_indexes(fallback)
    feeds = []
    native = []
    carriers = []
    for name, ref in scanned:
        parsed = parse_ref(ref)
        if parsed is None:
            continue
        if tp.kind in ("mis", "dvb"):
            native.append((name, ref))
            continue
        if tp.kind == "biss":
            pid = None
            if pnr is not None:
                pid = pnr.carrier_data_pid(parsed["sid"])
            if pid is None and parsed["sid"] in fallback_by_sid:
                pid = int(fallback_by_sid[parsed["sid"]].get("pid")
                          or fallback_by_sid[parsed["sid"]].get("data_pid")
                          or 0) or None
            if pid is not None and _is_data_service(parsed):
                carriers.append((name, ref, parsed, int(pid)))
            else:
                native.append((name, ref))
            continue
        # t2mi: data services are the carriers, everything else native
        if _is_data_service(parsed):
            # SES Ukraine carries ordinary TV alongside two direct T2-MI
            # services. SID 800 carries 4096; SID 801 carries 4097.
            if (tp.orb == 48 and tp.freq_khz == 12073000 and tp.pol == "H"
                    and (parsed["onid"], parsed["tsid"]) == (85, 4219)):
                pid = {800: 4096, 801: 4097}.get(parsed["sid"])
                if pid in tp.pids and pid == tp.t2mi_pid and not feeds:
                    feed = _make_feed(tp, parsed, pid, name, cw_by_sid, {})
                    feeds.append(replace(feed, direct_t2mi=True, plp=tp.t2mi_plp_id))
                continue
            carriers.append((name, ref, parsed, None))
        else:
            native.append((name, ref))

    if tp.kind == "t2mi" and carriers:
        ordered_pids = sorted(tp.pids) if tp.pids else []
        ordered_carriers = sorted(carriers, key=lambda item: item[2]["sid"])
        for index, (name, ref, parsed, _pid) in enumerate(ordered_carriers):
            if index < len(ordered_pids):
                pid = ordered_pids[index]
            elif ordered_pids:
                pid = ordered_pids[0]
            else:
                pid = 4096
            carriers[index] = (name, ref, parsed, int(pid))

    for name, ref, parsed, pid in carriers:
        feeds.append(_make_feed(tp, parsed, pid, name, cw_by_sid, fallback))
    feeds.sort(key=lambda feed: feed.pid)
    return feeds, native


def cached_carriers(tp, lamedb, pnr, fallback):
    try:
        refs = feeds_mod.outer_data_refs(lamedb, tp)
        feeds, native = build_feeds_for_tp(tp, refs, pnr, fallback, {})
    except (OSError, ValueError, TypeError):
        return []
    if native or not set(tp.pids).issubset({feed.pid for feed in feeds}):
        return []
    return refs


_REGIONS = frozenset((
    "Extremadura", "La Rioja", "Murcia", "Valencia", "Navarra", "Asturias",
    "Aragón", "Aragon", "Cantabria", "Baleares", "CLM", "Andalucía", "Andalucia",
    "CyL", "Canarias", "País Vasco", "Pais Vasco", "Galicia", "Madrid",
    "RGE Cat", "Catalunya", "Tenerife", "Las Palmas",
))


def _regional_service(service, feed, pnr):
    """Qualify a live name only when carrier, PID, programme and name agree."""
    if not pnr or feed.namespace >> 16 != 3300:
        return service
    name = service.name.strip()
    # Regional relays can broadcast the national SID and name verbatim.
    # Qualify only validated live TV, never create a service from the map.
    region = {303: "Canarias", 8005: "Canarias", 420: "País Vasco",
              8001: "Madrid", 8006: "Catalunya", 2521: "Baleares"}.get(feed.pid)
    if region and service.service_type != 2 and not name.casefold().endswith(region.casefold()):
        return replace(service, name=name + " " + region)
    for item in pnr.mappings:
        if (item.data_pid, item.biss_sid, item.inner_pnr) != (feed.pid, feed.sid, service.sid):
            continue
        label = re.sub(r"\s*(?:\[\d+\]|\(\d+\))$", "", item.name).strip()
        label = " ".join(label.split())
        region = label[len(name):].strip()
        if region in _REGIONS and label.casefold().startswith(name.casefold() + " "):
            return replace(service, name=name + " " + region)
    return service


def _has_native_inner(native, feeds=()):
    if any(feed.direct_t2mi for feed in feeds):
        return False
    for _name, ref in native:
        parsed = parse_ref(ref)
        if parsed is not None and bouquet_mod.is_content_type(parsed["type"]):
            return True
    return False


def _dedupe(services):
    seen = set()
    out = []
    for service, feed in services:
        # National duplicates collapse, but regional names can share DVB IDs.
        key = (service.sid, service.tsid, service.onid, service.service_type,
               service.name.strip().casefold())
        if key in seen:
            continue
        seen.add(key)
        out.append((service, feed))
    return out


def feed_url(feed, port=config.ASTRA_PORT):
    return "http://127.0.0.1:%d/abertis/%s" % (
        port, astra_mod.feed_route_path(feed))


def _parse(parser, url, timeout, deadline, max_bytes):
    if parser is parser_mod:
        diagnostics = {}
        services = parser.parse_url(url, timeout=timeout, deadline=deadline,
                                    max_bytes=max_bytes, diagnostics=diagnostics)
        if diagnostics.get("reason") != "ok":
            _log("capture %s: %s" % (url.rsplit("/", 1)[-1], diagnostics))
        return services
    try:
        return parser.parse_url(url, timeout=timeout, deadline=deadline,
                                max_bytes=max_bytes)
    except TypeError:
        pass
    try:
        return parser.parse_url(url, timeout=timeout, max_bytes=max_bytes)
    except TypeError:
        return parser.parse_url(url, timeout=timeout)


# The T2-MI pipe/decap chain needs a few seconds before the inner transport
# appears.  A 2 MB/5 s capture can stop on the 35 Mbit/s outer common PLP
# before the first inner SDT (live 12583 V: PNR fallback was used although
# the chain worked).  Read a larger window for those feeds only.
T2MI_MIN_BYTES = 20_000_000
T2MI_MIN_DEADLINE = 9.0
T2MI_SETTLE = 5.0


def _batch_size(retry=False):
    # Keep two simultaneous streamserver inputs on 32-bit receivers: they
    # have less RAM/CPU headroom (e.g. 1 GB SF4008 with reserved vmalloc)
    # and a reboot during the second TP was traced to heavy parallel work.
    return 2 if retry or sys.maxsize < 2**32 else 4


def _feed_limits(feed, deadline, max_bytes):
    if getattr(feed, "t2mi", False):
        return (max(deadline, T2MI_MIN_DEADLINE),
                max(max_bytes, T2MI_MIN_BYTES))
    return deadline, max_bytes


def _astra_missing():
    for path in (config.ASTRA_BIN, config.ABERTIS_TOOL):
        if not path or not os.path.isfile(path) or not os.access(path, os.X_OK):
            return path
    return None


def extract_feeds(feeds, lamedb=config.LAMEDB, manifest=config.MANIFEST,
                  conf=config.SCAN_CONF, port=config.ASTRA_PORT,
                  timeout=5.0, settle=1.0, astra_bin=config.ASTRA_BIN,
                  pidfile=config.ASTRA_PID, log=config.ASTRA_LOG,
                  astra=astra_mod, parser=parser_mod, keys=keys_mod, e2=e2_mod,
                  progress=None, cancel_event=None, deadline=5.0,
                  max_bytes=2_000_000, on_service=None, pnr=None):
    """Decapsulate + parse each feed.  Caller writes bouquets/final astra."""
    result = ExtractResult(feeds=list(feeds))
    if not feeds:
        return result
    if astra is astra_mod:
        missing = _astra_missing()
        if missing:
            result.blocked = "Astra-SM missing"
            result.feeds_failed = [feed.pid for feed in feeds]
            result.errors.append("Astra-SM missing: %s" % missing)
            _log("extract: Astra-SM missing (%s); install astra-sm" % missing)
            return result
    stop_image = getattr(astra, "stop_image", None)
    if stop_image is not None:
        try:
            stop_image()
        except Exception:
            pass
    _log("extract: feeds=%s" % ",".join(str(f.pid) for f in feeds))
    try:
        feeds_mod.ensure_feed_services(lamedb, feeds, manifest)
    except Exception as exc:
        _log("batch lamedb error: %s; retrying separately" % exc)
        for feed in feeds:
            try:
                feeds_mod.ensure_feed_service(lamedb, feed, manifest)
            except Exception as error:
                result.errors.append("%d: lamedb %s" % (feed.pid, error))
    try:
        e2.reload_services()
        time.sleep(0.5)
    except Exception as exc:
        _log("extract: service reload failed: %s" % exc)

    # BISS descrambling for extraction and playback is done by the
    # embedded private astra (#biss= CWs from SoftCam.Key when present,
    # else the embedded fallback table; names also parse from the raw
    # stream).  OSCam is never queried or restarted here.
    _log("extract: integrated astra BISS, no OSCam required")
    for feed in feeds:
        if not feed.key and not feed.t2mi:
            _log("feed %d: no BISS key available, names from raw stream only"
                 % feed.pid)

    # One astra instance per batch, parsed concurrently: the previous code
    # restarted astra (and waited settle) for every feed and every fallback,
    # which made a 12-TP scan take ~20 minutes.  Feeds on the same TP share
    # the same tuner/mux, so a single astra start is enough.
    initial = []
    for feed in feeds:
        if feed.t2mi:
            mode = None
        elif feed.key:
            mode = True
        else:
            mode = False
        initial.append((feed, mode))

    def _named(parsed):
        return [service for service in parsed
                if (service.name or "").strip()
                 and service.service_type < 0x80
                 and (service.vpid is not None or service.apid is not None)]

    def _timed_out(error):
        return error is not None and "timed out" in str(error).lower()

    def _key(feed):
        return astra_mod.feed_route_path(feed)

    def _run_batch(batch, deadline_override, progress_cb=None, retry=False):
        results = {}
        if not batch:
            return results
        groups = {}
        for feed, mode in batch:
            key = (feed.namespace, feed.tsid, feed.onid, bool(feed.t2mi))
            groups.setdefault(key, []).append((feed, mode))
        for group in groups.values():
            # The streamserver accepts a limited number of concurrent
            # service streams (8 simultaneous inputs failed live, 4 is
            # safe on 64-bit; 2 on 32-bit to leave memory/CPU headroom).
            # Each chunk keeps the proven per-feed "#biss on input, then
            # pipe" chain, one astra start per chunk.
            size = _batch_size(retry)
            for start in range(0, len(group), size):
                if cancel_event is not None and cancel_event.is_set():
                    return results
                chunk = group[start:start + size]
                workings = [feed if feed.t2mi else replace(feed, use_biss=mode)
                            for feed, mode in chunk]
                _log("extract: batch feeds=%s" % ",".join(
                    str(working.pid) for working in workings))
                parts = [astra_mod.HEADER % port]
                for feed, mode in chunk:
                    parts.append(astra_mod.feed_blocks(
                        feed, port=port, tool=config.ABERTIS_TOOL,
                        biss=mode))
                astra_mod.write_conf_text(conf, "\n".join(parts))
                astra.stop(pidfile, conf)
                time.sleep(settle)
                if astra.start(astra_bin, conf, pidfile, log) != 0:
                    astra.stop(pidfile, conf)
                    for working in workings:
                        results[_key(working)] = (
                            working, [], "astra did not start")
                    continue
                try:
                    wait = getattr(astra, "wait_ready", None)
                    if wait is not None and not wait(port, timeout=6.0):
                        for working in workings:
                            results[_key(working)] = (
                                working, [], "astra HTTP port not ready")
                        continue
                    if any(working.t2mi for working in workings):
                        time.sleep(T2MI_SETTLE)

                    def parse_one(working):
                        feed_deadline, feed_bytes = _feed_limits(
                            working, deadline_override, max_bytes)
                        if retry:
                            feed_bytes = max(feed_bytes, 8_000_000)
                        try:
                            parsed = _parse(
                                parser, feed_url(working, port), timeout,
                                feed_deadline, feed_bytes)
                            return working, parsed, None
                        except Exception as exc:
                            return working, [], exc

                    total = len(workings)
                    done = 0
                    with ThreadPoolExecutor(max_workers=min(4, total)) as pool:
                        futures = [pool.submit(parse_one, working)
                                   for working in workings]
                        for future in as_completed(futures):
                            working, parsed, error = future.result()
                            results[_key(working)] = (working, parsed, error)
                            done += 1
                            if progress_cb is not None:
                                try:
                                    progress_cb(working.pid, done, total)
                                except Exception:
                                    pass
                finally:
                    astra.stop(pidfile, conf)
                    time.sleep(min(settle, 1.0))
        return results

    if cancel_event is not None and cancel_event.is_set():
        _log("extract: cancelled before start")
        return result

    results = _run_batch(initial, deadline, progress)
    chosen = {}
    errors = {}
    for feed, mode in initial:
        key = _key(feed)
        working, parsed, error = results.get(
            key, (feed, [], "no result"))
        good = _named(parsed)
        label = "t2mi" if mode is None else ("biss" if mode else "plain")
        if good:
            chosen[key] = (working, good)
            _log("feed %d: %s mode detected %d named services" % (
                feed.pid, label, len(good)))
        else:
            errors[key] = error
            _log("feed %d: %s mode no named services%s" % (
                feed.pid, label,
                " (%s)" % error if error is not None else ""))

    # Plain fallback only for BISS feeds that failed: some broadcasters
    # leave the outer mux clear even when the scan flags it BISS.
    fallback = [(feed, False) for feed, mode in initial
                if _key(feed) not in chosen and mode is True
                and not _timed_out(errors.get(_key(feed)))]
    if fallback:
        _log("extract: plain fallback for %s" % ",".join(
            str(feed.pid) for feed, _ in fallback))
        fb_results = _run_batch(fallback, deadline)
        for feed, _mode in fallback:
            key = _key(feed)
            working, parsed, error = fb_results.get(
                key, (feed, [], "no result"))
            good = _named(parsed)
            if good:
                chosen[key] = (working, good)
                _log("feed %d: plain fallback detected %d named services" % (
                    feed.pid, len(good)))
            else:
                errors[key] = error
                _log("feed %d: plain fallback no named services%s" % (
                    feed.pid,
                    " (%s)" % error if error is not None else ""))

    # A user's SoftCam key can belong to another service with the same SID.
    # Retry failed carriers once with the catalogue key before giving up.
    key_retry = [(replace(feed, key=feed.alt_key, use_biss=True), True)
                 for feed, _mode in initial
                 if _key(feed) not in chosen and getattr(feed, "alt_key", None)]
    if key_retry and not (cancel_event and cancel_event.is_set()):
        _log("extract: key fallback for %s" % ",".join(
            str(feed.pid) for feed, _ in key_retry))
        for key, (working, parsed, error) in _run_batch(
                key_retry, deadline).items():
            good = _named(parsed)
            if good:
                chosen[key] = (working, good)
                _log("feed %d: fallback key detected %d named services" % (
                    working.pid, len(good)))
            else:
                errors[key] = error

    # At 24 Mbit/s 2 MB covers <0.7 s. A late SDT can be missed even
    # when another PID on this mux succeeded. Retry only missing inputs.
    retry = [(feed, mode) for feed, mode in initial if _key(feed) not in chosen]
    if retry and not (cancel_event and cancel_event.is_set()):
        _log("extract: extended retry %s" % [f.pid for f, _ in retry])
        if not chosen:
            time.sleep(2.0)
        for key, (working, parsed, error) in _run_batch(
                retry, deadline * 2, retry=True).items():
            good = _named(parsed)
            if good:
                chosen[key] = (working, good)
                _log("feed %d: retry detected %d named services" % (
                    working.pid, len(good)))
            else:
                errors[key] = error

    for feed in feeds:
        key = _key(feed)
        entry = chosen.get(key)
        if entry is None:
            result.feeds_failed.append(feed.pid)
            error = errors.get(key)
            result.errors.append("%d: no named services%s" % (
                feed.pid, " (%s)" % error if error is not None else ""))
            _log("feed %d: no named services (carrier only)" % feed.pid)
            continue
        working, good = entry
        result.feeds_ok.append(feed.pid)
        result.ok_feeds.append(working)
        for service in good:
            service = _regional_service(service, working, pnr)
            result.services.append((service, working))
            if on_service is not None:
                try:
                    on_service(service, working)
                except Exception:
                    pass
        _log("feed %d: ok, %d named services" % (feed.pid, len(good)))

    result.services = _dedupe(result.services)
    _log("extract: ok=%s failed=%s services=%d" % (
        result.feeds_ok, result.feeds_failed, len(result.services)))
    return result


def extract_tp(tp, scanned, pnr, fallback, cw_by_sid, **kwargs):
    """Full per-transponder extraction after the native scan."""
    result = ExtractResult()
    _log("tp %s kind=%s scanned=%d" % (tp.name, tp.kind, len(scanned)))
    if tp.kind in ("mis", "dvb"):
        result.native = list(scanned)
        _log("tp %s: native %s services=%d" % (
            tp.name, tp.kind.upper(), len(result.native)))
        return result
    feeds, native = build_feeds_for_tp(tp, scanned, pnr, fallback, cw_by_sid)
    if tp.kind == "t2mi" and _has_native_inner(native, feeds):
        result.native = native
        _log("tp %s: OE-A delivered native T2-MI inner services=%d" % (
            tp.name, len(native)))
        return result
    result.native = native
    if not feeds:
        result.errors.append("%s: no carrier feeds identified" % tp.name)
        _log("tp %s: no carrier feeds" % tp.name)
        return result
    extracted = extract_feeds(feeds, pnr=pnr, **kwargs)
    result.services = extracted.services
    result.feeds_ok = extracted.feeds_ok
    result.ok_feeds = extracted.ok_feeds
    result.feeds_failed = extracted.feeds_failed
    result.errors = extracted.errors
    result.feeds = extracted.feeds
    return result


def auto_detect_feeds(lamedb=config.LAMEDB, pnr=None, fallback=None,
                      cw_by_sid=None):
    """Auto-Detect lamedb mode: feeds from existing Abertis lamedb blocks."""
    fallback = fallback or {}
    blocks = feeds_mod.discover_data_services(lamedb)
    feeds = []
    seen = set()
    for sid, namespace, tsid, onid, _type, name, _provider in blocks:
        pid = None
        if name.startswith("Abertis PID "):
            try:
                pid = int(name.split()[-1])
            except Exception:
                pid = None
        if pid is None and pnr is not None:
            pid = pnr.carrier_data_pid(sid)
        if pid is None and sid in _fallback_indexes(fallback):
            fb = _fallback_indexes(fallback)[sid]
            pid = int(fb.get("pid") or fb.get("data_pid") or 0) or None
        if pid is None:
            continue
        outer_key = (sid, namespace, tsid, onid, pid)
        if outer_key in seen:
            continue
        seen.add(outer_key)
        parsed = {"sid": sid, "tsid": tsid, "onid": onid,
                  "namespace": namespace}
        feeds.append(_make_feed(None, parsed, pid, name, cw_by_sid, fallback))
    feeds.sort(key=lambda feed: feed.pid)
    return feeds


def finalize(feeds_ok, conf=config.ASTRA_CONF, port=config.ASTRA_PORT,
             settle=1.0, astra_bin=config.ASTRA_BIN,
             pidfile=config.ASTRA_PID, log=config.ASTRA_LOG,
             astra=astra_mod, manifest=config.MANIFEST):
    """Leave the private astra running with all successfully extracted feeds."""
    unique = []
    seen = set()
    for feed in feeds_ok or []:
        try:
            key = astra_mod.feed_route_path(feed)
        except Exception:
            key = getattr(feed, "pid", None)
        if key in seen:
            continue
        seen.add(key)
        unique.append(feed)
    feeds_ok = unique
    if not feeds_ok:
        try:
            astra.stop(pidfile, conf)
        except Exception:
            pass
        return False
    astra.write_conf(conf, list(feeds_ok), port=port, manifest_path=manifest)
    astra.stop(pidfile, conf)
    time.sleep(settle)
    if astra.start(astra_bin, conf, pidfile, log) != 0:
        _log("finalize: astra did not start")
        return False
    wait = getattr(astra, "wait_ready", None)
    if wait is not None and not wait(port, timeout=6.0):
        _log("finalize: astra HTTP port not ready")
        return False
    _log("finalize: astra running feeds=%s" % ",".join(
        str(f.pid) for f in feeds_ok))
    return True
