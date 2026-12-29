import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PKG = REPO / "AbertisScanner"
sys.path.insert(0, str(PKG / "usr" / "lib" / "enigma2" / "python" / "Plugins" / "SystemPlugins"))
SHARE = PKG / "usr" / "share" / "abertisscanner"


class FakeScreen(object):
    def __init__(self, session=None):
        self.session = session
        self._widgets = {}
        self.onLayoutFinish = []
        self.onClose = []
        self.title = None
        self.closed_with = "NOT_CLOSED"
        self.focused = None

    def setFocus(self, widget):
        self.focused = widget

    def __setitem__(self, key, value):
        self._widgets[key] = value

    def __getitem__(self, key):
        return self._widgets[key]

    def setTitle(self, title):
        self.title = title

    def close(self, *args):
        self.closed_with = args[0] if args else None


class FakeWidget(object):
    def __init__(self):
        self.list = []


class FakeConfigListScreen(FakeScreen):
    def __init__(self, session=None):
        FakeScreen.__init__(self, session)
        self["config"] = FakeWidget()


class FakeMenuList(object):
    def __init__(self, items=None):
        self._list = list(items or [])
        self._index = 0
        self.onSelectionChanged = []

    def setList(self, items):
        self._list = list(items)

    def getCurrent(self):
        if not self._list:
            return None
        return self._list[self._index]

    def getCurrentIndex(self):
        return self._index

    def setCurrentIndex(self, index):
        self._index = index

    def enableAutoNavigation(self, value):
        pass

    def goLineUp(self):
        self._index = max(0, self._index - 1)

    def goLineDown(self):
        self._index = min(max(0, len(self._list) - 1), self._index + 1)

    def goPageUp(self):
        self._index = 0

    def goPageDown(self):
        self._index = max(0, len(self._list) - 1)

    def goTop(self):
        self._index = 0

    def goBottom(self):
        self._index = max(0, len(self._list) - 1)

    def count(self):
        return len(self._list)


class OpenPliMenuList(object):
    """MenuList as shipped by OpenPLi (no OpenATV convenience helpers)."""

    def __init__(self, items=None, enableWrapAround=True, content=None):
        self._list = list(items or [])
        self._index = 0
        self.onSelectionChanged = []
        self.instance = None

    def setList(self, items):
        self._list = list(items)

    def getCurrent(self):
        return self._list[self._index] if self._list else None

    def getSelectionIndex(self):
        return self._index

    def getSelectedIndex(self):
        return self._index

    def moveToIndex(self, index):
        if self.instance is not None:
            self.instance.moveSelectionTo(index)
        self._index = index

    def up(self):
        self._index = max(0, self._index - 1)

    def down(self):
        self._index = min(max(0, len(self._list) - 1), self._index + 1)

    def pageUp(self):
        self._index = 0

    def pageDown(self):
        self._index = max(0, len(self._list) - 1)


class FakeLabel(object):
    def __init__(self, text=""):
        self.text = text

    def setText(self, text):
        self.text = text

    def getText(self):
        return self.text


class FakeProgressBar(object):
    def __init__(self):
        self.value = 0

    def setValue(self, value):
        self.value = value


class FakeActionMap(object):
    def __init__(self, contexts=None, actions=None, prio=0):
        self.actions = actions or {}


class FakeTimer(object):
    def __init__(self):
        self.callback = []

    def start(self, *args):
        pass

    def stop(self):
        pass


class FakeConfig(object):
    def __init__(self, default=None, **kwargs):
        self.value = default
        self.choices = kwargs.get("choices")


class FakeMessageBox(object):
    TYPE_INFO = 0
    TYPE_ERROR = 1
    TYPE_YESNO = 2

    def __init__(self, *args, **kwargs):
        pass


class FakeDescriptor(object):
    WHERE_AUTOSTART = 0
    WHERE_MENU = 1
    WHERE_PLUGINMENU = 2

    def __init__(self, *args, **kwargs):
        pass


class FakeNav(object):
    def getCurrentlyPlayingServiceReference(self):
        return None

    def stopService(self):
        pass


class FakeSession(object):
    def __init__(self):
        self.nav = FakeNav()
        self.opened = []

    def open(self, screen, *args, **kwargs):
        self.opened.append((screen, args, kwargs))

    def openWithCallback(self, callback, screen, *args, **kwargs):
        self.opened.append((screen, args, kwargs))


def _module(name, **attrs):
    module = types.ModuleType(name)
    for key, value in attrs.items():
        setattr(module, key, value)
    return module


def _install_fakes():
    modules = {
        "enigma": _module("enigma", eTimer=FakeTimer),
        "Screens": _module("Screens"),
        "Screens.Screen": _module("Screens.Screen", Screen=FakeScreen),
        "Screens.MessageBox": _module("Screens.MessageBox",
                                      MessageBox=FakeMessageBox),
        "Components": _module("Components"),
        "Components.ActionMap": _module("Components.ActionMap",
                                        ActionMap=FakeActionMap),
        "Components.ConfigList": _module(
            "Components.ConfigList", ConfigListScreen=FakeConfigListScreen),
        "Plugins": _module("Plugins"),
        "Plugins.Plugin": _module("Plugins.Plugin",
                                  PluginDescriptor=FakeDescriptor),
        "Components.Label": _module("Components.Label", Label=FakeLabel),
        "Components.MenuList": _module("Components.MenuList",
                                       MenuList=FakeMenuList),
        "Components.ProgressBar": _module("Components.ProgressBar",
                                          ProgressBar=FakeProgressBar),
        "Components.config": _module(
            "Components.config", ConfigInteger=FakeConfig,
            ConfigSelection=FakeConfig, ConfigText=FakeConfig,
            ConfigYesNo=FakeConfig),
    }
    saved = {}
    for name, module in modules.items():
        saved[name] = sys.modules.get(name)
        sys.modules[name] = module
    sys.modules["Screens"].Screen = modules["Screens.Screen"]
    sys.modules["Screens"].MessageBox = modules["Screens.MessageBox"]
    sys.modules["Components"].config = modules["Components.config"]
    return saved


def _restore(saved):
    for name, previous in saved.items():
        if previous is None:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = previous


class TestScreens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.saved = _install_fakes()
        for name in list(sys.modules):
            if name.startswith("Abertis"):
                del sys.modules[name]
        import importlib
        cls.screen_mod = importlib.import_module("Abertis.scanner_screen")
        cls.config = importlib.import_module("Abertis.config")
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.orig = {}
        for key in ("TP_JSON", "PNR_CONF", "STATE_FILE", "LOG"):
            cls.orig[key] = getattr(cls.config, key)
        cls.config.TP_JSON = str(root / "abertis_transponders.json")
        cls.config.PNR_CONF = str(root / "abertis_pnr.conf")
        cls.config.STATE_FILE = str(root / "abertisscanner.json")
        cls.config.LOG = str(root / "abertisscanner.log")
        cls.config.DEFAULT_TP_JSON = str(SHARE / "abertis_transponders.json")
        cls.config.DEFAULT_PNR_CONF = str(SHARE / "abertis_pnr.conf")
        shutil.copyfile(SHARE / "abertis_transponders.json", cls.config.TP_JSON)
        shutil.copyfile(SHARE / "abertis_pnr.conf", cls.config.PNR_CONF)

    @classmethod
    def tearDownClass(cls):
        for key, value in cls.orig.items():
            setattr(cls.config, key, value)
        cls.tmp.cleanup()
        _restore(cls.saved)

    def setUp(self):
        shutil.copyfile(SHARE / "abertis_transponders.json", self.config.TP_JSON)
        shutil.copyfile(SHARE / "abertis_pnr.conf", self.config.PNR_CONF)
        try:
            Path(self.config.STATE_FILE).unlink()
        except FileNotFoundError:
            pass

    def test_scanner_widgets_fit_hd_and_full_hd_desktops(self):
        import xml.etree.ElementTree as ET
        from unittest.mock import patch, Mock
        m = self.screen_mod
        with patch("enigma.getDesktop", create=True) as desktop:
            for width, height in ((1280, 720), (1920, 1080), (3840, 2160)):
                size = desktop.return_value.size.return_value
                size.width.return_value = width
                size.height.return_value = height
                from Abertis.satfinder import SatFinder
                for cls in (SatFinder, m.AbertisMenuScreen, m.AbertisSatSelectScreen, m.AbertisScannerScreen,
                            m.AbertisTpManagerScreen, m.AbertisTpEditorScreen):
                    screen = Mock(skin=cls.skin)
                    m._fit_skin(screen)
                    root = ET.fromstring(screen.skin)
                    self.assertEqual(root.get("size"), "%d,%d" % (width, height))
                    for widget in root:
                        x, y = map(int, widget.get("position").split(","))
                        w, h = map(int, widget.get("size").split(","))
                        self.assertLessEqual(x+w, width, widget.attrib)
                        self.assertLessEqual(y+h, height, widget.attrib)
                    if cls is m.AbertisSatSelectScreen:
                        row = root.find("widget[@name='sat_list']")
                        self.assertGreaterEqual(int(row.get("itemHeight")), height // 18)
                        self.assertIsNotNone(root.find("widget[@name='orbit_name']"))
                    for key in ("red", "green"):
                        button = root.find("widget[@name='key_%s']" % key)
                        y = int(button.get("position").split(",")[1])
                        self.assertGreaterEqual(y, height * .85)

    def test_about_page_shows_the_developer_and_copyright(self):
        m = self.screen_mod
        menu = m.AbertisMenuScreen(FakeSession())
        menu["items"].setCurrentIndex(0)
        menu.preview()
        self.assertIn("KingCS", menu["description"].text)
        self.assertIn("2026", menu["description"].text)

    def test_menu_language_persists_and_refreshes_satellite_labels(self):
        from unittest.mock import patch
        from Abertis import language
        with tempfile.TemporaryDirectory() as folder, patch.object(self.config, "BASE_DIR", folder):
            session = FakeSession()
            screen = self.screen_mod.AbertisSatSelectScreen(session)
            screen._menu()
            menu = session.opened[-1][0](session)
            self.assertEqual(len(menu["items"]._list), 6)
            for index, (code, label) in enumerate(zip(("EN", "FR", "AR", "DE"),
                                                     ("Close", "Fermer", "إغلاق", "Schließen"))):
                menu["items"].setCurrentIndex(2)
                menu.select()
                menu["items"].setCurrentIndex(index)
                menu.select()
                language.load()
                screen._menu_closed()
                self.assertEqual(language.code, code)
                self.assertEqual(screen["key_red"].text, label)
        language.load()

    def test_update_switch_persists_across_opens(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as folder, patch.object(self.config, "BASE_DIR", folder):
            for current in ("ON", "OFF"):
                menu = self.screen_mod.AbertisMenuScreen(FakeSession())
                menu["items"].setCurrentIndex(3)
                menu.select()
                self.assertIn(current, menu["items"]._list[1])
                menu["items"].setCurrentIndex(1)
                menu.select()
            self.assertIn("ON", menu["items"]._list[1])

    def test_manual_update_works_with_auto_off_and_respects_scan_lock(self):
        from unittest.mock import Mock, patch
        from Abertis import updates
        session, console, timer = Mock(), Mock(), Mock()
        session.nav.getRecordings.return_value = []
        with tempfile.TemporaryDirectory() as folder, patch.object(self.config, "BASE_DIR", folder), \
                patch.object(self.config, "SCAN_LOCK", str(Path(folder) / "scan")):
            updates.toggle()
            updater = updates.Updater(session, timer, console)
            updater.opened = True
            results = []
            updater.check(results.append)
            command, done = console.ePopen.call_args.args
            staged = Path(command[-1]) / "scanner.ipk"
            staged.write_bytes(b"test")
            Path(self.config.SCAN_LOCK).touch()
            done("", 0, [])
            self.assertEqual(console.ePopen.call_count, 1)
            self.assertEqual(results, ["busy"])
            Path(self.config.SCAN_LOCK).unlink()
            updater.check(results.append)
            console.ePopen.call_args.args[1]("", 0, [])
            self.assertEqual(results[-1], "latest")
            timer.startLongTimer.assert_not_called()

    def test_recording_started_during_update_download_defers_install(self):
        from unittest.mock import Mock, patch
        from Abertis import updates
        session, console, timer = Mock(), Mock(), Mock()
        session.nav.getRecordings.return_value = []
        with patch.object(self.config, "BASE_DIR", self.tmp.name):
            updater = updates.Updater(session, timer, console)
            updater.check()
            command, done = console.ePopen.call_args.args
            staged = Path(command[-1]) / "scanner.ipk"
            staged.write_bytes(b"test")
            session.nav.getRecordings.return_value = [object()]
            done("", 0, [])
            self.assertEqual(console.ePopen.call_count, 1)
            self.assertFalse(staged.exists())
            timer.startLongTimer.assert_called_with(900)

    def test_satellite_preview_follows_focus_without_toggling(self):
        screen = self.screen_mod.AbertisSatSelectScreen(FakeSession())
        hidden = set(screen.selection.hidden)
        screen["sat_list"].setCurrentIndex(0)
        screen._preview()
        self.assertEqual(screen["orbit_name"].text, "Hispasat")
        self.assertIn("30.0W", screen["orbit_pos"].text)
        screen["sat_list"].setCurrentIndex(1)
        screen._preview()
        self.assertNotEqual(screen["orbit_name"].text, "Hispasat")
        self.assertEqual(screen.selection.hidden, hidden)

    def test_open_scanner_opens_select_screen(self):
        # Regression: open_scanner must use the relative import and must
        # not crash when scanner_screen has no getConfigListEntry upstream.
        import importlib
        plugin = importlib.import_module("Abertis.plugin")
        session = FakeSession()
        plugin.open_scanner(session)
        self.assertEqual(len(session.opened), 1)
        self.assertIs(session.opened[0][0],
                      self.screen_mod.AbertisSatSelectScreen)

    def test_row_text_and_filters(self):
        meta = {"status": "NEW", "type": "HD TV", "name": "La 1 HD",
                "hd": True, "codec": "H264/AAC", "mux": "[2270]",
                "access": "BISS"}
        text = self.screen_mod.build_row_text(meta)
        self.assertIn("NEW", text)
        self.assertIn("La 1 HD", text)
        self.assertIn("H264/AAC", text)
        self.assertIn("BISS", text)
        live = dict(meta, live=True)
        self.assertTrue(
            self.screen_mod.build_row_text(live).startswith("> LIVE"))
        self.assertTrue(self.screen_mod.passes_filter(0, meta))
        self.assertTrue(self.screen_mod.passes_filter(1, meta))
        self.assertTrue(self.screen_mod.passes_filter(3, meta))
        self.assertTrue(self.screen_mod.passes_filter(4, meta))
        self.assertFalse(self.screen_mod.passes_filter(2, meta))
        self.assertFalse(self.screen_mod.passes_filter(5, meta))

    def test_scanned_hd_services_are_listed_not_treated_as_data(self):
        # Regression: the live scan list dropped the four 0x19 HD services
        # of Badr 26.0E MIS:32, showing only Tamazight and Laayoune TV.
        from Abertis import tpdata
        _version, tps = tpdata.load_transponders(self.config.TP_JSON)
        tp = [t for t in tps if t.freq_khz == 11180000 and t.is_id == 32][0]
        screen = self.screen_mod.AbertisScannerScreen(FakeSession(), [tp])
        refs = [
            ("Aflam HD", "1:0:19:7:2:1:1040000:0:0:0:"),
            ("Tamazight", "1:0:1:8:2:1:1040000:0:0:0:"),
            ("Laayoune TV", "1:0:1:9:2:1:1040000:0:0:0:"),
            ("Al Aoula HD", "1:0:19:A:2:1:1040000:0:0:0:"),
            ("Arryadia HD", "1:0:19:D:2:1:1040000:0:0:0:"),
            ("Assadissa HD", "1:0:19:10:2:1:1040000:0:0:0:"),
        ]
        for name, ref in refs:
            screen._on_scanned_service(name, ref)
        channels = [entry[2] for entry in screen.rows_data
                    if entry[2].get("kind") == "channel"]
        self.assertEqual(len(channels), 6)
        types = {meta["name"]: meta["type"] for meta in channels}
        self.assertEqual(types["Aflam HD"], "HD TV")
        self.assertEqual(types["Tamazight"], "SD TV")
        self.assertEqual(screen._counts[3], 4)

    def test_zap_uses_openatv_navigation_without_waiting_for_webif(self):
        from unittest.mock import Mock, patch
        nav = Mock()
        with patch.dict(sys.modules, {"NavigationInstance": _module("NavigationInstance", instance=nav)}), \
                patch("enigma.eServiceReference", new=str, create=True), \
                patch("urllib.request.urlopen") as web:
            ref = "1:0:1:8:2:1:1040000:0:0:0:"
            self.assertTrue(self.screen_mod.e2.zap(ref))
            web.assert_not_called()
            nav.playService.assert_called_once_with(ref)

    def test_empty_fast_mux_falls_back_to_native_scan_once(self):
        from unittest.mock import Mock, patch
        m = self.screen_mod
        tp = next(t for t in m.tpdata.load_transponders(self.config.TP_JSON)[1]
                  if t.freq_khz == 12548500)
        screen = m.AbertisScannerScreen(FakeSession(), [tp, tp], full_scan=True)
        hints = [("", "1:0:C:6A5:EA67:0:CE4B104:0:0:0:")]
        with patch.object(m.builder, "cached_carriers", return_value=hints), \
                patch.object(screen, "_start_extract") as extract, \
                patch.object(m.scanctrl, "ScanController") as controller:
            controller.return_value.start_tp.return_value = 0
            screen._next_job()
            extract.assert_called_once()
            controller.return_value.start_tp.assert_not_called()
            screen.worker = Mock(status="done", result=m.builder.ExtractResult())
            screen._poll_inner()
            controller.return_value.start_tp.assert_called_once_with(tp)
            self.assertEqual(screen.job_index, 0)
            self.assertEqual(screen.phase, "scan")
            self.assertEqual(screen.total_channels, 0)

    def test_busy_scan_never_stops_playback_or_clears_another_lock(self):
        from unittest.mock import patch, Mock
        m = self.screen_mod
        tp = m.tpdata.load_transponders(self.config.TP_JSON)[1][0]
        for locked, recordings in ((True, []), (False, [object()])):
            screen = m.AbertisScannerScreen(FakeSession(), [tp])
            screen.session.nav.getRecordings = Mock(return_value=recordings)
            with patch.object(m.astracore, "scan_active", return_value=locked), \
                    patch.object(screen, "_prepare_playback") as prepare, \
                    patch.object(screen, "_next_job") as start, \
                    patch.object(m.astracore, "clear_scan_lock") as clear:
                screen._start()
                prepare.assert_not_called()
                start.assert_not_called()
                clear.assert_not_called()

    def test_recording_started_during_scan_stops_next_tune(self):
        from unittest.mock import Mock, patch
        m = self.screen_mod
        tp = m.tpdata.load_transponders(self.config.TP_JSON)[1][0]
        s = m.AbertisScannerScreen(FakeSession(), [tp])
        s.session.nav.getRecordings = Mock(return_value=[object()])
        with patch.object(s, "_finish") as finish, patch.object(s, "_start_native") as tune:
            s._next_job()
            tune.assert_not_called()
            finish.assert_called_once_with(cancelled=True)
        with patch.dict(sys.modules, {"NavigationInstance": _module("NavigationInstance", instance=s.session.nav)}):
            self.assertTrue(m.e2.is_recording())

    def test_report_counts_new_names_not_moved_refs(self):
        from unittest.mock import patch
        m = self.screen_mod
        tp = m.tpdata.load_transponders(self.config.TP_JSON)[1][0]
        with tempfile.TemporaryDirectory() as folder, patch.multiple(
                m.config, BASE_DIR=folder, BOUQUET_DIR=folder, MANIFEST=folder+"/manifest.json",
                BOUQUETS_TV=folder+"/bouquets.tv", ASTRA_CONF=folder+"/astra.conf"):
            p = Path(folder)/m.config.bouquet_filename(tp.orb)
            p.write_text("#SERVICE 1:0:2:1:2:3:0:0:0:0:http%3a//127.0.0.1%3a9997/abertis/pid8001:Radio 5 RNE\n"
                         "#DESCRIPTION Radio 5 RNE\n")
            s = m.AbertisScannerScreen(FakeSession(), [tp], full_scan=True)
            s._finish_job(s.jobs[0], m.builder.ExtractResult(native=[
                ("Radio 5 RNE", "1:0:2:5:2:3:0:0:0:0:"),
                ("Telemadrid HD", "1:0:1:6:2:3:0:0:0:0:")]))
            s._finish()
            cls, args, _kw = s.session.opened[-1]
            report = cls(s.session, *args)
            self.assertIn("+1", report["description"].text)

    def test_review_save_preserves_previous_failed_route(self):
        from unittest.mock import patch
        m = self.screen_mod
        tp = m.tpdata.load_transponders(self.config.TP_JSON)[1][0]
        with tempfile.TemporaryDirectory() as folder, patch.multiple(
                m.config, BASE_DIR=folder, BOUQUET_DIR=folder, MANIFEST=folder+"/manifest.json",
                BOUQUETS_TV=folder+"/bouquets.tv", ASTRA_CONF=folder+"/astra.conf"):
            p = Path(folder)/m.config.bouquet_filename(tp.orb)
            old = "#SERVICE 1:0:1:1:2:3:0:0:0:0:http%3a//127.0.0.1%3a9997/abertis/pid303:Old HD\n#DESCRIPTION Old HD\n"
            p.write_text(old)
            Path(m.config.ASTRA_CONF).write_text('"/abertis/pid303"')
            s = m.AbertisScannerScreen(FakeSession(), [tp], full_scan=True)
            s._finish_job(s.jobs[0], m.builder.ExtractResult(
                native=[("New", "1:0:1:9:8:7:0:0:0:0:")]))
            s._finish()
            self.assertEqual(p.read_text(), old)
            cls, args, _kw = s.session.opened[-1]
            report = cls(s.session, *args)
            self.assertTrue(all(getattr(cb, "__self__", None) is report
                                for cb in report.onLayoutFinish))
            self.assertIn("+1", report["description"].text)
            with patch.object(m.astracore, "running", return_value=True), \
                    patch.object(m.astracore, "clear_scan_lock"), patch.object(m.e2, "reload_services"):
                s._review_choice("save")
            self.assertIn(old, p.read_text())
            self.assertIn("#DESCRIPTION New", p.read_text())

    def test_playing_stream_is_released_before_first_tuning_tick(self):
        from unittest.mock import Mock, patch
        m = self.screen_mod
        tp = m.tpdata.load_transponders(self.config.TP_JSON)[1][0]
        s = m.AbertisScannerScreen(FakeSession(), [tp])
        s._prev_ref = "1:0:1:1:2:3:0:0:0:0:http%3a//127.0.0.1%3a9997/abertis/pid8008plp0"
        s.session.nav.getRecordings = Mock(return_value=[])
        s.session.nav.stopService = Mock()
        with patch.object(m.storage, "snapshot"), patch.object(s, "_prepare_playback"), \
                patch.object(m.astracore, "scan_active", return_value=False), \
                patch.object(m.astracore, "stop") as stop, patch.object(s, "_next_job") as tune:
            s._start()
            s.session.nav.stopService.assert_called_once()
            stop.assert_called_once_with(m.config.ASTRA_PID, m.config.ASTRA_CONF)
            tune.assert_not_called()
            s._poll_inner()
            tune.assert_called_once()

    def test_native_busy_retries_same_tp_on_later_tick(self):
        from unittest.mock import patch
        m = self.screen_mod
        tp = m.tpdata.load_transponders(self.config.TP_JSON)[1][0]
        s = m.AbertisScannerScreen(FakeSession(), [tp])
        with patch.object(m.scanctrl, "ScanController") as factory:
            factory.return_value.start_tp.side_effect = [-1, 0]
            s._next_job()
            self.assertEqual(s.phase, "release")
            s._poll_inner()
            self.assertEqual(s.phase, "scan")
            self.assertEqual(s.job_index, 0)
            self.assertEqual(factory.return_value.start_tp.call_count, 2)

    def test_review_before_save_and_retry_only_failed(self):
        from unittest.mock import patch, Mock
        m = self.screen_mod
        tp = m.tpdata.load_transponders(self.config.TP_JSON)[1][0]
        s = m.AbertisScannerScreen(FakeSession(), [tp])
        good, bad = Mock(pid=301), Mock(pid=303)
        s._finish_job(s.jobs[0], m.builder.ExtractResult(
            feeds=[good, bad], feeds_ok=[301], feeds_failed=[303]))
        with patch.object(m, "Worker") as worker, patch.object(s, "_publish_bouquets") as publish:
            s._finish()
            self.assertEqual(s.phase, "review")
            worker.assert_not_called()
            publish.assert_not_called()
            with patch.object(s, "_start_extract") as extract:
                s._review_choice("retry")
                self.assertEqual(extract.call_args.args[0], [bad])
                self.assertEqual(list(s.ok_feeds.values()), [good])

    def test_two_tps_with_same_pid_keep_both_feeds_and_bouquet_routes(self):
        from unittest.mock import patch
        from Abertis import parser as parser_mod
        m = self.screen_mod
        tps = m.tpdata.load_transponders(self.config.TP_JSON)[1]
        tp_a = next(tp for tp in tps
                    if tp.orb == 390 and tp.freq_khz == 11760000)
        tp_b = next(tp for tp in tps
                    if tp.orb == 390 and tp.freq_khz == 11779000)
        feed_a = m.tpdata.Feed(
            pid=4096, sid=0x65, tsid=0x3E9, onid=0, namespace=0x01862DF0,
            data_pid=4096, t2mi=True, plp=0, pnr=0, t2mi_pid=4096, tp=tp_a)
        feed_b = m.tpdata.Feed(
            pid=4096, sid=0x65, tsid=0x3E9, onid=0, namespace=0x01862E01,
            data_pid=4096, t2mi=True, plp=0, pnr=0, t2mi_pid=4096, tp=tp_b)
        svc_a = parser_mod.Service(1, 10, 1, 0, 1, "Alpha", "HellasSat",
                                   100, 101, 101)
        svc_b = parser_mod.Service(2, 20, 2, 0, 1, "Beta", "HellasSat",
                                   200, 201, 201)
        with tempfile.TemporaryDirectory() as folder, patch.multiple(
                m.config, BASE_DIR=folder, BOUQUET_DIR=folder,
                MANIFEST=folder + "/manifest.json",
                BOUQUETS_TV=folder + "/bouquets.tv",
                ASTRA_CONF=folder + "/astra.conf"), patch.object(
                    m.storage, "options", return_value={
                        "deep": False, "markers": False, "alphabetic": False,
                        "separate_radio": False, "keep_order": False}):
            s = m.AbertisScannerScreen(FakeSession(), [tp_a, tp_b])
            s._finish_job(s.jobs[0], m.builder.ExtractResult(
                feeds=[feed_a], feeds_ok=[4096], ok_feeds=[feed_a],
                services=[(svc_a, feed_a)]))
            s.job_index = 1
            s._finish_job(s.jobs[1], m.builder.ExtractResult(
                feeds=[feed_b], feeds_ok=[4096], ok_feeds=[feed_b],
                services=[(svc_b, feed_b)]))
            self.assertEqual(len(s.ok_feeds), 2)
            self.assertEqual({f.ref for f in s.ok_feeds.values()},
                             {feed_a.ref, feed_b.ref})
            s._finish()
            self.assertEqual(s.phase, "review")
            entries = next(iter(s.preview_entries.values()))[1]
            text = "\n".join(block for _rank, _name, block in entries)
            self.assertIn("/abertis/%s" % m.astracore.feed_route_path(feed_a),
                          text)
            self.assertIn("/abertis/%s" % m.astracore.feed_route_path(feed_b),
                          text)

    def test_retry_result_with_same_pid_marks_only_failed_tp(self):
        from unittest.mock import Mock, patch
        m = self.screen_mod
        tps = m.tpdata.load_transponders(self.config.TP_JSON)[1]
        tp_a = next(tp for tp in tps
                    if tp.orb == 390 and tp.freq_khz == 11760000)
        tp_b = next(tp for tp in tps
                    if tp.orb == 390 and tp.freq_khz == 11779000)
        feed_a = m.tpdata.Feed(
            pid=4096, sid=0x65, tsid=0x3E9, onid=0, namespace=0x01862DF0,
            data_pid=4096, t2mi=True, plp=0, pnr=0, t2mi_pid=4096, tp=tp_a)
        feed_b = m.tpdata.Feed(
            pid=4096, sid=0x65, tsid=0x3E9, onid=0, namespace=0x01862E01,
            data_pid=4096, t2mi=True, plp=0, pnr=0, t2mi_pid=4096, tp=tp_b)
        s = m.AbertisScannerScreen(FakeSession(), [tp_a, tp_b])
        s._finish_job(s.jobs[0], m.builder.ExtractResult(
            feeds=[feed_a, feed_b], feeds_ok=[4096], feeds_failed=[4096],
            ok_feeds=[feed_a]))
        self.assertEqual(list(s.ok_feeds.values()), [feed_a])
        self.assertEqual([feed for _key, feed in s.failed.items()], [feed_b])
        with patch.object(m, "Worker"), patch.object(s, "_publish_bouquets"):
            s._finish()
            with patch.object(s, "_start_extract") as extract:
                s._review_choice("retry")
                self.assertEqual(extract.call_args.args[0], [feed_b])

    def test_repeated_exit_after_save_does_not_discard_bouquet(self):
        from unittest.mock import Mock, patch
        m = self.screen_mod
        tp = m.tpdata.load_transponders(self.config.TP_JSON)[1][0]
        with tempfile.TemporaryDirectory() as folder, patch.multiple(
                m.config, BASE_DIR=folder, BOUQUET_DIR=folder, MANIFEST=folder+"/manifest.json",
                BOUQUETS_TV=folder+"/bouquets.tv", ASTRA_CONF=folder+"/astra.conf"), \
                patch.object(m, "Worker") as worker, patch.object(m.e2, "reload_services"), \
                patch.object(m.astracore, "clear_scan_lock"):
            Path(m.config.BOUQUETS_TV).write_text("")
            s = m.AbertisScannerScreen(FakeSession(), [tp])
            s._finish_job(s.jobs[0], m.builder.ExtractResult(
                native=[("Outer TV", "1:0:1:1:2:3:0:0:0:0:")],
                feeds=[Mock(pid=4096)], feeds_ok=[4096]))
            s._finish()
            s._review_choice("save")
            self.assertEqual(s.phase, "finalize")
            s._on_cancel()
            s._on_cancel()
            worker.return_value.status = "done"
            worker.return_value.result = True
            s._poll_inner()
            tv = Path(folder) / m.config.bouquet_filename(tp.orb)
            self.assertTrue(tv.exists())
            self.assertIn("#DESCRIPTION Outer TV", tv.read_text())

    def test_scan_options_and_three_backups(self):
        from unittest.mock import patch
        m = self.screen_mod
        with tempfile.TemporaryDirectory() as folder, patch.multiple(
                m.config, BASE_DIR=folder, BOUQUET_DIR=folder,
                BOUQUETS_TV=folder+"/bouquets.tv", ASTRA_CONF=folder+"/astra.conf"):
            menu = m.AbertisMenuScreen(FakeSession())
            menu.show_page("Scan & bouquets")
            menu.select()
            self.assertTrue(m.storage.options()["deep"])
            p = Path(folder)/m.config.bouquet_filename(-300)
            for i in range(4):
                p.write_text(str(i))
                m.storage.snapshot()
            copies = m.storage.backups()
            self.assertEqual(len(copies), 3)
            m.storage.restore(copies[-1])
            self.assertEqual(p.read_text(), "1")

    def test_separate_radio_bouquet_is_written_and_registered(self):
        from unittest.mock import patch
        m = self.screen_mod
        tp = m.tpdata.load_transponders(self.config.TP_JSON)[1][0]
        with tempfile.TemporaryDirectory() as folder, patch.multiple(
                m.config, BASE_DIR=folder, BOUQUET_DIR=folder, MANIFEST=folder+"/manifest.json",
                BOUQUETS_TV=folder+"/bouquets.tv", ASTRA_CONF=folder+"/astra.conf"):
            Path(m.config.BOUQUETS_TV).write_text("")
            prefs = {"deep": False, "markers": True, "alphabetic": False, "separate_radio": True}
            with patch.object(m.storage, "options", return_value=prefs):
                s = m.AbertisScannerScreen(FakeSession(), [tp])
                s._finish_job(s.jobs[0], m.builder.ExtractResult(native=[
                    ("TV One", "1:0:1:1:2:3:0:0:0:0:"),
                    ("Radio One", "1:0:2:5:6:7:0:0:0:0:")]))
                s._finish()
                with patch.object(m.astracore, "running", return_value=True), \
                        patch.object(m.astracore, "clear_scan_lock"), \
                        patch.object(m.e2, "reload_services"):
                    s._review_choice("save")
            tv = Path(folder)/m.config.bouquet_filename(tp.orb)
            radio = Path(folder)/m.config.radio_bouquet_filename(tp.orb)
            self.assertTrue(radio.exists())
            self.assertIn("#DESCRIPTION TV One", tv.read_text())
            self.assertNotIn("Radio One", tv.read_text())
            self.assertIn("#DESCRIPTION Radio One", radio.read_text())
            self.assertNotIn("#SERVICE 1:64:", radio.read_text())
            self.assertIn(radio.name, Path(m.config.BOUQUETS_TV).read_text())
            self.assertIn(tv.name, Path(m.config.BOUQUETS_TV).read_text())

    def test_partial_scan_retains_each_bouquet_separately(self):
        from unittest.mock import patch
        m = self.screen_mod
        tp = m.tpdata.load_transponders(self.config.TP_JSON)[1][0]
        with tempfile.TemporaryDirectory() as folder, patch.multiple(
                m.config, BASE_DIR=folder, BOUQUET_DIR=folder, MANIFEST=folder+"/manifest.json",
                BOUQUETS_TV=folder+"/bouquets.tv", ASTRA_CONF=folder+"/astra.conf"):
            tv = Path(folder)/m.config.bouquet_filename(tp.orb)
            radio = Path(folder)/m.config.radio_bouquet_filename(tp.orb)
            tv.write_text("#NAME T\n#SERVICE 1:64:A02:0:0:0:0:0:0:0::HD\n#DESCRIPTION HD\n"
                          "#SERVICE 1:0:1:1:2:3:0:0:0:0:\n#DESCRIPTION Old TV\n")
            radio.write_text("#NAME R\n#SERVICE 1:0:2:5:6:7:0:0:0:0:\n#DESCRIPTION Old Radio\n")
            prefs = {"deep": False, "markers": True, "alphabetic": False, "separate_radio": True}
            with patch.object(m.storage, "options", return_value=prefs):
                s = m.AbertisScannerScreen(FakeSession(), [tp])
                s._finish_job(s.jobs[0], m.builder.ExtractResult(native=[
                    ("New TV", "1:0:1:9:8:7:0:0:0:0:")]))
                s._finish()
                with patch.object(m.astracore, "running", return_value=True), \
                        patch.object(m.astracore, "clear_scan_lock"), \
                        patch.object(m.e2, "reload_services"):
                    s._review_choice("save")
            self.assertIn("Old TV", tv.read_text())
            self.assertNotIn("Old Radio", tv.read_text())
            self.assertIn("Old Radio", radio.read_text())
            self.assertNotIn("Old TV", radio.read_text())

    def test_disabling_separate_radio_removes_old_radio_bouquet(self):
        from unittest.mock import patch
        m = self.screen_mod
        tp = m.tpdata.load_transponders(self.config.TP_JSON)[1][0]
        with tempfile.TemporaryDirectory() as folder, patch.multiple(
                m.config, BASE_DIR=folder, BOUQUET_DIR=folder, MANIFEST=folder+"/manifest.json",
                BOUQUETS_TV=folder+"/bouquets.tv", ASTRA_CONF=folder+"/astra.conf"):
            radio = Path(folder)/m.config.radio_bouquet_filename(tp.orb)
            radio.write_text("#NAME R\n#SERVICE 1:0:2:5:6:7:0:0:0:0:\n#DESCRIPTION Old Radio\n")
            m.bouquet_mod.register_bouquet(m.config.BOUQUETS_TV, radio.name)
            prefs = {"deep": False, "markers": True, "alphabetic": False, "separate_radio": False}
            with patch.object(m.storage, "options", return_value=prefs):
                s = m.AbertisScannerScreen(FakeSession(), [tp])
                s._finish_job(s.jobs[0], m.builder.ExtractResult(native=[
                    ("New Radio", "1:0:2:9:8:7:0:0:0:0:")]))
                s._finish()
                with patch.object(m.astracore, "running", return_value=True), \
                        patch.object(m.astracore, "clear_scan_lock"), \
                        patch.object(m.e2, "reload_services"):
                    s._review_choice("save")
            self.assertFalse(radio.exists())
            self.assertNotIn(radio.name, Path(m.config.BOUQUETS_TV).read_text())
            tv = Path(folder)/m.config.bouquet_filename(tp.orb)
            self.assertIn("New Radio", tv.read_text())

    def test_storage_snapshot_keeps_radio_bouquet(self):
        from unittest.mock import patch
        m = self.screen_mod
        with tempfile.TemporaryDirectory() as folder, patch.multiple(
                m.config, BASE_DIR=folder, BOUQUET_DIR=folder,
                MANIFEST=folder+"/manifest.json", BOUQUETS_TV=folder+"/bouquets.tv",
                ASTRA_CONF=folder+"/astra.conf"):
            radio = Path(folder)/m.config.radio_bouquet_filename(-300)
            radio.write_text("#NAME R\n#SERVICE 1:0:2:5:6:7:0:0:0:0:\n#DESCRIPTION Old Radio\n")
            copy = m.storage.snapshot()
            radio.unlink()
            m.storage.restore(copy)
            self.assertIn("Old Radio", radio.read_text())

    def test_keep_order_preserves_manual_positions_and_appends_new(self):
        from unittest.mock import patch
        m = self.screen_mod
        tp = m.tpdata.load_transponders(self.config.TP_JSON)[1][0]
        with tempfile.TemporaryDirectory() as folder, patch.multiple(
                m.config, BASE_DIR=folder, BOUQUET_DIR=folder, MANIFEST=folder+"/manifest.json",
                BOUQUETS_TV=folder+"/bouquets.tv", ASTRA_CONF=folder+"/astra.conf"):
            tv = Path(folder)/m.config.bouquet_filename(tp.orb)
            tv.write_text("#NAME X\n#SERVICE 1:64:A03:0:0:0:0:0:0:0::SD\n#DESCRIPTION SD\n"
                          "#SERVICE 1:0:1:3:3:3:0:0:0:0:\n#DESCRIPTION C\n"
                          "#SERVICE 1:0:1:1:1:1:0:0:0:0:\n#DESCRIPTION A\n"
                          "#SERVICE 1:0:1:2:2:2:0:0:0:0:\n#DESCRIPTION B\n")
            prefs = {"deep": False, "markers": True, "alphabetic": False,
                     "separate_radio": False, "keep_order": True}
            with patch.object(m.storage, "options", return_value=prefs):
                s = m.AbertisScannerScreen(FakeSession(), [tp], full_scan=True)
                s._finish_job(s.jobs[0], m.builder.ExtractResult(native=[
                    ("A", "1:0:1:1:1:1:0:0:0:0:"),
                    ("B", "1:0:1:2:2:2:0:0:0:0:"),
                    ("C", "1:0:1:3:3:3:0:0:0:0:"),
                    ("D", "1:0:1:4:4:4:0:0:0:0:")]))
                s._finish()
                with patch.object(m.astracore, "running", return_value=True), \
                        patch.object(m.astracore, "clear_scan_lock"), \
                        patch.object(m.e2, "reload_services"):
                    s._review_choice("save")
            names = [line[13:].strip() for line in tv.read_text().splitlines()
                     if line.startswith("#DESCRIPTION ") and line[13:].strip() != "SD"]
            self.assertEqual(names, ["C", "A", "B", "D"])

    def test_keep_order_and_alphabetic_are_exclusive(self):
        from unittest.mock import patch
        m = self.screen_mod
        with tempfile.TemporaryDirectory() as folder, patch.object(m.config, "BASE_DIR", folder):
            m.storage.toggle("alphabetic")
            self.assertTrue(m.storage.options()["alphabetic"])
            m.storage.toggle("keep_order")
            prefs = m.storage.options()
            self.assertTrue(prefs["keep_order"])
            self.assertFalse(prefs["alphabetic"])
            m.storage.toggle("alphabetic")
            prefs = m.storage.options()
            self.assertTrue(prefs["alphabetic"])
            self.assertFalse(prefs["keep_order"])

    def test_report_shows_missing_astra_reason(self):
        m = self.screen_mod
        tp = m.tpdata.load_transponders(self.config.TP_JSON)[1][0]
        old = m.language.code
        m.language.code = "EN"
        try:
            s = m.AbertisScannerScreen(FakeSession(), [tp])
            s._finish_job(s.jobs[0], m.builder.ExtractResult(
                blocked="Astra-SM missing", feeds_failed=[801]))
            s._finish()
            cls, args, _kw = s.session.opened[-1]
            report = cls(s.session, *args)
            text = report["description"].text
        finally:
            m.language.code = old
        self.assertIn("Astra-SM missing", text)

    def test_arabic_report_summary_keeps_labels_first(self):
        m = self.screen_mod
        old = m.language.code
        m.language.code = "AR"
        try:
            text = m._report_summary([4, 86, 3, 166], 0, 2, 12, 596, 37, 56)
        finally:
            m.language.code = old
        lines = [line.lstrip("\u200f") for line in text.splitlines()]
        self.assertTrue(lines[0].startswith("\u0627\u0644\u062a\u0631\u062f\u062f\u0627\u062a: 12"))
        self.assertIn("9:56", lines[0])
        self.assertEqual(lines[1], "PID: 37 / 56")
        self.assertIn("\u0627\u0644\u062e\u062f\u0645\u0627\u062a: 259", lines[4])
        self.assertIn("\u062c\u062f\u064a\u062f: 0", lines[4])
        self.assertNotIn("+0", text)
        self.assertTrue(lines[5].endswith(": 2"))

    def test_feed_burst_updates_list_once(self):
        from Abertis import parser, tpdata
        from unittest.mock import patch
        screen = self.screen_mod.AbertisScannerScreen(FakeSession(), [])
        feed = tpdata.Feed(301, 1301, 3, 1, 0, 301)
        for sid in range(12):
            screen._queue_service(parser.Service(sid, 1, 1, 0, 1, "TV %d" % sid,
                                                 "TV", 100, 101, 99), feed)
        widget = screen["ch_list"]
        with patch.object(widget, "setList", wraps=widget.setList) as refresh:
            screen._drain_pending()
        self.assertEqual(len(widget._list), 12)
        self.assertEqual(screen._counts[:3], [12, 12, 0])
        self.assertEqual(refresh.call_count, 1)

    def test_read_bouquet_entries(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "bq.tv")
            with open(path, "w", encoding="utf-8") as f:
                f.write("#NAME X\n#SERVICE 1:0:1:1:2:3:0:0:0:0:url:La 1 HD\n"
                        "#DESCRIPTION La 1 HD\n"
                        "#SERVICE 1:0:1:9:8:7:0:0:0:0:\n")
            entries = self.screen_mod._read_bouquet_entries(path)
            self.assertEqual(entries[0],
                             ("La 1 HD", "1:0:1:1:2:3:0:0:0:0:url:La 1 HD"))
            self.assertEqual(entries[1], ("", "1:0:1:9:8:7:0:0:0:0:"))

    def test_signal_filter_keeps_only_locked(self):
        from Abertis import tpdata as _tp
        _version, tps = _tp.load_transponders(
            str(SHARE / "abertis_transponders.json"))
        locked = {self.screen_mod.signal_key(tps[0])}
        filtered = self.screen_mod.filter_locked_transponders(tps, locked)
        self.assertEqual(filtered, [tps[0]])
        self.assertEqual(
            self.screen_mod.filter_locked_transponders(tps, None), tps)
        rows = self.screen_mod.build_sat_rows(
            _tp.group_by_orb(tps),
            self.screen_mod.SatSelection(_tp.group_by_orb(tps)),
            signal_summary=(1, 40))
        self.assertEqual(rows[-1][1], "visibility")
        self.assertIn("1/40", rows[-1][0])

    def test_existing_bouquet_does_not_resurrect_deleted_services(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            live = str(Path(tmp) / "bq.tv")
            with open(live, "w", encoding="utf-8") as f:
                f.write("#NAME X\n#SERVICE 1:0:1:1:2:3:0:0:0:0:\n"
                        "#DESCRIPTION One\n")
            with open(live + ".del", "w", encoding="utf-8") as f:
                f.write("#NAME X\n#SERVICE 1:0:1:1:2:3:0:0:0:0:\n"
                        "#DESCRIPTION One\n"
                        "#SERVICE 1:0:1:9:8:7:0:0:0:0:\n#DESCRIPTION Two\n")
            entries = self.screen_mod._read_bouquet_entries(live)
            self.assertEqual(entries, [("One", "1:0:1:1:2:3:0:0:0:0:")])

    def test_list_move_helpers(self):
        screen = FakeScreen()
        screen["lst"] = FakeMenuList(["a", "b", "c"])
        self.screen_mod._list_move(screen, "lst", 1)
        self.assertEqual(screen["lst"].getCurrentIndex(), 1)
        self.screen_mod._list_move(screen, "lst", -1)
        self.assertEqual(screen["lst"].getCurrentIndex(), 0)
        self.screen_mod._list_move_to(screen, "lst", "bottom")
        self.assertEqual(screen["lst"].getCurrentIndex(), 2)
        self.screen_mod._list_move_to(screen, "lst", "top")
        self.assertEqual(screen["lst"].getCurrentIndex(), 0)

    def test_list_items_are_plain_strings(self):
        # Regression (live 1.0.24): 1-element tuples are non-selectable
        # header rows in OE-A's listbox content, so arrows never moved.
        session = FakeSession()
        select = self.screen_mod.AbertisSatSelectScreen(session)
        items = select["sat_list"]._list
        self.assertTrue(items)
        self.assertTrue(all(isinstance(item, str) for item in items))
        manager = self.screen_mod.AbertisTpManagerScreen(session)
        items = manager["tp_list"]._list
        self.assertTrue(items)
        self.assertTrue(all(isinstance(item, str) for item in items))
        from Abertis import tpdata as _tp
        _version, tps = _tp.load_transponders(
            str(SHARE / "abertis_transponders.json"))
        scanner = self.screen_mod.AbertisScannerScreen(session, [tps[0]])
        scanner._add_row("Test Channel", None, False, {"name": "Test Channel"})
        items = scanner["ch_list"]._list
        self.assertTrue(items)
        self.assertTrue(all(isinstance(item, str) for item in items))
        self.assertIn(scanner._on_selection_changed,
                      scanner["ch_list"].onSelectionChanged)
        select["sat_list"].setCurrentIndex(0)
        self.assertEqual(select._current_row(), select.rows[0])

    def test_scan_reads_active_frontend_and_clears_on_lock_loss(self):
        from unittest.mock import Mock
        from Abertis import tpdata
        _, tps = tpdata.load_transponders(self.config.TP_JSON)
        screen = self.screen_mod.AbertisScannerScreen(FakeSession(), [tps[0]])
        screen.phase = "scan"
        screen.controller = self.screen_mod.scanctrl.ScanController(screen.session)
        scan = screen.controller.scan = Mock()
        scan.getProgress.return_value = 10
        readings = {"tuner_locked": 1, "tuner_signal_quality": 49152,
                    "tuner_signal_power": 32768, "tuner_signal_quality_db": 1150}
        scan.getFrontend.return_value.getFrontendStatus.side_effect = lambda d: d.update(readings)
        screen._poll_inner()
        self.assertIn("75%", screen["sig_snr"].text)
        self.assertIn("11.50 dB", screen["sig_snr"].text)
        self.assertEqual(screen["sig_agc"].text, "AGC: 50%")
        self.assertEqual(screen["sig_lock"].text, "LOCKED")
        readings["tuner_signal_power"] = 118
        screen._poll_inner()
        self.assertEqual(screen["sig_agc"].text, "AGC: ~93%")
        screen.controller.scan = None
        screen._show_signal(screen.controller.signal_status(), last=True)
        self.assertEqual(screen["sig_lock"].text, "TP: LOCKED")
        screen.controller.scan = scan
        readings.update(tuner_locked=0, tuner_signal_quality=0,
                        tuner_signal_power=0, tuner_signal_quality_db=-1)
        screen._poll_inner()
        self.assertEqual(screen["sig_lock"].text, "NO LOCK")
        self.assertEqual(screen["sig_snr"].text, "SNR: 0%")
        self.assertEqual(screen["sig_agc"].text, "AGC: 0%")

    def test_signal_bars_brighten_independently_in_yellow_and_red(self):
        from unittest.mock import Mock, patch
        screen = self.screen_mod.AbertisScannerScreen(FakeSession(), [])
        snr = screen["snr_fill"].instance = Mock()
        agc = screen["agc_fill"].instance = Mock()
        screen["sig_lock"].instance = Mock()

        def colors(quality, power):
            screen._show_signal({"tuner_locked": True, "tuner_signal_quality": quality,
                                 "tuner_signal_power": power})
            return [meter.setBackgroundColor.call_args.args[0].to_bytes(3, "big")
                    for meter in (snr, agc)]

        with patch("enigma.eSize", create=True), patch("enigma.gRGB", create=True, new=int):
            yellow_low, red_high = colors(6554, 65535)
            yellow_mid, red_mid = colors(32768, 32768)
            yellow_high, red_low = colors(65535, 6554)
            self.assertTrue(yellow_low[1] < yellow_mid[1] < yellow_high[1])
            self.assertTrue(red_low[0] < red_mid[0] < red_high[0])
            for r, g, b in (yellow_low, yellow_mid, yellow_high):
                self.assertTrue(r >= g > 4 * b)
            for r, g, b in (red_low, red_mid, red_high):
                self.assertGreater(r, 3 * max(g, b))

    def test_agc_estimate_needs_lock_and_quality_and_drives_meter(self):
        from unittest.mock import Mock, patch
        screen = self.screen_mod.AbertisScannerScreen(FakeSession(), [])
        meter = screen["agc_fill"].instance = Mock()
        screen["snr_fill"].instance = None
        screen["sig_lock"].instance = Mock()
        status = {"tuner_signal_power": 118, "tuner_locked": True}
        with patch("enigma.eSize", create=True, new=lambda w, h: (w, h)), \
                patch("enigma.gRGB", create=True):
            screen._show_signal(status)
            self.assertEqual(screen["sig_agc"].text, "AGC: --")
            for quality, expected in ((16384, 45), (32768, 75), (58500, 97), (65535, 100)):
                status["tuner_signal_quality"] = quality
                screen._show_signal(status)
                self.assertEqual(screen["sig_agc"].text, "AGC: ~%d%%" % expected)
                meter.resize.assert_called_with((round(512 * expected / 100), 9))
            meter.reset_mock()
            status["tuner_locked"] = False
            screen._show_signal(status)
            self.assertEqual(screen["sig_agc"].text, "AGC: --")
            meter.hide.assert_called_once()
            status.update(tuner_locked=True, tuner_signal_power=65535)
            screen._show_signal(status)
            self.assertEqual(screen["sig_agc"].text, "AGC: 100%")

    def test_overall_percent_tracks_extract_progress(self):
        from Abertis import tpdata as _tp
        _version, tps = _tp.load_transponders(
            str(SHARE / "abertis_transponders.json"))
        tp = [t for t in tps if t.freq_khz == 11302000][0]
        screen = self.screen_mod.AbertisScannerScreen(FakeSession(), [tp])
        self.assertEqual(screen._overall_percent(), 0)
        screen.phase = "extract"
        screen._extract_done = 4
        screen._extract_total = 10
        self.assertEqual(screen._overall_percent(), 40)
        screen.phase = "done"
        self.assertEqual(screen._overall_percent(), 100)

    def test_on_scan_opens_scanner_screen(self):
        # Regression (live crash 00:24:45): _on_scan called a missing
        # self._save_state instead of the module-level _save_state().
        session = FakeSession()
        screen = self.screen_mod.AbertisSatSelectScreen(session)
        screen._on_scan()
        self.assertEqual(len(session.opened), 1)
        self.assertIs(session.opened[0][0],
                      self.screen_mod.AbertisScannerScreen)

    def test_screens_work_with_openpli_menulist_api(self):
        from unittest.mock import patch
        m = self.screen_mod

        def openpli_table(screen, name):
            for title, offset in m.ui.LISTS[name][0]:
                if title:
                    screen["col_%d" % offset] = FakeLabel()
            return OpenPliMenuList()

        with tempfile.TemporaryDirectory() as folder, patch.multiple(
                m.config, STATE_FILE=folder + "/state.json"), \
                patch.object(m, "MenuList", OpenPliMenuList), \
                patch.object(m.ui, "table_list", side_effect=openpli_table):
            menu = m.AbertisMenuScreen(FakeSession())
            m._list_move(menu, "items", 1)
            self.assertEqual(m._list_index(menu["items"]), 1)
            menu.select()
            self.assertEqual(len(menu.session.opened), 1)

            session = FakeSession()
            screen = m.AbertisSatSelectScreen(session)
            self.assertEqual(len(screen.rows[len(screen.groups):]), 3)
            m._list_move(screen, "sat_list", 1)
            self.assertEqual(m._list_index(screen["sat_list"]), 1)
            screen._on_ok()
            self.assertEqual(len(session.opened), 1)
            self.assertIs(session.opened[0][0], m.AbertisScannerScreen)
            self.assertEqual({tp.orb for tp in session.opened[0][1][0]},
                             {screen.rows[1][2]})
            screen["sat_list"].moveToIndex(0)
            m._list_move_to(screen, "sat_list", "bottom")
            self.assertEqual(m._list_index(screen["sat_list"]),
                             len(screen.rows) - 1)

            manager = m.AbertisTpManagerScreen(FakeSession())
            self.assertEqual(manager._selected_index(), 0)
            self.assertIsNotNone(manager._selected_tp())
            screen._focus_sat_list()
            self.assertIs(screen.focused, screen["sat_list"])
            manager._focus_tp_list()
            self.assertIs(manager.focused, manager["tp_list"])

            from Abertis import tpdata
            _version, tps = tpdata.load_transponders(
                str(SHARE / "abertis_transponders.json"))
            scanner = m.AbertisScannerScreen(FakeSession(), [tps[0]])
            scanner._add_row("Test Channel 1", "1:0:1:1:1:1:0:0:0:0:")
            scanner._add_row("Test Channel 2", "1:0:1:2:1:1:0:0:0:0:")
            self.assertEqual(m._list_index(scanner["ch_list"]), 1)
            scanner._on_selection_changed()
            scanner._on_ok()
            m._list_move_to(scanner, "ch_list", "top")
            self.assertEqual(m._list_index(scanner["ch_list"]), 0)
            m._list_move(scanner, "ch_list", 1)
            self.assertEqual(m._list_index(scanner["ch_list"]), 1)

            report = m.ScanReport(FakeSession(), "summary", [], True)
            m._list_move(report, "items", 1)
            self.assertEqual(m._list_index(report["items"]), 1)

    def test_scan_done_repairs_invalid_lamedb_utf8(self):
        from unittest.mock import patch
        m = self.screen_mod
        _version, tps = m.tpdata.load_transponders(self.config.TP_JSON)
        tp = tps[0]
        with tempfile.TemporaryDirectory() as folder:
            lamedb = Path(folder) / "lamedb"
            lamedb.write_bytes(
                b"eDVB services /4/\ntransponders\n/\nservices\n"
                b"p:DVB-S2 8PSK 12584V 330.0\xb0E,c:031fff,"
                b"c:151f48,c:191390,C:2600,f:1\n"
                b"end\n")
            screen = m.AbertisScannerScreen(FakeSession(), [tp])
            screen.jobs = [{"tp": tp, "orb": tp.orb,
                            "title": tp.bouquet_title(), "feeds": None}]
            screen.job_index = 0
            screen.phase = "scan"
            screen.controller = type("DoneController", (), {
                "done": True, "services": [],
                "signal_status": lambda self: {},
            })()
            with patch.object(self.config, "LAMEDB", str(lamedb)), \
                    patch.object(m.e2, "reload_services",
                                 return_value=True) as reload, \
                    patch.object(screen, "_show_signal"), \
                    patch.object(screen, "_update_progress"), \
                    patch.object(m.builder, "build_feeds_for_tp",
                                 return_value=([], [])), \
                    patch.object(screen, "_finish_job"), \
                    patch.object(screen, "_advance"):
                screen._poll_inner()
            self.assertIn(b"330.0\xc2\xb0E", lamedb.read_bytes())
            reload.assert_called_once()

    def test_autostart_repairs_invalid_lamedb_utf8(self):
        import importlib
        from unittest.mock import Mock, patch
        plugin = importlib.import_module("Abertis.plugin")
        with tempfile.TemporaryDirectory() as folder:
            lamedb = Path(folder) / "lamedb"
            lamedb.write_bytes(
                b"eDVB services /4/\ntransponders\n/\nservices\n"
                b"p:DVB-S2 8PSK 12584V 330.0\xb0E,c:031fff,"
                b"c:151f48,c:191390,C:2600,f:1\n"
                b"end\n")
            reload = Mock(return_value=True)
            with patch.object(plugin, "install_hook"), \
                    patch.object(plugin, "_bootstrap_playback"), \
                    patch.object(self.config, "LAMEDB", str(lamedb)), \
                    patch.object(self.screen_mod.e2, "reload_services", reload):
                plugin.autostart(0)
            self.assertIn(b"330.0\xc2\xb0E", lamedb.read_bytes())
            reload.assert_called_once()

    def test_close_callbacks_accept_no_argument(self):
        # Regression (live crash 01:11:21): OE-A openWithCallback invokes
        # the callback with zero args when a screen closes with close().
        session = FakeSession()
        select = self.screen_mod.AbertisSatSelectScreen(session)
        select._on_manager_closed()
        manager = self.screen_mod.AbertisTpManagerScreen(session)
        manager._on_editor_closed()
        from Abertis import tpdata as _tp
        _version, tps = _tp.load_transponders(
            str(SHARE / "abertis_transponders.json"))
        tp = [t for t in tps if t.freq_khz == 11302000][0]
        scanner = self.screen_mod.AbertisScannerScreen(session, [tp])
        scanner._on_tp_manager_closed()

    def test_sat_selection_logic(self):
        from Abertis import tpdata
        _version, tps = tpdata.load_transponders(
            str(SHARE / "abertis_transponders.json"))
        groups = tpdata.group_by_orb(tps)
        selection = self.screen_mod.SatSelection(groups)
        self.assertFalse(hasattr(selection, "checked"))
        self.assertFalse(hasattr(selection, "selected"))
        self.assertEqual(selection.visible_orbs(),
                         [orb for orb, _tps in groups])
        self.assertEqual(selection.visible_groups(), groups)
        self.assertFalse(selection.toggle_hidden(-300))
        self.assertIn(-300, selection.hidden)
        self.assertNotIn(-300, selection.visible_orbs())
        self.assertNotIn(-300,
                         [orb for orb, _tps in selection.visible_groups()])
        self.assertTrue(selection.toggle_hidden(-300))
        self.assertNotIn(-300, selection.hidden)
        self.assertFalse(selection.toggle_hidden(9999))
        self.assertNotIn(9999, selection.hidden)
        selection.toggle_hidden(390)
        selection.show_all()
        self.assertEqual(selection.hidden, set())

    def test_sat_rows(self):
        from Abertis import tpdata
        _version, tps = tpdata.load_transponders(
            str(SHARE / "abertis_transponders.json"))
        groups = tpdata.group_by_orb(tps)
        selection = self.screen_mod.SatSelection(groups)
        rows = self.screen_mod.build_sat_rows(groups, selection)
        self.assertEqual(rows[0][1], "sat")
        self.assertEqual(rows[0][2], -300)
        self.assertFalse(rows[0][0].startswith("["))
        self.assertIn("30.0W", rows[0][0])
        self.assertIn("Hispasat", rows[0][0])
        self.assertIn("12 TPs", rows[0][0])
        self.assertEqual([r[1] for r in rows[len(groups):]],
                         ["auto", "sync", "visibility"])
        selection.toggle_hidden(390)
        rows = self.screen_mod.build_sat_rows(groups, selection)
        self.assertNotIn(390, [r[2] for r in rows if r[1] == "sat"])
        hide_rows = self.screen_mod.build_sat_rows(
            groups, selection, hide_mode=True)
        self.assertEqual(len([r for r in hide_rows if r[1] == "sat"]), len(groups))
        hidden_row = next(r for r in hide_rows if r[1] == "sat" and r[2] == 390)
        visible_row = next(r for r in hide_rows if r[1] == "sat" and r[2] == -300)
        self.assertTrue(hidden_row[0].startswith("Hidden"))
        self.assertTrue(visible_row[0].startswith("Visible"))
        for text, _, _ in rows + hide_rows:
            self.assertNotRegex(text, r"\[[x ]\]")
        self.assertEqual(hide_rows[-1][1], "visibility_done")

    def test_sat_select_screen_instantiates(self):
        screen = self.screen_mod.AbertisSatSelectScreen(FakeSession())
        self.assertEqual([r[1] for r in screen.rows[len(screen.groups):]],
                         ["auto", "sync", "visibility"])
        self.assertFalse(screen.rows[0][0].startswith("["))
        item = screen["sat_list"]._list[0]
        self.assertNotIn(" ON ", item)
        self.assertNotIn(" OFF ", item)

    def test_sat_screen_ok_on_satellite_scans_it_directly(self):
        from unittest.mock import patch
        m = self.screen_mod
        with tempfile.TemporaryDirectory() as folder, patch.multiple(
                m.config, STATE_FILE=folder + "/state.json"):
            session = FakeSession()
            screen = m.AbertisSatSelectScreen(session)
            sat_rows = [r for r in screen.rows if r[1] == "sat"]
            self.assertEqual(len(sat_rows), len(screen.groups))
            target = sat_rows[1]
            screen["sat_list"].setCurrentIndex(screen.rows.index(target))
            screen._on_ok()
            self.assertEqual(len(session.opened), 1)
            cls, args, _kwargs = session.opened[-1]
            self.assertIs(cls, m.AbertisScannerScreen)
            self.assertEqual({tp.orb for tp in args[0]}, {target[2]})
            self.assertEqual(len(args[0]), len(dict(screen.groups)[target[2]]))
            # No ON/OFF or selected-satellite state is persisted.
            saved = Path(m.config.STATE_FILE).read_text(encoding="utf-8")
            self.assertNotIn("selected", saved)
            self.assertNotIn("checked", saved)
            reopened = m.AbertisSatSelectScreen(FakeSession())
            self.assertEqual(len([r for r in reopened.rows if r[1] == "sat"]),
                             len(screen.groups))

    def test_hide_show_satellites_filters_list_and_persists(self):
        from unittest.mock import patch
        m = self.screen_mod
        with tempfile.TemporaryDirectory() as folder, patch.multiple(
                m.config, STATE_FILE=folder + "/state.json"):
            screen = m.AbertisSatSelectScreen(FakeSession())
            visibility_index = next(
                i for i, r in enumerate(screen.rows) if r[1] == "visibility")
            screen["sat_list"].setCurrentIndex(visibility_index)
            screen._on_ok()
            self.assertTrue(screen.hide_mode)
            target = next(r for r in screen.rows if r[1] == "sat")
            screen["sat_list"].setCurrentIndex(screen.rows.index(target))
            screen._on_ok()
            self.assertIn(target[2], screen.selection.hidden)
            done_index = next(
                i for i, r in enumerate(screen.rows) if r[1] == "visibility_done")
            screen["sat_list"].setCurrentIndex(done_index)
            screen._on_ok()
            self.assertFalse(screen.hide_mode)
            self.assertNotIn(target[2],
                             [r[2] for r in screen.rows if r[1] == "sat"])
            reopened = m.AbertisSatSelectScreen(FakeSession())
            self.assertIn(target[2], reopened.selection.hidden)
            self.assertNotIn(target[2],
                             [r[2] for r in reopened.rows if r[1] == "sat"])

    def test_hide_mode_uses_index_and_unhides_30w_on_ok(self):
        from unittest.mock import patch
        m = self.screen_mod
        with tempfile.TemporaryDirectory() as folder, patch.multiple(
                m.config, STATE_FILE=folder + "/state.json"):
            screen = m.AbertisSatSelectScreen(FakeSession())
            visibility_index = next(
                i for i, r in enumerate(screen.rows) if r[1] == "visibility")
            screen["sat_list"].setCurrentIndex(visibility_index)
            # Real receivers return multi-content payloads from getCurrent();
            # row lookup must use the list index instead of that payload.
            screen["sat_list"].getCurrent = lambda: [object()]
            screen._on_ok()
            self.assertTrue(screen.hide_mode)
            self.assertEqual(screen["sat_list"].getCurrentIndex(), 0)
            self.assertEqual(screen.rows[0][2], -300)
            screen._on_ok()
            self.assertIn(-300, screen.selection.hidden)
            done_index = next(
                i for i, r in enumerate(screen.rows)
                if r[1] == "visibility_done")
            screen["sat_list"].setCurrentIndex(done_index)
            screen._on_ok()
            self.assertFalse(screen.hide_mode)
            self.assertNotIn(-300,
                             [r[2] for r in screen.rows if r[1] == "sat"])
            reopened = m.AbertisSatSelectScreen(FakeSession())
            visibility_index = next(
                i for i, r in enumerate(reopened.rows) if r[1] == "visibility")
            reopened["sat_list"].setCurrentIndex(visibility_index)
            reopened["sat_list"].getCurrent = lambda: [object()]
            reopened._on_ok()
            self.assertTrue(reopened.hide_mode)
            self.assertEqual(reopened["sat_list"].getCurrentIndex(), 0)
            self.assertEqual(reopened.rows[0][2], -300)
            reopened._on_ok()
            self.assertNotIn(-300, reopened.selection.hidden)
            done_index = next(
                i for i, r in enumerate(reopened.rows)
                if r[1] == "visibility_done")
            reopened["sat_list"].setCurrentIndex(done_index)
            reopened._on_ok()
            self.assertIn(-300,
                          [r[2] for r in reopened.rows if r[1] == "sat"])

    def test_hide_mode_renders_status_and_show_all(self):
        from unittest.mock import patch
        m = self.screen_mod
        captured = []
        with tempfile.TemporaryDirectory() as folder, patch.multiple(
                m.config, STATE_FILE=folder + "/state.json"), \
                patch.object(m.ui, "row",
                             side_effect=lambda lst, text, cells:
                             captured.append((text, cells)) or text):
            screen = m.AbertisSatSelectScreen(FakeSession())
            normal_cells = next(cells for text, cells in captured
                                if "30.0W" in cells)
            self.assertEqual(normal_cells[0], "30.0W")
            screen.selection.hidden.add(-300)
            screen.hide_mode = True
            screen._refresh()
            hidden_cells = [cells for text, cells in captured
                            if "30.0W" in cells][-1]
            self.assertIn("Hidden", hidden_cells)
            screen.selection.hidden.add(260)
            screen._refresh()
            all_index = next(
                i for i, r in enumerate(screen.rows)
                if r[1] == "visibility_all")
            screen["sat_list"].setCurrentIndex(all_index)
            screen._on_ok()
            self.assertEqual(screen.selection.hidden, set())

    def test_upgrade_restores_all_satellites_once(self):
        from unittest.mock import patch
        m = self.screen_mod
        with tempfile.TemporaryDirectory() as folder, patch.multiple(
                m.config, STATE_FILE=folder + "/state.json"):
            Path(m.config.STATE_FILE).write_text(
                '{"checked":[48], "hidden":[-140,-50,-8,48,90,160,235,260,'
                '330,390,400,530,550], "auto":true}',
                encoding="utf-8")
            screen = m.AbertisSatSelectScreen(FakeSession())
            self.assertEqual(len([r for r in screen.rows if r[1] == "sat"]), 14)
            saved = Path(m.config.STATE_FILE).read_text(encoding="utf-8")
            self.assertNotIn("auto", saved)
            self.assertNotIn("checked", saved)
            screen["sat_list"].setCurrentIndex(len(screen.rows) - 1)
            screen._on_ok()
            screen._on_ok()
            screen._on_cancel()
            reopened = m.AbertisSatSelectScreen(FakeSession())
            self.assertEqual(reopened.selection.hidden, {-300})

    def test_auto_ok_scans_once_without_redirecting_green(self):
        from unittest.mock import patch
        m = self.screen_mod
        session = FakeSession()
        feeds = [object()]
        with tempfile.TemporaryDirectory() as folder, patch.multiple(
                m.config, STATE_FILE=folder + "/state.json"), \
                patch.object(m.builder, "auto_detect_feeds", return_value=feeds), \
                patch.object(m.keys_mod, "read_softcam_keys", return_value={}):
            screen = m.AbertisSatSelectScreen(session)
            screen["sat_list"].setCurrentIndex(next(
                i for i, r in enumerate(screen.rows) if r[1] == "auto"))
            screen._on_ok()
            self.assertEqual(len(session.opened), 1)
            self.assertIs(session.opened[0][2]["auto_feeds"], feeds)
            screen["sat_list"].setCurrentIndex(0)
            screen._on_scan()
            self.assertEqual({tp.orb for tp in session.opened[-1][1][0]}, {-300})

    def test_manager_screen_instantiates(self):
        screen = self.screen_mod.AbertisTpManagerScreen(FakeSession())
        self.assertEqual(len(screen.transponders), 89)
        self.assertEqual(len(screen["tp_list"]._list), 89)

    def test_tp_manager_ok_scans_directly_and_blue_edits(self):
        from unittest.mock import Mock
        m = self.screen_mod
        screen = m.AbertisTpManagerScreen(FakeSession())
        tp = screen.transponders[0]
        screen.close = Mock()
        screen["tp_list"].setCurrentIndex(0)
        screen["actions"].actions["ok"]()
        screen.close.assert_called_once_with(tp)
        self.assertEqual(screen["key_blue"].text, m._("Edit"))
        self.assertIn(m._("Scan"), screen["tip_lbl"].text)
        editor = m.AbertisTpManagerScreen(FakeSession())
        editor["tp_list"].setCurrentIndex(1)
        editor["actions"].actions["blue"]()
        cls, args, _kwargs = editor.session.opened[-1]
        self.assertIs(cls, m.AbertisTpEditorScreen)
        self.assertIs(args[0], editor.transponders[1])

    def test_skins_are_well_formed_xml(self):
        import xml.etree.ElementTree as ET
        for cls in (self.screen_mod.AbertisSatSelectScreen,
                    self.screen_mod.AbertisScannerScreen,
                    self.screen_mod.AbertisTpManagerScreen,
                    self.screen_mod.AbertisTpEditorScreen):
            root = ET.fromstring(cls.skin)
            self.assertEqual(root.tag, "screen")
            self.assertTrue(root.findall("widget"))
            # OE-A eListbox/eLabel reject DreamOS-only attributes; the
            # resulting skin errors broke list widget attachment.
            self.assertNotIn("selectionDia", cls.skin)
            self.assertNotIn("cornerDia", cls.skin)

    def test_finder_yellow_blocks_recording(self):
        session = FakeSession()
        menu = self.screen_mod.AbertisMenuScreen(session)
        self.assertNotIn("SatFinder", menu.sections)
        selector = self.screen_mod.AbertisSatSelectScreen(session)
        self.assertIn("SatFinder", selector["key_yellow"].text)
        yellow = selector["actions"].actions["yellow"]
        session.nav.getRecordings = lambda: [1]
        yellow()
        self.assertIs(session.opened[-1][0], FakeMessageBox)
        session.nav.getRecordings = lambda: []
        yellow()
        self.assertEqual(session.opened[-1][0].__name__, "SatFinder")

    def test_finder_green_tests_selection_and_filters_scan(self):
        from unittest.mock import Mock, patch
        from Abertis import satfinder as sf
        session = FakeSession()
        selector = self.screen_mod.AbertisSatSelectScreen(session)
        orb, tps = next((o, ts[:2]) for o, ts in selector.groups if len(ts) >= 2)
        selector.groups = [(orb, tps)]
        selector.selection.groups = selector.groups
        selector["actions"].actions["yellow"]()
        cls, args, kwargs = session.opened[-1]
        frontend = Mock()
        status = {"tuner_locked": True, "tuner_signal_quality": 49152}
        frontend.getFrontendStatus.side_effect = lambda out: out.update(status)
        with tempfile.TemporaryDirectory() as folder, patch.multiple(
                self.config, BASE_DIR=folder, SCAN_LOCK=folder+"/lock"), \
                patch.object(sf, "allocate", return_value=(object(), frontend, Mock())), \
                patch.object(sf.scanctrl, "tune_tuner", return_value=None), \
                patch.object(sf.time, "monotonic", return_value=10) as clock:
            finder = cls(session, *args, **kwargs)
            finder.start()
            finder["actions"].actions["green"]()
            self.assertEqual(finder.tp, tps[0])
            clock.return_value = 11
            finder.poll()
            self.assertIn("75%", finder["sig_snr"].text)
            clock.return_value = 11.6
            finder.poll()
            self.assertEqual(finder.tp, tps[1])
            status["tuner_locked"] = False
            clock.return_value = 16
            finder.poll()
            finder.finish()
            selector._finder_closed(finder.closed_with)
            self.assertEqual(selector._signal_summary, (1, 2))
            selector._on_scan()
            self.assertEqual(session.opened[-1][1][0], tps[:1])
            selector["sat_list"].setCurrentIndex(0)
            selector._on_ok()
            self.assertEqual(session.opened[-1][1][0], tps[:1])

    def test_finder_allocate_falls_back_to_free_dvb_s_tuner(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        from Abertis import satfinder as sf

        class Nims(object):
            def getNimListOfType(self, kind):
                return [0, 1]

            def getSatListForNim(self, slot):
                return []  # target satellite not configured on either slot

        frontend = object()
        raw = SimpleNamespace(getFrontend=lambda: frontend)
        manager = Mock()
        manager.allocateRawChannel.side_effect = lambda slot: None if slot == 0 else raw

        class FakeTuner(object):
            def __init__(self, fe):
                self.frontend = fe

        modules = {
            "Components.NimManager": SimpleNamespace(nimmanager=Nims()),
            "Components.TuneTest": SimpleNamespace(Tuner=FakeTuner),
            "enigma": SimpleNamespace(eDVBResourceManager=SimpleNamespace(
                getInstance=lambda: manager)),
        }
        with patch.dict(sys.modules, modules):
            got_raw, got_frontend, tuner = sf.allocate(3550)
        self.assertIs(got_raw, raw)
        self.assertIs(got_frontend, frontend)
        self.assertIs(tuner.frontend, frontend)
        self.assertEqual([call.args[0] for call in manager.allocateRawChannel.call_args_list],
                         [0, 1])

    def test_finder_live_retune_audio_and_restore(self):
        from unittest.mock import Mock, patch
        from Abertis import satfinder as sf
        session = FakeSession()
        session.nav.getCurrentlyPlayingServiceReference = lambda: "previous"
        session.nav.playService = Mock()
        status = dict(tuner_locked=True, tuner_signal_quality=49152,
                      tuner_signal_quality_db=1150, tuner_signal_power=2)
        frontend = Mock()
        frontend.getFrontendStatus.side_effect = lambda out: out.update(status)
        with tempfile.TemporaryDirectory() as folder, patch.multiple(
                self.config, BASE_DIR=folder, SCAN_LOCK=folder+"/lock"), \
                patch.object(sf, "allocate", return_value=(object(), frontend, Mock())), \
                patch.object(sf.scanctrl, "tune_tuner", return_value=None), \
                patch.object(sf.time, "monotonic", return_value=10) as clock, \
                patch.object(sf, "DvbTone") as tone, \
                patch.object(sf.astracore, "running", return_value=True), \
                patch.object(sf.astracore, "stop"), patch.object(sf.astracore, "start") as restart:
            screen = sf.SatFinder(session)
            self.assertFalse(screen.beep)
            tone.return_value.process.poll.return_value = None
            screen.start()
            self.assertTrue(sf.astracore.scan_active())
            screen.toggle()
            screen.poll()
            tone.assert_not_called()
            clock.return_value = 11
            screen.poll()
            self.assertIn("11.50 dB", screen["sig_snr"].text)
            self.assertIn("~", screen["sig_agc"].text)
            tone.assert_called_once()
            clock.return_value = 12
            status["tuner_signal_quality"] = 65535
            screen.poll()
            tone.assert_called_once()
            self.assertAlmostEqual(tone.return_value.period, .45)
            status["tuner_locked"] = False
            clock.return_value = 13
            screen.poll()
            tone.return_value.stop.assert_called_once()
            screen.move(0, 1)
            self.assertNotIn("11.50", screen["sig_snr"].text)
            for callback in screen.onClose:
                callback()
            self.assertFalse(sf.astracore.scan_active())
            restart.assert_called_once()
            session.nav.playService.assert_called_once_with("previous")
            reopened = sf.SatFinder(session)
            self.assertTrue(reopened.beep)
            self.assertEqual(reopened.tp, screen.tp)
            self.assertLess(sf.interval(65535), sf.interval(100))

    def test_finder_dvb_audio_has_preroll_and_repeated_stereo_pulses(self):
        from Abertis import satfinder as sf
        self.assertTrue(hasattr(sf, "DvbTone"))
        blocks = sf.DvbTone.blocks(types.SimpleNamespace(period=.45))
        samples = [next(blocks) for i in range(22)]
        self.assertTrue(all(len(b) == 9600 for b in samples))
        pair = [True, True, False, True, True]
        self.assertEqual([any(b) for b in samples], [False]*8 + pair + [False]*4 + pair)
        def cycles(block):
            import struct
            pcm = [l for l, r in struct.iter_unpack("<hh", block)]
            return sum(a <= 0 < b for a, b in zip(pcm, pcm[1:]))
        self.assertGreater(cycles(samples[11]), cycles(samples[8]))
        self.assertEqual(samples[8][::4], samples[8][2::4])

    def test_finder_manual_tp_is_temporary(self):
        from Abertis.satfinder import ManualTP
        original = self.screen_mod.load_transponders(self.config.TP_JSON)[1][0]
        before = original.to_dict()
        editor = ManualTP(FakeSession(), original)
        editor.fields["freq_khz"].value = 12073
        editor.fields["sr"].value = 30000
        editor.fields["t2mi_plp_id"].value = "0"
        editor.apply()
        self.assertEqual(editor.closed_with.freq_khz, 12073000)
        self.assertEqual(editor.closed_with.sr, 30000000)
        self.assertEqual(editor.closed_with.t2mi_plp_id, 0)
        self.assertEqual(original.to_dict(), before)

    def test_finder_manual_labels_in_all_languages(self):
        from unittest.mock import patch
        from Abertis import language, satfinder
        tp = self.screen_mod.load_transponders(self.config.TP_JSON)[1][0]
        for code in ("FR", "AR", "DE"):
            with patch.object(language, "code", code):
                editor = satfinder.ManualTP(FakeSession(), tp)
                labels = [row[0] for row in editor["config"].list]
                self.assertIn(language.tr("Symbol rate") + " (kSym/s)", labels)
                self.assertIn("T2-MI PLP (-1 = %s)" % language.tr("OFF"), labels)
                self.assertNotEqual(editor["key_green"].text, "Tune")

    def test_finder_recording_during_manual_edit_releases_tuner(self):
        from unittest.mock import Mock, patch
        from Abertis import satfinder as sf
        session = FakeSession()
        with tempfile.TemporaryDirectory() as folder, patch.multiple(
                self.config, BASE_DIR=folder, SCAN_LOCK=folder+"/lock"), \
                patch.object(sf, "allocate", return_value=(object(), Mock(), Mock())), \
                patch.object(sf.scanctrl, "tune_tuner", return_value=None):
            screen = sf.SatFinder(session)
            screen.start()
            screen.edit()
            session.nav.getRecordings = lambda: [1]
            screen.poll()
            self.assertIsNone(screen.raw)
            self.assertFalse(sf.astracore.scan_active())
            self.assertEqual(screen.closed_with, "NOT_CLOSED")
            screen.edited(screen.tp)
            self.assertIsNone(screen.closed_with)

    def test_finder_yields_before_scheduled_recording_needs_tuner(self):
        from unittest.mock import Mock, patch
        from Abertis import satfinder as sf
        session = FakeSession()
        session.nav.getRecordings = lambda: []
        timers = session.nav.RecordTimer = Mock()
        with tempfile.TemporaryDirectory() as folder, patch.multiple(
                self.config, BASE_DIR=folder, SCAN_LOCK=folder+"/lock"), \
                patch.object(sf, "allocate", return_value=(object(), Mock(), Mock())), \
                patch.object(sf.scanctrl, "tune_tuner", return_value=None), \
                patch.object(sf.time, "time", return_value=1000):
            timers.getNextRecordingTime.return_value = 1050
            sf.launch(session)
            self.assertIs(session.opened[-1][0], FakeMessageBox)
            timers.getNextRecordingTime.return_value = -1
            screen = sf.SatFinder(session)
            screen.start()
            self.assertIsNotNone(screen.raw)
            timers.getNextRecordingTime.return_value = 1060
            screen.poll()
            self.assertIsNone(screen.raw)
            self.assertFalse(sf.astracore.scan_active())

    def test_editor_selects_satellite_and_saves_signed_orbit(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        manager = SimpleNamespace(satList=[
            (3530, "(43) 7.0W Nilesat 201/301", 0), (-70, "Nilesat 201/301", 0),
            (130, "Hot Bird", 0), (48, "4.8E Astra 4A", 0)])
        tps = []
        with patch.dict(sys.modules, {"Components.NimManager": SimpleNamespace(nimmanager=manager)}):
            editor = self.screen_mod.AbertisTpEditorScreen(FakeSession(), None, tps, 12, None)
        choices = editor._cfg_orb.choices
        self.assertIsNotNone(choices)
        self.assertEqual([name for key, name in choices if key == "-70"], ["7.0W Nilesat 201/301"])
        self.assertEqual(dict(choices)["130"], "13.0E Hot Bird")
        self.assertIn("-300", dict(choices))
        editor._cfg_orb.value = "-70"
        editor.keySave()
        saved = self.screen_mod.tpdata.load_transponders(self.config.TP_JSON)[1][0]
        self.assertEqual((saved.orb, saved.pos), (-70, 3530))
        self.assertEqual(saved.name, "7.0W 11302 H")

    def test_editor_openpli_satellites_available_offline(self):
        from unittest.mock import patch
        m = self.screen_mod
        with patch.object(m.tpdata, "_receiver_satellites", return_value=[]), \
                patch.object(m.config, "SHARE_DIR", str(SHARE)):
            choices = dict(m.tpdata.satellite_choices([], -300))
        self.assertGreaterEqual(len(choices), 209)
        self.assertIn("Nilesat", choices["-70"])
        self.assertIn("Astra 4A", choices["48"])
        self.assertIn("Ku-band Intelsat 18", choices["1800"])
        self.assertIn("C-band Intelsat 18", choices["-1799"])

    def test_editor_keeps_custom_orbit_missing_from_receiver(self):
        m = self.screen_mod
        tp = m.tpdata.load_transponders(self.config.TP_JSON)[1][0]
        tp.orb = -777
        editor = m.AbertisTpEditorScreen(FakeSession(), tp, [tp], 12, None)
        self.assertEqual(editor._cfg_orb.value, "-777")
        self.assertEqual(dict(editor._cfg_orb.choices)["-777"], "77.7W")

    def test_editor_add_and_save(self):
        tps = []
        editor = self.screen_mod.AbertisTpEditorScreen(
            FakeSession(), None, tps, 9, lambda: None)
        editor.keySave()
        self.assertEqual(len(tps), 1)
        self.assertEqual(editor.closed_with, "saved")
        self.assertTrue(Path(self.config.TP_JSON).exists())


if __name__ == "__main__":
    unittest.main()
