# -*- coding: utf-8 -*-
"""Live transponder scan controller (OE-A eComponentScan).

Mirrors the original scanner's live-tuner approach: one eComponentScan per
transponder, services collected as they are found, tuner freed first and
the previous service restored by the caller afterwards.
"""

import gc
import time

from . import config, tpdata


def _log(message):
    try:
        with open(config.LOG, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), message))
    except Exception:
        pass


def _const(cls, name, default=None):
    return getattr(cls, name, default)


def build_sat_transponder(tp, parm_cls=None, use_t2mi=True):
    """Build an eDVBFrontendParametersSatellite from a Transponder.

    Field assignment follows OE-A ScanSetup.getInitialTransponderList.
    parm_cls is injectable for offline tests.

    Outer scans must keep the frontend in normal TS mode (use_t2mi=False):
    OpenATV passes t2mi_plp_id to the driver, and some tuners then switch
    to hardware T2-MI decapsulation and return no PAT/SDT services.
    """
    if parm_cls is None:
        from enigma import eDVBFrontendParametersSatellite as parm_cls

    parm = parm_cls()
    fec_name = "FEC_" + str(tp.fec).replace("/", "_")
    mod_name = "Modulation_" + str(tp.mod or "8PSK").replace("-", "")
    pol_map = {
        "H": _const(parm_cls, "Polarisation_Horizontal", 0),
        "V": _const(parm_cls, "Polarisation_Vertical", 1),
    }
    rolloff_map = {
        0: _const(parm_cls, "RollOff_auto"),
        1: _const(parm_cls, "RollOff_alpha_0_20"),
        2: _const(parm_cls, "RollOff_alpha_0_25"),
        3: _const(parm_cls, "RollOff_alpha_0_35"),
    }
    pilot_map = {
        0: _const(parm_cls, "Pilot_Off"),
        1: _const(parm_cls, "Pilot_On"),
        2: _const(parm_cls, "Pilot_Unknown"),
    }
    pls_map = {
        "Gold": _const(parm_cls, "PLS_Gold"),
        "Root": _const(parm_cls, "PLS_Root"),
        "Combo": _const(parm_cls, "PLS_Combo"),
    }
    values = {
        "frequency": int(tp.freq_khz),
        "symbol_rate": int(tp.sr),
        "polarisation": pol_map.get(tp.pol, 0),
        "fec": _const(parm_cls, fec_name, _const(parm_cls, "FEC_Auto", 0)),
        "inversion": _const(parm_cls, "Inversion_Unknown", 2),
        "orbital_position": int(tp.pos),
        "system": _const(parm_cls,
                         "System_DVB_S" if tp.sys == "DVB-S" else "System_DVB_S2",
                         1 if tp.sys != "DVB-S" else 0),
        "modulation": _const(parm_cls, mod_name,
                             _const(parm_cls, "Modulation_8PSK", 1)),
        "rolloff": rolloff_map.get(tp.rolloff, rolloff_map[0]),
        "pilot": pilot_map.get(tp.pilot, pilot_map[2]),
        "is_id": tp.is_id if tp.is_id is not None else _const(
            parm_cls, "No_Stream_Id_Filter", -1),
        "pls_mode": pls_map.get(tp.pls_mode, pls_map["Gold"]),
        "pls_code": tp.pls_code if tp.pls_code is not None else _const(
            parm_cls, "PLS_Default_Gold_Code", 0),
        "t2mi_plp_id": (int(tp.t2mi_plp_id)
                        if use_t2mi and tp.t2mi_plp_id is not None
                        else _const(parm_cls, "No_T2MI_PLP_Id", -1)),
        "t2mi_pid": (int(tp.t2mi_pid) if use_t2mi and tp.t2mi_pid is not None
                     else (int(tp.pids[0]) if use_t2mi and tp.kind == "t2mi"
                           and tp.pids else
                           _const(parm_cls, "T2MI_Default_Pid", 4096))),
    }
    for key, value in values.items():
        if value is None:
            continue
        try:
            setattr(parm, key, value)
        except Exception as exc:
            _log("scanctrl: cannot set %s=%r (%s)" % (key, value, exc))
    return parm


def find_feid(orb_pos):
    """Choose a DVB-S frontend configured for this orbital position.

    Multi-tuner receivers often have one fixed dish/LNB switch on one
    tuner and a motor or another fixed dish on another.  Using slot 0
    blindly made scans miss every satellite connected to the second
    tuner (e.g. Hispasat 30W on DM920 tuner B while tuner A has Badr).
    """
    try:
        from Components.NimManager import nimmanager
    except Exception:
        return 0
    try:
        pos = int(orb_pos)
    except (TypeError, ValueError):
        pos = 0
    slots = []
    getter = getattr(nimmanager, "getNimListForSat", None)
    if callable(getter):
        try:
            slots = [int(slot) for slot in (getter(pos) or [])]
        except Exception:
            slots = []
        if slots:
            return slots[0]
    getter = getattr(nimmanager, "getNimListOfType", None)
    if callable(getter):
        try:
            slots = [int(slot) for slot in (getter("DVB-S") or [])
                     if isinstance(slot, int)]
        except Exception:
            slots = []
    if not slots:
        nimlist = None
        getter = getattr(nimmanager, "getNimList", None)
        if callable(getter):
            try:
                nimlist = getter()
            except Exception:
                nimlist = None
        if not nimlist:
            nimlist = getattr(nimmanager, "nimList", None) or []
        for nim in nimlist:
            slot = getattr(nim, "slot", nim if isinstance(nim, int) else None)
            if isinstance(slot, int) and slot not in slots:
                slots.append(slot)
    get_sats = getattr(nimmanager, "getSatListForNim", None)
    if callable(get_sats):
        for slot in slots:
            try:
                sats = get_sats(slot) or []
                if any(int(sat[0]) == pos for sat in sats):
                    return slot
            except (TypeError, ValueError, IndexError, AttributeError):
                continue
    return slots[0] if slots else 0


class ScanController(object):
    """One eComponentScan at a time; poll `done` from a UI timer."""

    def __init__(self, session, scan_factory=None, parm_builder=None,
                 feid_finder=None, on_new=None):
        self.session = session
        self._scan_factory = scan_factory
        self._parm_builder = parm_builder or (
            lambda tp: build_sat_transponder(tp, use_t2mi=False))
        self._feid_finder = feid_finder or find_feid
        self.on_new = on_new
        self.scan = None
        self.last_signal = {}
        self.services = []
        self.done = False
        self.cancelled = False
        self.error = None

    def _new_scan(self):
        if self._scan_factory is not None:
            return self._scan_factory()
        from enigma import eComponentScan
        return eComponentScan()

    def stop_service(self):
        try:
            self.session.nav.stopService()
        except Exception:
            pass

    def _stop_private_astra(self):
        # The private astra on 9997 may still be holding a streamserver
        # tuner (e.g. the bouquet channel was playing through it).  Stop it
        # so eComponentScan can allocate the frontend.  The image astra on
        # 9999 eagerly holds the same tuner with its Abertis channels, so
        # it must be stopped too (live 1.0.29: eComponentScan.start = -1).
        try:
            from . import astracore
            astracore.stop(config.ASTRA_PID, config.ASTRA_CONF)
            stopped = astracore.stop_image()
            if stopped:
                _log("scanctrl: image astra stopped %s" % stopped)
        except Exception:
            pass

    def start_tp(self, tp):
        self.last_signal = {}
        self.services = []
        self.done = False
        self.cancelled = False
        self.error = None
        self.stop_service()
        self._stop_private_astra()
        self.scan = self._new_scan()
        self.scan.newService.get().append(self._on_new_service)
        self.scan.statusChanged.get().append(self._on_status_changed)
        self.scan.addInitial(self._parm_builder(tp))
        flags = 0
        try:
            from enigma import eComponentScan
            flags = getattr(eComponentScan, "scanDontRemoveUnscanned", 0) or 0
        except Exception:
            pass
        feid = self._feid_finder(getattr(tp, "pos", 0))
        _log("scanctrl: start %s feid=%d flags=%d" % (tp.name, feid, flags))
        result = self.scan.start(feid, flags, 0)
        if result:
            self._cleanup()
            self.error = "eComponentScan.start returned %s" % result
            self.done = True
            _log("scanctrl: start failed: %s" % self.error)
        return result

    def _on_new_service(self):
        try:
            name = self.scan.getLastServiceName()
            ref = self.scan.getLastServiceRef()
        except Exception as exc:
            _log("scanctrl: getLastService failed: %s" % exc)
            return
        self.services.append((name, ref))
        if self.on_new is not None:
            try:
                self.on_new(name, ref)
            except Exception:
                pass

    def signal_status(self):
        """Read the scan's own frontend without retaining the tuner."""
        if self.scan is None:
            return self.last_signal
        try:
            frontend = self.scan.getFrontend()
            if frontend is not None:
                status = {}
                frontend.getFrontendStatus(status)
                if status:
                    self.last_signal = status
        except (AttributeError, RuntimeError, TypeError, OSError):
            pass
        return self.last_signal

    def _signal_summary(self):
        status = self.last_signal or {}
        parts = []
        if "tuner_locked" in status:
            parts.append("lock=%s" % bool(status.get("tuner_locked")))
        if status.get("tuner_state") is not None:
            parts.append("state=%s" % status.get("tuner_state"))
        for key, label in (("tuner_signal_quality", "quality"),
                           ("tuner_signal_quality_db", "db"),
                           ("tuner_signal_power", "power")):
            if status.get(key) is not None:
                parts.append("%s=%s" % (label, status.get(key)))
        return " ".join(parts) if parts else "n/a"

    def _on_status_changed(self):
        try:
            if self.scan.isDone():
                if not self.last_signal:
                    self.signal_status()
                self.error = self.scan.getError() or None
                self.done = True
                _log("scanctrl: done services=%d error=%s signal: %s" % (
                    len(self.services), self.error, self._signal_summary()))
                self._cleanup()
        except Exception as exc:
            self.error = str(exc)
            self.done = True
            _log("scanctrl: status error: %s" % exc)

    def _cleanup(self):
        scan = self.scan
        if scan is None:
            return
        for signal, callback in ((getattr(scan, "newService", None),
                                  self._on_new_service),
                                 (getattr(scan, "statusChanged", None),
                                  self._on_status_changed)):
            try:
                container = signal.get()
                if callback in container:
                    container.remove(callback)
            except Exception:
                pass
        try:
            scan.clear()
        except Exception:
            pass
        # Drop our reference so the C++ eComponentScan object is destroyed
        # and releases the frontend.  clear() alone does not free it: while
        # the scan object lives, the streamserver cannot allocate a tuner
        # ("can't allocate frontend!" in the debug log) and the private
        # astra receives 0 bitrate for every carrier.
        self.scan = None
        gc.collect()

    def cancel(self):
        self.cancelled = True
        self.done = True
        self._cleanup()

    @property
    def progress(self):
        try:
            return self.scan.getProgress() if self.scan is not None else 0
        except Exception:
            return 0


def tune_tuner(tuner, tp, parm_cls=None):
    """Tune with integer frontend parameters, not OpenPLi's float tuple path.

    OpenPLi's TuneTest.Tuner.tune multiplies the tuple frequency directly
    without int(), so a float MHz value is rejected by SWIG's unsigned int
    setter.  Passing eDVBFrontendParametersSatellite through tuneSatObj works
    with both OpenATV and OpenPLi.
    """
    parm = build_sat_transponder(tp, parm_cls=parm_cls)
    tune_obj = getattr(tuner, "tuneSatObj", None)
    if callable(tune_obj):
        tune_obj(parm)
    else:
        tuner.tune(sat_transponder_tuple(tp, parm_cls=parm_cls))


def sat_transponder_tuple(tp, parm_cls=None):
    """ScanSetup-style tuple for Components.TuneTest.Tuner.tune().

    Frequencies/symbol rates are in kHz units (Tuner multiplies by 1000).
    """
    parm = build_sat_transponder(tp, parm_cls=parm_cls)
    return (
        int(tp.freq_khz) / 1000.0, int(tp.sr) // 1000, parm.polarisation, parm.fec,
        parm.inversion, parm.orbital_position, parm.system, parm.modulation,
        parm.rolloff, parm.pilot, parm.is_id, parm.pls_mode, parm.pls_code,
        parm.t2mi_plp_id, parm.t2mi_pid,
    )


class SignalTester(object):
    """Satfinder-style pre-test: tune each TP, keep only locked ones.

    Allocates a raw frontend channel (like OE-A Satfinder), tunes with
    Components.TuneTest.Tuner and polls getFrontendStatus until lock or
    timeout.  Results map tpdata.tp_key(tp) -> (locked, snr_percent).
    """

    def __init__(self, session, tuner_factory=None, channel_factory=None,
                 feid_finder=None, on_progress=None, time_func=None,
                 lock_timeout=4.0, parm_cls=None):
        self.session = session
        self._tuner_factory = tuner_factory
        self._channel_factory = channel_factory
        self._feid_finder = feid_finder or find_feid
        self.on_progress = on_progress
        self._time = time_func or time.time
        self.lock_timeout = lock_timeout
        self._parm_cls = parm_cls
        self.done = False
        self.cancelled = False
        self.error = None
        self.results = {}
        self._tps = []
        self._index = 0
        self._raw = None
        self._frontend = None
        self._tuner = None
        self._current = None
        self._tune_started = 0.0
        self.tune_failures = 0

    def _stop_all(self):
        try:
            self.session.nav.stopService()
        except Exception:
            pass
        try:
            from . import astracore
            astracore.stop(config.ASTRA_PID, config.ASTRA_CONF)
            astracore.stop_image()
        except Exception:
            pass

    def _allocate(self, feid):
        if self._channel_factory is not None:
            return self._channel_factory(feid)
        try:
            from enigma import eDVBResourceManager
            res_mgr = eDVBResourceManager.getInstance()
            if res_mgr is None:
                return None
            return res_mgr.allocateRawChannel(feid)
        except Exception as exc:
            _log("signaltest: allocate failed: %s" % exc)
            return None

    def _make_tuner(self, frontend):
        if self._tuner_factory is not None:
            return self._tuner_factory(frontend)
        from Components.TuneTest import Tuner
        return Tuner(frontend)

    def _release(self):
        self._raw = None
        self._frontend = None
        self._tuner = None
        gc.collect()

    def start(self, tps):
        self._tps = list(tps)
        self.results = {}
        self.tune_failures = 0
        self._index = 0
        self.done = False
        self.cancelled = False
        self.error = None
        if not self._tps:
            self.done = True
            return False
        self._stop_all()
        feid = self._feid_finder(getattr(self._tps[0], "pos", 0))
        raw = self._allocate(feid)
        if raw is None:
            raw = self._allocate(feid)
        if raw is None:
            self.error = "frontend not available"
            self.done = True
            _log("signaltest: %s" % self.error)
            return False
        self._raw = raw
        try:
            self._frontend = raw.getFrontend()
        except Exception:
            self._frontend = None
        if self._frontend is None:
            self._release()
            self.error = "frontend not available"
            self.done = True
            return False
        try:
            self._tuner = self._make_tuner(self._frontend)
        except Exception as exc:
            self._release()
            self.error = "tuner init failed: %s" % exc
            self.done = True
            return False
        _log("signaltest: start %d TPs feid=%d" % (len(self._tps), feid))
        self._tune_current()
        return True

    def _notify(self, tp, locked, snr_pct):
        if self.on_progress is not None:
            try:
                self.on_progress(tp, self._index, len(self._tps),
                                 locked, snr_pct)
            except Exception:
                pass

    def _tune_current(self):
        tp = self._tps[self._index]
        self._current = tp
        self._tune_started = self._time()
        try:
            tune_tuner(self._tuner, tp, parm_cls=self._parm_cls)
        except Exception as exc:
            _log("signaltest: tune failed %s: %s" % (tp.name, exc))
            self.tune_failures += 1
            self.results[tpdata.tp_key(tp)] = (False, 0)
            self._advance()
            return
        self._notify(tp, None, 0)

    def _advance(self):
        self._index += 1
        if self._index >= len(self._tps):
            self.done = True
            _log("signaltest: done locked=%d/%d" % (
                sum(1 for ok, _snr in self.results.values() if ok),
                len(self._tps)))
            self._release()
            return
        self._tune_current()

    def poll(self):
        if self.done or self._frontend is None or self._current is None:
            return
        status = {}
        try:
            self._frontend.getFrontendStatus(status)
        except Exception:
            status = {}
        locked = bool(status.get("tuner_locked"))
        snr = status.get("tuner_signal_quality") or 0
        if snr < 0:
            snr = 65536
        snr_pct = int(100 * snr / 65536) if snr else 0
        self._notify(self._current, locked, snr_pct)
        elapsed = self._time() - self._tune_started
        # Ignore a lock reported in the first 0.8s: it can be the stale
        # lock of the previous transponder / service before the retune
        # (and any motor move) has settled.
        if locked and snr_pct > 0 and elapsed >= 0.8:
            self.results[tpdata.tp_key(self._current)] = (True, snr_pct)
            self._advance()
        elif elapsed >= self.lock_timeout:
            self.results[tpdata.tp_key(self._current)] = (False, snr_pct)
            self._advance()

    def cancel(self):
        self.cancelled = True
        self.done = True
        self._release()
