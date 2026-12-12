# -*- coding: utf-8 -*-
"""Restore everything the port changed (used by prerm on remove/purge)."""

import glob
import os

from . import astracore, bouquet, config, manifest


def restore(manifest_path, bouquets_tv, astra_pidfile, bouquet_dir=None):
    acted = manifest.restore_all(manifest_path)
    if bouquet_dir is None:
        bouquet_dir = config.BOUQUET_DIR
    for path in glob.glob(os.path.join(bouquet_dir, "userbouquet.abertis_*.tv")):
        name = os.path.basename(path)
        try:
            bouquet.unregister_bouquet(bouquets_tv, name)
        except Exception:
            pass
        try:
            os.remove(path)
            acted.append(path)
        except Exception:
            pass
    try:
        astracore.stop(astra_pidfile)
    except Exception:
        pass
    return acted
