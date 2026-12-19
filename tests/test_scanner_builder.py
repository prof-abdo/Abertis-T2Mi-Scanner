import io
import os
import re
import struct
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PKG = REPO / "AbertisScanner"
sys.path.insert(0, str(PKG / "usr" / "lib" / "enigma2" / "python" / "Plugins" / "SystemPlugins"))
SHARE = PKG / "usr" / "share" / "abertisscanner"

from Abertis import builder, parser, tpdata


class FakeAstra(object):
    def __init__(self):
        self.started = False
        self.confs = []

    def write_conf(self, path, feeds, port=9997, manifest_path=None,
                   biss=None):
        self.confs.append([(f.pid, biss) for f in feeds])
        with open(path, "w") as f:
            f.write("conf\n")

    def start(self, bin_path, conf_path, pidfile, log):
        self.started = True
        return 0

    def stop(self, pidfile, conf_path=None):
        pass

    def wait_ready(self, port, timeout=6.0):
        return True


def _pid_from_url(url):
    match = re.search(r"/pid(\d+)", url)
    if not match:
        raise ValueError("no PID in URL: %s" % url)
    return int(match.group(1))


class FakeParser(object):
    def __init__(self):
        parser_mod = parser

    def parse_url(self, url, timeout=None, deadline=None, max_bytes=None):
        pid = _pid_from_url(url)
        return [parser.Service(
            sid=380 + pid % 10, tsid=0x41B, onid=0x22D4, namespace=0,
            service_type=1, name="tdp HD", provider="RTVE",
            vpid=4001, apid=4002, pmt_pid=4000)]


class FlakyParser(FakeParser):
    """Fails the first two parses per pid (clear + raw), then succeeds."""

    def __init__(self):
        self.calls = {}

    def parse_url(self, url, timeout=None, deadline=None, max_bytes=None):
        pid = _pid_from_url(url)
        self.calls[pid] = self.calls.get(pid, 0) + 1
        if self.calls[pid] <= 2:
            return []
        return FakeParser.parse_url(self, url, timeout=timeout,
                                     deadline=deadline, max_bytes=max_bytes)


class FakeKeys(object):
    def active_oscam(self):
        return None


class FakeE2(object):
    def __init__(self):
        self.reloaded = False

    def reload_services(self):
        self.reloaded = True
        return True


LAMEDB_TEMPLATE = (
    "eDVB services /1/\n"
    "transponders\n"
    "00ce4000:ea76:0001\n"
    "\tt 11302000:0:5:5:3:2:4:4:2:0:0:0\n"
    "/\n"
    "services\n"
    "0cc6:00ce4000:ea76:0001:12:0:0\n"
    "11302H SID 0xcc6\n"
    "p:,f:0\n"
    "end\n"
)


class TestExtractTp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.lamedb = os.path.join(self.dir, "lamedb")
        with open(self.lamedb, "w", encoding="utf-8") as f:
            f.write(LAMEDB_TEMPLATE)
        self.manifest = os.path.join(self.dir, "manifest.json")
        self.conf = os.path.join(self.dir, "astra.conf")
        _version, tps = tpdata.load_transponders(
            str(SHARE / "abertis_transponders.json"))
        self.tp_list = tps
        self.tps = {tp.freq_khz: tp for tp in tps}
        self.pnr = tpdata.PnrIndex.load(str(SHARE / "abertis_pnr.conf"))
        self.fallback = tpdata.load_fallback_feeds(
            str(SHARE / "fallback_feeds.json"))
        self.astra = FakeAstra()
        self.e2 = FakeE2()

    def tearDown(self):
        self.tmp.cleanup()

    def _kwargs(self):
        return {
            "lamedb": self.lamedb, "manifest": self.manifest,
            "conf": self.conf, "settle": 0, "astra": self.astra,
            "parser": FakeParser(), "keys": FakeKeys(), "e2": self.e2,
        }

    def test_biss_extraction_with_scanned_namespace(self):
        tp = self.tps[11302000]
        scanned = [
            ("11302H SID 0xcc6", "1:0:C:CC6:EA76:1:CE40000:0:0:0:"),
            ("RNE 1", "1:0:1:64:EA76:1:CE40000:0:0:0:"),
        ]
        result = builder.extract_tp(tp, scanned, self.pnr, self.fallback, {},
                                    **self._kwargs())
        self.assertEqual(result.feeds_ok, [2270])
        self.assertEqual(result.feeds_failed, [])
        self.assertEqual(len(result.services), 1)
        service, feed = result.services[0]
        self.assertEqual(service.name, "tdp HD")
        self.assertEqual(feed.key, "19103C655FDC9CD7")
        self.assertEqual(feed.pmt_pid, 7270)
        self.assertEqual(result.native,
                         [("RNE 1", "1:0:1:64:EA76:1:CE40000:0:0:0:")])
        with open(self.lamedb, "rb") as f:
            data = f.read().lower()
        self.assertIn(b"abertis pid 2270", data)
        self.assertIn(b"00ce4000", data)
        self.assertIn(b"c:1508de", data.replace(b" ", b""))

    def test_unreachable_plp_cannot_publish_catalogue_entries(self):
        class EmptyParser(object):
            def parse_url(self, url, timeout=None, deadline=None,
                          max_bytes=None):
                return []

        feed = tpdata.Feed(
            pid=8008, sid=0x03F0, tsid=0xEA68, onid=0,
            namespace=0x0CE4B128, data_pid=8008, pmt_pid=5008,
            key="FE6566C9EB28697C", t2mi=True, plp=0, pnr=0,
            t2mi_pid=4096)
        old_settle = builder.T2MI_SETTLE
        builder.T2MI_SETTLE = 0
        try:
            result = builder.extract_feeds(
                [feed], lamedb=self.lamedb, manifest=self.manifest,
                conf=self.conf, settle=0, astra=FakeAstra(),
                parser=EmptyParser(), keys=FakeKeys(), e2=FakeE2(),
                pnr=self.pnr)
        finally:
            builder.T2MI_SETTLE = old_settle
        self.assertEqual(result.feeds_failed, [8008])
        self.assertEqual(result.feeds_ok, [])
        self.assertEqual(result.services, [])

    def test_partial_scan_preserves_and_replaces_direct_t2mi_route(self):
        from Abertis import astracore
        from dataclasses import replace
        direct = tpdata.Feed(4096, 800, 4219, 85, 0x302F29, 4096,
                             t2mi=True, plp=0, direct_t2mi=True)
        other = tpdata.Feed(2520, 3520, 60025, 1, 0xce40000, 2520)
        astracore.write_conf(self.conf, [direct])
        astracore.write_conf(self.conf, [other])
        self.assertIn(direct.ref, Path(self.conf).read_text())
        astracore.write_conf(self.conf, [replace(direct, namespace=0x300000)])
        text = Path(self.conf).read_text()
        self.assertNotIn(direct.ref, text)
        self.assertEqual(text.count("/pid4096plp0\""), 1)
        self.assertIn(other.ref, text)

    def test_partial_scan_keeps_other_routes_and_replaces_old_service(self):
        from Abertis import astracore, bouquet
        from dataclasses import replace
        feed = tpdata.Feed(2520, 3520, 60025, 1, 0xce40000, 2520)
        other = replace(feed, pid=301, sid=1301, data_pid=301)
        astracore.write_conf(self.conf, [feed, other])
        astracore.write_conf(self.conf, [replace(feed, namespace=123)])
        text = Path(self.conf).read_text()
        self.assertIn('/pid301"', text)
        self.assertEqual(text.count('/pid2520"'), 1)
        svc = parser.Service(389, 1051, 8916, 0, 1, "Clan HD", "", 2501, 2502, 2500)
        old = [("Clan HD", bouquet.service_ref(replace(svc, sid=509), replace(feed, pid=2035))),
               ("Old", bouquet.service_ref(replace(svc, sid=508), feed)),
               ("Other", bouquet.service_ref(replace(svc, sid=507), other))]
        kept = bouquet.retained_entries(old, {2520}, self.conf)
        self.assertEqual(kept, [old[-1]])

    def test_same_channel_on_multiple_live_muxes_is_listed_once(self):
        from Abertis import bouquet
        from dataclasses import replace
        feed = tpdata.Feed(2520, 3520, 60025, 1, 0xce40000, 2520)
        svc = parser.Service(389, 1051, 8916, 0, 1, "Clan HD", "", 2501, 2502, 2500)
        path = os.path.join(self.dir, "clan.tv")
        bouquet.build_mixed_bouquet([(svc, feed), (replace(svc, sid=509, tsid=1109),
                                     replace(feed, pid=2035))], [], path, "Test")
        self.assertEqual(Path(path).read_text().count("#DESCRIPTION Clan HD"), 1)

    def test_extract_retries_parse_once(self):
        feed = tpdata.Feed(
            pid=2270, sid=0x0CC6, tsid=0xEA76, onid=1,
            namespace=0x0CE40000, data_pid=2270, pmt_pid=7270,
            key="19103C655FDC9CD7")
        result = builder.extract_feeds(
            [feed], lamedb=self.lamedb, manifest=self.manifest,
            conf=self.conf, settle=0, astra=FakeAstra(),
            parser=FlakyParser(), keys=FakeKeys(), e2=FakeE2())
        self.assertEqual(result.feeds_ok, [2270])
        self.assertEqual(len(result.services), 1)

    def test_rrt_mixed_mux_keeps_tv_and_decapsulates_only_pid_4096(self):
        tp = self.tps[12073000]
        native = [("Outer TV", "1:0:19:196E:107B:55:302F29:0:0:0:")]
        scanned = native + [("Service 801", "1:0:C:321:107B:55:302F29:0:0:0:"),
                            ("MX", "1:0:C:320:107B:55:302F29:0:0:0:")]
        result = builder.extract_tp(tp, scanned, self.pnr, self.fallback, {},
                                    **self._kwargs())
        self.assertEqual(result.native, native)
        self.assertEqual([(f.sid, f.pid, f.plp) for _, f in result.services],
                         [(800, 4096, 0)])
        conf = Path(self.conf).read_text()
        self.assertIn('input = "http://localhost:8001/1:0:1:320:107B:55:302F29:0:0:0:"', conf)
        self.assertIn("pid = 4096", conf)
        self.assertNotIn('format = "pipe"', conf)

    def test_rrt_reads_matching_softcam_key_for_direct_input(self):
        from unittest.mock import patch
        from Abertis import keys, astracore
        Path(self.dir, "SoftCam.Key").write_text(
            "F 03201000 00 010203060405060F\nF 03201001 00 AAAAAAAAAAAAAAAA\n")
        with patch.object(keys, "active_oscam", return_value=None), \
                patch.object(keys, "SOFTCAM_DIRS", ()):
            cw = keys.read_softcam_keys(self.dir)
        feeds, _ = builder.build_feeds_for_tp(
            self.tps[12073000], [("MX", "1:0:C:320:107B:55:302F29:0:0:0:")],
            self.pnr, self.fallback, cw)
        self.assertIn("#biss=010203060405060F", astracore.build_conf(feeds))

    def test_rrt_other_carrier_is_not_relabelled_as_pid_4096(self):
        feeds, _ = builder.build_feeds_for_tp(
            self.tps[12073000], [("Data", "1:0:C:321:107B:55:302F29:0:0:0:")],
            self.pnr, self.fallback, {})
        self.assertEqual(feeds, [])

    def test_t2mi_native_inner_passthrough(self):
        tp = [t for t in self.tp_list
              if t.freq_khz == 12149000 and t.is_id == 90][0]
        self.assertEqual(tp.kind, "t2mi")
        scanned = [
            ("outer data", "1:0:C:1000:5A:110:5A0000:0:0:0:"),
            ("Canale 5", "1:0:1:1:5A:110:5A0000:0:0:0:"),
        ]
        result = builder.extract_tp(tp, scanned, self.pnr, self.fallback, {},
                                    **self._kwargs())
        self.assertEqual(result.native, [("Canale 5", scanned[1][1])])
        self.assertEqual(result.services, [])
        self.assertFalse(self.astra.started)

    def test_mis_native_passthrough(self):
        tp = [t for t in self.tp_list if t.mode == "mis"][0]
        scanned = [("Al Aoula", "1:0:1:1:1:1:104ABAC:0:0:0:"),
                   ("2M NATIONAL HD", "1:0:1:2:1:1:104ABAC:0:0:0:")]
        result = builder.extract_tp(tp, scanned, self.pnr, self.fallback, {},
                                    **self._kwargs())
        self.assertEqual(result.native, scanned)
        self.assertFalse(self.astra.started)

    def test_fast_carriers_require_exact_mux_and_every_configured_pid(self):
        from dataclasses import replace
        tp = self.tps[12548500]
        header = ("eDVB services /4/\ntransponders\n0ce4b104:ea67:0000\n"
                  "\ts 12548500:29600000:1:3:-300:2:0:1:2:3:2\n/\nservices\n")
        blocks = ["%04x:0ce4b104:ea67:0000:12:0:0\nCarrier\np:DVB\n" % sid
                  for sid in (1701, 1702, 1703)]
        def candidates(target, rows):
            Path(self.lamedb).write_text(header + "".join(rows) + "end\n")
            return builder.cached_carriers(target, self.lamedb, self.pnr, self.fallback)
        self.assertFalse(candidates(tp, blocks[:-1]))
        self.assertFalse(candidates(replace(tp, pol="H"), blocks))
        self.assertFalse(candidates(replace(tp, freq_khz=12549000), blocks))
        self.assertFalse(candidates(tp, blocks + [blocks[0].replace(":12:", ":2:")]))
        refs = candidates(tp, blocks)
        self.assertEqual([builder.parse_ref(ref)["sid"] for _, ref in refs], [1701, 1702, 1703])

    def test_shared_sid_does_not_override_another_carrier(self):
        from Abertis import keys
        mapping = {1002: {8002}}
        other = "F 03EA0123 00 1111111111111111"
        exact = "F 03EA1F42 00 2222222222222222"
        generic = "F 03EAFFFF 00 3333333333333333"
        self.assertEqual(keys.parse_keys_by_sid(other, mapping), {})
        self.assertEqual(keys.parse_keys_by_sid("\n".join([exact, generic, other]), mapping),
                         {1002: "2222222222222222"})
        self.assertEqual(keys.parse_keys_by_sid(generic, mapping), {1002: "3333333333333333"})
        self.assertEqual(keys.parse_keys_by_sid(other, {}), {1002: "1111111111111111"})

    def test_missing_astra_blocks_extraction_with_reason(self):
        from unittest.mock import patch
        feed = tpdata.Feed(701, 1701, 60007, 0, 0xce4b104, 701)
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(builder.config, "ASTRA_BIN", folder + "/astra"), \
                patch.object(builder.config, "ABERTIS_TOOL", folder + "/abertis"):
            result = builder.extract_feeds(
                [feed], lamedb=self.lamedb, manifest=self.manifest, conf=self.conf)
        self.assertEqual(result.blocked, "Astra-SM missing")
        self.assertEqual(result.feeds_failed, [701])
        self.assertFalse(self.astra.started)

    def test_fallback_key_retry_after_local_key_fails(self):
        class KeyParser(FakeParser):
            def __init__(self):
                self.calls = 0
            def parse_url(self, url, timeout=None, deadline=None, max_bytes=None):
                self.calls += 1
                if self.calls < 3:
                    return []
                return super().parse_url(url)
        feed = tpdata.Feed(701, 1701, 60007, 0, 0xce4b104, 701,
                           key="1111111111111111", alt_key="2222222222222222")
        args = self._kwargs()
        parser_fake = KeyParser()
        args["parser"] = parser_fake
        result = builder.extract_feeds([feed], **args)
        self.assertEqual(result.feeds_ok, [701])
        self.assertEqual(result.ok_feeds[0].key, "2222222222222222")
        self.assertEqual(parser_fake.calls, 3)

    def test_retry_failed_sibling_without_repeating_good_feed(self):
        from collections import Counter
        calls = Counter()
        class SlowParser(FakeParser):
            def parse_url(self, url, timeout=None, deadline=None, max_bytes=None):
                pid = _pid_from_url(url)
                calls[pid] += 1
                if pid == 702 and max_bytes < 6_000_000:
                    return []
                if pid == 703 and calls[pid] == 1:
                    raise TimeoutError("timed out")
                return super().parse_url(url)
        mux = [tpdata.Feed(p, p + 1000, 60007, 0, 0xce4b104, p) for p in (701, 702, 703)]
        args = self._kwargs()
        args["parser"] = SlowParser()
        result = builder.extract_feeds(mux, **args)
        self.assertEqual(result.feeds_ok, [701, 702, 703])
        self.assertEqual(calls, {701: 1, 702: 2, 703: 2})

    def test_same_live_name_different_regions_survive_rescan(self):
        from Abertis import bouquet
        class RegionalParser(FakeParser):
            def parse_url(self, url, **kwargs):
                sid = 504 if url.endswith("2025") else 544
                return [parser.Service(sid, 1001, 8916, 0, 1, "La 1 HD", "RTVE", 51, 52, 50)]
        mux = [tpdata.Feed(p, p+1000, 60020, 1, 0xce40000, p) for p in (2025, 2027)]
        args = self._kwargs()
        args["parser"] = RegionalParser()
        result = builder.extract_feeds(mux, pnr=self.pnr, **args)
        path = os.path.join(self.dir, "regions.tv")
        bouquet.build_mixed_bouquet(result.services, [], path, "Test")
        text = Path(path).read_text()
        self.assertEqual(text.count("#SERVICE 1:0:"), 2)
        self.assertIn("La 1 HD Extremadura", text)
        self.assertIn("La 1 HD Murcia", text)

    def test_astra_conf_embeds_biss_key_without_oscam(self):
        # The integrated BISS emulator is the shipped astra binary: the CW
        # is applied to the streamserver input (#biss=), no OSCam involved.
        from Abertis import astracore
        feed = tpdata.Feed(
            pid=2270, sid=0x0CC6, tsid=0xEA76, onid=1,
            namespace=0x0CE40000, data_pid=2270, key="19103C655FDC9CD7")
        conf = astracore.build_conf([feed])
        self.assertIn("#biss=19103C655FDC9CD7", conf)
        # Live 1.0.28 proof: BISS must be applied to the streamserver
        # input BEFORE the decapsulator pipe; that chain yields the real
        # SDT names (Canal Extremadura TV), while BISS-after-pipe or a
        # plain passthrough only returns carrier placeholders.
        self.assertIn('format = "pipe"', conf)
        self.assertIn("scripts/abertis", conf)
        self.assertLess(conf.index("#biss="), conf.index('format = "pipe"'))
        feed_no_key = tpdata.Feed(
            pid=2270, sid=0x0CC6, tsid=0xEA76, onid=1,
            namespace=0x0CE40000, data_pid=2270, key=None)
        conf_no_key = astracore.build_conf([feed_no_key])
        self.assertNotIn("#biss=", conf_no_key)
        self.assertIn('format = "pipe"', conf_no_key)

    def test_t2mi_feeds_go_directly_to_decap_with_optional_biss(self):
        # Standard DVB-S2 T2-MI carriers (Dasto 16E, Cyprus 39E, RRT 4.8E)
        # must feed the streamserver transport stream directly to
        # make_t2mi_decap. The old extra abertis TS-header strip turned the
        # T2-MI payload into a non-TS stream and produced 0 bit/s.
        from Abertis import astracore
        feed = tpdata.Feed(
            pid=4096, sid=0x3F0, tsid=0xEA68, onid=0,
            namespace=0x0CE4B128, data_pid=4096,
            key="FE6566C9EB28697C", t2mi=True, plp=0, pnr=0,
            t2mi_pid=4096, direct_t2mi=True)
        conf = astracore.build_conf([feed])
        self.assertNotIn('format = "pipe"', conf)
        self.assertNotIn("scripts/abertis", conf)
        self.assertIn("make_t2mi_decap", conf)
        self.assertIn(
            'input = "http://localhost:8001/1:0:1:3F0:EA68:0:CE4B128:0:0:0:#biss=FE6566C9EB28697C"',
            conf)
        self.assertIn("plp = 0", conf)
        self.assertIn("pid = 4096", conf)
        self.assertIn("/abertis/pid4096plp0", conf)
        plain = tpdata.Feed(
            pid=4095, sid=0x1, tsid=0x190, onid=0x7FE,
            namespace=0x00A0AC89, data_pid=4095, t2mi=True,
            plp=0, pnr=0, t2mi_pid=4095, direct_t2mi=True)
        plain_conf = astracore.build_conf([plain])
        self.assertNotIn('format = "pipe"', plain_conf)
        self.assertIn(
            'input = "http://localhost:8001/1:0:1:1:190:7FE:A0AC89:0:0:0:"',
            plain_conf)
        self.assertIn("pid = 4095", plain_conf)

    def test_abertis_t2mi_uhd_feed_uses_pipe_then_decap(self):
        # Hispasat 30W 12583 V RGE2 UHD is an Abertis-encapsulated carrier:
        # the streamserver output is not plain T2-MI until the abertis pipe
        # recovers the inner TS, then make_t2mi_decap extracts PID 4096.
        from Abertis import astracore
        feed = tpdata.Feed(
            pid=8008, sid=0x3F0, tsid=0xEA68, onid=0,
            namespace=0x0CE4B128, data_pid=8008,
            key="FE6566C9EB28697C", t2mi=True, plp=0, pnr=0,
            t2mi_pid=4096, direct_t2mi=False)
        conf = astracore.build_conf([feed])
        self.assertIn("#biss=FE6566C9EB28697C", conf)
        self.assertIn('format = "pipe"', conf)
        self.assertIn("scripts/abertis 8008", conf)
        self.assertIn('input = "http://0.0.0.0:9997/abertis/pid8008"', conf)
        self.assertIn("make_t2mi_decap", conf)
        self.assertIn("plp = 0", conf)
        self.assertIn("pid = 4096", conf)
        self.assertLess(conf.index("#biss="), conf.index('format = "pipe"'))
        self.assertLess(conf.index('format = "pipe"'), conf.index("make_t2mi_decap"))

    def test_builder_marks_direct_and_abertis_t2mi_routes(self):
        tp_uhd = next(tp for tp in self.tp_list if tp.orb == -300 and tp.freq_khz == 12583140)
        feeds, _native = builder.build_feeds_for_tp(
            tp_uhd, [("", "1:0:C:3F0:EA68:0:CE4B128:0:0:0:")],
            self.pnr, self.fallback, {})
        from Abertis import astracore
        self.assertEqual([f.pid for f in feeds], [8008])
        self.assertTrue(feeds[0].t2mi)
        self.assertIn('format = "pipe"', astracore.build_conf(feeds))
        tp_cyprus = next(
            tp for tp in self.tp_list if tp.orb == 390 and tp.freq_khz == 11760000)
        feeds, _native = builder.build_feeds_for_tp(
            tp_cyprus, [("", "1:0:C:65:3E9:0:1862DF1:0:0:0:")],
            self.pnr, self.fallback, {})
        self.assertEqual([f.pid for f in feeds], [4096])
        self.assertTrue(feeds[0].t2mi)
        self.assertNotIn('format = "pipe"', astracore.build_conf(feeds))

    def _same_pid_tp_feeds(self):
        tp_a = next(tp for tp in self.tp_list
                    if tp.orb == 390 and tp.freq_khz == 11760000)
        tp_b = next(tp for tp in self.tp_list
                    if tp.orb == 390 and tp.freq_khz == 11779000)
        feed_a = tpdata.Feed(
            pid=4096, sid=0x65, tsid=0x3E9, onid=0, namespace=0x01862DF0,
            data_pid=4096, t2mi=True, plp=0, pnr=0, t2mi_pid=4096, tp=tp_a)
        feed_b = tpdata.Feed(
            pid=4096, sid=0x65, tsid=0x3E9, onid=0, namespace=0x01862E01,
            data_pid=4096, t2mi=True, plp=0, pnr=0, t2mi_pid=4096, tp=tp_b)
        return tp_a, tp_b, feed_a, feed_b

    def test_same_outer_pid_on_two_tps_gets_unique_routes_and_blocks(self):
        from Abertis import astracore, bouquet
        _, _, feed_a, feed_b = self._same_pid_tp_feeds()
        self.assertEqual(feed_a.pid, feed_b.pid)
        route_a = astracore.feed_route_path(feed_a)
        route_b = astracore.feed_route_path(feed_b)
        self.assertNotEqual(route_a, route_b)
        self.assertIn("11760000", route_a)
        self.assertIn("11779000", route_b)
        conf = astracore.build_conf([feed_a, feed_b])
        self.assertEqual(conf.count("make_t2mi_decap"), 2)
        variables = re.findall(r"^(\w+) = make_t2mi_decap\(", conf, re.M)
        self.assertEqual(len(set(variables)), 2)
        channel_names = re.findall(
            r'make_channel\(\{\s*name = "([^"]+)"', conf)
        self.assertEqual(len(set(channel_names)), len(channel_names))
        self.assertIn("/abertis/%s" % route_a, conf)
        self.assertIn("/abertis/%s" % route_b, conf)
        self.assertEqual(builder.feed_url(feed_a),
                         "http://127.0.0.1:9997/abertis/%s" % route_a)
        self.assertEqual(builder.feed_url(feed_b),
                         "http://127.0.0.1:9997/abertis/%s" % route_b)
        svc = parser.Service(1, 10, 1, 0, 1, "Alpha", "HellasSat",
                              100, 101, 101)
        self.assertNotEqual(bouquet.service_ref(svc, feed_a),
                            bouquet.service_ref(svc, feed_b))

    def test_partial_scan_keeps_same_pid_other_tp_and_replaces_same_tp(self):
        from Abertis import astracore
        _, _, feed_a, feed_b = self._same_pid_tp_feeds()
        route_a = astracore.feed_route_path(feed_a)
        route_b = astracore.feed_route_path(feed_b)
        astracore.write_conf(self.conf, [feed_a])
        astracore.write_conf(self.conf, [feed_b])
        text = Path(self.conf).read_text()
        self.assertEqual(text.count("make_t2mi_decap"), 2)
        self.assertIn(feed_a.ref, text)
        self.assertIn(feed_b.ref, text)
        self.assertIn("/abertis/%s" % route_a, text)
        self.assertIn("/abertis/%s" % route_b, text)
        # Rescanning TP A replaces only A; TP B must remain.
        astracore.write_conf(self.conf, [feed_a])
        text = Path(self.conf).read_text()
        self.assertEqual(text.count("make_t2mi_decap"), 2)
        self.assertEqual(text.count("/abertis/%s" % route_a), 1)
        self.assertEqual(text.count("/abertis/%s" % route_b), 1)
        self.assertIn(feed_a.ref, text)
        self.assertIn(feed_b.ref, text)

    def test_upgrade_replaces_legacy_same_tp_and_keeps_legacy_other_tp(self):
        from dataclasses import replace
        from Abertis import astracore
        _, _, feed_a, feed_b = self._same_pid_tp_feeds()
        legacy_a = replace(feed_a, tp=None, direct_t2mi=True)
        self.assertEqual(astracore.feed_route_path(legacy_a), "pid4096plp0")
        astracore.write_conf(self.conf, [legacy_a])
        astracore.write_conf(self.conf, [feed_b])
        text = Path(self.conf).read_text()
        self.assertEqual(text.count("make_t2mi_decap"), 2)
        self.assertIn("/abertis/pid4096plp0", text)
        self.assertIn(feed_a.ref, text)
        self.assertIn(feed_b.ref, text)
        # Rescanning TP A under the new unique route drops its legacy block
        # while keeping TP B.
        astracore.write_conf(self.conf, [feed_a])
        text = Path(self.conf).read_text()
        self.assertEqual(text.count("make_t2mi_decap"), 2)
        self.assertNotIn("/abertis/pid4096plp0", text)
        self.assertIn("/abertis/%s" % astracore.feed_route_path(feed_a), text)
        self.assertIn("/abertis/%s" % astracore.feed_route_path(feed_b), text)

    def test_extract_feeds_keeps_same_pid_on_two_tps_apart(self):
        class SamePidParser(FakeParser):
            def parse_url(self, url, timeout=None, deadline=None, max_bytes=None):
                alpha = "11760000" in url
                return [parser.Service(
                    sid=1 if alpha else 2, tsid=0x41B, onid=0x22D4,
                    namespace=0, service_type=1,
                    name="Alpha" if alpha else "Beta", provider="Test",
                    vpid=4001, apid=4002, pmt_pid=4000)]
        _, _, feed_a, feed_b = self._same_pid_tp_feeds()
        args = self._kwargs()
        args["parser"] = SamePidParser()
        result = builder.extract_feeds([feed_a, feed_b], **args)
        self.assertEqual({feed.ref for feed in result.ok_feeds},
                         {feed_a.ref, feed_b.ref})
        self.assertEqual({service.name for service, _feed in result.services},
                         {"Alpha", "Beta"})
        self.assertEqual(result.feeds_ok, [4096, 4096])
        self.assertEqual(result.feeds_failed, [])

    def test_finalize_keeps_two_tps_sharing_outer_pid(self):
        _, _, feed_a, feed_b = self._same_pid_tp_feeds()
        fake = FakeAstra()
        self.assertTrue(builder.finalize(
            [feed_a, feed_b], conf=self.conf, settle=0,
            astra=fake, manifest=self.manifest))
        self.assertEqual(len(fake.confs[-1]), 2)

    def test_partial_scan_retains_other_tp_with_same_pid(self):
        from Abertis import astracore, bouquet
        _, _, feed_a, feed_b = self._same_pid_tp_feeds()
        astracore.write_conf(self.conf, [feed_a, feed_b])
        svc_a = parser.Service(1, 10, 1, 0, 1, "Alpha", "HellasSat",
                               100, 101, 101)
        svc_b = parser.Service(2, 20, 2, 0, 1, "Beta", "HellasSat",
                               200, 201, 201)
        old = [("Alpha", bouquet.service_ref(svc_a, feed_a)),
               ("Beta", bouquet.service_ref(svc_b, feed_b))]
        kept = bouquet.retained_entries(
            old, {"/abertis/%s" % astracore.feed_route_path(feed_a)},
            self.conf)
        self.assertEqual(kept, [old[1]])

    def test_biss_mode_first_when_key_present(self):
        feed = tpdata.Feed(
            pid=2270, sid=0x0CC6, tsid=0xEA76, onid=1,
            namespace=0x0CE40000, data_pid=2270, pmt_pid=7270,
            key="19103C655FDC9CD7")
        result = builder.extract_feeds(
            [feed], lamedb=self.lamedb, manifest=self.manifest,
            conf=self.conf, settle=0, astra=FakeAstra(),
            parser=FakeParser(), keys=FakeKeys(), e2=FakeE2())
        self.assertEqual(result.feeds_ok, [2270])
        self.assertEqual(len(result.ok_feeds), 1)
        self.assertIs(result.ok_feeds[0].use_biss, True)

    def test_plain_mode_without_key(self):
        feed = tpdata.Feed(
            pid=2270, sid=0x0CC6, tsid=0xEA76, onid=1,
            namespace=0x0CE40000, data_pid=2270, pmt_pid=7270,
            key=None)
        result = builder.extract_feeds(
            [feed], lamedb=self.lamedb, manifest=self.manifest,
            conf=self.conf, settle=0, astra=FakeAstra(),
            parser=FakeParser(), keys=FakeKeys(), e2=FakeE2())
        self.assertEqual(result.feeds_ok, [2270])
        self.assertIs(result.ok_feeds[0].use_biss, False)

    def test_extract_does_not_need_oscam(self):
        class ExplodingKeys(object):
            def active_oscam(self):
                raise AssertionError("oscam must not be queried")

        feed = tpdata.Feed(
            pid=2270, sid=0x0CC6, tsid=0xEA76, onid=1,
            namespace=0x0CE40000, data_pid=2270, pmt_pid=7270,
            key="19103C655FDC9CD7")
        result = builder.extract_feeds(
            [feed], lamedb=self.lamedb, manifest=self.manifest,
            conf=self.conf, settle=0, astra=FakeAstra(),
            parser=FakeParser(), keys=ExplodingKeys(), e2=FakeE2())
        self.assertEqual(result.feeds_ok, [2270])
        self.assertEqual(len(result.services), 1)

    def test_extract_dedupes_same_service_from_two_feeds(self):
        class SameParser(object):
            def parse_url(self, url, timeout=None, deadline=None, max_bytes=None):
                return [parser.Service(
                    sid=380, tsid=0x41B, onid=0x22D4, namespace=0,
                    service_type=1, name="tdp HD", provider="RTVE",
                    vpid=4001, apid=4002, pmt_pid=4000)]

        feeds = [
            tpdata.Feed(pid=2270, sid=0x0CC6, tsid=0xEA76, onid=1,
                        namespace=0x0CE40000, data_pid=2270, pmt_pid=7270,
                        key="19103C655FDC9CD7"),
            tpdata.Feed(pid=2050, sid=0x0BEA, tsid=0xEA74, onid=1,
                        namespace=0x0CE40000, data_pid=2050, pmt_pid=7050,
                        key="19103C655FDC9CD7"),
        ]
        result = builder.extract_feeds(
            feeds, lamedb=self.lamedb, manifest=self.manifest,
            conf=self.conf, settle=0, astra=FakeAstra(),
            parser=SameParser(), keys=FakeKeys(), e2=FakeE2())
        self.assertEqual(result.feeds_ok, [2270, 2050])
        self.assertEqual(len(result.services), 1)

    def test_mixed_bouquet_dedupes_by_identity(self):
        from Abertis import bouquet as bq_mod
        svc = parser.Service(
            sid=380, tsid=0x41B, onid=0x22D4, namespace=0, service_type=1,
            name="tdp HD", provider="RTVE", vpid=4001, apid=4002, pmt_pid=4000)
        feed_a = tpdata.Feed(pid=2270, sid=0x0CC6, tsid=0xEA76, onid=1,
                             namespace=0, data_pid=2270)
        feed_b = tpdata.Feed(pid=2050, sid=0x0BEA, tsid=0xEA74, onid=1,
                             namespace=0, data_pid=2050)
        path = os.path.join(self.dir, "bq.tv")
        bq_mod.build_mixed_bouquet(
            [(svc, feed_a), (svc, feed_b)],
            [("tdp HD", "1:0:1:17C:41B:22D4:0:0:0:0:http%3a//x:tdp HD")],
            path, "TEST")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(text.count("#SERVICE 1:0:"), 1)

    def test_batch_size_is_two_on_32bit_receivers(self):
        from unittest.mock import patch
        with patch.object(builder.sys, "maxsize", 2147483647):
            self.assertEqual(builder._batch_size(), 2)
            self.assertEqual(builder._batch_size(retry=True), 2)
        with patch.object(builder.sys, "maxsize", 9223372036854775807):
            self.assertEqual(builder._batch_size(), 4)
            self.assertEqual(builder._batch_size(retry=True), 2)

    def test_ffprobe_is_serialized_and_skipped_when_memory_is_low(self):
        import threading
        import time as _time
        from unittest.mock import patch
        from Abertis import parser as parser_mod

        with patch.object(parser_mod, "_mem_available_kb", return_value=32 * 1024), \
                patch.object(parser_mod.subprocess, "run", side_effect=AssertionError):
            self.assertEqual(parser_mod._video_info(b"sample"), {})

        active = []
        max_active = [0]
        guard = threading.Lock()

        class Result:
            returncode = 0
            stdout = b'{"streams": []}'

        def fake_run(*args, **kwargs):
            with guard:
                active.append(1)
                max_active[0] = max(max_active[0], len(active))
            _time.sleep(0.05)
            with guard:
                active.pop()
            return Result()

        with patch.object(parser_mod, "_mem_available_kb", return_value=512 * 1024), \
                patch.object(parser_mod.subprocess, "run", side_effect=fake_run):
            threads = [threading.Thread(target=parser_mod._video_info, args=(b"x",))
                       for _ in range(3)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual(max_active[0], 1)

    def test_measured_video_overrides_name_and_markers_optional(self):
        from Abertis import bouquet
        from unittest.mock import patch
        feed = tpdata.Feed(702, 1702, 60007, 0, 0xce4b104, 702)
        service = parser.Service(149, 42, 1, 0, 1, "Cinema HD", "", 256, 2, 3)
        with patch.object(parser, "_video_info", return_value={
                256: (3840, 2160, "progressive"), 257: (720, 576, "tt")}):
            measured, = parser.measure(b"sample", [service])
        path = str(Path(self.dir)/"measured.tv")
        bouquet.build_bouquet([(measured, feed)], path)
        self.assertIn("#DESCRIPTION UHD / 4K", Path(path).read_text())
        bouquet.build_mixed_bouquet([(measured, feed)], [], path, "Test", markers=False)
        self.assertNotIn("1:64:", Path(path).read_text())

    def test_prado_radio_names_are_readable_and_deduplicated(self):
        from Abertis import bouquet
        self.assertEqual(bouquet.pretty_radio_name("R1_ALBACE_PRADO"), "Radio 1 Albacete")
        self.assertEqual(bouquet.pretty_radio_name("R5_C_REAL_PRADO"), "Radio 5 Ciudad Real")
        self.assertEqual(bouquet.pretty_radio_name("R4_CATALU_PRADO"), "Radio 4 Catalu\u00f1a")
        self.assertEqual(bouquet.pretty_radio_name("R2_NACION_PRADO"), "Radio 2")
        self.assertEqual(bouquet.pretty_radio_name("R9_XYZ_PRADO"), "Radio 9 Xyz")
        self.assertEqual(bouquet.pretty_radio_name("Radio 4 RNE"), "Radio 4 RNE")
        path = str(Path(self.dir) / "prado.tv")
        native = [("R1_NACION_PRADO", "1:0:2:64:EA79:1:CE40000:0:0:0:"),
                  ("R1_NACION_PRADO", "1:0:2:64:EA76:1:CE40000:0:0:0:"),
                  ("R1_ALBACE_PRADO", "1:0:2:302:EA79:1:CE40000:0:0:0:")]
        bouquet.build_mixed_bouquet([], native, path, "Test")
        text = Path(path).read_text()
        self.assertEqual(text.count("#SERVICE 1:0:2:"), 2)
        self.assertIn("#DESCRIPTION Radio 1 Albacete", text)
        self.assertIn("1:0:2:64:EA79:1:CE40000:0:0:0:", text)

    def test_dvb_transponder_keeps_all_services_native(self):
        tp = tpdata.Transponder.from_dict({
            "name": "4.8E 12072 H - Megogo", "orb": 48,
            "freq_khz": 12072000, "pol": "H", "sr": 30000000,
            "fec": "3/4", "mode": "dvb", "pids": []})
        self.assertEqual(tp.kind, "dvb")
        scanned = [("TV One", "1:0:1:1:2:3:0:0:0:0:"),
                   ("Radio One", "1:0:2:4:5:6:0:0:0:0:")]
        feeds, native = builder.build_feeds_for_tp(tp, scanned, None, {}, {})
        self.assertEqual(feeds, [])
        self.assertEqual(native, scanned)
        result = builder.extract_tp(tp, scanned, None, {}, {})
        self.assertEqual(result.native, scanned)

    def test_hdr_is_grouped_with_uhd(self):
        from Abertis import bouquet
        self.assertEqual(bouquet._entry_rank(
            "Telemadrid HDR", 0x1F, vcodec="HEVC", height=1080), 0)
        self.assertEqual(bouquet._entry_rank("Radio HDR", 2), 3)
        path = str(Path(self.dir) / "hdr.tv")
        bouquet.build_mixed_bouquet([], [
            ("Telemadrid HDR", "1:0:1:1A5:1838:22D4:0:0:0:0:")], path, "Test")
        text = Path(path).read_text()
        self.assertIn("#SERVICE 1:64:A01", text)
        self.assertIn("#DESCRIPTION Telemadrid HDR", text)

    def test_hd_hevc_is_not_necessarily_uhd(self):
        from Abertis import bouquet
        self.assertEqual(bouquet._entry_rank("La1HD HEVC Sat", 0x1F), 1)
        self.assertEqual(bouquet._entry_rank("Canal 4K", 0x1F), 0)
        self.assertEqual(bouquet._entry_rank("Cinema", 0x20), 0)

    def test_quality_markers_and_retained_hd_without_name_hint(self):
        from Abertis import bouquet
        feed = tpdata.Feed(702, 1702, 60007, 0, 0xce4b104, 702)
        hd = parser.Service(149, 42, 1, 0, 0x19, "Antena 3", "", 1, 2, 3)
        native = [("Radio", "1:0:2:4:1:1:1040000:0:0:0:"),
                  ("SD Test", "1:0:1:3:1:1:1040000:0:0:0:"),
                  ("Cinema 4K", "1:0:20:1:1:1:1040000:0:0:0:")]
        path = str(Path(self.dir) / "markers.tv")
        bouquet.build_mixed_bouquet([(hd, feed)], native, path, "TEST")
        first = Path(path).read_text()
        self.assertEqual([l[13:] for l in first.splitlines() if l.startswith("#DESCRIPTION ")],
                         ["UHD / 4K", "Cinema 4K", "HD", "Antena 3", "SD", "SD Test", "Radio", "Radio"])
        self.assertEqual(first.count("#SERVICE 1:64:"), 4)
        bouquet.build_mixed_bouquet([], native + [("Antena 3", bouquet.service_ref(hd, feed)),
                                    ("OLD", "1:64:FF:0:0:0:0:0:0:0::OLD")], path, "TEST")
        self.assertEqual(Path(path).read_text(), first)
        bouquet.build_mixed_bouquet([(hd, feed)], [], path, "TEST")
        self.assertEqual(Path(path).read_text().count("#SERVICE 1:64:"), 1)

    def test_national_and_canarias_same_sid_and_live_name(self):
        from Abertis import bouquet
        pairs = []
        for pid in (303, 702):
            feed = tpdata.Feed(pid, pid+1000, 60007, 0, 0xce4b104, pid)
            svc = parser.Service(149, 42, 1, 0, 0x19, "Antena 3", "", 1, 2, 3)
            pairs.append((builder._regional_service(svc, feed, self.pnr), feed))
        path = str(Path(self.dir) / "regional.tv")
        bouquet.build_mixed_bouquet(builder._dedupe(pairs + pairs), [], path, "TEST")
        text = Path(path).read_text()
        self.assertEqual(text.count("#SERVICE 1:0:"), 2)
        self.assertIn("#DESCRIPTION Antena 3 Canarias\n", text)
        self.assertIn("#DESCRIPTION Antena 3\n", text)

    def test_mixed_bouquet_sorted_by_quality(self):
        from Abertis import bouquet as bq_mod
        feed = tpdata.Feed(pid=8008, sid=0x3F0, tsid=0xEA68, onid=0,
                           namespace=0x0CE4B128, data_pid=8008)
        base = dict(tsid=0x41B, onid=0x22D4, namespace=0, vpid=None,
                    apid=None, pmt_pid=None, provider="")
        services = [
            (parser.Service(sid=4, service_type=2, name="R1 Radio", **base),
             feed),
            (parser.Service(sid=3, service_type=1, name="SD Channel", **base),
             feed),
            (parser.Service(sid=2, service_type=0x19, name="La 1 HD", **base),
             feed),
            (parser.Service(sid=1, service_type=1, name="La 1 UHD", **base),
             feed),
        ]
        native = [
            ("12583V SID 0xfffe", "1:0:C:FFFE:EA68:0:CE4B128:0:0:0:"),
            ("RNE Radio", "1:0:2:61A85:EA68:0:CE4B128:0:0:0:"),
            ("La 2 UHD", "1:0:1:9C41:EA68:0:CE4B128:0:0:0:"),
        ]
        path = os.path.join(self.dir, "sorted.tv")
        bq_mod.build_mixed_bouquet(services, native, path, "TEST")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.assertNotIn("FFFE", text)
        order = [line.split(" ", 1)[1] for line in text.splitlines()
                 if line.startswith("#DESCRIPTION") and line[13:] not in ("UHD / 4K", "HD", "SD", "Radio")]
        self.assertEqual(order[0], "La 1 UHD")
        self.assertEqual(order[1], "La 2 UHD")
        self.assertIn("La 1 HD", order)
        self.assertIn("SD Channel", order)
        self.assertIn("R1 Radio", order)
        self.assertLess(order.index("La 1 HD"), order.index("SD Channel"))
        self.assertLess(order.index("SD Channel"), order.index("R1 Radio"))

    def test_mis_hd_native_services_are_kept(self):
        # Regression: Badr 26.0E MIS:32 advertises four HD services with
        # DVB service type 0x19.  They must not be treated as data just
        # because 0x19 >= 0x0C; only 0x0C..0x10 are data placeholders.
        from Abertis import bouquet as bq_mod
        native = [
            ("Aflam HD", "1:0:19:7:2:1:1040000:0:0:0:"),
            ("Tamazight", "1:0:1:8:2:1:1040000:0:0:0:"),
            ("Laayoune TV", "1:0:1:9:2:1:1040000:0:0:0:"),
            ("Al Aoula HD", "1:0:19:A:2:1:1040000:0:0:0:"),
            ("Arryadia HD", "1:0:19:D:2:1:1040000:0:0:0:"),
            ("Assadissa HD", "1:0:19:10:2:1:1040000:0:0:0:"),
        ]
        path = os.path.join(self.dir, "mis.tv")
        bq_mod.build_mixed_bouquet([], native, path, "MIS 26.0E")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(text.count("#SERVICE 1:0:"), 6)
        order = [line.split(" ", 1)[1] for line in text.splitlines()
                 if line.startswith("#DESCRIPTION") and line[13:] not in ("HD", "SD")]
        self.assertEqual(order[:4], ["Aflam HD", "Al Aoula HD",
                                     "Arryadia HD", "Assadissa HD"])
        self.assertEqual(order[4:], ["Laayoune TV", "Tamazight"])

    def test_t2mi_hd_native_service_is_not_a_carrier(self):
        from Abertis import bouquet as bq_mod
        tp = [t for t in self.tp_list
              if t.freq_khz == 12149000 and t.is_id == 90][0]
        scanned = [("Canale 5 HD", "1:0:19:1:5A:110:5A0000:0:0:0:")]
        feeds, native = builder.build_feeds_for_tp(
            tp, scanned, self.pnr, self.fallback, {})
        self.assertEqual(feeds, [])
        self.assertEqual(native, scanned)
        self.assertTrue(builder._has_native_inner(native))
        self.assertFalse(bq_mod.is_data_type(0x19))
        self.assertTrue(bq_mod.is_data_type(0x0C))

    def test_service_name_falls_back_to_scan_name(self):
        from Abertis import bouquet as bq_mod
        svc = parser.Service(
            sid=3284, tsid=60022, onid=0, namespace=0, service_type=2,
            name="", provider="", vpid=None, apid=None, pmt_pid=7284)
        feed = tpdata.Feed(pid=2284, sid=0x0CD4, tsid=0xEA76, onid=1,
                           namespace=0x0CE40000, data_pid=2284,
                           scan_name="HS127.84")
        self.assertEqual(bq_mod._service_name(svc, feed), "HS127.84")
        ref = bq_mod.service_ref(svc, feed)
        self.assertTrue(ref.endswith(":HS127.84"))
        named = parser.Service(
            sid=3284, tsid=60022, onid=0, namespace=0, service_type=2,
            name="Real Name", provider="", vpid=None, apid=None,
            pmt_pid=7284)
        self.assertEqual(bq_mod._service_name(named, feed), "Real Name")

    def test_mux_updates_lamedb_once_and_preserves_other_services(self):
        from Abertis import feeds
        from unittest.mock import patch
        mux = [tpdata.Feed(pid, pid, 3, 1, 0, pid) for pid in range(20, 26)]
        with patch.object(feeds, "_write_lines", wraps=feeds._write_lines) as writes:
            builder.extract_feeds(mux, **self._kwargs())
            builder.extract_feeds(mux, **self._kwargs())
        text = Path(self.lamedb).read_bytes()
        self.assertIn(b"11302H SID 0xcc6", text)
        self.assertEqual(text.count(b"Abertis PID "), 6)
        self.assertEqual(writes.call_count, 1)

    def test_lamedb_invalid_utf8_degree_byte_is_repaired(self):
        from Abertis import feeds
        raw = (
            b"eDVB services /4/\ntransponders\n/\nservices\n"
            b"03f0:0ce4b128:ea68:0000:1:0:0\n"
            b"Abertis PID 8008\n"
            b"p:DVB-S2 8PSK 12584V 330.0\xb0E,c:031fff,"
            b"c:151f48,c:191390,C:2600,f:1\n"
            b"end\n"
        )
        Path(self.lamedb).write_bytes(raw)
        self.assertTrue(feeds.repair_lamedb_utf8(self.lamedb))
        fixed = Path(self.lamedb).read_bytes()
        self.assertEqual(
            fixed,
            raw.replace(b"330.0\xb0E", "330.0°E".encode("utf-8")))
        self.assertFalse(feeds.repair_lamedb_utf8(self.lamedb))

    def test_ensure_feed_services_repairs_invalid_utf8_before_backup(self):
        from Abertis import feeds
        raw = (
            b"eDVB services /4/\ntransponders\n/\nservices\n"
            b"p:DVB-S2 8PSK 12584V 330.0\xb0E,c:031fff,"
            b"c:151f48,c:191390,C:2600,f:1\n"
            b"end\n"
        )
        Path(self.lamedb).write_bytes(raw)
        feed = tpdata.Feed(
            pid=2270, sid=0x0CC6, tsid=0xEA76, onid=1,
            namespace=0x00CE4000, data_pid=2270, pmt_pid=0x7270)
        feeds.ensure_feed_services(self.lamedb, [feed], self.manifest)
        data = Path(self.lamedb).read_bytes()
        data.decode("utf-8")
        self.assertIn("330.0°E".encode("utf-8"), data)
        self.assertIn(b"Abertis PID 2270", data)
        backup = Path(self.lamedb + ".abetris_scan.bak")
        self.assertTrue(backup.exists())
        backup.read_bytes().decode("utf-8")

    def test_auto_detect_feeds_from_lamedb(self):
        with open(self.lamedb, "w", encoding="utf-8") as f:
            f.write(
                "eDVB services /1/\ntransponders\n/\nservices\n"
                "0cc6:00ce4000:ea76:0001:1:0\n"
                "Abertis PID 2270\n"
                "p:ABERTIS,c:031fff,c:1508de,c:197270,C:2600,f:1\n"
                "end\n")
        feeds = builder.auto_detect_feeds(
            lamedb=self.lamedb, pnr=self.pnr, fallback=self.fallback,
            cw_by_sid={})
        self.assertEqual([f.pid for f in feeds], [2270])
        self.assertEqual(feeds[0].sid, 0x0CC6)
        self.assertEqual(feeds[0].key, "19103C655FDC9CD7")

    def test_auto_detect_keeps_same_pid_for_two_outer_namespaces(self):
        from Abertis import astracore
        with open(self.lamedb, "w", encoding="utf-8") as f:
            f.write(
                "eDVB services /1/\ntransponders\n/\nservices\n"
                "0cc6:00ce4000:ea76:0001:1:0\n"
                "Abertis PID 2270\n"
                "p:ABERTIS,c:031fff,c:1508de,c:197270,C:2600,f:1\n"
                "0cc7:00ce4001:ea76:0001:1:0\n"
                "Abertis PID 2270\n"
                "p:ABERTIS,c:031fff,c:1508de,c:197270,C:2600,f:1\n"
                "end\n")
        feeds = builder.auto_detect_feeds(
            lamedb=self.lamedb, pnr=self.pnr, fallback=self.fallback,
            cw_by_sid={})
        self.assertEqual([f.namespace for f in feeds],
                         [0x00CE4000, 0x00CE4001])
        routes = [astracore.feed_route_path(feed) for feed in feeds]
        self.assertNotEqual(routes[0], routes[1])
        astracore.write_conf(self.conf, feeds)
        text = Path(self.conf).read_text()
        for route in routes:
            self.assertIn("/abertis/" + route, text)
        self.assertEqual(text.count('format = "pipe"'), 2)


def _ts_packet(pid, payload, pusi=True):
    data = (b"\x00" if pusi else b"") + payload
    header = bytes([0x47, (0x40 if pusi else 0x00) | ((pid >> 8) & 0x1F),
                    pid & 0xFF, 0x10])
    packet = header + data
    return packet + b"\xff" * (188 - len(packet))


def _pat_section(program, pmt_pid, tsid=0x2D85):
    body = struct.pack(">H", tsid)
    body += b"\xc1\x00\x00"
    body += struct.pack(">HH", program, 0xE000 | pmt_pid)
    body += b"\x00\x00\x00\x00"
    return b"\x00" + struct.pack(">H", len(body)) + body


def _pmt_section(program, pcr_pid, streams):
    body = struct.pack(">H", program)
    body += b"\xc1\x00\x00"
    body += struct.pack(">H", pcr_pid)
    body += struct.pack(">H", 0)
    for stream_type, pid in streams:
        body += bytes([stream_type]) + struct.pack(">H", pid) + struct.pack(">H", 0)
    body += b"\x00\x00\x00\x00"
    return b"\x02" + struct.pack(">H", len(body)) + body


def _sdt_section(services, tsid=0x2D85, onid=0x012D):
    body = struct.pack(">H", tsid)
    body += b"\xC1\x00\x00"
    body += struct.pack(">H", onid)
    body += b"\x00"
    for sid, stype, provider, name in services:
        inner = bytes([stype, len(provider)]) + provider + bytes([len(name)]) + name
        desc = b"\x48" + bytes([len(inner)]) + inner
        body += struct.pack(">H", sid) + b"\xFC" + struct.pack(">H", len(desc)) + desc
    body += b"\x00\x00\x00\x00"
    return b"\x42" + struct.pack(">H", len(body)) + body


class TestParserCodecs(unittest.TestCase):
    def test_sdt_dvb_cyrillic_and_unmarked_latin(self):
        section = _sdt_section([
            (1, 1, b"\x01\xd0", b"\x01\xc1\xdf\xde\xe0\xe2"),
            (2, 1, b"TV", b"Caf\xe9"),
        ])
        services = parser._parse_sdt(section)[2]
        self.assertEqual(services[1], (1, "а", "Спорт"))
        self.assertEqual(services[2], (1, "TV", "Café"))

    def test_capture_stops_only_after_all_programs_have_live_media(self):
        class Capture(io.BytesIO):
            def close(self):
                self.consumed = self.tell()
                super().close()

        pat = _pat_section(389, 100)
        pat = b"\x00\x00\x11" + pat[3:-4] + struct.pack(">HH", 390, 0xE065) + pat[-4:]
        cycle = (_ts_packet(0, pat)
                 + _ts_packet(100, _pmt_section(389, 501, [(27, 501)]))
                 + _ts_packet(101, _pmt_section(390, 502, [(27, 502)]))
                 + _ts_packet(17, _sdt_section([(389, 1, b"TV", b"One"),
                                               (390, 1, b"TV", b"Two")]))
                 + _ts_packet(501, b"\x00\x01\xe0") + _ts_packet(8191, b"") * 100)
        complete = cycle + _ts_packet(502, b"\x00\x01\xe0")
        for prefix in (b"", cycle * 65):
            data = prefix + complete * 110
            capture = Capture(data)
            result = parser.parse_url("test", deadline=5, max_bytes=2_000_000,
                                      opener=lambda *_: capture)
            self.assertEqual(result, parser.parse_ts(data[:2_000_000], require_media=True))
            self.assertEqual([s.name for s in result], ["One", "Two"])
            if not prefix:
                self.assertLess(capture.consumed, 1_000_000)

    def test_private_audio_radio_uses_live_audio_pid_and_radio_ref(self):
        from Abertis import bouquet
        ts = _ts_packet(0, _pat_section(40005, 100))
        ts += _ts_packet(100, _pmt_section(40005, 2021, [(0x06, 2022)]))
        ts += _ts_packet(17, _sdt_section([(40005, 10, b"RTVE", b"RNE")]))
        ts += _ts_packet(2022, b"\x00\x01\xbd")
        service, = parser.parse_url("test", opener=lambda *_: io.BytesIO(ts))
        self.assertEqual(service.apid, 2022)
        feed = tpdata.Feed(8008, 1008, 60008, 0, 0xce4b127, 8008)
        self.assertTrue(bouquet.service_ref(service, feed).startswith("1:0:2:"))

    def test_capture_diagnostics_distinguish_missing_tables_and_absent_video(self):
        ts = _ts_packet(8191, b"") * 3
        for extra, reason in [
                (b"", "no PAT"),
                (_ts_packet(0, _pat_section(389, 100)), "no matching PMT"),
                (_ts_packet(100, _pmt_section(389, 2501, [(27, 2501)])), "no matching SDT names"),
                (_ts_packet(17, _sdt_section([(389, 1, b"RTVE", b"Clan HD")])), "no validated media")]:
            ts += extra
            info = {}
            self.assertEqual(parser.parse_url("test", opener=lambda *_: io.BytesIO(ts),
                                              diagnostics=info), [])
            self.assertEqual(info["reason"], reason)
            self.assertEqual(info["bytes"], len(ts))

    def test_live_capture_rejects_video_advertised_but_not_carried(self):
        ts = _ts_packet(0, _pat_section(389, 100))
        ts += _ts_packet(100, _pmt_section(389, 2501, [(0x1B, 2501)]))
        ts += _ts_packet(17, _sdt_section([(389, 1, b"RTVE", b"Clan HD")]))
        ts += _ts_packet(17, _sdt_section([(389, 1, b"Other", b"Wrong")], tsid=123))
        self.assertEqual(parser.parse_url("test", opener=lambda *_: io.BytesIO(ts)), [])
        ts += _ts_packet(2501, b"\x00\x01\xe0")
        services = parser.parse_url("test", opener=lambda *_: io.BytesIO(ts))
        self.assertEqual([s.name for s in services], ["Clan HD"])

    def test_vcodec_acodec_from_pmt(self):
        ts = _ts_packet(0, _pat_section(0x1E4, 0x12D))
        ts += _ts_packet(0x12D, _pmt_section(
            0x1E4, 0x12D, [(0x1B, 0x12D), (0x0F, 0x12E)]))
        ts += _ts_packet(0x11, _sdt_section([(0x1E4, 1, b"RTVE", b"La 1 HD")]))
        services = parser.parse_ts(ts)
        self.assertEqual(len(services), 1)
        self.assertEqual(services[0].vcodec, "H264")
        self.assertEqual(services[0].acodec, "AAC")

    def test_deadline_window_starts_at_first_chunk(self):
        ts = _ts_packet(0, _pat_section(0x1E4, 0x12D))
        ts += _ts_packet(0x12D, _pmt_section(0x1E4, 0x12E, [(0x02, 0x12E)]))
        ts += _ts_packet(0x12E, b"\x00\x01\xe0")
        ts += _ts_packet(0x11, _sdt_section([(0x1E4, 1, b"RTVE", b"La 1 HD")]))
        services = parser.parse_url(
            "http://x/stream", opener=lambda u, t: io.BytesIO(ts), deadline=0)
        self.assertEqual(len(services), 1)
        self.assertEqual(services[0].name, "La 1 HD")


if __name__ == "__main__":
    unittest.main()
