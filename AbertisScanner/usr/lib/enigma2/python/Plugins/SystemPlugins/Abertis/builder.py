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
    if not key and fb.get("key"):
        key = fb["key"]
    t2mi = bool(fb.get("t2mi")) or (tp is not None and tp.kind == "t2mi")
    return Feed(
        pid=int(pid),
        sid=sid,
        tsid=parsed["tsid"],
        onid=parsed["onid"],
        namespace=parsed["namespace"],
        data_pid=int(pid),
        pmt_pid=fb.get("pmt_pid"),
        key=key,
        t2mi=t2mi,
        plp=fb.get("plp") if fb.get("plp") is not None else (0 if t2mi else None),
        pnr=fb.get("pnr") if fb.get("pnr") is not None else (0 if t2mi else None),
        t2mi_pid=fb.get("t2mi_pid") if fb.get("t2mi_pid") is not None else (
            int(pid) if t2mi else None),
        tp=tp,
        scan_name=name or "",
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
        if tp.kind == "mis":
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


def _has_native_inner(native):
    for _name, ref in native:
        parsed = parse_ref(ref)
        if parsed is not None and bouquet_mod.is_content_type(parsed["type"]):
            return True
    return False


def _dedupe(services):
    seen = set()
    out = []
    for service, feed in services:
        # Identity is (sid, tsid, onid, type): the same inner service seen
        # via two carriers (e.g. national feeds 2050 and 2270) must only
        # enter the bouquet once, whatever the feed/name.
        key = (service.sid, service.tsid, service.onid, service.service_type)
        if key in seen:
            continue
        seen.add(key)
        out.append((service, feed))
    return out


def feed_url(feed, port=config.ASTRA_PORT):
    url = "http://127.0.0.1:%d/abertis/pid%d" % (port, feed.pid)
    if feed.t2mi:
        url += "plp%d" % (feed.plp if feed.plp is not None else 0)
    return url


def _parse(parser, url, timeout, deadline, max_bytes):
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


def _feed_limits(feed, deadline, max_bytes):
    if getattr(feed, "t2mi", False):
        return (max(deadline, T2MI_MIN_DEADLINE),
                max(max_bytes, T2MI_MIN_BYTES))
    return deadline, max_bytes


def _parse_feed_mode(feed, mode, astra, parser, conf, port, manifest,
                     astra_bin, pidfile, log, timeout, deadline, max_bytes,
                     settle):
    """Run one astra mode (plain/BISS/T2-MI) and parse its HTTP output."""
    working = feed if feed.t2mi else replace(feed, use_biss=mode)
    feed_deadline, feed_bytes = _feed_limits(feed, deadline, max_bytes)
    astra_mod.write_conf_text(conf, astra_mod.build_conf(
        [working], port=port, biss=mode))
    astra.stop(pidfile, conf)
    time.sleep(settle)
    if astra.start(astra_bin, conf, pidfile, log) != 0:
        astra.stop(pidfile, conf)
        return working, [], "astra did not start"
    try:
        wait = getattr(astra, "wait_ready", None)
        if wait is not None and not wait(port, timeout=6.0):
            return working, [], "astra HTTP port not ready"
        if getattr(working, "t2mi", False):
            time.sleep(T2MI_SETTLE)
        try:
            parsed = _parse(parser, feed_url(feed, port), timeout,
                            feed_deadline, feed_bytes)
            return working, parsed, None
        except Exception as exc:
            return working, [], exc
    finally:
        astra.stop(pidfile, conf)
        time.sleep(min(settle, 1.0))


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
    stop_image = getattr(astra, "stop_image", None)
    if stop_image is not None:
        try:
            stop_image()
        except Exception:
            pass
    _log("extract: feeds=%s" % ",".join(str(f.pid) for f in feeds))
    for feed in feeds:
        try:
            feeds_mod.ensure_feed_service(lamedb, feed, manifest)
        except Exception as exc:
            result.errors.append("%d: lamedb %s" % (feed.pid, exc))
            _log("feed %d: lamedb error: %s" % (feed.pid, exc))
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

    def _run_batch(batch, deadline_override, progress_cb=None):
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
            # safe).  Each chunk keeps the proven per-feed
            # "#biss on input, then pipe" chain, one astra start for up
            # to 4 feeds.
            for start in range(0, len(group), 4):
                chunk = group[start:start + 4]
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
                        results[working.pid] = (
                            working, [], "astra did not start")
                    continue
                try:
                    wait = getattr(astra, "wait_ready", None)
                    if wait is not None and not wait(port, timeout=6.0):
                        for working in workings:
                            results[working.pid] = (
                                working, [], "astra HTTP port not ready")
                        continue
                    if any(working.t2mi for working in workings):
                        time.sleep(T2MI_SETTLE)

                    def parse_one(working):
                        feed_deadline, feed_bytes = _feed_limits(
                            working, deadline_override, max_bytes)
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
                            results[working.pid] = (working, parsed, error)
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
        working, parsed, error = results.get(
            feed.pid, (feed, [], "no result"))
        good = _named(parsed)
        label = "t2mi" if mode is None else ("biss" if mode else "plain")
        if good:
            chosen[feed.pid] = (working, good)
            _log("feed %d: %s mode detected %d named services" % (
                feed.pid, label, len(good)))
        else:
            errors[feed.pid] = error
            _log("feed %d: %s mode no named services%s" % (
                feed.pid, label,
                " (%s)" % error if error is not None else ""))

    # Plain fallback only for BISS feeds that failed: some broadcasters
    # leave the outer mux clear even when the scan flags it BISS.
    fallback = [(feed, False) for feed, mode in initial
                if feed.pid not in chosen and mode is True
                and not _timed_out(errors.get(feed.pid))]
    if fallback:
        _log("extract: plain fallback for %s" % ",".join(
            str(feed.pid) for feed, _ in fallback))
        fb_results = _run_batch(fallback, deadline)
        for feed, _mode in fallback:
            working, parsed, error = fb_results.get(
                feed.pid, (feed, [], "no result"))
            good = _named(parsed)
            if good:
                chosen[feed.pid] = (working, good)
                _log("feed %d: plain fallback detected %d named services" % (
                    feed.pid, len(good)))
            else:
                errors[feed.pid] = error
                _log("feed %d: plain fallback no named services%s" % (
                    feed.pid,
                    " (%s)" % error if error is not None else ""))

    # Tuner-release grace for the first feed only when nothing succeeded:
    # if other feeds parsed, the tuner/streamserver is healthy and retrying
    # only slows the scan down.
    if feeds and not chosen and feeds[0].pid not in chosen:
        first = feeds[0]
        first_mode = initial[0][1]
        _log("feed %d: retrying with longer deadline" % first.pid)
        time.sleep(2.0)
        working, parsed, error = _parse_feed_mode(
            first, first_mode, astra, parser, conf, port, manifest,
            astra_bin, pidfile, log, timeout, deadline * 2, max_bytes,
            settle)
        good = _named(parsed)
        if good:
            chosen[first.pid] = (working, good)
            _log("feed %d: retry detected %d named services" % (
                first.pid, len(good)))
        else:
            errors[first.pid] = error

    for feed in feeds:
        entry = chosen.get(feed.pid)
        if entry is None:
            result.feeds_failed.append(feed.pid)
            error = errors.get(feed.pid)
            result.errors.append("%d: no named services%s" % (
                feed.pid, " (%s)" % error if error is not None else ""))
            _log("feed %d: no named services (carrier only)" % feed.pid)
            continue
        working, good = entry
        result.feeds_ok.append(feed.pid)
        result.ok_feeds.append(working)
        for service in good:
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
    if tp.kind == "mis":
        result.native = list(scanned)
        _log("tp %s: MIS native services=%d" % (tp.name, len(result.native)))
        return result
    feeds, native = build_feeds_for_tp(tp, scanned, pnr, fallback, cw_by_sid)
    if tp.kind == "t2mi" and _has_native_inner(native):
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
        if pid is None or pid in seen:
            continue
        seen.add(pid)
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
        pid = getattr(feed, "pid", None)
        if pid in seen:
            continue
        seen.add(pid)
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
