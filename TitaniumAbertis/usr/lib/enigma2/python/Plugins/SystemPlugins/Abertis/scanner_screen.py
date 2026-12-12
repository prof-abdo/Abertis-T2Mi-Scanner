# -*- coding: utf-8 -*-
"""Titanium Abertis screens for OpenATV: satellite select, live scanner,
transponder manager and editor.  Texts/flow mirror the DreamOS Titanium
plugin (AbertisSatSelectScreen / AbertisScannerScreen /
AbertisTpManagerScreen / AbertisTpEditorScreen in scanner_screen.so).
"""

import gc
import glob
import json
import os
import threading
import time

try:
    _
except NameError:
    def _(text):
        return text

from Components.ActionMap import ActionMap
from Components.ConfigList import ConfigListScreen


def getConfigListEntry(text, configelement):
    # Removed from Components.ConfigList in recent OE-A; a plain
    # (text, element) tuple is exactly what ConfigListScreen expects.
    return (text, configelement)
from Components.Label import Label
from Components.MenuList import MenuList
from Components.ProgressBar import ProgressBar
from Components.config import (ConfigInteger, ConfigSelection, ConfigText,
                               ConfigYesNo)
from Screens.MessageBox import MessageBox
from Screens.Screen import Screen
from enigma import eTimer

from . import bouquet as bouquet_mod
from . import astracore
from . import builder, config, e2, enosat, keys as keys_mod, manifest, scanctrl, tpdata
from .feeds import discover_data_services
from .tpdata import Transponder, group_by_orb, load_transponders, save_transponders
from .worker import Worker


def _log(message):
    try:
        with open(config.LOG, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), message))
    except Exception:
        pass


class SatSelection(object):
    """Pure selection state for the satellite select screen (testable)."""

    def __init__(self, groups, checked=None, auto=False):
        self.groups = groups  # [(orb, [Transponder])]
        self.known = [orb for orb, _tps in groups]
        if checked is None:
            self.checked = set(self.known)
        else:
            self.checked = set(int(o) for o in checked if int(o) in self.known)
        self.auto = bool(auto)

    def toggle_orb(self, orb):
        orb = int(orb)
        if orb in self.checked:
            self.checked.discard(orb)
            return False
        self.checked.add(orb)
        return True

    def toggle_all_configured(self):
        if self.known and all(o in self.checked for o in self.known):
            self.checked = set()
        else:
            self.checked = set(self.known)
        return bool(self.checked)

    def selected_orbs(self):
        return [orb for orb in self.known if orb in self.checked]

    def selected_transponders(self):
        wanted = set(self.selected_orbs())
        out = []
        for orb, tps in self.groups:
            if orb in wanted:
                out.extend(tps)
        return out


def filter_locked_transponders(tps, locked_keys):
    if locked_keys is None:
        return list(tps)
    return [tp for tp in tps if tpdata.tp_key(tp) in locked_keys]


def build_sat_rows(groups, selection, signal_summary=None):
    """Rows: [(label, kind, orb)] kind=sat|auto|sync|toggleall."""
    rows = []
    for orb, tps in groups:
        kinds = ",".join(sorted({tp.title_kind for tp in tps}))
        mark = "[x]" if orb in selection.checked else "[ ]"
        pid_count = sum(len(tp.pids) for tp in tps)
        rows.append(("%s  %s  %s  ·  %d TPs / %d PIDs  ·  %s" % (
            mark, config.orbital_str(orb),
            tpdata.sat_name(orb).ljust(14), len(tps), pid_count, kinds),
            "sat", orb))
    mark = "[x]" if selection.auto else "[ ]"
    rows.append(("%s Auto-Detect Data PIDs from lamedb (All)" % mark,
                 "auto", None))
    rows.append(("Sync transponders from Enosat (online)", "sync", None))
    if signal_summary:
        locked_count, total_count = signal_summary
        toggle_label = "Toggle All satellites — %d/%d TPs locked" % (
            locked_count, total_count)
    else:
        toggle_label = "Toggle All satellites"
    rows.append((toggle_label, "toggleall", None))
    return rows


def _load_state():
    try:
        with open(config.STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data.get("checked"), bool(data.get("auto", False))
    except Exception:
        return None, False


def _save_state(selection):
    try:
        payload = {"checked": sorted(int(o) for o in selection.checked),
                   "auto": bool(selection.auto)}
        manifest.atomic_write(
            config.STATE_FILE,
            (json.dumps(payload, indent=2) + "\n").encode("utf-8"))
    except Exception:
        pass


def _load_pnr():
    try:
        return tpdata.PnrIndex.load(config.PNR_CONF)
    except Exception:
        try:
            return tpdata.PnrIndex.load(config.DEFAULT_PNR_CONF)
        except Exception:
            return tpdata.PnrIndex([])


def _oscam_outer_sids():
    """Every outer carrier the scan can hand to the private astra."""
    sids = set(astracore.conf_sids(config.ASTRA_CONF))
    for entry in tpdata.load_fallback_feeds().values():
        try:
            sids.add(int(entry.get("sid") or 0))
        except Exception:
            pass
    try:
        for mapping in _load_pnr().mappings:
            value = int(mapping.biss_sid)
            if 0 < value <= 0xFFFF:
                sids.add(value)
    except Exception:
        pass
    return sorted(sid for sid in sids if 0 < sid <= 0xFFFF)


def _nav_shadow(screen):
    shadow = getattr(screen, "_nav_index", None)
    if shadow is None:
        shadow = {}
        screen._nav_index = shadow
    return shadow


def _list_move(screen, name, delta):
    """Move the list selection with the native MenuList helpers.

    Items must be plain strings.  In OE-A's listbox content a 1-element
    tuple marks a *non-selectable* header row, so moveSelection() skips
    every row, wraps around and leaves the cursor on 0 (live bug 1.0.24).
    """
    try:
        lst = screen[name]
        if not lst.count():
            return
        if delta == -1:
            lst.goLineUp()
        elif delta == 1:
            lst.goLineDown()
        elif delta < 0:
            lst.goPageUp()
        else:
            lst.goPageDown()
        index = lst.getCurrentIndex()
        _nav_shadow(screen)[name] = index
        _log("nav %s: index %s" % (name, index))
    except Exception as exc:
        _log("nav %s failed: %s" % (name, exc))


def _list_move_to(screen, name, where):
    try:
        lst = screen[name]
        if not lst.count():
            return
        if where == "top":
            lst.goTop()
        else:
            lst.goBottom()
        index = lst.getCurrentIndex()
        _nav_shadow(screen)[name] = index
        _log("nav %s: index %s" % (name, index))
    except Exception as exc:
        _log("nav %s failed: %s" % (name, exc))


def _fit_skin(screen):
    """Fit Titanium's 1080p layout to the Enigma2 desktop, not HDMI output."""
    from xml.etree import ElementTree as ET
    try:
        from enigma import getDesktop
        desktop = getDesktop(0).size()
        sx, sy = desktop.width() / 1920, desktop.height() / 1080
    except ImportError:
        sx = sy = 1
    screen.progress_size = (round(512 * sx), round(14 * sy))
    root = ET.fromstring(screen.skin)
    root.set("flags", "wfNoBorder")
    for node in root.iter():
        for attr in ("position", "size"):
            x, y = map(int, node.get(attr).split(","))
            minimum = 1 if attr == "size" else 0
            node.set(attr, "%d,%d" % (max(minimum, round(x * sx)),
                                     max(minimum, round(y * sy))))
        if node.get("font"):
            face, points = node.get("font").split(";")
            node.set("font", "%s;%d" % (face, round(int(points) * min(sx, sy))))
        for attr in ("itemHeight", "borderWidth"):
            if node.get(attr):
                node.set(attr, str(max(1, round(int(node.get(attr)) * sy))))
    screen.skin = ET.tostring(root, encoding="unicode")


class AbertisSatSelectScreen(Screen):
    # Full-HD skin reconstructed from the Titanium original
    # (scanner_screen.so fragments + DM920 screenshots, forum post 1059290198).
    skin = """
<screen name="AbertisSatSelectScreen" position="0,0" size="1920,1080" title="Select Satellite(s) to Scan" backgroundColor="#10141b">
  <widget name="hdr_title" position="58,36" size="1200,44" font="Bold;28" foregroundColor="#ffffff" backgroundColor="#10141b" transparent="1" />
  <widget name="session_badge" position="1650,40" size="210,36" font="Bold;22" halign="right" valign="center" foregroundColor="#32b9de" backgroundColor="#10141b" />
  <eLabel position="0,92" size="1920,5" backgroundColor="#00ff96" zPosition="3" />
  <widget name="info_lbl" position="60,114" size="1800,52" font="Regular;23" valign="center" foregroundColor="#32b9de" backgroundColor="#0a0d12" transparent="1" zPosition="3" />
  <widget name="sat_list" position="56,210" size="1808,600" font="Regular;30" itemHeight="60" enableWrapAround="1" backgroundColor="#0a0d12" foregroundColor="#ffffff" backgroundColorSelected="#00ff96" foregroundColorSelected="#000000" scrollbarMode="showOnDemand" transparent="1" zPosition="3" />
  <widget name="tip_lbl" position="60,834" size="1740,50" font="Regular;24" halign="center" valign="center" foregroundColor="#32b9de" backgroundColor="#0a0d12" transparent="1" zPosition="3" />
  <widget name="key_red" position="58,910" size="430,52" font="Bold;22" halign="center" valign="center" backgroundColor="#9f1313" foregroundColor="#ffffff" />
  <widget name="key_green" position="504,910" size="430,52" font="Bold;22" halign="center" valign="center" backgroundColor="#1f771f" foregroundColor="#ffffff" />
  <widget name="key_yellow" position="950,910" size="430,52" font="Bold;22" halign="center" valign="center" backgroundColor="#b58900" foregroundColor="#000000" />
  <widget name="key_blue" position="1396,910" size="430,52" font="Bold;22" halign="center" valign="center" backgroundColor="#185a9d" foregroundColor="#ffffff" />
</screen>"""

    def __init__(self, session):
        Screen.__init__(self, session)
        _fit_skin(self)
        self.setTitle(_("ABERTIS / T2-MI  MULTI-SAT DISCOVERY SCAN"))
        tpdata.ensure_data_files()
        _log("satselect open")
        try:
            self.version, self.transponders = load_transponders(config.TP_JSON)
        except Exception:
            self.version, self.transponders = load_transponders(
                config.DEFAULT_TP_JSON)
        self._reload_groups()
        checked, auto = _load_state()
        self.selection = SatSelection(self.groups, checked=checked, auto=auto)
        self._signal_ok = None
        self._signal_summary = None
        self._tester = None
        self._tester_timer = None
        self._tester_cleanup_registered = False
        self.rows = []
        self["hdr_title"] = Label(_("ABERTIS / T2-MI — SELECT SATELLITE(S)"))
        self["session_badge"] = Label("TITANIUM")
        self["sat_list"] = MenuList([])
        self["info_lbl"] = Label(
            _("ABERTIS TRANSPONDERS  (abertis_transponders.json)"))
        self["tip_lbl"] = Label(
            _("OK: toggle  ·  GREEN = Scan  ·  YELLOW: Test Signal  ·  "
              "BLUE/MENU: TPs"))
        self["key_red"] = Label(_("Close"))
        self["key_green"] = Label(_("Scan"))
        self["key_yellow"] = Label(_("Test Signal"))
        self["key_blue"] = Label(_("TP Manager"))
        try:
            self["sat_list"].enableAutoNavigation(False)
        except Exception:
            pass
        self["actions"] = ActionMap(
            ["OkCancelActions", "ColorActions", "DirectionActions",
             "MenuActions"], {
                "ok": self._on_ok,
                "cancel": self.close,
                "green": self._on_scan,
                "yellow": self._start_signal_test,
                "blue": self._on_manager,
                "menu": self._on_manager,
                "left": self._cycle_row,
                "right": self._cycle_row,
                "up": lambda: _list_move(self, "sat_list", -1),
                "down": lambda: _list_move(self, "sat_list", 1),
            }, prio=0)
        self._sync_worker = None
        self._sync_timer = None
        self.onLayoutFinish.append(self._focus_sat_list)
        self._refresh()

    def _focus_sat_list(self):
        try:
            self["sat_list"].enableAutoNavigation(False)
            self.setFocus(self["sat_list"])
            _log("satselect focus: instance=%s" % bool(
                getattr(self["sat_list"], "instance", None)))
        except Exception as exc:
            _log("satselect focus failed: %s" % exc)

    def _reload_groups(self):
        self.groups = group_by_orb(self.transponders)

    def _refresh(self):
        self.rows = build_sat_rows(
            self.groups, self.selection,
            signal_summary=getattr(self, "_signal_summary", None))
        # Plain strings: 1-element tuples are non-selectable header rows
        # in the OE-A listbox content and block all navigation.
        self["sat_list"].setList([row[0] for row in self.rows])
        self._nav_index = {"sat_list": 0}
        try:
            self["info_lbl"].setText(
                "ABERTIS TRANSPONDERS  (abertis_transponders.json)"
                "  ·  %d TPs selected" % len(
                    self.selection.selected_transponders()))
        except Exception:
            pass

    def _current_row(self):
        try:
            current = self["sat_list"].getCurrent()
        except Exception:
            return None
        if not current:
            return None
        text = current[0] if isinstance(current, tuple) else current
        for row in self.rows:
            if row[0] == text:
                return row
        return None

    def _cycle_row(self):
        # LEFT/RIGHT: jump to previous/next satellite row.
        try:
            index = self["sat_list"].getCurrentIndex()
        except Exception:
            return
        orb_rows = [i for i, row in enumerate(self.rows) if row[1] == "sat"]
        if not orb_rows:
            return
        # ActionMap cannot tell left from right here; right() is handled by
        # list navigation, so LEFT is treated as "previous satellite".
        previous = [i for i in orb_rows if i < index]
        target = previous[-1] if previous else orb_rows[-1]
        try:
            self["sat_list"].setCurrentIndex(target)
        except Exception:
            pass

    def _on_ok(self):
        row = self._current_row()
        if row is None:
            return
        _label, kind, orb = row
        if kind == "sat":
            self.selection.toggle_orb(orb)
        elif kind == "auto":
            self.selection.auto = not self.selection.auto
        elif kind == "toggleall":
            self._on_toggle_all()
            return
        elif kind == "sync":
            self._on_sync_enosat()
            return
        _save_state(self.selection)
        self._refresh()

    def _on_toggle_all(self):
        if self.selection.auto:
            self.selection.auto = False
        self.selection.toggle_all_configured()
        _save_state(self.selection)
        self._refresh()

    def _on_scan(self):
        _save_state(self.selection)
        if self.selection.auto:
            fallback = tpdata.load_fallback_feeds()
            pnr = _load_pnr()
            cw = keys_mod.read_softcam_keys()
            auto_feeds = builder.auto_detect_feeds(
                pnr=pnr, fallback=fallback, cw_by_sid=cw)
            if not auto_feeds:
                self.session.open(
                    MessageBox,
                    _("No Abertis data services found in lamedb.\n"
                      "Run a normal transponder scan first."),
                    MessageBox.TYPE_INFO)
                return
            self.session.open(
                AbertisScannerScreen, [], auto_feeds=auto_feeds)
            return
        tps = self.selection.selected_transponders()
        if not tps:
            row = self._current_row()
            if row is not None and row[1] == "sat":
                tps = dict(self.groups).get(row[2], [])
        if self._signal_ok is not None:
            tps = filter_locked_transponders(tps, self._signal_ok)
        if not tps:
            if self._signal_ok is not None:
                message = _(
                    "No transponders with signal left. "
                    "Run the signal test again or check the dish position.")
            else:
                message = _(
                    "Select at least one satellite (OK toggles it), "
                    "then press GREEN to scan.")
            self.session.open(MessageBox, message, MessageBox.TYPE_INFO)
            return
        self.session.open(AbertisScannerScreen, tps, full_scan=self._signal_ok is None)

    def _on_manager(self):
        self.session.openWithCallback(
            self._on_manager_closed, AbertisTpManagerScreen)

    def _on_manager_closed(self, result=None):
        try:
            self.version, self.transponders = load_transponders(config.TP_JSON)
        except Exception:
            pass
        self._reload_groups()
        known = set(self.selection.known)
        self.selection.checked.intersection_update(known)
        self.selection.known = [orb for orb, _tps in self.groups]
        self._refresh()
        if isinstance(result, Transponder):
            self.session.open(AbertisScannerScreen, [result])

    def _on_signal_progress(self, tp, index, total, locked, snr_pct):
        try:
            if locked is None:
                text = "Signal test %d/%d: %s — tuning..." % (
                    index + 1, total, tp.name)
            elif locked:
                text = "Signal test %d/%d: %s — LOCK SNR %d%%" % (
                    index + 1, total, tp.name, snr_pct)
            else:
                text = "Signal test %d/%d: %s — no lock (SNR %d%%)" % (
                    index + 1, total, tp.name, snr_pct)
            self["info_lbl"].setText(text)
        except Exception:
            pass

    def _start_signal_test(self):
        if self._tester is not None and not self._tester.done:
            return
        tps = list(self.transponders) if self.selection.auto \
            else self.selection.selected_transponders()
        if not tps:
            tps = list(self.transponders)
        if not self._tester_cleanup_registered:
            self.onClose.append(self._cleanup_tester)
            self._tester_cleanup_registered = True
        self._tester = scanctrl.SignalTester(
            self.session, on_progress=self._on_signal_progress)
        if not self._tester.start(tps):
            error = self._tester.error or "frontend not available"
            self._tester = None
            self.session.open(
                MessageBox,
                _("Signal test failed:\n%s" % error),
                MessageBox.TYPE_ERROR)
            return
        self._tester_timer = eTimer()
        self._tester_timer.callback.append(self._poll_signal_test)
        self._tester_timer.start(250, False)

    def _poll_signal_test(self):
        tester = self._tester
        if tester is None:
            return
        tester.poll()
        if not tester.done:
            return
        try:
            self._tester_timer.stop()
        except Exception:
            pass
        self._tester = None
        if tester.cancelled:
            return
        if tester.error:
            self.session.open(
                MessageBox,
                _("Signal test failed:\n%s" % tester.error),
                MessageBox.TYPE_ERROR)
            self._refresh()
            return
        if getattr(tester, "tune_failures", 0) and \
                tester.tune_failures >= len(tester.results):
            # Every tune raised (e.g. frontend rejected the parameters):
            # not a no-signal result - keep the previous selection intact.
            _log("signal test aborted: all tunes failed")
            self.session.open(
                MessageBox,
                _("Signal test failed: tuner did not accept any frequency."),
                MessageBox.TYPE_ERROR)
            self._refresh()
            return
        locked_keys = {key for key, (ok, _snr) in tester.results.items() if ok}
        self._signal_ok = locked_keys
        self._signal_summary = (len(locked_keys), len(tester.results))
        orb_locked = {}
        for tp in self.transponders:
            if tpdata.tp_key(tp) in locked_keys:
                orb_locked[tp.orb] = orb_locked.get(tp.orb, 0) + 1
        self.selection.checked = {
            orb for orb in self.selection.checked
            if orb_locked.get(orb, 0) > 0}
        _save_state(self.selection)
        _log("signal test: locked=%d/%d checked_orbs=%s" % (
            len(locked_keys), len(tester.results),
            sorted(self.selection.checked)))
        self._refresh()
        self.session.open(
            MessageBox,
            _("Signal test finished:\n%d/%d transponders locked.\n"
              "Only locked TPs will be scanned." % (
                  len(locked_keys), len(tester.results))),
            MessageBox.TYPE_INFO)

    def _cleanup_tester(self):
        try:
            if self._tester_timer is not None:
                self._tester_timer.stop()
        except Exception:
            pass
        if getattr(self, "_tester", None) is not None:
            try:
                self._tester.cancel()
            except Exception:
                pass
            self._tester = None

    def _on_sync_enosat(self):
        if self._sync_worker is not None and self._sync_worker.status == "running":
            return

        def operation():
            added, updated, parsed = enosat.sync_enosat(self.transponders)
            save_transponders(config.TP_JSON, self.version, self.transponders)
            return added, updated, parsed

        self._sync_worker = Worker(operation)
        self._sync_worker.start()
        self._sync_timer = eTimer()
        self._sync_timer.callback.append(self._poll_sync)
        self._sync_timer.start(300, False)
        self["info_lbl"].setText(_("Syncing transponders from Enosat..."))

    def _poll_sync(self):
        worker = self._sync_worker
        if worker is None or worker.status == "running":
            return
        try:
            self._sync_timer.stop()
        except Exception:
            pass
        self._sync_worker = None
        self._reload_groups()
        self._refresh()
        if worker.status == "error" or worker.result is None:
            _log("enosat sync failed: %s" % (worker.error or "no result"))
            self.session.open(
                MessageBox,
                _("Enosat sync failed:\n%s" % (worker.error or "unknown error")),
                MessageBox.TYPE_ERROR)
            return
        added, updated, parsed = worker.result
        _log("enosat sync: parsed=%d added=%d updated=%d" % (
            parsed, added, updated))
        self.session.open(
            MessageBox,
            _("Enosat sync complete: +%d added, %d updated (%d total TPs)."
              % (added, updated, len(self.transponders))),
            MessageBox.TYPE_INFO)


def _orb_of_feed(feed):
    namespace = getattr(feed, "namespace", 0) or 0
    pos = (int(namespace) >> 16) & 0xFFFF
    return pos if pos <= 1800 else pos - 3600


def _read_bouquet_entries(path):
    """Existing [(name, ref)] entries of a bouquet file (for merging)."""
    entries = []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except Exception:
        return entries
    for line in lines:
        if line.startswith("#SERVICE "):
            entries.append(["", line[9:].strip()])
        elif line.startswith("#DESCRIPTION ") and entries:
            entries[-1][0] = line[13:].strip()
    return [(name, ref) for name, ref in entries if ref]


def _snapshot_bouquet_refs():
    refs = set()
    for path in glob.glob(os.path.join(
            config.BOUQUET_DIR, "userbouquet.abertis_*.tv")):
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    if line.startswith("#SERVICE "):
                        refs.add(line[9:].strip())
        except Exception:
            pass
    return refs


def _is_hd_service(service):
    name = (getattr(service, "name", "") or "").upper()
    return "UHD" in name or "HD" in name


FILTER_LABELS = ["ALL", "TV", "RADIO", "HD/UHD", "NEW", "UPDATED"]


def passes_filter(mode, meta):
    if mode == 0:
        return True
    if mode == 1:
        return str(meta.get("type", "")).endswith("TV")
    if mode == 2:
        return meta.get("type") == "RADIO"
    if mode == 3:
        return bool(meta.get("hd"))
    if mode == 4:
        return meta.get("status") == "NEW"
    if mode == 5:
        return meta.get("status") == "UPDATED"
    return True


def build_row_text(meta):
    status = "> LIVE" if meta.get("live") else meta.get("status", "KNOWN")
    text = "%-8s %-7s %s" % (status, meta.get("type", "TV"), meta.get("name", ""))
    suffix = [part for part in (meta.get("codec", ""), meta.get("mux", ""),
                                meta.get("access", "")) if part]
    if suffix:
        text += "   " + "  ·  ".join(suffix)
    return text


class AbertisScannerScreen(Screen):
    # Full-HD skin reconstructed from the Titanium original
    # (scanner_screen.so fragments + DM920 screenshots, forum post 1059290198).
    skin = """
<screen name="AbertisScannerScreen" position="0,0" size="1920,1080" title="Abertis / T2-MI Live Discovery Scan" backgroundColor="#10141b">
  <widget name="hdr_title" position="58,36" size="1300,44" font="Bold;28" foregroundColor="#ffffff" backgroundColor="#10141b" transparent="1" />
  <widget name="session_badge" position="1480,40" size="380,36" font="Bold;22" halign="right" valign="center" foregroundColor="#ff6622" backgroundColor="#10141b" />
  <eLabel position="0,92" size="1920,5" backgroundColor="#00ff96" zPosition="3" />
  <widget name="pod0_box" position="60,106" size="290,84" backgroundColor="#0a0d12" borderColor="#9aa2aa" borderWidth="2" zPosition="2"  text=" "/>
  <widget name="pod1_box" position="362,106" size="290,84" backgroundColor="#0a0d12" borderColor="#32b9de" borderWidth="2" zPosition="2"  text=" "/>
  <widget name="pod2_box" position="664,106" size="290,84" backgroundColor="#0a0d12" borderColor="#c586e8" borderWidth="2" zPosition="2"  text=" "/>
  <widget name="pod3_box" position="966,106" size="290,84" backgroundColor="#0a0d12" borderColor="#32b9de" borderWidth="2" zPosition="2"  text=" "/>
  <widget name="pod4_box" position="1268,106" size="290,84" backgroundColor="#0a0d12" borderColor="#00ff96" borderWidth="2" zPosition="2"  text=" "/>
  <widget name="pod5_box" position="1570,106" size="290,84" backgroundColor="#0a0d12" borderColor="#ffaa00" borderWidth="2" zPosition="2"  text=" "/>
  <widget name="pod0_lbl" position="60,112" size="290,26" font="Regular;19" halign="center" foregroundColor="#9aa2aa" backgroundColor="#0a0d12" transparent="1" zPosition="3" />
  <widget name="pod1_lbl" position="362,112" size="290,26" font="Regular;19" halign="center" foregroundColor="#9aa2aa" backgroundColor="#0a0d12" transparent="1" zPosition="3" />
  <widget name="pod2_lbl" position="664,112" size="290,26" font="Regular;19" halign="center" foregroundColor="#9aa2aa" backgroundColor="#0a0d12" transparent="1" zPosition="3" />
  <widget name="pod3_lbl" position="966,112" size="290,26" font="Regular;19" halign="center" foregroundColor="#9aa2aa" backgroundColor="#0a0d12" transparent="1" zPosition="3" />
  <widget name="pod4_lbl" position="1268,112" size="290,26" font="Regular;19" halign="center" foregroundColor="#9aa2aa" backgroundColor="#0a0d12" transparent="1" zPosition="3" />
  <widget name="pod5_lbl" position="1570,112" size="290,26" font="Regular;19" halign="center" foregroundColor="#9aa2aa" backgroundColor="#0a0d12" transparent="1" zPosition="3" />
  <widget name="pod0_val" position="60,140" size="290,44" font="Bold;32" halign="center" foregroundColor="#ffffff" backgroundColor="#0a0d12" transparent="1" zPosition="3" />
  <widget name="pod1_val" position="362,140" size="290,44" font="Bold;32" halign="center" foregroundColor="#32b9de" backgroundColor="#0a0d12" transparent="1" zPosition="3" />
  <widget name="pod2_val" position="664,140" size="290,44" font="Bold;32" halign="center" foregroundColor="#c586e8" backgroundColor="#0a0d12" transparent="1" zPosition="3" />
  <widget name="pod3_val" position="966,140" size="290,44" font="Bold;32" halign="center" foregroundColor="#32b9de" backgroundColor="#0a0d12" transparent="1" zPosition="3" />
  <widget name="pod4_val" position="1268,140" size="290,44" font="Bold;32" halign="center" foregroundColor="#00ff96" backgroundColor="#0a0d12" transparent="1" zPosition="3" />
  <widget name="pod5_val" position="1570,140" size="290,44" font="Bold;32" halign="center" foregroundColor="#ffaa00" backgroundColor="#0a0d12" transparent="1" zPosition="3" />
  <eLabel text="&gt;&gt; ABERTIS PROGRESS &amp; SIGNAL" position="60,206" size="640,36" font="Bold;25" foregroundColor="#ff6622" backgroundColor="#10141b" transparent="1" zPosition="2" />
  <widget name="prog_box" position="60,246" size="640,302" backgroundColor="#0a0d12" borderColor="#ff6622" borderWidth="2" zPosition="2"  text=" "/>
  <widget name="scan_sat" position="76,262" size="608,34" font="Bold;24" foregroundColor="#32b9de" backgroundColor="#0a0d12" valign="center" transparent="1" zPosition="3" />
  <widget name="scan_state" position="76,302" size="608,36" font="Bold;26" foregroundColor="#ffffff" backgroundColor="#0a0d12" valign="center" transparent="1" zPosition="3" />
  <widget name="scan_tp" position="76,344" size="608,30" font="Regular;20" foregroundColor="#e2e6ea" backgroundColor="#0a0d12" valign="center" transparent="1" zPosition="3" />
  <widget name="prog_bar_bg" position="76,384" size="520,22" backgroundColor="#131c29" zPosition="3" />
  <widget name="prog_bar_fill" position="80,388" size="1,14" backgroundColor="#ff6622" zPosition="4" />
  <widget name="prog_pct" position="604,380" size="80,30" font="Bold;24" halign="right" valign="center" foregroundColor="#ff6622" backgroundColor="#0a0d12" transparent="1" zPosition="3" />
  <widget name="scan_meta" position="76,420" size="608,28" font="Regular;18" foregroundColor="#9aa2aa" backgroundColor="#0a0d12" valign="center" transparent="1" zPosition="3" />
  <eLabel position="76,456" size="608,2" backgroundColor="#28303d" zPosition="3" />
  <widget name="sig_snr" position="76,466" size="300,30" font="Bold;20" foregroundColor="#00ff96" backgroundColor="#0a0d12" valign="center" transparent="1" zPosition="3" />
  <widget name="sig_lock" position="376,466" size="300,30" font="Bold;20" halign="right" foregroundColor="#00ff96" backgroundColor="#0a0d12" valign="center" transparent="1" zPosition="3" />
  <widget name="sig_agc" position="76,502" size="608,28" font="Regular;20" foregroundColor="#32b9de" backgroundColor="#0a0d12" valign="center" transparent="1" zPosition="3" />
  <eLabel position="76,538" size="608,2" backgroundColor="#28303d" zPosition="3" />
  <widget name="last_srv" position="76,548" size="608,64" font="Regular;18" foregroundColor="#e2e6ea" backgroundColor="#0a0d12" valign="top" transparent="1" zPosition="3" />
  <eLabel text="&gt;&gt; CHANNEL INSPECTOR" position="60,564" size="640,36" font="Bold;25" foregroundColor="#32b9de" backgroundColor="#10141b" transparent="1" zPosition="2" />
  <widget name="insp_box" position="60,606" size="640,340" backgroundColor="#0a0d12" borderColor="#32b9de" borderWidth="2" zPosition="2"  text=" "/>
  <widget name="det_title" position="76,620" size="608,38" font="Bold;26" foregroundColor="#ffffff" backgroundColor="#0a0d12" valign="center" transparent="1" zPosition="3" />
  <widget name="det_prov" position="76,666" size="608,28" font="Regular;20" foregroundColor="#32b9de" backgroundColor="#0a0d12" valign="center" transparent="1" zPosition="3" />
  <widget name="det_tp" position="76,700" size="608,28" font="Regular;20" foregroundColor="#e2e6ea" backgroundColor="#0a0d12" valign="center" transparent="1" zPosition="3" />
  <widget name="det_pids" position="76,734" size="608,28" font="Regular;19" foregroundColor="#9aa2aa" backgroundColor="#0a0d12" valign="center" transparent="1" zPosition="3" />
  <widget name="det_diff" position="76,768" size="608,60" font="Regular;20" foregroundColor="#ffaa00" backgroundColor="#0a0d12" valign="top" transparent="1" zPosition="3" />
  <widget name="det_hint" position="76,900" size="608,30" font="Regular;18" foregroundColor="#9aa2aa" backgroundColor="#0a0d12" valign="center" transparent="1" zPosition="3" />
  <widget name="tab_0" position="724,206" size="180,40" font="Bold;20" halign="center" valign="center" backgroundColor="#00ff96" foregroundColor="#000000" zPosition="3" />
  <widget name="tab_1" position="915,206" size="180,40" font="Bold;20" halign="center" valign="center" backgroundColor="#131c29" foregroundColor="#9aa2aa" zPosition="3" />
  <widget name="tab_2" position="1106,206" size="180,40" font="Bold;20" halign="center" valign="center" backgroundColor="#131c29" foregroundColor="#9aa2aa" zPosition="3" />
  <widget name="tab_3" position="1297,206" size="180,40" font="Bold;20" halign="center" valign="center" backgroundColor="#131c29" foregroundColor="#9aa2aa" zPosition="3" />
  <widget name="tab_4" position="1488,206" size="180,40" font="Bold;20" halign="center" valign="center" backgroundColor="#131c29" foregroundColor="#9aa2aa" zPosition="3" />
  <widget name="tab_5" position="1679,206" size="180,40" font="Bold;20" halign="center" valign="center" backgroundColor="#131c29" foregroundColor="#9aa2aa" zPosition="3" />
  <widget name="ch_border" position="716,246" size="1144,700" backgroundColor="#0a0d12" borderColor="#1f771f" borderWidth="2" zPosition="2"  text=" "/>
  <eLabel text="STATUS" position="740,254" size="120,28" font="Bold;17" foregroundColor="#9aa2aa" backgroundColor="#0a0d12" transparent="1" zPosition="3" />
  <eLabel text="TYPE" position="866,254" size="90,28" font="Bold;17" foregroundColor="#9aa2aa" backgroundColor="#0a0d12" transparent="1" zPosition="3" />
  <eLabel text="CHANNEL" position="962,254" size="430,28" font="Bold;17" foregroundColor="#9aa2aa" backgroundColor="#0a0d12" transparent="1" zPosition="3" />
  <eLabel text="CODEC" position="1398,254" size="150,28" font="Bold;17" foregroundColor="#9aa2aa" backgroundColor="#0a0d12" transparent="1" zPosition="3" />
  <eLabel text="MUX / PID" position="1554,254" size="150,28" font="Bold;17" foregroundColor="#9aa2aa" backgroundColor="#0a0d12" transparent="1" zPosition="3" />
  <eLabel text="ACCESS" position="1710,254" size="140,28" font="Bold;17" halign="right" foregroundColor="#9aa2aa" backgroundColor="#0a0d12" transparent="1" zPosition="3" />
  <widget name="ch_list" position="724,286" size="1128,652" font="Regular;24" itemHeight="48" enableWrapAround="1" backgroundColor="#0a0d12" foregroundColor="#ffffff" backgroundColorSelected="#00ff96" foregroundColorSelected="#000000" scrollbarMode="showOnDemand" transparent="1" zPosition="3" />
  <widget name="key_red" position="58,970" size="430,52" font="Bold;22" halign="center" valign="center" backgroundColor="#9f1313" foregroundColor="#ffffff" />
  <widget name="key_green" position="504,970" size="430,52" font="Bold;22" halign="center" valign="center" backgroundColor="#1f771f" foregroundColor="#ffffff" />
  <widget name="key_yellow" position="950,970" size="430,52" font="Bold;22" halign="center" valign="center" backgroundColor="#b58900" foregroundColor="#000000" />
  <widget name="key_blue" position="1396,970" size="430,52" font="Bold;22" halign="center" valign="center" backgroundColor="#185a9d" foregroundColor="#ffffff" />
</screen>
"""

    def __init__(self, session, transponders, auto_feeds=None, full_scan=False):
        Screen.__init__(self, session)
        _fit_skin(self)
        self.full_scan = full_scan
        self.setTitle(_("Abertis / T2-MI Live Discovery Scan"))
        self.jobs = []
        for tp in transponders or []:
            self.jobs.append({"tp": tp, "orb": tp.orb,
                              "title": tp.bouquet_title(), "feeds": None})
        if auto_feeds:
            by_orb = {}
            for feed in auto_feeds:
                by_orb.setdefault(_orb_of_feed(feed), []).append(feed)
            for orb in sorted(by_orb):
                self.jobs.append({
                    "tp": None, "orb": orb,
                    "title": "***** ABERTIS | %s *****" % config.orbital_str(orb),
                    "feeds": by_orb[orb]})
        self.job_index = 0
        self.phase = "idle"
        self.rows = []
        self.rows_data = []
        self.pending = []
        self.per_orb = {}
        self.ok_feeds = {}
        self.total_channels = 0
        self.done_tps = 0
        self.cancel_event = threading.Event()
        self.worker = None
        self.controller = None
        self.current_result = None
        self._prev_ref = None
        try:
            ref = session.nav.getCurrentlyPlayingServiceReference()
            if ref is not None:
                self._prev_ref = ref.toString()
        except Exception:
            self._prev_ref = None
        self["hdr_title"] = Label(_("22 Ti  •  ABERTIS / T2-MI  MULTI-SAT DISCOVERY SCAN"))
        self["session_badge"] = Label("SCANNING")
        self["info_lbl"] = Label(_("Reads live SDT / NIT / PAT / PMT directly from satellite stream"))
        for _pod_index, _pod_label in enumerate(
                ["TOTAL", "TV CHANNELS", "RADIO", "MUXES LOCKED",
                 "NEW (ADDED)", "UPDATED"]):
            self["pod%d_lbl" % _pod_index] = Label(_pod_label)
            self["pod%d_val" % _pod_index] = Label("0")
        for _tab_index, _tab_label in enumerate(FILTER_LABELS):
            self["tab_%d" % _tab_index] = Label("%s (0)" % _tab_label)
        self["scan_sat"] = Label("")
        self["scan_state"] = Label(_("Scanning transponders..."))
        self["scan_tp"] = Label("")
        self["prog_bar_bg"] = Label("")
        self["prog_bar_fill"] = Label("")
        for _box_index in range(6):
            self["pod%d_box" % _box_index] = Label("")
        self["prog_box"] = Label("")
        self["insp_box"] = Label("")
        self["ch_border"] = Label("")
        self["prog_pct"] = Label("0%")
        self["scan_meta"] = Label("")
        self["sig_snr"] = Label("SNR: --")
        self["sig_lock"] = Label("")
        self["sig_agc"] = Label("AGC: --")
        self["last_srv"] = Label("")
        self["det_title"] = Label("")
        self["det_prov"] = Label("")
        self["det_tp"] = Label("")
        self["det_pids"] = Label("")
        self["det_diff"] = Label("")
        self["det_hint"] = Label(_("OK / GREEN = Zap  •  BLUE = Rescan  •  MENU = Edit/Add TPs"))
        self["ch_list"] = MenuList([])
        self["key_red"] = Label(_("Back to Sats"))
        self["key_green"] = Label(_("Zap Channel"))
        self["key_yellow"] = Label(_("Filter: ALL"))
        self["key_blue"] = Label(_("Rescan"))
        self._snapshot_refs = _snapshot_bouquet_refs()
        self._playing_ref = self._prev_ref
        self._feeds_total = 0
        self._counts = [0] * 6
        self._start_time = None
        self._current_pid = None
        self._extract_done = 0
        self._extract_total = 0
        self.filter_mode = 0
        self._view = []
        self["actions"] = ActionMap(
            ["OkCancelActions", "DirectionActions", "MenuActions",
             "ColorActions"], {
                "ok": self._on_ok,
                "cancel": self._on_cancel,
                "menu": self._open_tp_manager,
                "yellow": lambda: self._cycle_filter(1),
                "blue": self._rescan_current,
                "left": lambda: self._cycle_filter(-1),
                "right": lambda: self._cycle_filter(1),
                "up": lambda: _list_move(self, "ch_list", -1),
                "down": lambda: _list_move(self, "ch_list", 1),
            }, prio=1)
        self["ch_list"].enableAutoNavigation(False) if hasattr(
            self["ch_list"], "enableAutoNavigation") else None
        try:
            # MenuList.selectionChanged is the callback dispatcher; the
            # callbacks themselves live in onSelectionChanged.
            self["ch_list"].onSelectionChanged.append(self._on_selection_changed)
        except Exception:
            pass
        self.timer = eTimer()
        self.timer.callback.append(self._poll)
        self.onLayoutFinish.append(self._start)

    # -- list helpers -------------------------------------------------------
    def _add_row(self, text, payload=None, is_radio=False, meta=None):
        meta = dict(meta or {})
        meta.setdefault("name", text.strip())
        if "type" not in meta:
            meta["type"] = "RADIO" if is_radio else "SD TV"
        meta.setdefault("status", "KNOWN")
        meta.setdefault("kind", "channel")
        self.rows.append((text,))
        self.rows_data.append((payload, bool(is_radio), meta))
        self._render_rows(follow=True)
        self._update_metrics()
        self._update_tabs()

    def _render_rows(self, follow=False):
        self._view = []
        visible = []
        for index, entry in enumerate(self.rows_data):
            payload = entry[0] if isinstance(entry, tuple) else entry
            meta = dict(entry[2]) if len(entry) > 2 and isinstance(entry[2], dict) else {}
            if meta.get("kind", "channel") != "channel" and self.filter_mode != 0:
                continue
            meta["live"] = bool(payload) and payload == getattr(
                self, "_playing_ref", None)
            if not passes_filter(self.filter_mode, meta):
                continue
            self._view.append(index)
            # Plain strings, not 1-tuples (see _list_move docstring).
            visible.append(build_row_text(meta))
        try:
            self["ch_list"].setList(visible)
            if follow and visible:
                self["ch_list"].goBottom()
        except Exception:
            pass
        try:
            _nav_shadow(self)["ch_list"] = self["ch_list"].getCurrentIndex()
        except Exception:
            pass

    def _cycle_filter(self, direction):
        self.filter_mode = (self.filter_mode + direction) % 6
        self._update_tabs()
        self._render_rows()

    def _filter_counts(self):
        counts = [0] * 6
        for entry in self.rows_data:
            meta = entry[2] if len(entry) > 2 and isinstance(entry[2], dict) else {}
            if meta.get("kind", "channel") != "channel":
                continue
            counts[0] += 1
            if str(meta.get("type", "")).endswith("TV"):
                counts[1] += 1
            if meta.get("type") == "RADIO":
                counts[2] += 1
            if meta.get("hd"):
                counts[3] += 1
            if meta.get("status") == "NEW":
                counts[4] += 1
            if meta.get("status") == "UPDATED":
                counts[5] += 1
        return counts

    def _update_metrics(self):
        try:
            counts = self._filter_counts()
            self._counts = counts
            self["pod0_val"].setText(str(counts[0]))
            self["pod1_val"].setText(
                "%d (%d HD)" % (counts[1], counts[3]) if counts[3]
                else str(counts[1]))
            self["pod2_val"].setText(str(counts[2]))
            self["pod3_val"].setText("%d/%d" % (
                len(self.ok_feeds), self._feeds_total))
            self["pod4_val"].setText(str(counts[4]))
            self["pod5_val"].setText(str(counts[5]))
        except Exception:
            pass

    def _update_tabs(self):
        counts = self._filter_counts()
        try:
            from enigma import gRGB
        except Exception:
            gRGB = None
        for index, label in enumerate(FILTER_LABELS):
            try:
                widget = self["tab_%d" % index]
                active = index == self.filter_mode
                widget.setText("%s (%d)" % (label, counts[index]))
                if gRGB is not None:
                    widget.instance.setBackgroundColor(
                        gRGB(0x00FF96 if active else 0x131C29))
                    try:
                        widget.instance.setForegroundColor(
                            gRGB(0x000000 if active else 0x9AA2AA))
                    except Exception:
                        pass
            except Exception:
                pass
        try:
            self["key_yellow"].setText(
                "Filter: %s" % FILTER_LABELS[self.filter_mode])
        except Exception:
            pass

    def _on_selection_changed(self):
        """Fill the CHANNEL INSPECTOR labels for the selected row."""
        try:
            index = self["ch_list"].getCurrentIndex()
            if index is None or index < 0 or index >= len(self._view):
                return
            entry = self.rows_data[self._view[index]]
            payload = entry[0] if isinstance(entry, tuple) else entry
            meta = dict(entry[2]) if len(entry) > 2 and isinstance(entry[2], dict) else {}
            live = bool(payload) and payload == getattr(
                self, "_playing_ref", None)
            name = meta.get("name", "")
            self["det_title"].setText(name + (" [PLAYING]" if live else ""))
            self["det_prov"].setText("Provider: %s • Mux: %s" % (
                meta.get("provider") or "-", meta.get("mux") or "-"))
            self["det_tp"].setText(
                meta.get("tp_text", "") or (payload or "")[:72])
            if meta.get("sid") is not None:
                parts = ["PNR: %d (0x%04X)" % (meta["sid"], meta["sid"])]
                if meta.get("vpid"):
                    parts.append("VPID: %d" % meta["vpid"])
                if meta.get("apid"):
                    parts.append("APID: %d" % meta["apid"])
                self["det_pids"].setText(" • ".join(parts))
            else:
                parsed = builder.parse_ref(payload) if payload else None
                if parsed is not None:
                    self["det_pids"].setText(
                        "SID 0x%X  TSID 0x%X  ONID 0x%X" % (
                            parsed["sid"], parsed["tsid"], parsed["onid"]))
            self["det_diff"].setText("Status: %s • Ref: %s" % (
                "LIVE" if live else meta.get("status", "KNOWN"),
                payload or ""))
        except Exception:
            pass

    def _on_ok(self):
        try:
            index = self["ch_list"].getCurrentIndex()
        except Exception:
            return
        if index is None or index < 0 or index >= len(self._view):
            return
        entry = self.rows_data[self._view[index]]
        payload = entry[0] if isinstance(entry, tuple) else entry
        if payload:
            self._playing_ref = payload
            e2.zap(payload)
            self._render_rows()

    def _open_tp_manager(self):
        # MENU = Edit TPs (original hint).  Only between jobs, never while
        # a scan/extraction is running.
        if self.phase not in ("idle", "done"):
            return
        try:
            self.session.openWithCallback(
                self._on_tp_manager_closed, AbertisTpManagerScreen)
        except Exception as exc:
            _log("open tp manager failed: %s" % exc)

    def _on_tp_manager_closed(self, result=None):
        if isinstance(result, Transponder):
            self.jobs = [{"tp": result, "orb": result.orb,
                          "title": result.bouquet_title(), "feeds": None}]
            self.job_index = 0
            self._next_job()

    def _rescan_current(self):
        # BLUE = Rescan (original hint): restart the last job once finished.
        if self.phase != "done" or not self.jobs:
            return
        self.job_index = len(self.jobs) - 1
        self.phase = "idle"
        self.timer.start(250, False)
        self._next_job()

    def _on_cancel(self):
        self.cancel_event.set()
        if self.phase in ("extract", "finalize") and self.worker is not None:
            return
        if self.controller is not None:
            try:
                self.controller.cancel()
            except Exception:
                pass
        self._finish(cancelled=True)

    # -- flow ---------------------------------------------------------------
    def _start(self):
        try:
            self["ch_list"].enableAutoNavigation(False)
            self.setFocus(self["ch_list"])
            _log("scanner focus: instance=%s" % bool(
                getattr(self["ch_list"], "instance", None)))
        except Exception as exc:
            _log("scanner focus failed: %s" % exc)
        if not self.jobs:
            self._finish(cancelled=False)
            return
        self._prepare_playback()
        self._start_time = time.time()
        self.timer.start(250, False)
        self._next_job()

    def _prepare_playback(self):
        """Keep OSCam off the Abertis carriers and block the watchdog."""
        astracore.touch_scan_lock()
        try:
            sids = _oscam_outer_sids()
            changed, message = keys_mod.sync_oscam_excludes(
                sids, config.MANIFEST)
            if changed:
                _log("scan: OSCam Abertis ignore rules updated (%s)"
                     % message)
        except Exception as exc:
            _log("scan: OSCam ignore sync failed: %s" % exc)

    def _sat_summary(self, job):
        orb = job["orb"]
        tps = [entry["tp"] for entry in self.jobs
               if entry["orb"] == orb and entry["tp"] is not None]
        if tps:
            return "%s  (%d TPs / %d PIDs)" % (
                config.orbital_str(orb), len(tps),
                sum(len(tp.pids) for tp in tps))
        return "%s  (%d PIDs)" % (
            config.orbital_str(orb), len(job.get("feeds") or []))

    def _next_job(self):
        if self.cancel_event.is_set() or self.job_index >= len(self.jobs):
            self._finish(cancelled=self.cancel_event.is_set())
            return
        self.current_result = None
        job = self.jobs[self.job_index]
        tp = job["tp"]
        label = tp.name if tp is not None else "Auto-Detect lamedb"
        try:
            self["scan_sat"].setText(self._sat_summary(job))
            self["scan_tp"].setText(label)
            self["session_badge"].setText("SCANNING")
            self._show_signal({})
        except Exception:
            pass
        self._update_metrics()
        if tp is None:
            self.phase = "extract"
            self._start_extract(job["feeds"] or [], job)
            return
        self._add_row("[TP] %s" % tp.name)
        self.controller = scanctrl.ScanController(
            self.session, on_new=self._on_scanned_service)
        self.phase = "scan"
        result = self.controller.start_tp(tp)
        if result:
            self._finish_job_errors(
                job, ["scan start failed (%s)" % result])
            # Defer advancing to the timer: advancing synchronously here
            # recurses through every remaining job on repeated failures.
            self.phase = "advance"
            return
        self._update_progress()

    def _on_scanned_service(self, name, ref):
        # Called from the scan callback (GUI thread on OE-A).
        parsed = builder.parse_ref(ref)
        is_radio = parsed is not None and parsed["type"] == 2
        is_data = parsed is not None and parsed["type"] >= 0xC
        if is_data:
            # Outer feed carriers are not channels.  The extraction step
            # adds the real SDT-named services; never show "11347H SID
            # 0xce5" as if it were a channel.
            return
        tp = None
        if 0 <= self.job_index < len(self.jobs):
            tp = self.jobs[self.job_index].get("tp")
        meta = {
            "kind": "data" if is_data else "channel",
            "type": ("DATA" if is_data else
                     ("RADIO" if is_radio else "SD TV")),
            "status": "KNOWN",
            "access": (("BISS" if tp is not None and tp.biss else "T2-MI")
                       if is_data else "FREE"),
            "tp_text": (("TP: %s %d MHz %s" % (
                tp.orbital_str, tp.freq_khz // 1000, tp.pol))
                if tp is not None else ""),
        }
        self._add_row(name, payload=ref, is_radio=is_radio, meta=meta)
        try:
            self["last_srv"].setText(name or "")
        except Exception:
            pass

    def _advance(self):
        self.job_index += 1
        self.done_tps += 1
        self._next_job()

    def _finish_job_errors(self, job, errors):
        _log("job %s errors: %s" % (job["title"], errors))

    def _start_extract(self, feeds, job):
        fallback = tpdata.load_fallback_feeds()
        pnr = _load_pnr()
        cw = keys_mod.read_softcam_keys()
        # Free the only tuner for the private astra: a failing live
        # service (wrong satellite) otherwise retunes forever and starves
        # the streamserver, giving every feed 0 bitrate.
        try:
            self.session.nav.stopService()
        except Exception:
            pass
        self.phase = "extract"
        self._extract_done = 0
        self._extract_total = len(feeds or [])
        if job["tp"] is not None and job.get("scanned") is not None:
            operation = lambda: builder.extract_tp(
                job["tp"], job["scanned"], pnr, fallback, cw,
                settle=0.8, on_service=self._queue_service,
                progress=self._extract_progress,
                cancel_event=self.cancel_event)
        else:
            operation = lambda: builder.extract_feeds(
                feeds, settle=0.8, on_service=self._queue_service,
                progress=self._extract_progress,
                cancel_event=self.cancel_event, pnr=pnr)
        self.worker = Worker(operation)
        self.worker.start()

    def _queue_service(self, service, feed):
        # Runs in the worker thread: only append to the plain list.
        self._current_pid = getattr(feed, "pid", None)
        self.pending.append((service, feed))

    def _drain_pending(self):
        while self.pending:
            service, feed = self.pending.pop(0)
            name = (service.name or "").strip()
            if not name or getattr(service, "service_type", 1) >= 0x80:
                # Never substitute the outer feed name for a detected
                # channel name in the scanner interface.
                continue
            ref = bouquet_mod.service_ref(service, feed)
            codec = "/".join([part for part in (
                getattr(service, "vcodec", ""), getattr(service, "acodec", ""))
                if part])
            tp = getattr(feed, "tp", None)
            if tp is not None:
                tp_text = "TP: %s %d MHz %s • Outer PID %d (0x%X)" % (
                    tp.orbital_str, tp.freq_khz // 1000, tp.pol,
                    feed.pid, feed.pid)
            else:
                tp_text = "Outer PID %d (0x%X)" % (feed.pid, feed.pid)
            meta = {
                "kind": "channel",
                "type": ("RADIO" if service.service_type == 2 else
                         ("HD TV" if _is_hd_service(service) else "SD TV")),
                "status": ("UPDATED" if ref in self._snapshot_refs else "NEW"),
                "hd": _is_hd_service(service),
                "provider": getattr(service, "provider", ""),
                "mux": "[%d]" % feed.pid,
                "access": ("T2-MI" if getattr(feed, "t2mi", False) else
                           ("BISS" if getattr(feed, "key", None) else "FREE")),
                "codec": codec,
                "tp_text": tp_text,
                "sid": service.sid,
                "vpid": service.vpid,
                "apid": service.apid,
            }
            self._add_row(name, payload=ref,
                          is_radio=getattr(service, "service_type", 1) == 2,
                          meta=meta)
            try:
                if getattr(self, "_current_pid", None) is not None:
                    self["scan_tp"].setText(tp_text)
            except Exception:
                pass

    def _finish_job(self, job, extracted):
        orb = job["orb"]
        slot = self.per_orb.setdefault(
            orb, {"title": job["title"], "services": [], "native": []})
        seen_native = {ref for _n, ref in slot["native"]}
        for name, ref in extracted.native:
            if ref not in seen_native:
                slot["native"].append((name, ref))
                seen_native.add(ref)
        slot["services"].extend(extracted.services)
        working = {getattr(feed, "pid", None): feed
                   for feed in getattr(extracted, "ok_feeds", [])}
        for feed in extracted.feeds:
            if feed.pid in extracted.feeds_ok:
                self.ok_feeds[feed.pid] = working.get(feed.pid, feed)
        self.total_channels += len(extracted.services) + len(extracted.native)
        self._feeds_total += len(extracted.feeds)
        self._extract_done = self._extract_total
        orb_channels = len(slot["services"]) + len(slot["native"])
        last_for_orb = (
            self.job_index + 1 >= len(self.jobs)
            or self.jobs[self.job_index + 1]["orb"] != orb)
        try:
            self["scan_state"].setText("%s - %d channels" % (
                "Scan Complete" if last_for_orb else "TP Complete",
                orb_channels))
        except Exception:
            pass
        self._update_metrics()
        slot.setdefault("scanned", set()).update(f.pid for f in extracted.feeds)
        if job["tp"] is not None:
            slot["scanned"].update(job["tp"].pids)
        if extracted.errors:
            _log("job %s errors: %s" % (job["title"], extracted.errors[:4]))

    def _publish_bouquets(self):
        for orb, slot in self.per_orb.items():
            if not slot["services"] and not slot["native"]:
                continue
            path = os.path.join(config.BOUQUET_DIR,
                                config.bouquet_filename(orb))
            try:
                deduped = _dedupe_services(slot["services"])
                merged_native = list(slot["native"])
                if not self.full_scan:
                    merged_native.extend(bouquet_mod.retained_entries(
                        _read_bouquet_entries(path), slot["scanned"], config.ASTRA_CONF))
                bouquet_mod.build_mixed_bouquet(
                    deduped, merged_native,
                    path, slot["title"], manifest_path=config.MANIFEST)
                bouquet_mod.register_bouquet(
                    config.BOUQUETS_TV, os.path.basename(path),
                    manifest_path=config.MANIFEST)
            except Exception as exc:
                _log("bouquet write failed %s: %s" % (path, exc))

    def _poll(self):
        try:
            # MenuList selectionChanged is not reliable on this OE-A build
            # when lists are rebuilt programmatically; refresh the
            # inspector from the current cursor on every tick instead.
            self._on_selection_changed()
        except Exception:
            pass
        try:
            self._poll_inner()
        except Exception as exc:
            _log("scanner poll error: %s" % exc)
            if self.phase in ("scan", "extract"):
                self._advance()

    def _show_signal(self, status, last=False):
        def percent(key):
            value = status.get(key)
            if not isinstance(value, (int, float)) or not 0 <= value <= 65536:
                return "--"
            return "%d%%" % int(value * 100 / 65536)

        snr = percent("tuner_signal_quality")
        db = status.get("tuner_signal_quality_db")
        if isinstance(db, (int, float)) and 0 < db < 10000:
            snr += " (%.2f dB)" % (db / 100)
        locked = status.get("tuner_locked")
        state = "TUNING" if locked is None else ("LOCKED" if locked else "NO LOCK")
        if last:
            state = "TP: " + state if locked is not None else "--"
        self["sig_snr"].setText("SNR: " + snr)
        agc = percent("tuner_signal_power")
        # Si2166D reports small nonzero counts without a calibrated scale.
        power = status.get("tuner_signal_power")
        if agc == "0%" and power:
            agc = "%d (raw)" % power
        self["sig_agc"].setText("AGC: " + agc)
        self["sig_lock"].setText(state)

    def _poll_inner(self):
        if self.phase == "advance":
            self._advance()
            return
        if self.phase == "scan" and self.controller is not None:
            self._show_signal(self.controller.signal_status(), last=self.controller.done)
            self._update_progress()
            if not self.controller.done:
                return
            job = self.jobs[self.job_index]
            job["scanned"] = list(self.controller.services)
            # Release the controller (and its eComponentScan) before the
            # astra extraction needs the frontend.
            self.controller = None
            gc.collect()
            feeds, native = builder.build_feeds_for_tp(
                job["tp"], job["scanned"], _load_pnr(),
                tpdata.load_fallback_feeds(), keys_mod.read_softcam_keys())
            if job["tp"].kind == "mis" or (
                    job["tp"].kind == "t2mi" and builder._has_native_inner(native)):
                extracted = builder.ExtractResult(native=list(job["scanned"])
                                                  if job["tp"].kind == "mis"
                                                  else native)
                self._finish_job(job, extracted)
                self._advance()
                return
            if not feeds:
                extracted = builder.ExtractResult(native=native)
                extracted.errors.append("no carrier feeds identified")
                self._finish_job(job, extracted)
                self._advance()
                return
            self._start_extract(feeds, job)
            return
        if self.phase == "extract":
            self._drain_pending()
            self._update_progress()
            try:
                if (self.session.nav.getCurrentlyPlayingServiceReference()
                        is not None):
                    self.session.nav.stopService()
            except Exception:
                pass
            if self.worker is None or self.worker.status == "running":
                return
            job = self.jobs[self.job_index]
            if self.worker.status == "error" or self.worker.result is None:
                _log("extract worker error: %s" % (self.worker.error or ""))
                extracted = builder.ExtractResult()
                extracted.errors.append(str(self.worker.error or "extract failed"))
            else:
                extracted = self.worker.result
                # Native part was decided before extraction for t2mi/mis;
                # extract_tp (used when scanned preset) already includes it.
                if job["tp"] is not None and not extracted.native:
                    _feeds, native = builder.build_feeds_for_tp(
                        job["tp"], job.get("scanned") or [], _load_pnr(),
                        tpdata.load_fallback_feeds(),
                        keys_mod.read_softcam_keys())
                    extracted.native = native
            self.worker = None
            self._finish_job(job, extracted)
            self._advance()
            return
        if self.phase == "finalize":
            if self.worker is None or self.worker.status in ("idle", "running"):
                return
            if not self.worker.result:
                _log("Playback failed: %s" % self.worker.error)
                self.cancel_event.set()
            self.worker = None
            self._finish(cancelled=self.cancel_event.is_set())

    def _extract_progress(self, pid, index, total):
        # Worker thread: plain attribute writes only.
        self._current_pid = pid
        self._extract_done = max(0, index - 1)
        self._extract_total = total

    def _overall_percent(self):
        total = len(self.jobs)
        if not total:
            return 100
        index = min(self.job_index, total - 1)
        if self.phase == "done":
            if self.cancel_event.is_set():
                frac = (self._extract_done / self._extract_total
                        if self._extract_total else 0.0)
                return int(100 * (index + frac) / total)
            return 100
        if self.phase == "scan" and self.controller is not None:
            frac = (self.controller.progress or 0) / 100.0
        elif self.phase == "extract":
            frac = (self._extract_done / self._extract_total
                    if self._extract_total else 0.0)
        elif self.phase == "finalize":
            frac = 1.0
        else:
            frac = 0.0
        return max(0, min(100, int(100 * (index + frac) / total)))

    def _set_progress(self, pct):
        pct = max(0, min(100, int(pct)))
        try:
            from enigma import eSize
            length, height = self.progress_size
            width = max(1, int(length * pct / 100))
            self["prog_bar_fill"].instance.resize(eSize(width, height))
        except Exception:
            pass
        try:
            self["prog_pct"].setText("%d%%" % pct)
        except Exception:
            pass

    def _update_progress(self):
        try:
            self._set_progress(self._overall_percent())
            self._update_metrics()
            try:
                counts = getattr(self, "_counts", [0] * 6)
                elapsed = int(time.time() - self._start_time) \
                    if getattr(self, "_start_time", None) else 0
                self["scan_meta"].setText(
                    "Elapsed %d:%02d • lamedb: +%d new, %d updated • Bouquet: %d" % (
                        elapsed // 60, elapsed % 60,
                        counts[4], counts[5], counts[0]))
            except Exception:
                pass
            if self.phase == "scan":
                value = 0
                if self.controller is not None:
                    value = int(self.controller.progress or 0)
                if value:
                    self["scan_state"].setText(
                        _("Scanning transponders... %d%%") % value)
                else:
                    found = 0
                    if self.controller is not None:
                        found = len(self.controller.services)
                    self["scan_state"].setText(
                        _("Scanning transponders... %d services found") % found)
            elif self.phase == "extract":
                self["scan_state"].setText(
                    "Extracting PID %s (%d/%d)..." % (
                        self._current_pid or "-",
                        self._extract_done, self._extract_total))
        except Exception:
            pass

    def _finish(self, cancelled=False):
        try:
            self.timer.stop()
        except Exception:
            pass
        self.phase = "done"
        ok_feeds = [self.ok_feeds[pid] for pid in sorted(self.ok_feeds)]
        if ok_feeds and not cancelled:
            self.worker = Worker(lambda: builder.finalize(ok_feeds))
            self.worker.start()
            self.timer.start(300, False)
            self.phase = "finalize"
            # finalize completion re-enters _finish via _poll_inner, but
            # guard against loops: mark by clearing ok_feeds.
            self.ok_feeds = {}
            try:
                self["scan_state"].setText(_("Starting Abertis playback service..."))
            except Exception:
                pass
            return
        if not cancelled:
            self._publish_bouquets()
        if os.path.exists(config.ASTRA_CONF) and not astracore.running(config.ASTRA_PID):
            astracore.start(config.ASTRA_BIN, config.ASTRA_CONF,
                            config.ASTRA_PID, config.ASTRA_LOG)
        try:
            e2.reload_services()
        except Exception:
            pass
        if self._prev_ref:
            self._playing_ref = self._prev_ref
            e2.zap(self._prev_ref)
        try:
            self._set_progress(
                self._overall_percent() if cancelled else 100)
            self["session_badge"].setText(
                "CANCELLED" if cancelled else "COMPLETE")
            if not cancelled and self.total_channels:
                self["last_srv"].setText(
                    "Saved Abertis / T2-MI bouquet(s) in Favourites\n"
                    "Log: /tmp/titaniumabertis.log")
        except Exception:
            pass
        text = _(
            "Scan %s.\nTransponders: %d/%d\nChannels found: %d\n"
            "Saved Abertis / T2-MI bouquet(s) in Favourites" % (
                "cancelled" if cancelled else "finished",
                self.done_tps, len(self.jobs), self.total_channels))
        _log("scan finish cancelled=%s tps=%d channels=%d" % (
            cancelled, self.done_tps, self.total_channels))
        astracore.clear_scan_lock()
        try:
            self.session.open(MessageBox, text, MessageBox.TYPE_INFO)
        except Exception:
            pass
        self.close()


def _dedupe_services(services):
    seen = set()
    out = []
    for service, feed in services:
        key = (service.sid, service.tsid, service.onid, service.service_type)
        if key in seen:
            continue
        seen.add(key)
        out.append((service, feed))
    return out


class AbertisTpManagerScreen(Screen):
    # Full-HD skin reconstructed from the Titanium original (scanner_screen.so).
    skin = """
<screen name="AbertisTpManagerScreen" position="0,0" size="1920,1080" title="Abertis Transponders Manager" backgroundColor="#10141b">
  <widget name="hdr_title" position="58,36" size="1200,44" font="Bold;28" foregroundColor="#ffffff" backgroundColor="#10141b" transparent="1" />
  <eLabel position="0,92" size="1920,5" backgroundColor="#00ff96" zPosition="3" />
  <widget name="info_lbl" position="60,114" size="1800,52" font="Regular;24" valign="center" foregroundColor="#32b9de" backgroundColor="#0a0d12" transparent="1" zPosition="3" />
  <widget name="tp_list" position="56,210" size="1808,600" font="Regular;26" itemHeight="56" enableWrapAround="1" backgroundColor="#0a0d12" foregroundColor="#ffffff" backgroundColorSelected="#00ff96" foregroundColorSelected="#000000" scrollbarMode="showOnDemand" transparent="1" zPosition="3" />
  <widget name="tip_lbl" position="60,834" size="1740,50" font="Regular;24" halign="center" valign="center" foregroundColor="#32b9de" backgroundColor="#0a0d12" transparent="1" zPosition="3" />
  <widget name="key_red" position="58,910" size="430,52" font="Bold;22" halign="center" valign="center" backgroundColor="#9f1313" foregroundColor="#ffffff" />
  <widget name="key_green" position="504,910" size="430,52" font="Bold;22" halign="center" valign="center" backgroundColor="#1f771f" foregroundColor="#ffffff" />
  <widget name="key_yellow" position="950,910" size="430,52" font="Bold;22" halign="center" valign="center" backgroundColor="#b58900" foregroundColor="#000000" />
  <widget name="key_blue" position="1396,910" size="430,52" font="Bold;22" halign="center" valign="center" backgroundColor="#185a9d" foregroundColor="#ffffff" />
</screen>"""

    def __init__(self, session):
        Screen.__init__(self, session)
        _fit_skin(self)
        self.setTitle(_("Abertis Transponders Manager"))
        tpdata.ensure_data_files()
        try:
            self.version, self.transponders = load_transponders(config.TP_JSON)
        except Exception:
            self.version, self.transponders = load_transponders(
                config.DEFAULT_TP_JSON)
        self["hdr_title"] = Label(_("Abertis Transponders Manager"))
        self["tp_list"] = MenuList([])
        self["info_lbl"] = Label(_("ABERTIS TRANSPONDERS  (abertis_transponders.json)"))
        self["tip_lbl"] = Label(
            _("OK: Edit  ·  GREEN: Add  ·  RED: Delete  ·  "
              "BLUE: Rescan  ·  YELLOW: Sync Enosat"))
        self["key_red"] = Label(_("Delete"))
        self["key_green"] = Label(_("Add"))
        self["key_yellow"] = Label(_("Sync Enosat"))
        self["key_blue"] = Label(_("Rescan"))
        self["actions"] = ActionMap(
            ["OkCancelActions", "ColorActions", "MenuActions",
             "DirectionActions"], {
                "ok": self._edit_selected,
                "cancel": self.close,
                "green": self._add_new,
                "red": self._delete_selected,
                "blue": self._rescan_selected,
                "yellow": self._sync_enosat,
                "menu": self._reset_defaults,
                "up": lambda: _list_move(self, "tp_list", -1),
                "down": lambda: _list_move(self, "tp_list", 1),
            }, prio=1)
        self.onLayoutFinish.append(self._focus_tp_list)
        self._refresh()

    def _focus_tp_list(self):
        try:
            self["tp_list"].enableAutoNavigation(False)
            self.setFocus(self["tp_list"])
            _log("tp_manager focus: instance=%s" % bool(
                getattr(self["tp_list"], "instance", None)))
        except Exception as exc:
            _log("tp_manager focus failed: %s" % exc)

    def _refresh(self):
        rows = []
        for tp in self.transponders:
            sub = "%.2f %s SR %d %s FEC %s PIDs %s" % (
                tp.freq_khz / 1000.0, tp.pol, tp.sr // 1000,
                tp.orbital_str, tp.fec,
                ",".join(str(p) for p in tp.pids) or "-")
            rows.append("%s\n%s" % (tp.name, sub))
        try:
            self["tp_list"].setList(rows)
        except Exception:
            pass
        self._nav_index = {"tp_list": 0}

    def _selected_index(self):
        try:
            return self["tp_list"].getCurrentIndex()
        except Exception:
            return None

    def _selected_tp(self):
        index = self._selected_index()
        if index is None or index < 0 or index >= len(self.transponders):
            return None
        return self.transponders[index]

    def _save(self):
        save_transponders(config.TP_JSON, self.version, self.transponders)

    def _edit_selected(self):
        tp = self._selected_tp()
        if tp is None:
            return
        self.session.openWithCallback(
            self._on_editor_closed, AbertisTpEditorScreen,
            tp, self.transponders, self.version, self._save)

    def _add_new(self):
        self.session.openWithCallback(
            self._on_editor_closed, AbertisTpEditorScreen,
            None, self.transponders, self.version, self._save)

    def _on_editor_closed(self, _result=None):
        self._refresh()

    def _delete_selected(self):
        tp = self._selected_tp()
        if tp is None:
            return

        def confirm(answer):
            if not answer:
                return
            self.transponders.remove(tp)
            self._save()
            self._refresh()

        self.session.openWithCallback(
            confirm, MessageBox,
            _("Delete transponder %d MHz %s (%d PIDs)?" % (
                tp.freq_khz // 1000, tp.pol, len(tp.pids))),
            MessageBox.TYPE_YESNO)

    def _rescan_selected(self):
        tp = self._selected_tp()
        if tp is not None:
            self.close(tp)

    def _sync_enosat(self):
        def operation():
            added, updated, parsed = enosat.sync_enosat(self.transponders)
            self._save()
            return added, updated, parsed

        def done(result):
            self._refresh()
            if result:
                added, updated, _parsed = result
                self.session.open(
                    MessageBox,
                    _("Enosat sync complete: +%d added, %d updated (%d total TPs)."
                      % (added, updated, len(self.transponders))),
                    MessageBox.TYPE_INFO)

        worker = Worker(operation)
        worker.start()
        # Simple blocking wait is avoided; poll with a timer via session.
        self._sync_worker = worker
        self._sync_done = done
        self._sync_timer = eTimer()
        self._sync_timer.callback.append(self._poll_sync)
        self._sync_timer.start(300, False)

    def _poll_sync(self):
        worker = getattr(self, "_sync_worker", None)
        if worker is None or worker.status == "running":
            return
        try:
            self._sync_timer.stop()
        except Exception:
            pass
        self._sync_worker = None
        callback = getattr(self, "_sync_done", None)
        if callback is not None:
            callback(worker.result if worker.status == "done" else None)

    def _reset_defaults(self):
        def confirm(answer):
            if not answer:
                return
            try:
                self.version, self.transponders = load_transponders(
                    config.DEFAULT_TP_JSON)
                self._save()
                self._refresh()
            except Exception as exc:
                _log("tp reset defaults failed: %s" % exc)

        try:
            default_count = len(load_transponders(
                config.DEFAULT_TP_JSON)[1])
        except Exception:
            default_count = 40
        self.session.openWithCallback(
            confirm, MessageBox,
            _("Reset abertis_transponders.json to default %d multi-sat transponders?"
              % default_count),
            MessageBox.TYPE_YESNO)


class AbertisTpEditorScreen(ConfigListScreen, Screen):
    # Full-HD skin reconstructed from the Titanium original (scanner_screen.so).
    skin = """
<screen name="AbertisTpEditorScreen" position="0,0" size="1920,1080" title="Edit Abertis Transponder" backgroundColor="#10141b">
  <widget name="hdr_title" position="58,36" size="1200,44" font="Bold;28" foregroundColor="#ffffff" backgroundColor="#10141b" transparent="1" />
  <eLabel position="0,92" size="1920,5" backgroundColor="#00ff96" zPosition="3" />
  <widget name="tip_lbl" position="60,114" size="1800,52" font="Regular;23" valign="center" foregroundColor="#32b9de" backgroundColor="#0a0d12" transparent="1" zPosition="3" />
  <widget name="config" position="60,180" size="1800,700" itemHeight="56" enableWrapAround="1" scrollbarMode="showOnDemand" backgroundColor="#0a0d12" foregroundColor="#ffffff" backgroundColorSelected="#1a3e52" foregroundColorSelected="#ffffff" transparent="1" zPosition="3" />
  <widget name="key_red" position="504,910" size="430,52" font="Bold;22" halign="center" valign="center" backgroundColor="#9f1313" foregroundColor="#ffffff" />
  <widget name="key_green" position="950,910" size="430,52" font="Bold;22" halign="center" valign="center" backgroundColor="#1f771f" foregroundColor="#ffffff" />
</screen>"""

    def __init__(self, session, tp, transponders, version, save_callback):
        self._is_new = tp is None
        if tp is None:
            tp = Transponder.from_dict({
                "name": "30.0W 00000 H - New", "orb": -300,
                "freq_khz": 11302000, "pol": "H", "sr": 30000000,
                "fec": "3/4", "ns": "", "tsid": "", "onid": "",
                "biss": True, "pids": [],
            })
        self._tp = tp
        self._transponders = transponders
        self._version = version
        self._save_callback = save_callback
        kind_value = tp.kind if tp.mode == "mis" or not tp.biss else "biss"
        if tp.mode == "mis":
            kind_value = "mis"
        elif tp.biss:
            kind_value = "biss"
        else:
            kind_value = "t2mi"
        self._cfg_name = ConfigText(tp.name or "")
        self._cfg_orb = ConfigInteger(int(tp.orb), limits=(-3600, 3600))
        self._cfg_freq = ConfigInteger(int(tp.freq_khz),
                                       limits=(1000000, 30000000))
        self._cfg_pol = ConfigSelection(
            default=tp.pol, choices=[("H", _("Horizontal")), ("V", _("Vertical"))])
        self._cfg_sr = ConfigInteger(int(tp.sr), limits=(1000000, 60000000))
        self._cfg_fec = ConfigSelection(default=tp.fec, choices=[
            (value, value) for value in
            ("Auto", "1/2", "2/3", "3/4", "3/5", "5/6", "7/8", "8/9", "9/10")])
        self._cfg_kind = ConfigSelection(default=kind_value, choices=[
            ("biss", _("BISS")), ("t2mi", _("T2-MI")), ("mis", _("MIS"))])
        self._cfg_pids = ConfigText(",".join(str(p) for p in tp.pids))
        self._cfg_isid = ConfigInteger(
            int(tp.is_id) if tp.is_id is not None else -1, limits=(-1, 255))
        self._cfg_plsmode = ConfigSelection(
            default=tp.pls_mode or "Unknown",
            choices=[(value, value) for value in
                     ("Unknown", "Gold", "Root", "Combo")])
        self._cfg_plscode = ConfigInteger(
            int(tp.pls_code) if tp.pls_code is not None else 0,
            limits=(0, 999999))
        Screen.__init__(self, session)
        _fit_skin(self)
        self.setTitle(_("Edit Abertis Transponder"))
        self.list = [
            getConfigListEntry(_("Name"), self._cfg_name),
            getConfigListEntry(_("Orbital position (tenths, -300 = 30.0W)"),
                               self._cfg_orb),
            getConfigListEntry(_("Frequency (kHz)"), self._cfg_freq),
            getConfigListEntry(_("Polarisation"), self._cfg_pol),
            getConfigListEntry(_("Symbol rate"), self._cfg_sr),
            getConfigListEntry(_("FEC"), self._cfg_fec),
            getConfigListEntry(_("Kind"), self._cfg_kind),
            getConfigListEntry(_("Data PIDs (comma separated)"), self._cfg_pids),
            getConfigListEntry(_("Stream Id (MIS, -1 = none)"), self._cfg_isid),
            getConfigListEntry(_("PLS mode"), self._cfg_plsmode),
            getConfigListEntry(_("PLS code"), self._cfg_plscode),
        ]
        ConfigListScreen.__init__(self, self.list)
        self["config"].list = self.list
        self["hdr_title"] = Label(_("Edit Abertis Transponder"))
        self["tip_lbl"] = Label(_("GREEN: Save   ·   RED: Cancel"))
        self["key_red"] = Label(_("Cancel"))
        self["key_green"] = Label(_("Save"))
        self["editorActions"] = ActionMap(
            ["ColorActions", "OkCancelActions"], {
                "green": self.keySave,
                "red": self.keyCancel,
                "cancel": self.keyCancel,
            }, prio=1)

    def keyCancel(self):
        self.close()

    def keySave(self):
        tp = self._tp
        tp.name = self._cfg_name.value.strip() or tp.name
        tp.orb = int(self._cfg_orb.value)
        tp.freq_khz = int(self._cfg_freq.value)
        tp.pol = self._cfg_pol.value
        tp.sr = int(self._cfg_sr.value)
        tp.fec = self._cfg_fec.value
        kind = self._cfg_kind.value
        tp.mode = "mis" if kind == "mis" else None
        tp.biss = kind == "biss"
        pids = []
        for part in str(self._cfg_pids.value).replace(";", ",").split(","):
            part = part.strip()
            if part.isdigit():
                pids.append(int(part))
        tp.pids = pids
        tp.is_id = int(self._cfg_isid.value)
        tp.pls_mode = self._cfg_plsmode.value
        tp.pls_code = int(self._cfg_plscode.value)
        if self._is_new:
            self._transponders.append(tp)
        try:
            save_transponders(config.TP_JSON, self._version, self._transponders)
        except Exception as exc:
            _log("tp editor save failed: %s" % exc)
        if self._save_callback is not None:
            try:
                self._save_callback()
            except Exception:
                pass
        self.close("saved")
