"""Scanner preferences and three private, complete pre-scan snapshots."""
import json
import re
import shutil
import tempfile
import time
from pathlib import Path

from . import bouquet, config, manifest


def options():
    defaults = {"deep": False, "markers": True, "alphabetic": False,
                "separate_radio": False, "keep_order": False}
    try:
        saved = json.loads((Path(config.BASE_DIR) / "scan.json").read_text())
        if isinstance(saved, dict):
            defaults.update({k: saved[k] for k in defaults if isinstance(saved.get(k), bool)})
    except (OSError, ValueError):
        pass
    return defaults


def toggle(key):
    prefs = options()
    prefs[key] = not prefs[key]
    if key in ("markers", "alphabetic") and prefs[key]:
        prefs["alphabetic" if key == "markers" else "markers"] = False
    if key == "alphabetic" and prefs[key]:
        prefs["keep_order"] = False
    if key == "keep_order" and prefs[key]:
        prefs["alphabetic"] = False
    manifest.atomic_write(str(Path(config.BASE_DIR) / "scan.json"),
                          json.dumps(prefs).encode())


def backups():
    folder = Path(config.BASE_DIR) / "backups"
    return sorted((p for p in folder.glob("scan-*") if p.is_dir()), reverse=True)


def _managed(folder):
    return {p.name: p for p in Path(folder).glob("userbouquet.abertis_*.tv")
            if re.fullmatch(r"userbouquet\.abertis_\d+(?:_\d)?[ew](?:_radio)?\.tv", p.name)}


def snapshot():
    folder = Path(config.BASE_DIR) / "backups"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(dir=folder))
    try:
        for path in _managed(config.BOUQUET_DIR).values():
            shutil.copyfile(path, stage / path.name)
        if Path(config.ASTRA_CONF).exists():
            shutil.copyfile(config.ASTRA_CONF, stage / "astra.conf")
        index = Path(config.BOUQUETS_TV)
        if index.exists():
            shutil.copyfile(index, stage / "bouquets.tv")
        target = folder / ("scan-%d" % time.time_ns())
        stage.rename(target)
    finally:
        if stage.exists():
            shutil.rmtree(stage)
    for expired in backups()[3:]:
        shutil.rmtree(expired)
    return target


def restore(folder):
    saved = _managed(folder)
    current = _managed(config.BOUQUET_DIR)
    index = folder / "bouquets.tv"
    original = index.read_bytes() if index.exists() else b""
    for name, path in saved.items():
        manifest.atomic_write(str(Path(config.BOUQUET_DIR) / name), path.read_bytes())
    for name in current.keys() | saved.keys():
        if name in saved and b'"' + name.encode() + b'"' in original:
            bouquet.register_bouquet(config.BOUQUETS_TV, name)
        else:
            bouquet.unregister_bouquet(config.BOUQUETS_TV, name)
        if name not in saved:
            current[name].unlink()
    conf = folder / "astra.conf"
    if conf.exists():
        manifest.atomic_write(config.ASTRA_CONF, conf.read_bytes(), mode=0o600)
    elif Path(config.ASTRA_CONF).exists():
        Path(config.ASTRA_CONF).unlink()
