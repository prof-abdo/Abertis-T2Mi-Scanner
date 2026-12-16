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
        self.assertEqual(self.version, 13)
        self.assertEqual(len(self.tps), 44)
        self.assertEqual(sum(1 for tp in self.tps if tp.biss), 20)
        self.assertEqual(sum(1 for tp in self.tps if tp.orb == -300), 12)
        megogo = [tp for tp in self.tps if int(tp.freq_khz) == 12073000]
        self.assertEqual(len(megogo), 1)
        self.assertEqual(megogo[0].fec, "2/3")
        self.assertEqual(megogo[0].pids, [4096])
        self.assertEqual(megogo[0].kind, "t2mi")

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
            self.assertEqual([tp.is_id for tp in added], [15, 17])
            version, saved = tpdata.load_transponders(live)
            self.assertEqual((version, len(saved)), (13, 44))
            self.assertEqual([tp.to_dict() for tp in saved[:-2]],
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
