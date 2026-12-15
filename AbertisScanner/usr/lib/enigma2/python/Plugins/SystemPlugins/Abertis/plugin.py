# -*- coding: utf-8 -*-
"""
Abertis Scanner / T2-MI Plugin Launcher (OpenATV port).
Runtime picon hook and scanner/UI logic live in the sibling modules.

Copyright (c) 2026 prof-abdo / KingCS. Keep this notice in copies and
derivative distributions.
"""

from __future__ import print_function

import os

from Plugins.Plugin import PluginDescriptor
from . import updates

try:
    from Plugins.SystemPlugins.Abertis.picon_hook import install_hook
except Exception:
    try:
        from picon_hook import install_hook
    except Exception:
        def install_hook():
            pass


def _bootstrap_playback():
    """Start the private astra and keep OSCam off the Abertis carriers.

    Runs at enigma2 start so an already-written bouquet plays immediately
    after a reboot, without opening the scanner.  A daemon watchdog then
    restarts astra (or re-applies the OSCam ignore rules) if needed.
    """
    try:
        from . import astracore, config, keys
    except Exception:
        return
    try:
        sids = astracore.conf_sids(config.ASTRA_CONF)
        if sids:
            keys.sync_oscam_excludes(sids, config.MANIFEST)
    except Exception:
        pass
    try:
        if (os.path.exists(config.ASTRA_CONF)
                and not astracore.running(config.ASTRA_PID)):
            astracore.start(config.ASTRA_BIN, config.ASTRA_CONF,
                            config.ASTRA_PID, config.ASTRA_LOG)
    except Exception:
        pass
    try:
        astracore.start_watchdog()
    except Exception:
        pass


def autostart(reason, **kwargs):
    if reason == 0:
        try:
            from . import tpdata
            tpdata.ensure_data_files()
        except Exception:
            pass
        install_hook()
        _bootstrap_playback()


def open_scanner(session, **kwargs):
    updater = updates.current
    if updater and updater.installing:
        from Screens.MessageBox import MessageBox
        session.open(MessageBox, "Abertis update in progress. Please try again shortly.",
                     MessageBox.TYPE_INFO, timeout=5)
        return
    try:
        from .scanner_screen import AbertisSatSelectScreen
    except Exception as exc:
        try:
            from Plugins.SystemPlugins.Abertis.scanner_screen import AbertisSatSelectScreen
        except Exception:
            try:
                from . import config as _cfg
                with open(_cfg.LOG, "a", encoding="utf-8") as log:
                    log.write("open_scanner failed: %r\n" % (exc,))
            except Exception:
                pass
            try:
                from Screens.MessageBox import MessageBox
                session.open(
                    MessageBox,
                    "Abertis Scanner failed to load:\n%s" % exc,
                    MessageBox.TYPE_ERROR)
            except Exception:
                pass
            return
    screen = session.open(AbertisSatSelectScreen)
    if screen is None:
        return
    if updater:
        updater.opened = True
        screen.onClose.append(lambda: setattr(updater, "opened", False))
    try:
        from . import astra_install
        astra_install.on_open(screen)
    except Exception as exc:
        print("[Abertis] Astra-SM setup unavailable:", exc)


def menu_scanner(menuid, **kwargs):
    if menuid == "scan":
        return [("Abertis / T2Mi Scanner", open_scanner, "abertis_live_scan", 55)]
    return []


def open_satfinder(session, **kwargs):
    from .satfinder import launch
    launch(session)


def Plugins(**kwargs):
    return [
        PluginDescriptor(
            name="Abertis automatic updates",
            where=PluginDescriptor.WHERE_SESSIONSTART,
            fnc=updates.session_start,
        ),
        PluginDescriptor(
            name="Abertis Scanner Picon Resolver",
            description="Picon fallback for OpenATV Abertis & T2-MI channels",
            where=PluginDescriptor.WHERE_AUTOSTART,
            fnc=autostart,
        ),
        PluginDescriptor(
            name="Abertis / T2Mi Scanner",
            description="Multi-satellite Abertis, T2-MI & Multistream scanner by prof-abdo / KingCS (integrated BISS via astra, no OSCam required)",
            where=PluginDescriptor.WHERE_MENU,
            icon="plugin.png",
            fnc=menu_scanner,
        ),
        PluginDescriptor(
            name="Abertis / T2Mi Scanner",
            description="Multi-satellite Abertis, T2-MI & Multistream scanner by prof-abdo / KingCS (integrated BISS via astra, no OSCam required)",
            where=PluginDescriptor.WHERE_PLUGINMENU,
            icon="plugin.png",
            fnc=open_scanner,
        ),
        PluginDescriptor(
            name="Abertis SatFinder",
            description="SNR / AGC / Lock • Abertis, T2-MI, MIS, DVB-S/S2",
            where=PluginDescriptor.WHERE_PLUGINMENU,
            icon="plugin.png",
            fnc=open_satfinder,
        ),
    ]


try:
    install_hook()
except Exception:
    pass
