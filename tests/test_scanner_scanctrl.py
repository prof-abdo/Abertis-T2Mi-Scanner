import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PKG = REPO / "AbertisScanner"
sys.path.insert(0, str(PKG / "usr" / "lib" / "enigma2" / "python" / "Plugins" / "SystemPlugins"))
SHARE = PKG / "usr" / "share" / "abertisscanner"

from Abertis import scanctrl, tpdata


class FakeParm(object):
    System_DVB_S = 0
    System_DVB_S2 = 1
    Modulation_QPSK = 0
    Modulation_8PSK = 2
    Modulation_16APSK = 4
    FEC_8_9 = 6
    Polarisation_Horizontal = 0
    Polarisation_Vertical = 1
    Inversion_Unknown = 2
    FEC_Auto = 0
    FEC_3_4 = 5
    FEC_5_6 = 7
    FEC_2_3 = 4
    RollOff_auto = 3
    RollOff_alpha_0_20 = 2
    RollOff_alpha_0_25 = 1
    RollOff_alpha_0_35 = 0
    Pilot_Off = 0
    Pilot_On = 1
    Pilot_Unknown = 2
    PLS_Gold = 1
    PLS_Root = 0
    PLS_Combo = 2
    PLS_Default_Gold_Code = 262143
    No_Stream_Id_Filter = -1
    No_T2MI_PLP_Id = -1
    T2MI_Default_Pid = 4096


class FakeSignal(object):
    def __init__(self):
        self.items = []

    def get(self):
        return self.items


class FakeScan(object):
    def __init__(self):
        self.newService = FakeSignal()
        self.statusChanged = FakeSignal()
        self.parm = None
        self.started = None
        self.cleared = False
        self._done = False

    def addInitial(self, parm):
        self.parm = parm

    def start(self, feid, flags, networkid):
        self.started = (feid, flags, networkid)
        self._done = True
        for callback in list(self.newService.get()):
            callback()
        for callback in list(self.statusChanged.get()):
            callback()
        return 0

    def getLastServiceName(self):
        return "11302H SID 0xcc6"

    def getLastServiceRef(self):
        return "1:0:C:CC6:EA76:1:CE40000:0:0:0:"

    def isDone(self):
        return self._done

    def getError(self):
        return 0

    def getProgress(self):
        return 100

    def clear(self):
        self.cleared = True


class FlakyStartScan(FakeScan):
    def __init__(self):
        FakeScan.__init__(self)
        self.start_calls = 0

    def start(self, feid, flags, networkid):
        self.start_calls += 1
        if self.start_calls == 1:
            return -1
        return FakeScan.start(self, feid, flags, networkid)


class FakeFrontend(object):
    def __init__(self):
        self.locked = False
        self.snr = 0

    def getFrontendStatus(self, out):
        out.clear()
        out["tuner_locked"] = self.locked
        out["tuner_signal_quality"] = self.snr


class FakeRawChannel(object):
    def __init__(self, frontend):
        self._frontend = frontend

    def getFrontend(self):
        return self._frontend


class FakeTunerObj(object):
    def __init__(self, frontend):
        self.frontend = frontend
        self.tuned = []

    def tune(self, transponder):
        self.tuned.append(transponder)
        if transponder[0] == 11302:
            self.frontend.locked = True
            self.frontend.snr = 40000
        else:
            self.frontend.locked = False
            self.frontend.snr = 0


class FakeNav(object):
    def __init__(self):
        self.stopped = 0

    def stopService(self):
        self.stopped += 1


class FakeSession(object):
    def __init__(self):
        self.nav = FakeNav()


class TestParmBuilding(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _version, tps = tpdata.load_transponders(
            str(SHARE / "abertis_transponders.json"))
        cls.tps = tps

    def _tp(self, freq, is_id=None):
        for tp in self.tps:
            if tp.freq_khz == freq and (is_id is None or tp.is_id == is_id):
                return tp
        raise AssertionError("tp not found")

    def test_italian_mis_tuner_parameters(self):
        streams = [t for t in self.tps if t.orb == 90 and t.kind == "mis"
                   and (t.is_id, t.freq_khz) in (
                       (14, 12226400), (15, 12303100), (17, 12466100))]
        self.assertEqual([t.is_id for t in streams], [14, 15, 17])
        for tp, freq, sr, fec, mod in zip(streams, [12226.4, 12303.1, 12466.1],
                [31400, 31400, 41950], [4, 6, 4], [4, 2, 4]):
            params = scanctrl.sat_transponder_tuple(tp, FakeParm)
            self.assertEqual(params[:4], (freq, sr, FakeParm.Polarisation_Vertical, fec))
            self.assertEqual(params[5:8], (90, FakeParm.System_DVB_S2, mod))
            self.assertEqual(params[10:14], (tp.is_id, FakeParm.PLS_Gold, 262140, -1))

    def test_megogo_tuner_parameters(self):
        tp = next(t for t in self.tps if t.orb == 48 and t.freq_khz == 12073000)
        params = scanctrl.sat_transponder_tuple(tp, FakeParm)
        self.assertEqual(params[:4], (12073, 30000, FakeParm.Polarisation_Horizontal, FakeParm.FEC_2_3))
        self.assertEqual(params[5:11], (48, FakeParm.System_DVB_S2, FakeParm.Modulation_8PSK,
                                        FakeParm.RollOff_alpha_0_20, FakeParm.Pilot_On, -1))
        self.assertEqual(params[13:], (0, 4096))

    def test_cyprus_and_vidi_tuner_parameters(self):
        cyprus = [t for t in self.tps if t.orb == 390 and t.kind == "t2mi"]
        for tp, freq in zip(cyprus, [11760.0, 11779.0]):
            params = scanctrl.sat_transponder_tuple(tp, FakeParm)
            self.assertEqual(params[:4], (freq, 16515, FakeParm.Polarisation_Horizontal,
                                          FakeParm.FEC_5_6))
            self.assertEqual(params[5:11], (390, FakeParm.System_DVB_S2,
                                            FakeParm.Modulation_8PSK,
                                            FakeParm.RollOff_alpha_0_20,
                                            FakeParm.Pilot_On, 0))
            self.assertEqual(params[11:15], (FakeParm.PLS_Gold, 242133, -1, 4096))
        vidi = next(t for t in self.tps if t.orb == 160 and t.kind == "t2mi")
        params = scanctrl.sat_transponder_tuple(vidi, FakeParm)
        self.assertEqual(params[:4], (11402.0, 17500, FakeParm.Polarisation_Vertical,
                                      FakeParm.FEC_3_4))
        self.assertEqual(params[5:11], (160, FakeParm.System_DVB_S2,
                                        FakeParm.Modulation_8PSK,
                                        FakeParm.RollOff_alpha_0_20,
                                        FakeParm.Pilot_On, 0))
        self.assertEqual(params[14], 4095)

    def test_biss_parm(self):
        parm = scanctrl.build_sat_transponder(
            self._tp(11302000), parm_cls=FakeParm)
        self.assertEqual(parm.frequency, 11302000)
        self.assertEqual(parm.symbol_rate, 30000000)
        self.assertEqual(parm.polarisation, FakeParm.Polarisation_Horizontal)
        self.assertEqual(parm.fec, FakeParm.FEC_3_4)
        self.assertEqual(parm.orbital_position, 3300)
        self.assertEqual(parm.system, FakeParm.System_DVB_S2)
        self.assertEqual(parm.is_id, FakeParm.No_Stream_Id_Filter)
        self.assertEqual(parm.t2mi_pid, FakeParm.T2MI_Default_Pid)

    def test_mis_parm(self):
        parm = scanctrl.build_sat_transponder(
            self._tp(11180000, is_id=16), parm_cls=FakeParm)
        self.assertEqual(parm.orbital_position, 260)
        self.assertEqual(parm.is_id, 16)
        self.assertEqual(parm.pls_code, 253312)
        self.assertEqual(parm.pls_mode, FakeParm.PLS_Gold)

    def test_t2mi_parm_pid(self):
        parm = scanctrl.build_sat_transponder(
            self._tp(12149000, is_id=90), parm_cls=FakeParm)
        self.assertEqual(parm.t2mi_pid, 4196)
        self.assertEqual(parm.is_id, 90)

    def test_t2mi_plp_override(self):
        tp = self._tp(12583140)
        tp.t2mi_plp_id = 2
        tp.t2mi_pid = 8008
        parm = scanctrl.build_sat_transponder(tp, parm_cls=FakeParm)
        self.assertEqual(parm.t2mi_plp_id, 2)
        self.assertEqual(parm.t2mi_pid, 8008)

    def test_openpli_tuner_gets_integer_parms_via_tune_sat_obj(self):
        class OpenPliTuner(object):
            def __init__(self):
                self.parm = None

            def tuneSatObj(self, parm):
                self.parm = parm

            def tune(self, transponder):
                raise AssertionError("float tuple must be avoided here")

        tp = self._tp(12073000)
        tuner = OpenPliTuner()
        scanctrl.tune_tuner(tuner, tp, parm_cls=FakeParm)
        self.assertIsInstance(tuner.parm, FakeParm)
        self.assertEqual(tuner.parm.frequency, 12073000)
        self.assertEqual(tuner.parm.symbol_rate, 30000000)
        self.assertIsInstance(tuner.parm.frequency, int)

    def test_scan_done_log_reports_frontend_lock_and_signal(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        class StatusScan(FakeScan):
            def __init__(self):
                FakeScan.__init__(self)
                self.frontend = FakeFrontend()
                self.frontend.locked = True
                self.frontend.snr = 40000

            def getFrontend(self):
                return self.frontend

        tp = self._tp(12073000)
        controller = scanctrl.ScanController(
            FakeSession(), scan_factory=StatusScan,
            parm_builder=lambda t: scanctrl.build_sat_transponder(
                t, parm_cls=FakeParm),
            feid_finder=lambda pos: 0)
        with patch.dict(sys.modules, {
                "enigma": SimpleNamespace(
                    eComponentScan=SimpleNamespace(
                        scanDontRemoveUnscanned=16))}), \
                patch.object(scanctrl, "_log") as log:
            self.assertEqual(controller.start_tp(tp), 0)
        messages = [call.args[0] for call in log.call_args_list]
        done = next(msg for msg in messages
                    if msg.startswith("scanctrl: done "))
        self.assertIn("lock=True", done)
        self.assertIn("quality=40000", done)

    def test_outer_scan_disables_hardware_t2mi_plp(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        tp = self._tp(12073000)
        parm = scanctrl.build_sat_transponder(
            tp, parm_cls=FakeParm, use_t2mi=False)
        self.assertEqual(parm.t2mi_plp_id, FakeParm.No_T2MI_PLP_Id)
        self.assertEqual(parm.t2mi_pid, FakeParm.T2MI_Default_Pid)
        fake_scan = FakeScan()
        controller = scanctrl.ScanController(
            FakeSession(), scan_factory=lambda: fake_scan,
            feid_finder=lambda pos: 0)
        with patch.dict(sys.modules, {
                "enigma": SimpleNamespace(
                    eDVBFrontendParametersSatellite=FakeParm)}):
            self.assertEqual(controller.start_tp(tp), 0)
        self.assertEqual(fake_scan.parm.t2mi_plp_id,
                         FakeParm.No_T2MI_PLP_Id)
        self.assertEqual(fake_scan.parm.t2mi_pid,
                         FakeParm.T2MI_Default_Pid)


class TestTunerSelection(unittest.TestCase):
    def _with_manager(self, manager):
        from types import SimpleNamespace
        from unittest.mock import patch
        return patch.dict(sys.modules, {
            "Components.NimManager": SimpleNamespace(nimmanager=manager)})

    def test_find_feid_uses_nim_configured_for_satellite(self):
        class Manager(object):
            def getNimListForSat(self, pos):
                return {3300: [1], 260: [0]}.get(pos, [])
            def getNimListOfType(self, kind):
                return [0, 1]
            def getSatListForNim(self, slot):
                return [(260, "Badr"), (192, "Astra 19E"), (130, "Hotbird"),
                        (3530, "Nilesat")] if slot == 0 else [(3300, "Hispasat")]

        with self._with_manager(Manager()):
            self.assertEqual(scanctrl.find_feid(3300), 1)
            self.assertEqual(scanctrl.find_feid(260), 0)

    def test_find_feid_falls_back_to_configured_satellite_list(self):
        class Manager(object):
            def getNimListOfType(self, kind):
                return [0, 1]
            def getSatListForNim(self, slot):
                return ([(260, "Badr"), (3530, "Nilesat")] if slot == 0
                        else [(3300, "Hispasat")])

        with self._with_manager(Manager()):
            self.assertEqual(scanctrl.find_feid(3300), 1)
            self.assertEqual(scanctrl.find_feid(3530), 0)
            self.assertEqual(scanctrl.find_feid(999), 0)

    def test_find_feid_without_matching_tuner_falls_back_safely(self):
        class Manager(object):
            def getNimListOfType(self, kind):
                return [2, 3]
            def getSatListForNim(self, slot):
                return [(260, "Badr")]

        with self._with_manager(Manager()):
            self.assertEqual(scanctrl.find_feid(3300), 2)

        from unittest.mock import patch
        with patch.dict(sys.modules, {"Components.NimManager": None}):
            self.assertEqual(scanctrl.find_feid(3300), 0)


class TestController(unittest.TestCase):
    def test_live_scan_collects_services(self):
        _version, tps = tpdata.load_transponders(
            str(SHARE / "abertis_transponders.json"))
        tp = [t for t in tps if t.freq_khz == 11302000][0]
        session = FakeSession()
        fake_scan = FakeScan()
        controller = scanctrl.ScanController(
            session,
            scan_factory=lambda: fake_scan,
            parm_builder=lambda t: scanctrl.build_sat_transponder(
                t, parm_cls=FakeParm),
            feid_finder=lambda pos: 3)
        result = controller.start_tp(tp)
        self.assertEqual(result, 0)
        self.assertTrue(controller.done)
        self.assertIsNone(controller.error)
        self.assertEqual(controller.services,
                         [("11302H SID 0xcc6",
                           "1:0:C:CC6:EA76:1:CE40000:0:0:0:")])
        self.assertEqual(fake_scan.started[0], 3)
        self.assertEqual(session.nav.stopped, 1)
        self.assertTrue(fake_scan.cleared)
        # The C++ scan object must be dropped so the frontend is released
        # before the astra extraction tries to tune (live debug log showed
        # "can't allocate frontend!" while the scan object was alive).
        self.assertIsNone(controller.scan)

    def test_busy_frontend_released_before_next_attempt(self):
        _version, tps = tpdata.load_transponders(
            str(SHARE / "abertis_transponders.json"))
        tp = [t for t in tps if t.freq_khz == 11302000][0]
        flaky = FlakyStartScan()
        controller = scanctrl.ScanController(
            FakeSession(),
            scan_factory=lambda: flaky,
            parm_builder=lambda t: scanctrl.build_sat_transponder(
                t, parm_cls=FakeParm),
            feid_finder=lambda pos: 0)
        result = controller.start_tp(tp)
        self.assertNotEqual(result, 0)
        self.assertIsNone(controller.scan)
        self.assertEqual(flaky.start_calls, 1)
        self.assertEqual(controller.start_tp(tp), 0)
        self.assertEqual(flaky.start_calls, 2)
        self.assertTrue(controller.done)
        self.assertEqual(len(controller.services), 1)

    def test_sat_transponder_tuple(self):
        _version, tps = tpdata.load_transponders(
            str(SHARE / "abertis_transponders.json"))
        tp = [t for t in tps if t.freq_khz == 11302000][0]
        tup = scanctrl.sat_transponder_tuple(tp, parm_cls=FakeParm)
        self.assertEqual(tup[0], 11302)
        self.assertEqual(tup[1], 30000)
        self.assertEqual(tup[5], 3300)

    def test_signal_tester_locks_and_timeouts(self):
        _version, tps = tpdata.load_transponders(
            str(SHARE / "abertis_transponders.json"))
        tp_lock = [t for t in tps if t.freq_khz == 11302000][0]
        tp_fail = [t for t in tps if t.freq_khz == 11222000][0]
        frontend = FakeFrontend()
        holder = {}

        def make_tuner(fe):
            tuner = FakeTunerObj(fe)
            holder["t"] = tuner
            return tuner

        clock = [1000.0]
        tester = scanctrl.SignalTester(
            FakeSession(), tuner_factory=make_tuner,
            channel_factory=lambda feid: FakeRawChannel(frontend),
            feid_finder=lambda pos: 0, time_func=lambda: clock[0],
            parm_cls=FakeParm)
        self.assertTrue(tester.start([tp_lock, tp_fail]))
        clock[0] += 1.0
        tester.poll()
        self.assertEqual(tester.results[tpdata.tp_key(tp_lock)], (True, 61))
        tester.poll()
        self.assertNotIn(tpdata.tp_key(tp_fail), tester.results)
        clock[0] += 4.5
        tester.poll()
        self.assertTrue(tester.done)
        self.assertEqual(tester.results[tpdata.tp_key(tp_fail)], (False, 0))
        self.assertEqual(len(holder["t"].tuned), 2)

    def test_signal_tester_counts_tune_failures(self):
        class RaisingTuner(object):
            def tune(self, transponder):
                raise RuntimeError("boom")

        _version, tps = tpdata.load_transponders(
            str(SHARE / "abertis_transponders.json"))
        tp = [t for t in tps if t.freq_khz == 11302000][0]
        tester = scanctrl.SignalTester(
            FakeSession(), tuner_factory=lambda fe: RaisingTuner(),
            channel_factory=lambda feid: FakeRawChannel(FakeFrontend()),
            feid_finder=lambda pos: 0, parm_cls=FakeParm,
            time_func=lambda: 0.0)
        self.assertTrue(tester.start([tp]))
        self.assertTrue(tester.done)
        self.assertEqual(tester.tune_failures, 1)
        self.assertEqual(tester.results[tpdata.tp_key(tp)], (False, 0))


if __name__ == "__main__":
    unittest.main()
