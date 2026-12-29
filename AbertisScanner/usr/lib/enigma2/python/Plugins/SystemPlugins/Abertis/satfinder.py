"""Continuous raw frontend measurement, independent of the scan results."""
import json
import os
import subprocess
import time
from pathlib import Path

from Components.ActionMap import ActionMap
from Components.ConfigList import ConfigListScreen
from Components.Label import Label
from Components.config import ConfigInteger, ConfigSelection
from Screens.MessageBox import MessageBox
from Screens.Screen import Screen
from enigma import eTimer

from . import astracore, config, control_skin as ui, e2, manifest, scanctrl, tpdata, updates
from .language import tr as _
from .dvb_tone import DvbTone
from .scanner_screen import AbertisScannerScreen, _busy, _fit_skin, _log, signal_key


def recording_due(nav):
    # A raw frontend can prevent RecordTimer from reaching the recording state.
    timer = getattr(nav, "RecordTimer", None)
    try:
        when = timer.getNextRecordingTime()
        if isinstance(when, (list, tuple)):
            when = when[0]
        return 0 < when <= time.time() + 90
    except (AttributeError, TypeError, IndexError, ValueError):
        return False


def busy(session):
    return _busy(session) or recording_due(session.nav) or (updates.current and updates.current.stage)


def launch(session, callback=None, groups=None, orb=None, checked=None):
    if busy(session):
        session.open(MessageBox, _("Receiver busy. Try again later."), MessageBox.TYPE_INFO)
    else:
        session.openWithCallback(callback, SatFinder, groups, orb, checked)


def allocate(pos):
    from Components.NimManager import nimmanager
    from Components.TuneTest import Tuner
    from enigma import eDVBResourceManager
    manager = eDVBResourceManager.getInstance()
    slots = list(nimmanager.getNimListOfType("DVB-S") or [])
    preferred = []
    get_sats = getattr(nimmanager, "getSatListForNim", None)
    if callable(get_sats):
        for slot in slots:
            try:
                if any(int(sat[0]) == pos for sat in (get_sats(slot) or [])):
                    preferred.append(slot)
            except (TypeError, ValueError, IndexError, AttributeError):
                continue
    ordered = preferred + [slot for slot in slots if slot not in preferred]
    for slot in ordered:
        raw = manager.allocateRawChannel(slot)
        if raw:
            frontend = raw.getFrontend()
            if frontend:
                return raw, frontend, Tuner(frontend)
    raise RuntimeError("No free satellite tuner for position %s" % pos)


def play_tone():
    # Use an independent local player, never replace the nav service.
    from enigma import eServiceCenter, eServiceReference
    ref = eServiceReference(4097, 0, os.path.join(config.PLUGIN_DIR, "beep.wav"))
    player = eServiceCenter.getInstance().play(ref)
    if not player or player.start() not in (0, None):
        raise RuntimeError("No local audio player")
    return player


def interval(quality):
    return 1.45 - max(0, min(65535, quality or 0)) / 65535


def catalog():
    for path in (config.TP_JSON, config.DEFAULT_TP_JSON):
        try:
            groups = tpdata.group_by_orb(tpdata.load_transponders(path)[1])
            if groups:
                return groups
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            _log("SatFinder catalog: %s" % exc)
    return []


class SatFinder(Screen):
    skin = ui.satfinder()
    meter_size = (720, 36)
    _show_signal = AbertisScannerScreen._show_signal
    image_init = "/etc/init.d/astra-sm"

    def __init__(self, session, groups=None, orb=None, checked=None):
        Screen.__init__(self, session)
        _fit_skin(self)
        self.groups = groups or catalog()
        self.targets = [(i, j) for i, (pos, tps) in enumerate(self.groups)
                        if not checked or pos in checked for j in range(len(tps))]
        self.testing = False
        self.sat = self.index = 0
        self.manual = None
        self.beep = self.active = self.editing = False
        self.private = self.image = False
        self.previous = self.player = None
        self.dvb_audio = True
        self.raw = self.frontend = self.tuner = None
        self.path = Path(config.BASE_DIR) / "satfinder.json"
        self.restore()
        for i, (pos, tps) in enumerate(self.groups):
            if pos == orb and i != self.sat:
                self.sat, self.index, self.manual = i, 0, None
        self.timer = eTimer()
        self.timer.callback.append(self.poll)
        for key in ("session_badge", "satellite", "details", "hint", "sig_lock",
                    "sig_snr", "sig_agc", "snr_fill", "agc_fill", "key_yellow"):
            self[key] = Label("")
        for i in range(5):
            self["row%d" % i] = Label("")
        self["hdr_title"] = Label(_("SatFinder"))
        self["key_red"] = Label(_("Back"))
        self["key_green"] = Label(_("Test Signal") + " (%d)" % len(self.targets))
        self["key_blue"] = Label(_("Manual TP"))
        self["actions"] = ActionMap(
            ["DirectionActions", "OkCancelActions", "ColorActions"], {
                "left": lambda: self.move(-1, 0), "right": lambda: self.move(1, 0),
                "up": lambda: self.move(0, -1), "down": lambda: self.move(0, 1),
                "green": self.test_signal, "ok": self.retune, "yellow": self.toggle,
                "blue": self.edit, "red": self.close, "cancel": self.close}, prio=-1)
        self.onLayoutFinish.append(self.start)
        self.onClose.append(self.finish)

    @property
    def tp(self):
        return self.manual or self.groups[self.sat][1][self.index]

    def restore(self):
        try:
            state = json.loads(self.path.read_text(encoding="utf-8"))
            last = tpdata.Transponder.from_dict(state["tp"])
            self.beep = state.get("beep") is True
            for i, (orb, tps) in enumerate(self.groups):
                if orb == last.orb:
                    self.sat = i
                    if state.get("manual") and last.freq_khz > 0 and last.sr > 0:
                        self.manual = last
                    for j, tp in enumerate(tps):
                        if (tpdata.tp_key(tp) == tpdata.tp_key(last) and
                                (tp.is_id, tp.t2mi_plp_id) == (last.is_id, last.t2mi_plp_id)):
                            self.index = j
                            break
                    break
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            pass

    def start(self):
        if busy(self.session) or not self.groups:
            self["hint"].setText(_("Receiver busy. Try again later.") if self.groups
                                 else _("Tuner unavailable"))
            return
        astracore.touch_scan_lock()
        if not astracore.scan_active():
            self["hint"].setText(_("Receiver busy. Try again later."))
            return
        self.active = True
        try:
            nav = self.session.nav
            self.previous = nav.getCurrentlyPlayingServiceReference()
            nav.stopService()
            self.private = astracore.running(config.ASTRA_PID)
            if self.private:
                astracore.stop(config.ASTRA_PID, config.ASTRA_CONF)
            if os.access(self.image_init, os.X_OK) and astracore._pids_for_conf(astracore.IMAGE_ASTRA_CONF):
                self.image = True
                astracore.stop_image()
            self.refresh_at = time.monotonic() + 60
            self.tune()
            self.timer.start(150, False)
        except Exception as exc:
            _log("SatFinder start: %s" % exc)
            self.finish()
            self["hint"].setText(_("Tuner unavailable"))

    def finish(self):
        if not self.active:
            return
        self.active = False
        self.timer.stop()
        self.silence()
        self.tuner = self.frontend = self.raw = None
        try:
            if self.private:
                astracore.start(config.ASTRA_BIN, config.ASTRA_CONF,
                                config.ASTRA_PID, config.ASTRA_LOG)
            if self.image:
                subprocess.Popen([self.image_init, "start"])
        except Exception as exc:
            _log("SatFinder Astra restore: %s" % exc)
        finally:
            astracore.clear_scan_lock()
        try:
            if self.previous and not e2.is_recording(self.session.nav):
                self.session.nav.playService(self.previous)
        except Exception as exc:
            _log("SatFinder playback: %s" % exc)
        try:
            tp, manual = self.before_test if self.testing else (self.tp, bool(self.manual))
            state = dict(tp=tp.to_dict(), manual=manual, beep=self.beep)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            manifest.atomic_write(str(self.path), json.dumps(state).encode("utf-8"))
        except OSError as exc:
            _log("SatFinder settings: %s" % exc)

    def move(self, satellite, step):
        if not self.active or self.testing:
            return
        self.sat = (self.sat + satellite) % len(self.groups)
        self.index = 0 if satellite else (self.index + step) % len(self.groups[self.sat][1])
        self.manual = None
        if satellite:
            self.tuner = self.frontend = self.raw = None
        self.tune()

    def edit(self):
        if self.active and not self.testing:
            self.editing = True
            self.silence()
            self.session.openWithCallback(self.edited, ManualTP, self.tp)

    def edited(self, tp=None):
        self.editing = False
        if not self.active:
            self.close()
        elif tp:
            self.manual = tp
            self.tune()

    def retune(self):
        if not self.testing:
            self.tune()

    def test_signal(self):
        if not self.active or self.testing or not self.targets:
            return
        self.before_test = self.tp, bool(self.manual)
        self.testing = True
        self.manual = None
        self.results = {}
        self.cursor = 0
        self["key_red"].setText(_("Cancel"))
        self["key_green"].setText("")
        self["key_blue"].setText("")
        self.next_target()

    def next_target(self):
        if self.cursor == len(self.targets):
            self.timer.stop()
            self.close(self.results)
            return
        sat, index = self.targets[self.cursor]
        if sat != self.sat:
            self.tuner = self.frontend = self.raw = None
        self.sat, self.index = sat, index
        self.cursor += 1
        self.advance_at = None
        self.tune()
        self["hint"].setText("%s   %d / %d     •     %s: %d" % (
            _("Test Signal"), self.cursor, len(self.targets), _("LOCKED"), sum(self.results.values())))
        if not self.frontend:
            # Unconfigured satellite: skip the rest of this group on the next tick.
            while (self.unavailable and self.cursor < len(self.targets)
                   and self.targets[self.cursor][0] == sat):
                self.cursor += 1
            self.advance_at = time.monotonic() + .5
            self["hint"].setText(_("Tuner unavailable"))

    def display(self):
        orb, tps = self.groups[self.sat]
        self["satellite"].setText("‹    %s    %s    ›" % (self.tp.orbital_str, tpdata.sat_name(orb)))
        self["session_badge"].setText(_("Manual TP") if self.manual else
                                      "%d / %d" % (self.index + 1, len(tps)))
        self["details"].setText(_("Manual TP") if self.manual else self.tp.name)
        for i in range(5):
            j = self.index + i - 2
            tp = self.tp if i == 2 else tps[j] if 0 <= j < len(tps) else None
            text = ""
            if tp:
                text = "%g %s    %d    %s    %s    %s" % (
                    tp.freq_khz / 1000, tp.pol, tp.sr // 1000, tp.fec,
                    tp.sys or "DVB-S2", tp.mod or "8PSK")
            self["row%d" % i].setText(text)
        self["hint"].setText("← →   %s       ↑ ↓   %s" % (_("Satellite"), _("Transponder")))
        self.audio_label()

    def tune(self):
        if not self.active or e2.is_recording(self.session.nav) or recording_due(self.session.nav):
            return
        self.silence()
        self.display()
        self._show_signal({})
        self.unavailable = False
        try:
            if not self.tuner:
                self.raw, self.frontend, self.tuner = allocate(self.tp.pos)
            scanctrl.tune_tuner(self.tuner, self.tp)
            self.ready = time.monotonic() + .8
        except Exception as exc:
            self.unavailable = self.raw is None
            self.tuner = self.frontend = self.raw = None
            self["sig_lock"].setText("--")
            self["hint"].setText(_("Tuner unavailable"))
            _log("SatFinder tune: %s" % exc)

    def audio_label(self):
        self["key_yellow"].setText(_("Beep") + ": " + _("ON" if self.beep else "OFF"))

    def toggle(self):
        self.beep = not self.beep
        self.silence()
        self.audio_label()

    def silence(self):
        self.next_tone = 0
        if self.player:
            try:
                self.player.stop()
            except Exception as exc:
                _log("SatFinder audio stop: %s" % exc)
            self.player = None

    def poll(self):
        if not self.active:
            return
        if e2.is_recording(self.session.nav) or recording_due(self.session.nav):
            self.finish()
            if not self.editing:
                self.close()
            return
        now = time.monotonic()
        if now >= self.refresh_at:
            astracore.touch_scan_lock()
            self.refresh_at = now + 60
        if self.testing and self.advance_at is not None:
            if now >= self.advance_at:
                self.next_target()
            return
        if self.editing or not self.frontend or now < self.ready:
            return
        status = {}
        try:
            self.frontend.getFrontendStatus(status)
        except Exception:
            status.clear()
        state = status.get("tuner_state")
        if state == "TUNING":
            status.clear()
        elif state:
            status.setdefault("tuner_locked", state == "LOCKED")
        self._show_signal(status)
        if self.testing:
            locked = bool(status.get("tuner_locked"))
            if locked or now >= self.ready + 3.2:
                self.results[signal_key(self.tp)] = locked
                if not locked:
                    self.silence()
                    self.next_target()
                    return
                # Keep a successful reading visible long enough to see and hear.
                self.advance_at = now + (.85 if self.beep else .5)
        if not self.beep or not status.get("tuner_locked"):
            self.silence()
            return
        period = interval(status.get("tuner_signal_quality"))
        if self.dvb_audio:
            try:
                if self.player is None:
                    self.player = DvbTone(period)
                elif self.player.process.poll() is not None or not self.player.worker.is_alive():
                    raise RuntimeError("DVB audio pipeline exited")
                self.player.period = period
                return
            except Exception as exc:
                _log("SatFinder switching to WAV: %s" % exc)
                self.silence()
                self.dvb_audio = False
        if now >= self.next_tone:
            self.silence()
            try:
                self.player = play_tone()
                self.next_tone = now + period
            except Exception as exc:
                _log("SatFinder audio: %s" % exc)
                self.toggle()
                self["hint"].setText(_("Audio unavailable"))


class ManualTP(ConfigListScreen, Screen):
    skin = ui.editor()

    def __init__(self, session, tp):
        Screen.__init__(self, session)
        _fit_skin(self)
        self.orb = tp.orb
        self.fields = {}
        rows = []

        def add(key, label, field):
            self.fields[key] = field
            rows.append((_(label), field))

        def choice(key, label, values):
            choices = [(str(i), _(v)) for i, v in enumerate(values)] if isinstance(values, tuple) else [
                (str(v), _(str(v))) for v in values]
            value = str(getattr(tp, key))
            if value not in dict(choices):
                value = choices[0][0]
            add(key, label, ConfigSelection(default=value, choices=choices))

        add("freq_khz", "Frequency (MHz)", ConfigInteger(tp.freq_khz // 1000, limits=(1000, 30000)))
        choice("pol", "Polarisation", ["H", "V"])
        add("sr", _("Symbol rate") + " (kSym/s)", ConfigInteger(tp.sr // 1000, limits=(100, 60000)))
        choice("fec", "FEC", ["Auto", "1/2", "2/3", "3/4", "3/5", "4/5", "5/6", "7/8", "8/9", "9/10"])
        choice("sys", "System", ["DVB-S2", "DVB-S"])
        choice("mod", "Modulation", ["8PSK", "QPSK", "16APSK", "32APSK"])
        choice("rolloff", "Roll-off", ("Auto", "0.20", "0.25", "0.35"))
        choice("pilot", "Pilot", ("OFF", "ON", "Auto"))
        if tp.pilot is None:
            self.fields["pilot"].value = "2"
        choice("is_id", "Stream Id (MIS, -1 = none)", range(-1, 256))
        choice("pls_mode", "PLS mode", ["Gold", "Root", "Combo"])
        add("pls_code", "PLS code", ConfigInteger(tp.pls_code or 0, limits=(0, 262143)))
        choice("t2mi_plp_id", "T2-MI PLP (-1 = %s)" % _("OFF"), range(-1, 256))
        pid = tp.t2mi_pid or (tp.pids[0] if tp.kind == "t2mi" and tp.pids else 4096)
        add("t2mi_pid", "T2-MI PID", ConfigInteger(pid, limits=(0, 8191)))
        ConfigListScreen.__init__(self, rows)
        self["config"].list = rows
        self["hdr_title"] = Label(_("Manual TP") + "   " + tp.orbital_str)
        self["tip_lbl"] = Label(_("Use the arrow keys to change values and the number keys to enter frequencies."))
        self["key_red"] = Label(_("Cancel"))
        self["key_green"] = Label(_("Tune"))
        self["manualActions"] = ActionMap(["ColorActions", "OkCancelActions"],
            {"green": self.apply, "red": self.close, "cancel": self.close}, prio=-2)

    def apply(self):
        data = {key: field.value for key, field in self.fields.items()}
        for key in ("rolloff", "pilot", "is_id", "t2mi_plp_id"):
            data[key] = int(data[key])
        data["freq_khz"] *= 1000
        data["sr"] *= 1000
        if data["sys"] == "DVB-S":
            data.update(mod="QPSK", is_id=-1, t2mi_plp_id=-1, pls_code=0,
                        pls_mode="Gold", rolloff=0, pilot=2)
        data["orb"] = self.orb
        self.close(tpdata.Transponder.from_dict(data))
