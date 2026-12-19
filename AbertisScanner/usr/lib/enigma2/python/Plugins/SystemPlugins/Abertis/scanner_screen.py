# -*- coding: utf-8 -*-
"""Abertis Scanner screens for OpenATV: satellite select, live scanner,
transponder manager and editor.  Texts/flow mirror the DreamOS
plugin (AbertisSatSelectScreen / AbertisScannerScreen /
AbertisTpManagerScreen / AbertisTpEditorScreen in scanner_screen.so).
"""

import gc
import glob
import json
import os
import threading
import time

from . import language, storage
from .language import tr as _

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
from . import control_skin as ui
from . import updates, __version__
from . import builder, config, e2, enosat, feeds as feeds_mod, keys as keys_mod, manifest, scanctrl, tpdata
from .feeds import discover_data_services
from .tpdata import Transponder, group_by_orb, load_transponders, save_transponders
from .worker import Worker


def _log(message):
    try:
        with open(config.LOG, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), message))
    except Exception:
        pass


def _report_summary(counts, added, failed, tps, elapsed, ok, total):
    """Scan report body; Arabic keeps every line label-first and right-aligned."""
    services = sum(counts)
    if language.code == "AR":
        return ("\u200fالترددات: %d      المدة: %d:%02d\n"
                "\u200fPID: %d / %d\n"
                "\u200fUHD / 4K: %d      HD: %d\n"
                "\u200fSD: %d      راديو: %d\n"
                "\u200fالخدمات: %d      جديد: %d\n"
                "\u200fمعرّفات فاشلة: %d") % (
            tps, elapsed // 60, elapsed % 60, ok, total,
            counts[0], counts[1], counts[2], counts[3], services, added, failed)
    return ("TP  %d      %d:%02d\nPID  %d / %d\n"
            "UHD / 4K   %d      HD   %d\nSD   %d      Radio   %d\n"
            "%s   %d      %s   +%d\n%s   %d") % (
        tps, elapsed // 60, elapsed % 60, ok, total,
        counts[0], counts[1], counts[2], counts[3],
        _("Services"), services, _("New"), added, _("Failed PIDs"), failed)


class SatSelection(object):
    """Satellite list visibility state only (no ON/OFF scan selection)."""

    def __init__(self, groups, hidden=None):
        self.groups = groups  # [(orb, [Transponder])]
        self.known = [orb for orb, _tps in groups]
        self.hidden = set()
        for orb in hidden or ():
            try:
                orb = int(orb)
            except (TypeError, ValueError):
                continue
            if orb in self.known:
                self.hidden.add(orb)

    def visibility(self, orb):
        return _("Hidden") if orb in self.hidden else _("Visible")

    def visible_orbs(self):
        return [orb for orb in self.known if orb not in self.hidden]

    def visible_groups(self):
        return [(orb, tps) for orb, tps in self.groups
                if orb not in self.hidden]

    def toggle_hidden(self, orb):
        try:
            orb = int(orb)
        except (TypeError, ValueError):
            return False
        if orb not in self.known:
            return False
        if orb in self.hidden:
            self.hidden.remove(orb)
        else:
            self.hidden.add(orb)
        return orb not in self.hidden

    def show_all(self):
        self.hidden.clear()


def signal_key(tp):
    return (tp.orb, tpdata.tp_key(tp), tp.is_id, tp.pls_mode, tp.pls_code,
            tp.t2mi_plp_id, tp.t2mi_pid)


def filter_locked_transponders(tps, locked_keys):
    if locked_keys is None:
        return list(tps)
    return [tp for tp in tps if signal_key(tp) in locked_keys]


def build_sat_rows(groups, selection, signal_summary=None, hide_mode=False):
    """Rows: [(label, kind, orb)].

    kind = sat|auto|sync|visibility|visibility_all|visibility_done.
    """
    rows = []
    if hide_mode:
        shown = groups
    else:
        shown = [(orb, tps) for orb, tps in groups
                 if orb not in selection.hidden]
    for orb, tps in shown:
        kinds = ",".join(sorted({tp.title_kind for tp in tps}))
        pid_count = sum(len(tp.pids) for tp in tps)
        mark = selection.visibility(orb) + "  " if hide_mode else ""
        rows.append(("%s%s  %s  ·  %s  ·  %s" % (
            mark, config.orbital_str(orb),
            tpdata.sat_name(orb).ljust(14),
            _("%d TPs / %d PIDs") % (len(tps), pid_count), kinds),
            "sat", orb))
    if hide_mode:
        rows.append((_("Show all satellites"), "visibility_all", None))
        rows.append((_("Done"), "visibility_done", None))
        return rows
    rows.append((_("Find data PIDs in lamedb"), "auto", None))
    rows.append((_("Sync Enosat"), "sync", None))
    visibility_label = _("Show / hide satellites")
    if signal_summary:
        locked_count, total_count = signal_summary
        visibility_label += " — %d/%d TPs locked" % (
            locked_count, total_count)
    rows.append((visibility_label, "visibility", None))
    return rows


def _load_state(groups):
    try:
        with open(config.STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if data.get("visibility_version") == 1:
            return SatSelection(groups, hidden=data.get("hidden"))
    except Exception:
        return SatSelection(groups)
    # Older lists could contain every orbit except the last selected one.
    selection = SatSelection(groups)
    _save_state(selection)
    return selection


def _save_state(selection):
    try:
        payload = {
            "hidden": sorted(int(o) for o in selection.hidden),
            "visibility_version": 1,
        }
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


def _list_count(lst):
    count = getattr(lst, "count", None)
    if callable(count):
        try:
            return int(count())
        except Exception:
            pass
    data = getattr(lst, "list", None)
    if data is None:
        data = getattr(lst, "_list", None)
    try:
        return len(data) if data is not None else 0
    except Exception:
        return 0


def _list_index(lst, default=None):
    for method in ("getCurrentIndex", "getSelectionIndex", "getSelectedIndex"):
        getter = getattr(lst, method, None)
        if callable(getter):
            try:
                value = getter()
            except Exception:
                continue
            if value is not None:
                try:
                    return int(value)
                except (TypeError, ValueError):
                    continue
    content = getattr(lst, "l", None)
    getter = getattr(content, "getCurrentSelectionIndex", None)
    if callable(getter):
        try:
            value = getter()
            if value is not None:
                return int(value)
        except Exception:
            pass
    return default


def _list_set_index(lst, index):
    try:
        index = max(0, int(index))
    except (TypeError, ValueError):
        return False
    for method in ("setCurrentIndex", "moveToIndex", "setSelectionIndex"):
        setter = getattr(lst, method, None)
        if callable(setter):
            try:
                setter(index)
                return True
            except Exception:
                continue
    instance = getattr(lst, "instance", None)
    setter = getattr(instance, "moveSelectionTo", None)
    if callable(setter):
        try:
            setter(index)
            return True
        except Exception:
            pass
    return False


def _list_native(lst, names):
    for method in names:
        fn = getattr(lst, method, None)
        if callable(fn):
            try:
                fn()
                return True
            except Exception:
                continue
    instance = getattr(lst, "instance", None)
    for method in names:
        fn = getattr(instance, method, None)
        if callable(fn):
            try:
                fn()
                return True
            except Exception:
                continue
    return False


def _list_move(screen, name, delta):
    """Move the list selection with the native MenuList helpers.

    Use native multi-content rows or plain strings. OE-A treats a
    one-element tuple as a non-selectable header. OpenPLi's MenuList
    lacks the go* helpers and uses up/down/pageUp/pageDown instead.
    """
    try:
        lst = screen[name]
        total = _list_count(lst)
        if not total:
            return
        if delta == -1:
            moved = _list_native(lst, ("goLineUp", "up"))
            step = -1
        elif delta == 1:
            moved = _list_native(lst, ("goLineDown", "down"))
            step = 1
        elif delta < 0:
            moved = _list_native(lst, ("goPageUp", "pageUp"))
            step = -total
        else:
            moved = _list_native(lst, ("goPageDown", "pageDown"))
            step = total
        if not moved:
            current = _list_index(lst, 0)
            _list_set_index(lst, max(0, min(total - 1, current + step)))
        index = _list_index(lst)
        _nav_shadow(screen)[name] = index
        _log("nav %s: index %s" % (name, index))
    except Exception as exc:
        _log("nav %s failed: %s" % (name, exc))


def _list_move_to(screen, name, where):
    try:
        lst = screen[name]
        total = _list_count(lst)
        if not total:
            return
        if where == "top":
            moved = _list_native(lst, ("goTop", "top"))
            target = 0
        else:
            moved = _list_native(lst, ("goBottom", "bottom"))
            target = total - 1
        if not moved:
            _list_set_index(lst, target)
        index = _list_index(lst)
        _nav_shadow(screen)[name] = index
        _log("nav %s: index %s" % (name, index))
    except Exception as exc:
        _log("nav %s failed: %s" % (name, exc))


def _fit_skin(screen):
    """Fit the scanner's 1080p layout to the Enigma2 desktop, not HDMI output."""
    from xml.etree import ElementTree as ET
    try:
        from enigma import getDesktop
        desktop = getDesktop(0).size()
        sx, sy = desktop.width() / 1920, desktop.height() / 1080
    except ImportError:
        sx = sy = 1
    screen.ui_scale = sx, sy
    screen.progress_size = (round(416 * sx), round(14 * sy))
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


def _busy(session):
    return (astracore.scan_active() or e2.is_recording(session.nav)
            or (updates.current and updates.current.installing))


def _restore_snapshot(folder):
    astracore.stop(config.ASTRA_PID, config.ASTRA_CONF)
    try:
        storage.restore(folder)
        e2.reload_services()
    finally:
        if os.path.exists(config.ASTRA_CONF):
            astracore.start(config.ASTRA_BIN, config.ASTRA_CONF,
                            config.ASTRA_PID, config.ASTRA_LOG)


class AbertisMenuScreen(Screen):
    skin = ui.menu()
    sections = ("About", "Version", "Language", "Update", "Scan & bouquets", "Restore")
    settings = (("deep", "Deep scan"), ("markers", "Markers"), ("alphabetic", "TV A-Z"),
                ("separate_radio", "Separate radio"), ("keep_order", "Keep order"))

    def __init__(self, session):
        Screen.__init__(self, session)
        _fit_skin(self)
        self.waiting = False
        self["items"] = MenuList([])
        for name in ("hdr_title", "session_badge", "key_red", "key_green",
                     "heading", "description", "status"):
            self[name] = Label("")
        self["items"].onSelectionChanged.append(self.preview)
        self["actions"] = ActionMap(
            ["OkCancelActions", "DirectionActions", "ColorActions", "MenuActions"],
            {"ok": self.select, "green": self.select, "cancel": self.back,
             "red": self.back, "menu": self.back,
             "up": lambda: self.move(-1), "down": lambda: self.move(1)}, prio=-1)
        self.onLayoutFinish.append(self.focus_items)
        self.show_page("Settings")

    def focus_items(self):
        try:
            self["items"].enableAutoNavigation(False)
        except (AttributeError, TypeError):
            pass
        self.setFocus(self["items"])
        self.preview()

    def move(self, step):
        if not self.waiting:
            _list_move(self, "items", step)

    def show_page(self, page, index=0):
        self.page = page
        if page == "Language":
            rows = ["%s     %s" % item for item in language.LANGUAGES.items()]
            index = list(language.LANGUAGES).index(language.code)
        elif page == "Update":
            rows = [_("Update now"), _("Auto updates") + "   " + _("ON" if updates.enabled() else "OFF")]
        elif page == "Scan & bouquets":
            prefs = storage.options()
            rows = [_(text) + "   " + _("ON" if prefs[key] else "OFF")
                    for key, text in self.settings]
        elif page == "Restore":
            self.copies = storage.backups()
            rows = [time.strftime("%Y-%m-%d   %H:%M:%S", time.localtime(p.stat().st_mtime))
                    for p in self.copies] or [_("No backups")]
        else:
            rows = [_(key) for key in self.sections]
        self["hdr_title"].setText(_(page))
        self["session_badge"].setText("Abertis / T2Mi Scanner")
        self["key_red"].setText(_("Back"))
        self["key_green"].setText(_("Select"))
        self["status"].setText("")
        self.rows = rows
        self["items"].setList(["   " + row for row in rows])
        _list_set_index(self["items"], index)
        self.preview()

    def preview(self):
        index = _list_index(self["items"], 0)
        if index < 0 or index >= len(self.rows):
            return
        if self.page == "Language":
            heading = list(language.LANGUAGES.values())[index]
            text = _("Plugin language only")
        elif self.page == "Update":
            heading = _("Auto updates" if index else "Update now")
            text = _("Check daily when idle." if index else "Install the latest stable release from GitHub.")
        elif self.page in ("Scan & bouquets", "Restore"):
            heading = self.rows[index]
            text = (_("Restore bouquets and playback?") if self.page == "Restore" else
                    (_("Longer capture and fresh tuning."), "UHD / 4K → HD → SD → Radio",
                     _("Alphabetical TV, then radio. Disables markers."),
                     _("TV and radio in two bouquets."),
                     _("Keep your manual order; new channels go last."))[index])
        else:
            heading = _(self.sections[index])
            text = ("Abertis / T2Mi Scanner\n" +
                    _("Developed by") + ": prof-abdo / KingCS\n© 2026\n\n" +
                    _("Scan Abertis, T2-MI and multistream services on OpenATV and save them in Favourites."),
                    _("Running version") + "   " + __version__ +
                    "\n\n" + _("Developer") + ": prof-abdo / KingCS\n© 2026",
                    language.LANGUAGES[language.code] + "\n\n" + _("Plugin language only"),
                    _("Update now") + "\n\n" + _("Auto updates") + "   " +
                    _("ON" if updates.enabled() else "OFF"),
                    _("Deep scan") + "\n" + _("Markers") + "\nTV A–Z",
                    _("Restore bouquets and playback?"))[index]
        self["heading"].setText(heading)
        self["description"].setText(text)

    def back(self):
        if self.waiting:
            return
        if self.page == "Settings":
            self.close()
        else:
            self.show_page("Settings", self.sections.index(self.page))

    def select(self):
        if self.waiting:
            return
        index = _list_index(self["items"], 0)
        try:
            if self.page == "Settings":
                if index < 2:
                    self.session.open(MessageBox, self["description"].getText(), MessageBox.TYPE_INFO)
                else:
                    self.show_page(self.sections[index])
            elif self.page == "Language":
                language.save(list(language.LANGUAGES)[index])
                self.back()
            elif self.page == "Scan & bouquets":
                storage.toggle(self.settings[index][0])
                self.show_page(self.page, index)
            elif self.page == "Restore":
                if self.copies:
                    folder = self.copies[index]
                    self.session.openWithCallback(
                        lambda yes: self.restore_copy(folder) if yes else None,
                        MessageBox, _("Restore bouquets and playback?") + "\n" + self.rows[index],
                        MessageBox.TYPE_YESNO, default=False)
            elif index == 1:
                updates.toggle()
                self.show_page("Update", 1)
            elif updates.current:
                self.waiting = True
                self["status"].setText(_("Checking for updates..."))
                updates.current.check(self.update_result)
            else:
                self.update_result("error")
        except OSError:
            self["status"].setText(_("Cannot save settings."))

    def restore_copy(self, folder):
        if _busy(self.session):
            self.update_result("busy")
            return
        astracore.touch_scan_lock()
        try:
            _restore_snapshot(folder)
            self["status"].setText(_("Restored"))
        except Exception as exc:
            _log("restore failed: %s" % exc)
            self["status"].setText(_("Restore failed"))
        finally:
            astracore.clear_scan_lock()

    def update_result(self, result):
        self.waiting = False
        self["status"].setText(_({
            "latest": "Already up to date.",
            "installed": "Update installed. Restart the GUI.",
            "busy": "Receiver busy. Try again later.",
            "error": "Update failed. Please try again.",
        }[result]))


class ScanReport(Screen):
    skin = ui.menu()

    def __init__(self, session, summary, failures, can_save):
        Screen.__init__(self, session)
        _fit_skin(self)
        self.choices = []
        if can_save:
            self.choices.append(("Save", "save"))
        if failures:
            self.choices.append(("Retry failed PIDs", "retry"))
        self.choices.append(("Discard", "discard"))
        self["items"] = MenuList(["   " + _(name) for name, _key in self.choices])
        try:
            self["items"].enableAutoNavigation(False)
        except (AttributeError, TypeError):
            pass
        self.onLayoutFinish.append(self.focus_items)
        for key, text in (("hdr_title", _("Scan report")), ("heading", _("Services")),
                          ("session_badge", "Abertis / T2Mi Scanner"), ("description", summary),
                          ("status", "PID: " + ", ".join(map(str, failures)) if failures else ""),
                          ("key_red", _("Discard")), ("key_green", _("Save") if can_save else "")):
            self[key] = Label(text)
        self["actions"] = ActionMap(
            ["OkCancelActions", "DirectionActions", "ColorActions"],
            {"up": lambda: _list_move(self, "items", -1),
             "down": lambda: _list_move(self, "items", 1),
             "ok": lambda: self.close(
                 self.choices[_list_index(self["items"], 0)][1]),
             "cancel": lambda: self.close("discard"), "red": lambda: self.close("discard"),
             "green": lambda: self.close("save") if can_save else None,
             "yellow": lambda: self.close("retry") if failures else None}, prio=-1)


    def focus_items(self):
        self.setFocus(self["items"])


class AbertisSatSelectScreen(Screen):
    skin = ui.satellite()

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
        self.selection = _load_state(self.groups)
        self.hide_mode = False
        self._signal_ok = None
        self._signal_summary = None
        self.rows = []
        self["hdr_title"] = Label("Abertis / T2Mi Scanner")
        self["session_badge"] = Label("")
        self["menu_hint"] = Label("")
        self["sat_list"] = ui.table_list(self, "sat_list")
        for field in ("info_lbl", "tip_lbl", "orbit_pos", "orbit_name", "orbit_detail"):
            self[field] = Label("")
        self["sat_list"].onSelectionChanged.append(self._preview)
        for key, color in ui.REMOTE:
            self["key_" + key] = Label("")
        try:
            self["sat_list"].enableAutoNavigation(False)
        except Exception:
            pass
        self["actions"] = ActionMap(
            ["OkCancelActions", "ColorActions", "DirectionActions",
             "MenuActions"], {
                "ok": self._on_ok,
                "cancel": self._on_cancel,
                "red": self._on_cancel,
                "green": self._on_scan,
                "yellow": self._open_finder,
                "blue": self._on_manager,
                "menu": self._menu,
                "left": self._cycle_row,
                "right": self._cycle_row,
                "up": lambda: _list_move(self, "sat_list", -1),
                "down": lambda: _list_move(self, "sat_list", 1),
            }, prio=0)
        self._sync_worker = None
        self._sync_timer = None
        self.onLayoutFinish.append(self._focus_sat_list)
        self._menu_closed()

    def _menu(self):
        if self._sync_worker:
            self.session.open(MessageBox, _("Receiver busy. Try again later."), MessageBox.TYPE_INFO)
            return
        self.session.openWithCallback(self._menu_closed, AbertisMenuScreen)

    def _menu_closed(self, *args):
        self["menu_hint"].setText("MENU   " + _("Settings"))
        for key, title in zip(("red", "green", "yellow", "blue"),
                              ("Close", "Scan", "SatFinder", "TP Manager")):
            self["key_" + key].setText(_(title))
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
        self._by_orbit = dict(self.groups)
        self._signal_ok = self._signal_summary = None
        if hasattr(self, "selection"):
            self.selection.groups = self.groups
            self.selection.known = [orb for orb, _tps in self.groups]
            self.selection.hidden.intersection_update(self.selection.known)

    def _refresh(self):
        self["session_badge"].setText(
            _("Show / hide satellites") if self.hide_mode else _("Satellites"))
        for title, offset in ui.SAT:
            self["col_%d" % offset].setText(
                _("Visibility") if self.hide_mode and title == "System" else _(title))
        self.rows = build_sat_rows(
            self.groups, self.selection,
            signal_summary=getattr(self, "_signal_summary", None),
            hide_mode=self.hide_mode)
        lst = self["sat_list"]
        index = max(0, min(_list_index(lst, 0), len(self.rows) - 1))
        items = []
        for text, kind, orb in self.rows:
            if kind == "sat":
                tps = self._by_orbit[orb]
                cells = (config.orbital_str(orb), tpdata.sat_name(orb), len(tps),
                         sum(len(tp.pids) for tp in tps),
                         self.selection.visibility(orb) if self.hide_mode else
                         "/".join(sorted({tp.title_kind for tp in tps})))
            else:
                cells = (text,)
            items.append(ui.row(lst, text, cells))
        lst.setList(items)
        _list_set_index(lst, index)
        self._nav_index = {"sat_list": index}
        visible = self.selection.visible_groups()
        self["info_lbl"].setText(
            _("Visible satellites: %d / %d     •     Transponders: %d") % (
                len(visible), len(self.groups),
                sum(len(tps) for _orb, tps in visible)))
        self["key_red"].setText(_("Back") if self.hide_mode else _("Close"))
        self._preview()

    def _preview(self):
        row = self._current_row()
        if not row:
            return
        kind, orb = row[1:]
        self["key_green"].setText(
            _("Scan") if not self.hide_mode and kind in ("sat", "auto") else "")
        if kind == "sat":
            tps = self._by_orbit[orb]
            heading, name = config.orbital_str(orb), tpdata.sat_name(orb)
            detail = _("%d transponders   /   %d PIDs") % (
                len(tps), sum(len(tp.pids) for tp in tps))
            if self.hide_mode:
                detail += "   /   " + self.selection.visibility(orb)
                tip = _("OK   Hide / show satellite")
            else:
                tip = _("OK   Scan satellite")
        else:
            heading = _("Tools")
            name, detail = {
                "auto": (_("Auto-detect"), _("Find data PIDs in lamedb")),
                "sync": (_("Enosat"), _("Update transponders online")),
                "visibility": (_("Show / hide satellites"),
                               _("Choose which satellites appear in the list")),
                "visibility_all": (_("Show all satellites"),
                                   _("Make every satellite visible again")),
                "visibility_done": (_("Done"),
                                    _("Choose which satellites appear in the list")),
            }[kind]
            tip = _("OK   Scan") if kind == "auto" else _("OK   Apply")
        for key, value in zip(("orbit_pos", "orbit_name", "orbit_detail", "tip_lbl"),
                              (heading, name, detail, tip)):
            self[key].setText(value)

    def _current_row(self):
        index = _list_index(self["sat_list"])
        if index is not None and 0 <= index < len(self.rows):
            return self.rows[index]
        try:
            current = self["sat_list"].getCurrent()
        except Exception:
            return None
        if not current:
            return None
        text = current[0] if isinstance(current, (tuple, list)) else current
        for row in self.rows:
            if row[0] == text:
                return row
        return None

    def _cycle_row(self):
        # LEFT/RIGHT: jump to previous/next satellite row.
        index = _list_index(self["sat_list"])
        if index is None:
            return
        orb_rows = [i for i, row in enumerate(self.rows) if row[1] == "sat"]
        if not orb_rows:
            return
        # ActionMap cannot tell left from right here; right() is handled by
        # list navigation, so LEFT is treated as "previous satellite".
        previous = [i for i in orb_rows if i < index]
        target = previous[-1] if previous else orb_rows[-1]
        _list_set_index(self["sat_list"], target)

    def _on_ok(self):
        row = self._current_row()
        if row is None:
            return
        _label, kind, orb = row
        if self.hide_mode:
            if kind == "sat":
                self.selection.toggle_hidden(orb)
                _save_state(self.selection)
                self._refresh()
            elif kind == "visibility_all":
                self.selection.show_all()
                _save_state(self.selection)
                self._refresh()
            elif kind == "visibility_done":
                self._finish_hide_mode()
            return
        if kind == "sat":
            self._scan_satellite(orb)
        elif kind == "auto":
            self._auto_detect()
        elif kind == "sync":
            self._on_sync_enosat()
        elif kind == "visibility":
            self.hide_mode = True
            self._refresh()
            self._focus_top_row()

    def _focus_top_row(self):
        _list_set_index(self["sat_list"], 0)
        self._nav_index = {"sat_list": 0}
        self._preview()

    def _finish_hide_mode(self):
        self.hide_mode = False
        _save_state(self.selection)
        self._refresh()
        self._focus_top_row()

    def _on_cancel(self):
        if self.hide_mode:
            self._finish_hide_mode()
        else:
            self.close()

    def _scan_satellite(self, orb):
        tps = dict(self.groups).get(orb, [])
        if not tps:
            return
        if self._signal_ok is not None:
            locked_orbs = {key[0] for key in self._signal_ok}
            if orb in locked_orbs:
                tps = filter_locked_transponders(tps, self._signal_ok)
            else:
                self._signal_ok = self._signal_summary = None
        if not tps:
            self.session.open(
                MessageBox,
                _("No transponders with signal left. "
                  "Run the signal test again or check the dish position."),
                MessageBox.TYPE_INFO)
            return
        _save_state(self.selection)
        self.session.open(AbertisScannerScreen, tps,
                          full_scan=self._signal_ok is None)

    def _on_scan(self):
        row = self._current_row()
        if row and row[1] in ("sat", "auto") and not self.hide_mode:
            self._on_ok()

    def _auto_detect(self):
        auto_feeds = builder.auto_detect_feeds(
            pnr=_load_pnr(), fallback=tpdata.load_fallback_feeds(),
            cw_by_sid=keys_mod.read_softcam_keys())
        if not auto_feeds:
            self.session.open(
                MessageBox,
                _("No Abertis data services found in lamedb.\n"
                  "Run a normal transponder scan first."),
                MessageBox.TYPE_INFO)
            return
        self.session.open(AbertisScannerScreen, [], auto_feeds=auto_feeds)

    def _on_manager(self):
        self.session.openWithCallback(
            self._on_manager_closed, AbertisTpManagerScreen)

    def _on_manager_closed(self, result=None):
        try:
            self.version, self.transponders = load_transponders(config.TP_JSON)
        except Exception:
            pass
        self._reload_groups()
        self._refresh()
        if isinstance(result, Transponder):
            self.session.open(AbertisScannerScreen, [result])

    def _open_finder(self):
        from .satfinder import launch
        if self._sync_worker:
            self.session.open(MessageBox, _("Receiver busy. Try again later."), MessageBox.TYPE_INFO)
            return
        row = self._current_row()
        orb = row[2] if row and row[1] == "sat" else None
        if orb is not None:
            checked = {orb}
        else:
            checked = set(self.selection.visible_orbs())
        launch(self.session, self._finder_closed, self.groups, orb, checked)

    def _finder_closed(self, results=None):
        if results is None:
            return
        if not results:
            self.session.open(
                MessageBox,
                _("Signal test failed: tuner did not accept any frequency."),
                MessageBox.TYPE_ERROR)
            return
        locked_keys = {key for key, ok in results.items() if ok}
        self._signal_ok = locked_keys
        self._signal_summary = (len(locked_keys), len(results))
        self._refresh()
        self.session.open(
            MessageBox,
            _("Signal test finished:\n%d/%d transponders locked.\n"
              "Only locked TPs will be scanned.") % (
                  len(locked_keys), len(results)),
            MessageBox.TYPE_INFO)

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
                _("Enosat sync failed:\n%s") % (worker.error or "unknown error"),
                MessageBox.TYPE_ERROR)
            return
        added, updated, parsed = worker.result
        _log("enosat sync: parsed=%d added=%d updated=%d" % (
            parsed, added, updated))
        self.session.open(
            MessageBox,
            _("Enosat sync complete: +%d added, %d updated (%d total TPs).")
            % (added, updated, len(self.transponders)),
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
    return [(name, ref) for name, ref in entries if ref and not bouquet_mod.is_marker(ref)]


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


def _snapshot_bouquet_names():
    """Existing channel names, so a moved SID is not reported as new."""
    names = set()
    for path in glob.glob(os.path.join(
            config.BOUQUET_DIR, "userbouquet.abertis_*.tv")):
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    if line.startswith("#DESCRIPTION "):
                        name = line[13:].strip()
                        if name not in bouquet_mod.SECTIONS:
                            names.add(name.casefold())
        except Exception:
            pass
    return names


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
    skin = ui.scanner()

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
        self.prefs = storage.options()
        self.failed = {}
        self.blocked = ""
        self.backup = None
        self.approved = False
        self.preview_entries = {}
        self.stale_bouquets = []
        self.original_tps = len(self.jobs)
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
        self["hdr_title"] = Label(_("Live channel scan"))
        self["session_badge"] = Label(_("SCANNING"))
        for _pod_index, _pod_label in enumerate(
                ["Services", "Television", "Radio", "Feeds found",
                 "New", "Updated"]):
            self["pod%d_lbl" % _pod_index] = Label(_(_pod_label))
            self["pod%d_val" % _pod_index] = Label("0")
        for _tab_index, _tab_label in enumerate(FILTER_LABELS):
            self["tab_%d" % _tab_index] = Label("%s (0)" % _(_tab_label))
        self["scan_sat"] = Label("")
        self["scan_state"] = Label(_("Scanning transponders..."))
        self["scan_tp"] = Label("")
        self["prog_bar_bg"] = Label("")
        self["prog_bar_fill"] = Label("")
        for _box_index in range(6):
            self["pod%d_box" % _box_index] = Label("")
        self["prog_box"] = Label("")
        self["insp_box"] = Label("")
        self["snr_fill"] = Label("")
        self["agc_fill"] = Label("")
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
        self["det_hint"] = Label(_("OK  Watch     /     MENU  Transponders"))
        self["ch_list"] = ui.table_list(self, "ch_list")
        self["key_red"] = Label(_("Back"))
        self["key_green"] = Label(_("Zap Channel"))
        self["key_yellow"] = Label(_("Filter") + ": " + _("ALL"))
        self["key_blue"] = Label(_("Rescan"))
        self._snapshot_refs = _snapshot_bouquet_refs()
        self._snapshot_names = _snapshot_bouquet_names()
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
    def _add_row(self, text, payload=None, is_radio=False, meta=None, refresh=True):
        meta = dict(meta or {})
        meta.setdefault("name", text.strip())
        if "type" not in meta:
            meta["type"] = "RADIO" if is_radio else "SD TV"
        meta.setdefault("status", "KNOWN")
        meta.setdefault("kind", "channel")
        self.rows.append((text,))
        self.rows_data.append((payload, bool(is_radio), meta))
        if refresh:
            self._refresh_rows()

    def _refresh_rows(self):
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
            channel = meta.get("name", "")
            if meta.get("kind") == "channel":
                quality = meta.get("type", "").replace(" TV", "")
                if quality != "RADIO" and any(k in channel.upper() for k in ("UHD", "4K")):
                    quality = "UHD"
                cells = (channel, quality, meta.get("codec") or "–",
                         meta.get("mux", "").strip("[]") or "–", meta.get("access", ""),
                         "LIVE" if meta["live"] else meta.get("status", ""))
            else:
                cells = (channel,)
            visible.append(ui.row(self["ch_list"], build_row_text(meta), cells))
        try:
            self["ch_list"].setList(visible)
            if follow and visible and not _list_native(
                    self["ch_list"], ("goBottom", "bottom")):
                total = _list_count(self["ch_list"])
                if total:
                    _list_set_index(self["ch_list"], total - 1)
        except Exception:
            pass
        try:
            _nav_shadow(self)["ch_list"] = _list_index(
                self["ch_list"])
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
                widget.setText("%s (%d)" % (_(label), counts[index]))
                if gRGB is not None:
                    widget.instance.setBackgroundColor(
                        gRGB(int((ui.CYAN if active else ui.STRIP)[1:], 16)))
                    try:
                        widget.instance.setForegroundColor(
                            gRGB(int((ui.NIGHT if active else ui.SOFT)[1:], 16)))
                    except Exception:
                        pass
            except Exception:
                pass
        try:
            self["key_yellow"].setText(
                _("Filter") + ": " + _(FILTER_LABELS[self.filter_mode]))
        except Exception:
            pass

    def _on_selection_changed(self):
        """Fill the CHANNEL INSPECTOR labels for the selected row."""
        try:
            index = _list_index(self["ch_list"])
            if index is None or index < 0 or index >= len(self._view):
                return
            entry = self.rows_data[self._view[index]]
            payload = entry[0] if isinstance(entry, tuple) else entry
            meta = dict(entry[2]) if len(entry) > 2 and isinstance(entry[2], dict) else {}
            live = bool(payload) and payload == getattr(
                self, "_playing_ref", None)
            name = meta.get("name", "")
            self["det_title"].setText(name + (" [PLAYING]" if live else ""))
            self["det_prov"].setText(meta.get("provider") or meta.get("access", ""))
            self["det_tp"].setText(meta.get("tp_text", "").split(" • ")[0])
            self["det_pids"].setText("")
            if meta.get("sid") is not None:
                parts = ["SID %d" % meta["sid"]]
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
            self["det_diff"].setText("   /   ".join(filter(None, (
                "LIVE" if live else meta.get("status"), meta.get("codec"),
                meta.get("access"), meta.get("mux")))) if payload else "")
        except Exception:
            pass

    def _on_ok(self):
        index = _list_index(self["ch_list"])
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
        # EXIT after Save must not roll back the bouquet while Astra starts.
        if self.approved and self.phase == "finalize":
            return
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
        if _busy(self.session):
            self.close()
            self.session.open(MessageBox, _("Receiver busy. Try again later."), MessageBox.TYPE_INFO)
            return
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
        try:
            self.backup = storage.snapshot()
        except OSError as exc:
            _log("backup failed: %s" % exc)
            self.close()
            self.session.open(MessageBox, _("Backup failed"), MessageBox.TYPE_ERROR)
            return
        self._prepare_playback()
        self._start_time = time.time()
        if self._prev_ref:
            # Give streamserver an event-loop turn to release the tuner.
            self.phase = "prepare"
            try:
                self.session.nav.stopService()
                if "/abertis/pid" in self._prev_ref:
                    astracore.stop(config.ASTRA_PID, config.ASTRA_CONF)
            except Exception as exc:
                _log("tuner release failed: %s" % exc)
                self._finish(cancelled=True)
                return
            self.timer.start(1000, True)
            return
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
            return "%s  (%s)" % (
                config.orbital_str(orb),
                _("%d TPs / %d PIDs") % (
                    len(tps), sum(len(tp.pids) for tp in tps)))
        return "%s  (%d PIDs)" % (
            config.orbital_str(orb), len(job.get("feeds") or []))

    def _next_job(self):
        if e2.is_recording(self.session.nav):
            self.cancel_event.set()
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
            self["session_badge"].setText(_("SCANNING"))
            self._show_signal({})
        except Exception:
            pass
        self._update_metrics()
        if tp is None:
            self.phase = "extract"
            self._start_extract(job["feeds"] or [], job)
            return
        self._add_row(tp.name, meta={"kind": "transponder", "tp_text": tp.name})
        # Single-TP rescans always rediscover the outer mux. Only skip
        # Enigma2's long SDT wait when all carrier references are present.
        if not self.prefs["deep"] and len(self.jobs) > 1 and tp.orb == -300 and tp.onid == "0000":
            refs = builder.cached_carriers(tp, config.LAMEDB, _load_pnr(),
                                           tpdata.load_fallback_feeds())
            if refs:
                _log("fast mux: %s live extraction via %d carriers" % (tp.name, len(refs)))
                job["scanned"] = refs
                job["fast"] = True
                self.phase = "extract"
                self._start_extract([], job)
                return
        self._start_native(job)

    def _start_native(self, job):
        tp = job["tp"]
        self.controller = scanctrl.ScanController(
            self.session, on_new=self._on_scanned_service)
        self.phase = "scan"
        result = self.controller.start_tp(tp)
        # Streamserver releases the old tuner on the Enigma2 event loop.
        # Sleeping inside start_tp prevents that callback from running.
        if result and job.get("attempts", 0) < 4:
            job["attempts"] = job.get("attempts", 0) + 1
            self.controller = None
            self.phase = "release"
            self.timer.start(1000, True)
            return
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
        stype = parsed["type"] if parsed is not None else None
        if bouquet_mod.is_data_type(stype):
            # Outer feed carriers are not channels.  The extraction step
            # adds the real SDT-named services; never show "11347H SID
            # 0xce5" as if it were a channel.
            return
        tp = None
        if 0 <= self.job_index < len(self.jobs):
            tp = self.jobs[self.job_index].get("tp")
        rank = bouquet_mod._entry_rank(name or "", ref=ref)
        is_radio = rank == 3
        is_hd = rank <= 1
        meta = {
            "kind": "channel",
            "type": _(("RADIO" if is_radio else
                      ("UHD TV" if rank == 0 else
                       ("HD TV" if rank == 1 else "SD TV")))),
            "status": "KNOWN",
            "hd": is_hd,
            "access": _("FREE"),
            "tp_text": ((_("TP: %s %d MHz %s") % (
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
        limits = ({"deadline": 10.0, "max_bytes": 12_000_000}
                  if self.prefs["deep"] or job.get("retry") else {})
        if job["tp"] is not None and job.get("scanned") is not None:
            operation = lambda: builder.extract_tp(
                job["tp"], job["scanned"], pnr, fallback, cw,
                settle=0.8, on_service=self._queue_service,
                progress=self._extract_progress,
                cancel_event=self.cancel_event, **limits)
        else:
            operation = lambda: builder.extract_feeds(
                feeds, settle=0.8, on_service=self._queue_service,
                progress=self._extract_progress,
                cancel_event=self.cancel_event, pnr=pnr, **limits)
        self.worker = Worker(operation)
        self.worker.start()

    def _queue_service(self, service, feed):
        # Runs in the worker thread: only append to the plain list.
        self._current_pid = getattr(feed, "pid", None)
        self.pending.append((service, feed))

    def _drain_pending(self):
        before = len(self.rows_data)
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
                tp_text = _("TP: %s %d MHz %s • Outer PID %d (0x%X)") % (
                    tp.orbital_str, tp.freq_khz // 1000, tp.pol,
                    feed.pid, feed.pid)
            else:
                tp_text = _("Outer PID %d (0x%X)") % (feed.pid, feed.pid)
            height = getattr(service, "height", 0)
            if height:
                order = service.field_order
                suffix = "p" if order == "progressive" else "i" if order in ("tt", "bb", "tb", "bt") else ""
                codec += " %dx%d%s" % (service.width, height, suffix)
            rank = bouquet_mod._entry_rank(name, service.service_type, height=height,
                                           vcodec=getattr(service, "vcodec", ""))
            if rank >= 4:
                continue
            meta = {
                "kind": "channel",
                "type": _(("UHD TV", "HD TV", "SD TV", "RADIO")[rank]),
                "status": ("UPDATED" if ref in self._snapshot_refs else "NEW"),
                "hd": rank <= 1,
                "provider": getattr(service, "provider", ""),
                "mux": "[%d]" % feed.pid,
                "access": ("T2-MI" if getattr(feed, "t2mi", False) else
                           ("BISS" if getattr(feed, "key", None) else _("FREE"))),
                "codec": codec,
                "tp_text": tp_text,
                "sid": service.sid,
                "vpid": service.vpid,
                "apid": service.apid,
            }
            self._add_row(name, payload=ref,
                          is_radio=getattr(service, "service_type", 1) == 2,
                          meta=meta, refresh=False)
        if len(self.rows_data) != before:
            self._refresh_rows()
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
        working = {astracore.feed_route_path(feed): feed
                   for feed in getattr(extracted, "ok_feeds", [])}
        ok_pids = set(extracted.feeds_ok)
        use_keys = bool(working)
        for feed in extracted.feeds:
            key = astracore.feed_route_path(feed)
            succeeded = (key in working) if use_keys else (feed.pid in ok_pids)
            if succeeded:
                self.failed.pop((orb, key), None)
                self.ok_feeds[key] = working.get(key, feed)
            elif key not in self.ok_feeds:
                self.failed[(orb, key)] = feed
        self.total_channels += len(extracted.services) + len(extracted.native)
        self._feeds_total += len(extracted.feeds)
        self._extract_done = self._extract_total
        orb_channels = len(slot["services"]) + len(slot["native"])
        last_for_orb = (
            self.job_index + 1 >= len(self.jobs)
            or self.jobs[self.job_index + 1]["orb"] != orb)
        try:
            self["scan_state"].setText(_("%s - %d channels") % (
                _("Scan Complete") if last_for_orb else _("TP Complete"),
                orb_channels))
        except Exception:
            pass
        self._update_metrics()
        scanned = slot.setdefault("scanned", set())
        scanned.update(astracore.feed_route_path(feed)
                       for feed in extracted.feeds)
        tp = job.get("tp")
        if tp is not None:
            covered = {getattr(feed, "pid", None) for feed in extracted.feeds}
            for pid in getattr(tp, "pids", []) or []:
                if pid not in covered:
                    scanned.add("tp:%s:%s:%s:pid%s" % (
                        getattr(tp, "orb", None),
                        getattr(tp, "freq_khz", None),
                        getattr(tp, "pol", None), pid))
        if getattr(extracted, "blocked", None):
            self.blocked = extracted.blocked
        if extracted.errors:
            _log("job %s errors: %s" % (job["title"], extracted.errors[:4]))

    def _review(self):
        self.phase = "review"
        self.preview_entries.clear()
        self.stale_bouquets = []
        separate_radio = self.prefs.get("separate_radio", False)
        counts = [0] * 4
        added = 0
        for orb, slot in self.per_orb.items():
            if not slot["services"] and not slot["native"]:
                continue
            path = os.path.join(config.BOUQUET_DIR,
                                config.bouquet_filename(orb))
            radio_path = os.path.join(
                config.BOUQUET_DIR, config.radio_bouquet_filename(orb))
            native = list(slot["native"])
            successful = {astracore.feed_route_path(feed)
                          for _, feed in slot["services"]}
            successful_routes = {"/abertis/" + route for route in successful}
            if not self.full_scan or slot["scanned"] - successful:
                native.extend(bouquet_mod.retained_entries(
                    _read_bouquet_entries(path), successful_routes,
                    config.ASTRA_CONF))
                if separate_radio:
                    native.extend(bouquet_mod.retained_entries(
                        _read_bouquet_entries(radio_path), successful_routes,
                        config.ASTRA_CONF))
            entries = bouquet_mod.bouquet_entries(
                builder._dedupe(slot["services"]), native, path)
            if separate_radio:
                television = [entry for entry in entries if entry[0] < 3]
                radio = [entry for entry in entries if entry[0] == 3]
                if television:
                    self.preview_entries[path] = (slot["title"], television)
                if radio:
                    self.preview_entries[radio_path] = (
                        slot["title"] + " Radio", radio)
                else:
                    self._retire_radio(radio_path)
            else:
                if entries:
                    self.preview_entries[path] = (slot["title"], entries)
                self._retire_radio(radio_path)
            for rank, sort_name, block in entries:
                counts[rank] += 1
                lines = block.splitlines()
                name = lines[1][13:].strip() if len(lines) > 1 else sort_name
                if name.casefold() not in self._snapshot_names:
                    added += 1
        elapsed = int(time.time() - self._start_time) if self._start_time else 0
        self.total_channels = sum(counts)
        summary = _report_summary(
            counts, added, len(self.failed), self.original_tps, elapsed,
            len(self.ok_feeds), len(self.ok_feeds) + len(self.failed))
        if self.blocked:
            summary += "\n%s: %s" % (_("Reason"), _(self.blocked))
        self._set_progress(100)
        self.timer.start(30000, False)
        self.session.openWithCallback(self._review_choice, ScanReport, summary,
                                      sorted(getattr(feed, "pid", 0)
                                             for feed in self.failed.values()),
                                      bool(self.preview_entries))

    def _review_choice(self, choice=None):
        self.timer.stop()
        if e2.is_recording(self.session.nav):
            choice = "discard"
        if choice == "retry" and self.failed:
            self.jobs = [{"orb": orb, "tp": None, "title": self.per_orb[orb]["title"],
                          "retry": True, "feeds": [feed for (sat, _), feed in self.failed.items()
                                                   if sat == orb]}
                         for orb in sorted({sat for sat, _ in self.failed})]
            self.job_index = 0
            self.timer.start(250, False)
            self._next_job()
            return
        self.approved = choice == "save" and bool(self.preview_entries)
        self._finish(cancelled=not self.approved)

    def _retire_radio(self, path):
        if os.path.exists(path) and path not in self.stale_bouquets:
            self.stale_bouquets.append(path)

    def _publish_bouquets(self):
        for path, (title, entries) in self.preview_entries.items():
            radio = path.endswith("_radio.tv")
            order = None
            if self.prefs.get("keep_order"):
                order = {ref: index for index, (_name, ref) in enumerate(
                    _read_bouquet_entries(path))}
            bouquet_mod._write_bouquet(
                entries, path, title, config.MANIFEST,
                self.prefs["markers"] and not radio,
                self.prefs["alphabetic"] or radio, order)
            bouquet_mod.register_bouquet(config.BOUQUETS_TV, os.path.basename(path),
                                         manifest_path=config.MANIFEST)
        for path in self.stale_bouquets:
            backup = manifest.backup_once(path)
            try:
                manifest.record(config.MANIFEST, path, backup)
                os.remove(path)
            except OSError as exc:
                _log("radio bouquet cleanup failed %s: %s" % (path, exc))
            bouquet_mod.unregister_bouquet(
                config.BOUQUETS_TV, os.path.basename(path),
                manifest_path=config.MANIFEST)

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
        def percent(value):
            if isinstance(value, (int, float)) and 0 <= value <= 65535:
                return int(value * 100 / 65535)
            return None

        quality = status.get("tuner_signal_quality")
        snr_level = percent(quality)
        snr = "--" if snr_level is None else "%d%%" % snr_level
        db = status.get("tuner_signal_quality_db")
        if isinstance(db, (int, float)) and 0 < db < 10000:
            snr += " (%.2f dB)" % (db / 100)
        locked = status.get("tuner_locked")
        state = _("TUNING") if locked is None else _("LOCKED" if locked else "NO LOCK")
        if last:
            state = "TP: " + state if locked is not None else "--"
        self["sig_snr"].setText("SNR: " + snr)
        power = status.get("tuner_signal_power")
        agc = percent(power)
        prefix = ""
        # OpenATV FrontendInfo.getAGC: Si2166D/Si2169D can return bogus
        # low counts even without lock. Mark the SNR-derived display estimate.
        if power is None or (agc is not None and power <= 255):
            agc = 0 if power == 0 else None
            if locked and snr_level is not None and quality > 0:
                q = quality * 100 / 65535
                if q < 35:
                    estimate = q * 1.8
                elif q < 70:
                    estimate = 63 + (q - 35) * 0.8
                else:
                    estimate = 91 + (q - 70) * 0.3
                agc = round(estimate)
                prefix = "~"
        self["sig_agc"].setText("AGC: --" if agc is None else "AGC: %s%d%%" % (prefix, agc))
        self["sig_lock"].setText(state)
        try:
            from enigma import eSize, gRGB
            sx, sy = self.ui_scale
            width, height = getattr(self, "meter_size", (512, 9))
            for field, reading in (("snr_fill", snr_level), ("agc_fill", agc)):
                meter = self[field].instance
                if meter is None:
                    continue
                if reading:
                    meter.setBackgroundColor(gRGB(ui.meter_color(field, reading)))
                    meter.resize(eSize(round(width * sx * reading / 100),
                                       round(height * sy)))
                    meter.show()
                else:
                    meter.hide()
            self["sig_lock"].instance.setForegroundColor(
                gRGB(int((ui.MINT if locked else ui.GOLD)[1:], 16)))
        except (ImportError, AttributeError):
            pass

    def _poll_inner(self):
        if self.phase == "prepare":
            self.timer.start(250, False)
            self._next_job()
            return
        if self.phase == "review":
            astracore.touch_scan_lock()
            return
        if (self.phase in ("scan", "extract", "release") and not self.cancel_event.is_set()
                and e2.is_recording(self.session.nav)):
            self._on_cancel()
            return
        if self.phase == "release":
            self.timer.start(250, False)
            self._start_native(self.jobs[self.job_index])
            return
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
            try:
                if feeds_mod.repair_lamedb_utf8(config.LAMEDB):
                    _log("scan: repaired invalid UTF-8 in lamedb")
                    e2.reload_services()
            except Exception as exc:
                _log("scan: lamedb UTF-8 check failed: %s" % exc)
            feeds, native = builder.build_feeds_for_tp(
                job["tp"], job["scanned"], _load_pnr(),
                tpdata.load_fallback_feeds(), keys_mod.read_softcam_keys())
            if job["tp"].kind in ("mis", "dvb") or (
                    job["tp"].kind == "t2mi" and builder._has_native_inner(native, feeds)):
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
            if self.worker is None or self.worker.status in ("idle", "running"):
                return
            # Include any final callbacks queued during the list refresh.
            self._drain_pending()
            job = self.jobs[self.job_index]
            if self.worker.status == "error" or self.worker.result is None:
                _log("extract worker error: %s" % (self.worker.error or ""))
                extracted = builder.ExtractResult()
                extracted.errors.append(str(self.worker.error or "extract failed"))
            else:
                extracted = self.worker.result
            # Keep ordinary services even when the mixed mux worker failed.
            if job["tp"] is not None and not extracted.native:
                _feeds, native = builder.build_feeds_for_tp(
                    job["tp"], job.get("scanned") or [], _load_pnr(),
                    tpdata.load_fallback_feeds(),
                    keys_mod.read_softcam_keys())
                extracted.native = native
            self.worker = None
            if (job.pop("fast", False) and not extracted.services
                    and not self.cancel_event.is_set()):
                _log("fast mux: empty, rescanning %s via Enigma2" % job["tp"].name)
                job.pop("scanned", None)
                self._start_native(job)
                return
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
                elapsed = int(time.time() - self._start_time) \
                    if getattr(self, "_start_time", None) else 0
                self["scan_meta"].setText(
                    _("TP %d / %d     •     %d:%02d elapsed") % (
                        min(self.job_index + 1, len(self.jobs)), len(self.jobs), elapsed // 60, elapsed % 60))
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
                        _("Scanning: %d services") % found)
            elif self.phase == "extract":
                self["scan_state"].setText(
                    _("Extracting PID %s (%d/%d)...") % (
                        self._current_pid or "-",
                        self._extract_done, self._extract_total))
        except Exception:
            pass

    def _finish(self, cancelled=False):
        try:
            self.timer.stop()
        except Exception:
            pass
        if not cancelled and not self.approved and self.jobs:
            try:
                self._review()
                return
            except Exception as exc:
                _log("review failed: %s" % exc)
                cancelled = True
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
        try:
            if not cancelled:
                self._publish_bouquets()
        except Exception as exc:
            _log("bouquet write failed: %s" % exc)
            cancelled = True
        if cancelled and self.approved and self.backup:
            try:
                _restore_snapshot(self.backup)
            except Exception as exc:
                _log("rollback failed: %s" % exc)
        if os.path.exists(config.ASTRA_CONF) and not astracore.running(config.ASTRA_PID):
            astracore.start(config.ASTRA_BIN, config.ASTRA_CONF,
                            config.ASTRA_PID, config.ASTRA_LOG)
        try:
            e2.reload_services()
        except Exception:
            pass
        if self._prev_ref and not e2.is_recording(self.session.nav):
            self._playing_ref = self._prev_ref
            e2.zap(self._prev_ref)
        try:
            self._set_progress(
                self._overall_percent() if cancelled else 100)
            self["session_badge"].setText(
                "CANCELLED" if cancelled else "COMPLETE")
            if not cancelled and self.total_channels:
                self["last_srv"].setText(
                    _("Saved Abertis / T2-MI bouquet(s) in Favourites\n"
                      "Log: /tmp/abertisscanner.log"))
        except Exception:
            pass
        text = _("Scan cancelled." if cancelled else "Scan finished.") + "\n"
        text += _("Transponders: %d/%d\nChannels found: %d") % (
            min(self.done_tps, self.original_tps), self.original_tps, self.total_channels)
        elapsed = time.time() - self._start_time if self._start_time else 0
        _log("scan finish cancelled=%s tps=%d channels=%d elapsed=%.1fs" % (
            cancelled, self.done_tps, self.total_channels, elapsed))
        astracore.clear_scan_lock()
        try:
            self.session.open(MessageBox, text, MessageBox.TYPE_INFO)
        except Exception:
            pass
        self.close()


class AbertisTpManagerScreen(Screen):
    skin = ui.manager()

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
        self["hdr_title"] = Label(_("Transponders"))
        self["tp_list"] = ui.table_list(self, "tp_list")
        self["info_lbl"] = Label("")
        self["tip_lbl"] = Label(_("OK  Scan transponder     /     BLUE  Edit     /     MENU  Restore defaults"))
        self["key_red"] = Label(_("Delete"))
        self["key_green"] = Label(_("Add"))
        self["key_yellow"] = Label(_("Sync Enosat"))
        self["key_blue"] = Label(_("Edit"))
        self["actions"] = ActionMap(
            ["OkCancelActions", "ColorActions", "MenuActions",
             "DirectionActions"], {
                "ok": self._rescan_selected,
                "cancel": self.close,
                "green": self._add_new,
                "red": self._delete_selected,
                "blue": self._edit_selected,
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
            cells = (tp.orbital_str, "%.2f %s" % (tp.freq_khz / 1000, tp.pol),
                     tp.name.split(" - ", 1)[-1], tp.sr // 1000, tp.fec, len(tp.pids))
            rows.append(ui.row(self["tp_list"], "%s  %s" % (tp.name, sub), cells))
        self["info_lbl"].setText(_("%d transponders") % len(rows))
        try:
            self["tp_list"].setList(rows)
        except Exception:
            pass
        self._nav_index = {"tp_list": 0}

    def _selected_index(self):
        return _list_index(self["tp_list"])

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
            _("Delete transponder %d MHz %s (%d PIDs)?") % (
                tp.freq_khz // 1000, tp.pol, len(tp.pids)),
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
                    _("Enosat sync complete: +%d added, %d updated (%d total TPs).")
                    % (added, updated, len(self.transponders)),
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
            _("Restore the %d default transponders?") % default_count,
            MessageBox.TYPE_YESNO)


class AbertisTpEditorScreen(ConfigListScreen, Screen):
    skin = ui.editor()

    def __init__(self, session, tp, transponders, version, save_callback):
        self._is_new = tp is None
        if tp is None:
            tp = Transponder.from_dict({
                "name": "", "orb": -300,
                "freq_khz": 11302000, "pol": "H", "sr": 30000000,
                "fec": "3/4", "ns": "", "tsid": "", "onid": "",
                "biss": True, "pids": [],
            })
        self._tp = tp
        self._transponders = transponders
        self._version = version
        self._save_callback = save_callback
        if tp.mode == "mis":
            kind_value = "mis"
        elif tp.mode == "dvb":
            kind_value = "dvb"
        elif tp.biss:
            kind_value = "biss"
        else:
            kind_value = "t2mi"
        self._cfg_name = ConfigText(tp.name or "")
        self._cfg_orb = ConfigSelection(
            default=str(tp.orb), choices=tpdata.satellite_choices(transponders, tp.orb))
        self._cfg_freq = ConfigInteger(int(tp.freq_khz),
                                       limits=(1000000, 30000000))
        self._cfg_pol = ConfigSelection(
            default=tp.pol, choices=[("H", _("Horizontal")), ("V", _("Vertical"))])
        self._cfg_sr = ConfigInteger(int(tp.sr), limits=(1000000, 60000000))
        self._cfg_fec = ConfigSelection(default=tp.fec, choices=[
            (value, value) for value in
            ("Auto", "1/2", "2/3", "3/4", "3/5", "5/6", "7/8", "8/9", "9/10")])
        self._cfg_kind = ConfigSelection(default=kind_value, choices=[
            ("biss", _("BISS")), ("t2mi", _("T2-MI")), ("mis", _("MIS")),
            ("dvb", _("DVB-S/S2"))])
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
            getConfigListEntry(_("Satellite"), self._cfg_orb),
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
        self["hdr_title"] = Label(_("Transponder settings"))
        self["tip_lbl"] = Label(_("Use the arrow keys to change values and the number keys to enter frequencies."))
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
        tp.orb = int(self._cfg_orb.value)
        tp.freq_khz = int(self._cfg_freq.value)
        tp.pol = self._cfg_pol.value
        tp.name = self._cfg_name.value.strip() or tp.name or (
            "%s %.8g %s" % (tp.orbital_str, tp.freq_khz / 1000, tp.pol))
        tp.sr = int(self._cfg_sr.value)
        tp.fec = self._cfg_fec.value
        kind = self._cfg_kind.value
        tp.mode = kind if kind in ("mis", "dvb") else None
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
