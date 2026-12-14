# -*- coding: utf-8 -*-
"""Thin, lazily-imported Enigma2 adapter.  Importing this module must work on
a development machine without Enigma2."""

import urllib.parse
import urllib.request


def reload_services():
    try:
        from enigma import eDVBDB
        db = eDVBDB.getInstance()
        db.reloadServicelist()
        try:
            db.reloadBouquets()
        except Exception:
            pass
        return True
    except Exception:
        pass
    try:
        urllib.request.urlopen(
            "http://127.0.0.1/web/servicelistreload?mode=0", timeout=10).read()
        return True
    except Exception:
        return False


def zap(ref):
    # Prefer the native API: the web API only finds services that are already
    # in the current bouquet and can silently fall back to the old service.
    try:
        import NavigationInstance
        from enigma import eServiceReference
        service = eServiceReference(ref)
        NavigationInstance.instance.playService(service)
        return True
    except Exception:
        pass
    try:
        url = "http://127.0.0.1/web/zap?sRef=" + urllib.parse.quote(ref, safe="")
        urllib.request.urlopen(url, timeout=10).read()
        return True
    except Exception:
        return False


def stop_service():
    try:
        import NavigationInstance
        NavigationInstance.instance.stopService()
        return True
    except Exception:
        return False


def current_service():
    try:
        import NavigationInstance
        ref = NavigationInstance.instance.getCurrentlyPlayingServiceReference()
        if ref is not None:
            return ref.toString(), ""
    except Exception:
        pass
    return None


def is_recording(nav=None):
    try:
        if nav is None:
            import NavigationInstance
            nav = NavigationInstance.instance
        # getRecordings() is the public API; RecordTimer is a fallback for
        # images that do not expose it.
        recordings = getattr(nav, "getRecordings", None)
        if callable(recordings):
            try:
                return bool(recordings())
            except Exception:
                pass
        if getattr(nav, "RecordTimer", None) is not None:
            return bool(nav.RecordTimer.isRecording())
        return False
    except Exception:
        return False
