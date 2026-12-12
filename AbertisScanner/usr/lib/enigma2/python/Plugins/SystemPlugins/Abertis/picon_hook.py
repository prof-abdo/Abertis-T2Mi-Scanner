# -*- coding: utf-8 -*-
"""Defensive picon fallback for Abertis inner services (OE-A).

The DreamOS original wraps PiconResolver.getPngName.  OE-A exposes picon
lookup differently per version, so every import/wrap here is best-effort:
if the target method cannot be found the hook is a no-op and normal picon
rendering is untouched.  Inner services are resolved to picon candidates
through abertis_pnr.conf (inner sid -> carrier) when possible.
"""

import os
import re
import time

from . import config

_INSTALLED = False
_ORIGINAL = None
_TARGET = None
_PNR = None


def _log(message):
    try:
        with open(config.LOG, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), message))
    except Exception:
        pass


def _pnr():
    global _PNR
    if _PNR is None:
        try:
            from .tpdata import PnrIndex
            _PNR = PnrIndex.load(config.PNR_CONF)
        except Exception:
            _PNR = False
    return _PNR or None


def _parse_ref(ref):
    parts = (ref or "").split(":")
    if len(parts) < 7:
        return None
    try:
        return {
            "sid": int(parts[3], 16),
            "tsid": int(parts[4], 16),
            "onid": int(parts[5], 16),
            "namespace": int(parts[6], 16) if parts[6] else 0,
        }
    except ValueError:
        return None


def _picon_dirs():
    dirs = []
    try:
        from Tools.Directories import resolveFilename, SCOPE_SKIN_IMAGE
        dirs.append(resolveFilename(SCOPE_SKIN_IMAGE))
    except Exception:
        pass
    dirs.extend(["/usr/share/enigma2/picon", "/media/hdd/picon",
                 "/media/usb/picon", "/data/picon"])
    seen = []
    for directory in dirs:
        if directory and directory not in seen:
            seen.append(directory)
    return seen


def _candidates(parsed):
    cands = []
    sid = parsed["sid"]
    tsid = parsed["tsid"]
    onid = parsed["onid"]
    ns = parsed["namespace"]
    names = [
        "%x_%x_%x_%x" % (sid, tsid, onid, ns),
        "%x_%x_%x" % (sid, tsid, onid),
        "%x" % sid,
    ]
    pnr = _pnr()
    if pnr is not None:
        mapping = pnr.mapping(ns, tsid, onid, sid)
        if mapping is not None and mapping.biss_sid:
            names.append("%x_%x_%x_%x" % (mapping.biss_sid, tsid, onid, ns))
            names.append("%x_%x_%x" % (mapping.biss_sid, tsid, onid))
            names.append("%x" % mapping.biss_sid)
        if mapping is not None and mapping.inner_pnr:
            names.append("%x" % mapping.inner_pnr)
    for name in names:
        cands.append(name + ".png")
    return cands


def resolve_abertis_picon(ref):
    parsed = _parse_ref(ref)
    if parsed is None:
        return None
    for directory in _picon_dirs():
        for candidate in _candidates(parsed):
            path = os.path.join(directory, candidate)
            if os.path.exists(path):
                return path
    return None


def _wrapped_get_picon_name(self, *args, **kwargs):
    result = _ORIGINAL(self, *args, **kwargs)
    if result and "picon_default" not in str(result):
        return result
    ref = None
    for arg in args:
        text = str(arg)
        if ":" in text:
            ref = text
            break
    if ref is None and kwargs:
        for value in kwargs.values():
            if ":" in str(value):
                ref = str(value)
                break
    if ref:
        found = resolve_abertis_picon(ref)
        if found:
            return found
    return result


def install_hook():
    global _INSTALLED, _ORIGINAL, _TARGET
    if _INSTALLED:
        return True
    targets = []
    try:
        from Components.Picon import Picon
        targets.append(Picon)
    except Exception:
        Picon = None
    for cls in targets:
        for method_name in ("getPiconName", "findPicon", "getPngName"):
            method = getattr(cls, method_name, None)
            if callable(method):
                _ORIGINAL = method
                _TARGET = (cls, method_name)
                try:
                    setattr(cls, method_name, _wrapped_get_picon_name)
                    _INSTALLED = True
                    _log("picon hook installed on %s.%s" % (
                        cls.__name__, method_name))
                    return True
                except Exception as exc:
                    _log("picon hook wrap failed: %s" % exc)
                    return False
    _log("picon hook: no wrap target found on this image (no-op)")
    return False
