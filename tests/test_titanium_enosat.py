import io
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PKG = REPO / "TitaniumAbertis"
sys.path.insert(0, str(PKG / "usr" / "lib" / "enigma2" / "python" / "Plugins" / "SystemPlugins"))

from Abertis import enosat, tpdata

HTML = """
<html><body><table>
<tr>
<td rowspan="4">125</td>
<td rowspan="4">1/60000/60020</td>
<td rowspan="4"><b>11222.<span>00</span> H</b><br><font>DVB-S2/8PSK</font></td>
<td rowspan="4">30000 3/4</td>
<td><b>Abertis DTT</b></td><td></td><td></td>
</tr>
<tr><td colspan="7"><b>Stream 2025</b> - RGE Extremadura <b>BISS</b></td></tr>
<tr><td>TVE La 1 Extremadura</td><td>MPEG-4/HD</td><td>504</td><td>301</td></tr>
<tr><td colspan="7"><b>Stream 2050</b> - RGE Nac <b>BISS</b></td></tr>
<tr>
<td rowspan="2">127</td>
<td rowspan="2">1/60000/60022</td>
<td rowspan="2"><b>11302.<span>00</span> H</b><br><font>DVB-S2/8PSK</font></td>
<td rowspan="2">30000 3/4</td>
<td><b>Abertis DTT</b></td><td></td><td></td>
</tr>
<tr><td colspan="7"><b>Stream 2270</b> - RGE Nac <b>BISS</b></td></tr>
</table></body></html>
"""


class FakeResponse(io.BytesIO):
    pass


def opener(url, timeout):
    return FakeResponse(HTML.encode("utf-8"))


class TestEnosat(unittest.TestCase):
    def test_parse_chart(self):
        tps = enosat.parse_enosat_html(HTML)
        self.assertEqual(len(tps), 2)
        first, second = tps
        self.assertEqual(first.freq_khz, 11222000)
        self.assertEqual(first.pol, "H")
        self.assertEqual(first.sr, 30000000)
        self.assertEqual(first.fec, "3/4")
        self.assertEqual(first.tsid, "ea74")
        self.assertEqual(first.onid, "0001")
        self.assertEqual(first.pids, [2025, 2050])
        self.assertTrue(first.biss)
        self.assertEqual(first.sys, "DVB-S2")
        self.assertEqual(first.mod, "8PSK")
        self.assertEqual(second.pids, [2270])
        self.assertEqual(second.orb, -300)

    def test_sync_merges_into_existing(self):
        existing = tpdata.Transponder.from_dict({
            "name": "30.0W 11222 H", "orb": -300, "freq_khz": 11222000,
            "pol": "H", "sr": 30000000, "fec": "3/4", "ns": "0ce42bd6",
            "tsid": "ea74", "onid": "0001", "biss": True, "pids": [2025],
        })
        tps = [existing]
        added, updated, parsed = enosat.sync_enosat(tps, opener=opener)
        self.assertEqual(parsed, 2)
        self.assertEqual(added, 1)
        self.assertEqual(updated, 1)
        self.assertEqual(existing.pids, [2025, 2050])
        self.assertEqual(len(tps), 2)


if __name__ == "__main__":
    unittest.main()
