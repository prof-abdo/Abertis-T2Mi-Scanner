# -*- coding: utf-8 -*-
"""Paths for the Titanium Abertis port on OpenATV.

Data files deliberately keep the Titanium locations
(/etc/enigma2/abertis_transponders.json, abertis_pnr.conf) so the catalogs
are identical to the original. Playback always uses a private configuration
and port, even when the receiver needs the image's native executable.
"""
import os
import sys

PLUGIN_NAME = "Abertis"
PLUGIN_DIR = "/usr/lib/enigma2/python/Plugins/SystemPlugins/Abertis"
SHARE_DIR = "/usr/share/titaniumabertis"

DEFAULT_TP_JSON = SHARE_DIR + "/abertis_transponders.json"
TP_JSON = "/etc/enigma2/abertis_transponders.json"
DEFAULT_PNR_CONF = SHARE_DIR + "/abertis_pnr.conf"
PNR_CONF = "/etc/enigma2/abertis_pnr.conf"
FALLBACK_FEEDS = SHARE_DIR + "/fallback_feeds.json"
STATE_FILE = "/etc/enigma2/titaniumabertis.json"

BASE_DIR = "/etc/titaniumabertis"
ASTRA_CONF = BASE_DIR + "/astra.conf"
SCAN_CONF = BASE_DIR + "/scan.conf"
ASTRA_INIT = "/etc/init.d/astra-titaniumabertis"
ASTRA_PID = "/var/run/astra-titaniumabertis.pid"
ASTRA_LOG = "/tmp/astra-titaniumabertis.log"
ASTRA_BIN = "/usr/lib/titaniumabertis/astra"
ABERTIS_TOOL = "/usr/lib/titaniumabertis/scripts/abertis"
if sys.maxsize < 2**32 or (sys.platform == "linux" and not any(
        os.path.isfile(d + "/libcrypto.so.1.0.2") for d in ("/lib", "/usr/lib"))):
    ASTRA_BIN = "/usr/bin/astra"
if sys.maxsize < 2**32:
    ABERTIS_TOOL = "/etc/astra/scripts/abertis"
ASTRA_PORT = 9997
SCAN_LOCK = "/tmp/titaniumabertis.scan.lock"

LAMEDB = "/etc/enigma2/lamedb"
BOUQUETS_TV = "/etc/enigma2/bouquets.tv"
BOUQUET_DIR = "/etc/enigma2"

LOG = "/tmp/titaniumabertis.log"
MANIFEST = BASE_DIR + "/manifest.json"
ENOSAT_URL = "http://enosat.euweb.cz/abertis30w.htm"


def bouquet_filename(orb):
    """Per-satellite bouquet file name, Titanium style (26e, 30w, 4_8e)."""
    value = abs(int(orb))
    direction = "w" if orb < 0 else "e"
    if value % 10:
        stem = "%d_%d%s" % (value // 10, value % 10, direction)
    else:
        stem = "%d%s" % (value // 10, direction)
    return "userbouquet.abertis_%s.tv" % stem


def orbital_str(orb):
    value = abs(int(orb))
    direction = "W" if orb < 0 else "E"
    return "%d.%d%s" % (value // 10, value % 10, direction)


def oe_position(orb):
    """Titanium orb (tenths, signed) -> OE-A orbital_position (0..3600)."""
    orb = int(orb)
    return orb if orb >= 0 else 3600 + orb
