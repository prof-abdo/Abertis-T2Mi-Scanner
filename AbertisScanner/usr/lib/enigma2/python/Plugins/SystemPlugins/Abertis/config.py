# -*- coding: utf-8 -*-
"""Paths for the Abertis Scanner port on OpenATV.

Data files deliberately keep the original locations
(/etc/enigma2/abertis_transponders.json, abertis_pnr.conf) so the catalogs
are identical to the original. Playback always uses a private configuration
and port, even when the receiver needs the image's native executable.
"""
import os
import platform
import sys

PLUGIN_NAME = "Abertis"
PLUGIN_DIR = "/usr/lib/enigma2/python/Plugins/SystemPlugins/Abertis"
SHARE_DIR = "/usr/share/abertisscanner"

DEFAULT_TP_JSON = SHARE_DIR + "/abertis_transponders.json"
TP_JSON = "/etc/enigma2/abertis_transponders.json"
DEFAULT_PNR_CONF = SHARE_DIR + "/abertis_pnr.conf"
PNR_CONF = "/etc/enigma2/abertis_pnr.conf"
FALLBACK_FEEDS = SHARE_DIR + "/fallback_feeds.json"
STATE_FILE = "/etc/enigma2/abertisscanner.json"

BASE_DIR = "/etc/abertisscanner"
ASTRA_CONF = BASE_DIR + "/astra.conf"
SCAN_CONF = BASE_DIR + "/scan.conf"
ASTRA_INIT = "/etc/init.d/astra-abertisscanner"
ASTRA_PID = "/var/run/astra-abertisscanner.pid"
ASTRA_LOG = "/tmp/astra-abertisscanner.log"
ASTRA_BIN = "/usr/lib/abertisscanner/astra"
ABERTIS_TOOL = "/usr/lib/abertisscanner/scripts/abertis"
_MACHINE = platform.machine().lower()
_ARM32 = (sys.maxsize < 2**32 and
          (_MACHINE.startswith("arm") or _MACHINE in ("aarch64", "arm64")))
if _ARM32:
    # 32-bit ARM uses the complete bundled runtime (BISS/T2-MI enabled);
    # OpenATV's astra-sm feed is an old build without BISS decryption.
    ASTRA_BIN = "/usr/lib/abertisscanner/arm/astra"
    ABERTIS_TOOL = "/usr/lib/abertisscanner/arm/abertis"
elif sys.maxsize < 2**32 or (sys.platform == "linux" and not any(
        os.path.isfile(d + "/libcrypto.so.1.0.2") for d in ("/lib", "/usr/lib"))):
    ASTRA_BIN = "/usr/bin/astra"
if sys.maxsize < 2**32 and not _ARM32:
    ABERTIS_TOOL = "/etc/astra/scripts/abertis"
ASTRA_PORT = 9997
SCAN_LOCK = "/tmp/abertisscanner.scan.lock"

LAMEDB = "/etc/enigma2/lamedb"
BOUQUETS_TV = "/etc/enigma2/bouquets.tv"
BOUQUET_DIR = "/etc/enigma2"

LOG = "/tmp/abertisscanner.log"
MANIFEST = BASE_DIR + "/manifest.json"
ENOSAT_URL = "http://enosat.euweb.cz/abertis30w.htm"


def bouquet_filename(orb):
    """Per-satellite bouquet file name, orbital notation (26e, 30w, 4_8e)."""
    value = abs(int(orb))
    direction = "w" if orb < 0 else "e"
    if value % 10:
        stem = "%d_%d%s" % (value // 10, value % 10, direction)
    else:
        stem = "%d%s" % (value // 10, direction)
    return "userbouquet.abertis_%s.tv" % stem


def radio_bouquet_filename(orb):
    """Optional radio-only companion bouquet for the same satellite."""
    return bouquet_filename(orb).replace(".tv", "_radio.tv")


def orbital_str(orb):
    value = abs(int(orb))
    direction = "W" if orb < 0 else "E"
    return "%d.%d%s" % (value // 10, value % 10, direction)


def oe_position(orb):
    """Signed orbital position (tenths, signed) -> OE-A orbital_position (0..3600)."""
    orb = int(orb)
    return orb if orb >= 0 else 3600 + orb
