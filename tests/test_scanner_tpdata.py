import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PKG = REPO / "AbertisScanner"
sys.path.insert(0, str(PKG / "usr" / "lib" / "enigma2" / "python" / "Plugins" / "SystemPlugins"))
SHARE = PKG / "usr" / "share" / "abertisscanner"

from Abertis import config as cfg
from Abertis import tpdata


class TestTransponders(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.version, cls.tps = tpdata.load_transponders(
            str(SHARE / "abertis_transponders.json"))

    def test_shipped_catalog_shape(self):
        self.assertEqual(self.version, 17)
        self.assertEqual(len(self.tps), 89)
        self.assertEqual(sum(1 for tp in self.tps if tp.biss), 20)
        self.assertEqual(sum(1 for tp in self.tps if tp.orb == -300), 12)
        megogo = [tp for tp in self.tps if int(tp.freq_khz) == 12073000]
        self.assertEqual(len(megogo), 1)
        self.assertEqual(megogo[0].fec, "2/3")
        self.assertEqual(megogo[0].pids, [4096])
        self.assertEqual(megogo[0].kind, "t2mi")

    def test_eutelsat_5w_multistream_and_radio_entries(self):
        fivew = [tp for tp in self.tps if tp.orb == -50]
        self.assertEqual(len(fivew), 26)
        mis = [tp for tp in fivew if tp.kind == "mis"]
        self.assertEqual(len(mis), 24)
        expected = {
            12648000: ((1, 2), 121212),
            12732000: ((1, 4, 6), 50416),
            12535500: ((1, 4, 9), 131070),
            12564000: ((1, 3, 5, 11, 21), 131070),
            12585000: ((1, 11), 262140),
            12606000: ((4,), 131070),
            12627000: ((1, 2, 3, 5), 131070),
            12690000: ((1, 7, 8, 10), 131070),
        }
        self.assertEqual({tp.freq_khz for tp in mis}, set(expected))
        for freq, (streams, pls_code) in expected.items():
            group = [tp for tp in mis if tp.freq_khz == freq]
            self.assertEqual(tuple(sorted(tp.is_id for tp in group)), streams)
            self.assertTrue(all(
                (tp.pls_mode, tp.pls_code, tp.sys, tp.sr)
                == ("Gold", pls_code, "DVB-S2", group[0].sr) for tp in group))
            self.assertTrue(all(
                (tp.rolloff, tp.pilot) == ((3, 1) if freq == 12732000 else (1, 1))
                for tp in group))
        self.assertEqual(
            (next(tp for tp in mis if tp.freq_khz == 12690000).mod,
             next(tp for tp in mis if tp.freq_khz == 12690000).fec),
            ("8PSK", "2/3"))
        radio = next(tp for tp in fivew if tp.freq_khz == 11460800)
        self.assertEqual(
            (radio.pol, radio.sr, radio.fec, radio.sys, radio.mod, radio.kind),
            ("H", 5780000, "3/4", "DVB-S2", "QPSK", "dvb"))
        self.assertEqual((radio.rolloff, radio.pilot), (1, 0))
        rai_t2mi = next(tp for tp in fivew if tp.kind == "t2mi")
        self.assertEqual((rai_t2mi.rolloff, rai_t2mi.pilot), (1, 1))

    def test_catalog_17_updates_5w_pilot_rolloff_preserving_custom(self):
        shipped = str(SHARE / "abertis_transponders.json")
        old = []
        for tp in self.tps:
            item = tp.to_dict()
            if item["orb"] == -50:
                item["rolloff"], item["pilot"] = 0, 2
            old.append(item)
        template = next(item for item in old
                        if item["orb"] == -50 and item["freq_khz"] == 12648000)
        custom = dict(template, name="My 5W feed", is_id=77)
        old.append(custom)
        with tempfile.TemporaryDirectory() as tmp:
            live = str(Path(tmp) / "tp.json")
            Path(live).write_text(json.dumps(
                {"version": 16, "transponders": old}), encoding="utf-8")
            self.assertEqual(tpdata.merge_defaults(live, shipped), [])
            version, saved = tpdata.load_transponders(live)
            self.assertEqual((version, len(saved)), (17, 90))
            by_key = {tpdata.tp_key(tp): tp for tp in saved
                      if tp.orb == -50 and tp.is_id != 77}
            self.assertEqual(
                sorted({(tp.freq_khz, tp.rolloff, tp.pilot)
                        for tp in by_key.values()}),
                [(11460800, 1, 0), (12535500, 1, 1), (12564000, 1, 1),
                 (12585000, 1, 1), (12606000, 1, 1), (12627000, 1, 1),
                 (12648000, 1, 1), (12690000, 1, 1), (12732000, 3, 1)])
            kept = next(tp for tp in saved if tp.is_id == 77)
            self.assertEqual((kept.name, kept.rolloff, kept.pilot),
                             ("My 5W feed", 0, 2))

    def test_9e_and_16e_multistream_updates(self):
        nine = [tp for tp in self.tps if tp.orb == 90 and tp.mode == "mis"]
        self.assertEqual(len(nine), 22)
        for freq, mod, fec, pls, ids in (
                (12111000, "16APSK", "2/3", 262140, (1, 3, 4)),
                (12149000, "16APSK", "2/3", 262140, (1, 2)),
                (12226400, "16APSK", "2/3", 262140, (14, 16, 19, 20)),
                (12303100, "8PSK", "8/9", 262140, (15, 21, 22)),
                (12341000, "16APSK", "2/3", 0, (33, 35, 36)),
                (12379500, "16APSK", "2/3", 262140, (18, 24, 25)),
                (12466100, "16APSK", "2/3", 262140, (12, 13, 17, 23))):
            group = [tp for tp in nine if tp.freq_khz == freq]
            self.assertEqual(tuple(sorted(tp.is_id for tp in group)), ids)
            self.assertTrue(all((tp.mod, tp.fec, tp.pls_code)
                                == (mod, fec, pls) for tp in group))
        balkans = next(tp for tp in self.tps
                       if tp.orb == 160 and tp.freq_khz == 12537300)
        self.assertEqual(
            (balkans.is_id, balkans.pls_mode, balkans.pls_code,
             balkans.mod, balkans.sr, balkans.fec),
            (3, "Gold", 210115, "QPSK", 13917000, "3/4"))

    def test_catalog_16_adds_multistream_entries_once(self):
        shipped = str(SHARE / "abertis_transponders.json")
        old_mis = {
            (-50, 12648000, 1), (-50, 12648000, 2),
            (-50, 12732000, 1), (-50, 12732000, 4), (-50, 12732000, 6),
            (90, 12226400, 14), (90, 12303100, 15), (90, 12466100, 17),
            (260, 11180000, 16), (260, 11180000, 32), (260, 11180000, 48),
        }
        old = [tp for tp in self.tps
               if tp.mode != "mis"
               or (tp.orb, tp.freq_khz, tp.is_id) in old_mis]
        self.assertEqual(len(old), 50)
        with tempfile.TemporaryDirectory() as tmp:
            live = str(Path(tmp) / "tp.json")
            tpdata.save_transponders(live, 15, old)
            added = tpdata.merge_defaults(live, shipped)
            self.assertEqual(len(added), 39)
            self.assertTrue(all(tp.mode == "mis" for tp in added))
            version, saved = tpdata.load_transponders(live)
            self.assertEqual((version, len(saved)), (17, 89))
            self.assertEqual(tpdata.merge_defaults(live, shipped), [])

    def test_kinds_and_positions(self):
        by_freq = {tp.freq_khz: tp for tp in self.tps}
        tp30 = by_freq[11302000]
        self.assertEqual(tp30.kind, "biss")
        self.assertEqual(tp30.pos, 3300)
        self.assertEqual(tp30.orbital_str, "30.0W")
        self.assertEqual(tp30.pids, [2270, 2271, 2272, 2273, 2274])
        self.assertEqual(tp30.bouquet_title(), "***** ABERTIS | 30.0W *****")
        mis = [tp for tp in self.tps if tp.mode == "mis"][0]
        self.assertEqual(mis.kind, "mis")
        self.assertEqual(mis.is_id, 16)
        self.assertEqual(mis.pls_code, 253312)
        self.assertEqual(mis.pos, 260)

    def test_current_t2mi_carrier_parameters(self):
        cyprus = [tp for tp in self.tps if tp.orb == 390 and tp.kind == "t2mi"]
        self.assertEqual([tp.freq_khz for tp in cyprus], [11760000, 11779000])
        for tp in cyprus:
            self.assertEqual((tp.sr, tp.fec, tp.mod, tp.rolloff, tp.pilot,
                              tp.is_id, tp.pls_mode, tp.pls_code, tp.pids),
                             (16515000, "5/6", "8PSK", 1, 1, 0, "Gold", 242133, [4096]))
        vidi = next(tp for tp in self.tps if tp.orb == 160 and tp.kind == "t2mi")
        self.assertEqual((vidi.freq_khz, vidi.sr, vidi.fec, vidi.mod, vidi.rolloff,
                          vidi.pilot, vidi.pls_mode, vidi.pids),
                         (11402000, 17500000, "3/4", "8PSK", 1, 1, "Unknown", [4095]))
        self.assertIn("11402 V", vidi.name)

    def test_bouquet_filenames(self):
        self.assertEqual(cfg.bouquet_filename(-300), "userbouquet.abertis_30w.tv")
        self.assertEqual(cfg.bouquet_filename(260), "userbouquet.abertis_26e.tv")
        self.assertEqual(cfg.bouquet_filename(48), "userbouquet.abertis_4_8e.tv")
        self.assertEqual(cfg.bouquet_filename(-8), "userbouquet.abertis_0_8w.tv")

    def test_group_by_orb(self):
        groups = tpdata.group_by_orb(self.tps)
        orbs = [orb for orb, _tps in groups]
        self.assertEqual(orbs, sorted(orbs))
        self.assertIn(-300, orbs)
        self.assertEqual(dict(groups)[-300].__len__(), 12)

    def test_merge_adds_new_shipped_transponders_once(self):
        import json
        with tempfile.TemporaryDirectory() as folder:
            live = str(Path(folder) / "live.json")
            shipped = str(Path(folder) / "shipped.json")
            Path(shipped).write_text(json.dumps({
                "version": 12,
                "transponders": [
                    {"name": "new", "orb": 48, "freq_khz": 12111000,
                     "pol": "H", "sr": 30000000, "fec": "3/4",
                     "mode": "dvb", "pids": []}]}))
            Path(live).write_text(json.dumps({
                "version": 11,
                "transponders": [
                    {"name": "retired", "orb": 48, "freq_khz": 12072000,
                     "pol": "H", "sr": 30000000, "fec": "3/4", "pids": []}]}))
            added = tpdata.merge_defaults(live, shipped)
            self.assertEqual([tp.name for tp in added], ["new"])
            version, tps = tpdata.load_transponders(live)
            self.assertEqual(version, 12)
            self.assertEqual([tp.name for tp in tps], ["new"])
            self.assertEqual(tpdata.merge_defaults(live, shipped), [])

    def test_catalog_14_migrates_old_cyprus_and_vidi_entries(self):
        old_values = {
            (390, 11760000): dict(
                name="My custom Cyprus TP",
                freq_khz=11761000, sr=16514000, rolloff=0, pilot=2),
            (390, 11779000): dict(
                name="39.0E 11778 H - Cyprus DTT Mux 2 (MIS PLS Gold)",
                freq_khz=11778000, sr=16514000, rolloff=0, pilot=2),
            (160, 11402000): dict(
                name="16.0E 11401 V - VIDI TV / Dasto T2-MI MIS",
                freq_khz=11401000, sr=17500000, rolloff=0, pilot=2),
        }
        live_tps = []
        for tp in self.tps:
            item = tp.to_dict()
            old = old_values.get((item["orb"], item["freq_khz"]))
            if old:
                item.update(old)
            live_tps.append(item)
        custom = dict(live_tps[0], name="My manual TP", orb=160,
                      freq_khz=11500000, pol="H")
        live_tps.append(custom)
        with tempfile.TemporaryDirectory() as tmp:
            live = str(Path(tmp) / "tp.json")
            Path(live).write_text(json.dumps({"version": 13, "transponders": live_tps}))
            added = tpdata.merge_defaults(live, str(SHARE / "abertis_transponders.json"))
            self.assertEqual(added, [])
            version, saved = tpdata.load_transponders(live)
            self.assertEqual((version, len(saved)), (17, 90))
            cyprus = [tp for tp in saved if tp.orb == 390 and tp.kind == "t2mi"]
            self.assertEqual([tp.freq_khz for tp in cyprus], [11760000, 11779000])
            self.assertEqual(cyprus[0].name, "My custom Cyprus TP")
            self.assertEqual([(tp.rolloff, tp.pilot, tp.sr) for tp in cyprus],
                             [(1, 1, 16515000), (1, 1, 16515000)])
            vidi = next(tp for tp in saved if tp.orb == 160 and tp.freq_khz == 11402000)
            self.assertEqual((vidi.name, vidi.rolloff, vidi.pilot),
                             ("16.0E 11402 V - VIDI TV T2-MI (PLP 0)", 1, 1))
            self.assertEqual(saved[-1].to_dict(), custom)
            self.assertEqual(tpdata.merge_defaults(
                live, str(SHARE / "abertis_transponders.json")), [])

    def test_italian_mis_upgrade_keeps_ukrainian_streams_and_manual_entry(self):
        shipped = str(SHARE / "abertis_transponders.json")
        old = [tp for tp in self.tps if not (tp.orb == 90 and tp.kind == "mis")]
        custom = tpdata.Transponder.from_dict(dict(
            name="My Italy", orb=90, freq_khz=12226000, pol="V", sr=31400000,
            mode="mis", is_id=14, pls_mode="Gold", pls_code=262140, fec="2/3"))
        with tempfile.TemporaryDirectory() as tmp:
            live = str(Path(tmp) / "tp.json")
            tpdata.save_transponders(live, 12, old + [custom])
            added = tpdata.merge_defaults(live, shipped)
            self.assertEqual(len(added), 21)
            self.assertEqual([tp.is_id for tp in added[:2]], [15, 17])
            version, saved = tpdata.load_transponders(live)
            self.assertEqual((version, len(saved)), (17, 89))
            self.assertEqual([tp.to_dict() for tp in saved[:len(old) + 1]],
                             [tp.to_dict() for tp in old + [custom]])
            self.assertEqual(tpdata.merge_defaults(live, shipped), [])

    def test_megogo_upgrade_preserves_custom_settings_and_order(self):
        shipped = str(SHARE / "abertis_transponders.json")
        old = next(t.to_dict() for t in self.tps if t.freq_khz == 12073000)
        old.update(rolloff=0, pilot=2, name="My RRT", custom=True)
        with tempfile.TemporaryDirectory() as tmp:
            live = str(Path(tmp) / "tp.json")
            entries = [old, dict(old, orb=160), dict(old, t2mi_pid=4097, pids=[4097]),
                       dict(old, rolloff=3, pilot=0)]
            Path(live).write_text(json.dumps({"version": 11, "transponders": entries}))
            tpdata.merge_defaults(live, shipped)
            version, tps = tpdata.load_transponders(live)
            self.assertEqual(version, self.version)
            self.assertEqual([t.to_dict() for t in tps if t.freq_khz == 12073000],
                             [dict(old, rolloff=1, pilot=1)] + entries[1:])
            self.assertEqual(tpdata.merge_defaults(live, shipped), [])

    def test_roundtrip_preserves_optional_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "tp.json")
            tpdata.save_transponders(path, self.version, self.tps)
            version2, tps2 = tpdata.load_transponders(path)
            self.assertEqual(version2, self.version)
            self.assertEqual(len(tps2), len(self.tps))
            biss_tp = [tp for tp in tps2 if tp.freq_khz == 11222000][0]
            self.assertNotIn("sys", biss_tp.to_dict())
            mis = [tp for tp in tps2 if tp.mode == "mis"][0]
            self.assertEqual(mis.to_dict()["pls_code"], 253312)
            self.assertEqual(mis.to_dict()["is_id"], 16)


class TestPnrConf(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = tpdata.PnrIndex.load(str(SHARE / "abertis_pnr.conf"))

    def test_parse_count_and_carrier_map(self):
        self.assertGreaterEqual(len(self.index.mappings), 170)
        self.assertEqual(self.index.carrier_data_pid(0x0CC6), 2270)
        self.assertEqual(self.index.carrier_data_pid(0x0BD1), 2025)

    def test_inner_lookup(self):
        mapping = self.index.mapping(0x0CE42C26, 0xEA76, 1, 383)
        self.assertIsNotNone(mapping)
        self.assertEqual(mapping.inner_pnr, 383)
        self.assertEqual(mapping.biss_sid, 0x0CC6)
        self.assertEqual(mapping.data_pid, 2270)

    def test_paren_comment_data_pid(self):
        mapping = self.index.mapping(0x0CE4B157, 0xEA62, 0, 0x01A7)
        self.assertIsNotNone(mapping)
        self.assertEqual(mapping.data_pid, 8002)


class TestFallbackFeeds(unittest.TestCase):
    def test_fallback_table(self):
        fallback = tpdata.load_fallback_feeds(str(SHARE / "fallback_feeds.json"))
        self.assertEqual(len(fallback), 58)
        self.assertEqual(fallback[2270]["key"], "19103C655FDC9CD7")
        self.assertEqual(fallback[2270]["pmt_pid"], 7270)
        self.assertEqual(fallback[2270]["sid"], 3270)


if __name__ == "__main__":
    unittest.main()
