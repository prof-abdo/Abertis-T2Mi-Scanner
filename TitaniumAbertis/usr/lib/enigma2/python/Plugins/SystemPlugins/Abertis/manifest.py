# -*- coding: utf-8 -*-
"""Backup + manifest + atomic write helpers.

Every shared file the plugin touches is copied once to <path>.abetris_scan.bak
and recorded in the manifest.  restore_all() puts the originals back and
removes files that did not exist before the plugin ran.
"""

import json
import os
import shutil
import stat


def _load(path):
    try:
        with open(path, "r") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return {"files": []}
        data.setdefault("files", [])
        return data
    except Exception:
        return {"files": []}


def _save(path, data):
    parent = os.path.dirname(path)
    if parent and not os.path.isdir(parent):
        try:
            os.makedirs(parent)
        except OSError:
            pass
    tmp = path + ".abetris_scan.tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2, sort_keys=True)
    os.replace(tmp, path)


def backup_once(path, suffix=".abetris_scan.bak"):
    """Copy path to path+suffix exactly once; return the backup path or None."""
    backup = path + suffix
    if os.path.exists(backup):
        return backup
    if not os.path.exists(path):
        return None
    try:
        parent = os.path.dirname(backup)
        if parent and not os.path.isdir(parent):
            os.makedirs(parent)
        shutil.copy2(path, backup)
        return backup
    except Exception:
        return None


def atomic_write(path, data, mode=None):
    """Write bytes through a temp file + rename, keeping the original mode."""
    tmp = path + ".abetris_scan.tmp"
    parent = os.path.dirname(path)
    if parent and not os.path.isdir(parent):
        try:
            os.makedirs(parent)
        except OSError:
            pass
    if mode is None:
        try:
            mode = stat.S_IMODE(os.stat(path).st_mode)
        except Exception:
            mode = None
    with open(tmp, "wb") as f:
        f.write(data)
    if mode is not None:
        try:
            os.chmod(tmp, mode)
        except Exception:
            pass
    os.replace(tmp, path)


def record(manifest_path, path, backup):
    data = _load(manifest_path)
    existed = bool(backup) or os.path.exists(path)
    entry = {"path": path, "backup": backup, "existed": existed}
    for item in data["files"]:
        if item.get("path") == path:
            item.update(entry)
            break
    else:
        data["files"].append(entry)
    _save(manifest_path, data)


def restore_all(manifest_path):
    """Restore every recorded file; return the list of paths acted on."""
    data = _load(manifest_path)
    acted = []
    for item in data.get("files", []):
        path = item.get("path")
        backup = item.get("backup")
        if not path:
            continue
        try:
            if backup and os.path.exists(backup):
                parent = os.path.dirname(path)
                if parent and not os.path.isdir(parent):
                    os.makedirs(parent)
                shutil.copy2(backup, path)
                acted.append(path)
            elif not item.get("existed", True) and os.path.exists(path):
                os.remove(path)
                acted.append(path)
        except Exception:
            continue
    _save(manifest_path, {"files": []})
    return acted
