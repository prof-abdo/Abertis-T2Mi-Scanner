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
        from enigma import NavigationInstance, eServiceReference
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
        from enigma import NavigationInstance
        NavigationInstance.instance.stopService()
        return True
    except Exception:
        return False


def current_service():
    try:
        from enigma import NavigationInstance
        ref = NavigationInstance.instance.getCurrentlyPlayingServiceReference()
        if ref is not None:
            return ref.toString(), ""
    except Exception:
        pass
    return None


def is_recording():
    try:
        from enigma import NavigationInstance
        return bool(NavigationInstance.instance.RecordTimer.isRecording())
    except Exception:
        return False
