[CENTER][SIZE=6][B]Abertis / T2Mi Scanner[/B][/SIZE]
[SIZE=5]Scan Abertis, T2-MI & Multistream channels on OpenATV — Arabic, French, English and German UI[/SIZE]
[SIZE=4]Version 1.6.18 — no OSCam, no ready-made channel lists[/SIZE][/CENTER]

[B]New in 1.6.18 | Eutelsat 5W catalog v17 (pilot/roll-off) and scan signal diagnostics[/B]
[LIST]
[*]Catalog v17 sets the exact DVB-S2 pilot and roll-off values for the Eutelsat 5W MIS/PLS streams and the 11461 H radio carrier (12648 V: 0.20/On, 12732 V: 0.35/On, Italian RAI MIS carriers: 0.20/On, radio: 0.20/Off). Some tuners cannot lock MIS/PLS when pilot/roll-off are set to auto/unknown. Upgrading from v16 corrects matching catalog entries while preserving custom transponders.
[*]Each completed scan now logs frontend lock state and signal readings, so a 0-service result can be distinguished between no tuner lock (reception/tuner/MIS support) and a locked carrier with no services.
[*]SatFinder now falls back to a free DVB-S tuner when the selected satellite is not in the image tuner configuration, matching the scanner's tuner selection and avoiding a false `No free satellite tuner` hint on satellites that still scan normally.
[/LIST]

[B]New in 1.6.17 | OpenPLi SatFinder/Test Signal tuning and focus fixes[/B]
[LIST]
[*]SatFinder and Test Signal now build integer frontend parameters and pass them through `tuneSatObj`. OpenPLi's `TuneTest.Tuner.tune` multiplies the MHz tuple directly without `int()`, which made SWIG reject the frequency as a non-unsigned-int and showed `Tuner unavailable`; OpenATV retains the same behavior.
[*]The satellite list, scanner channel list and TP Manager now set focus even when `MenuList.enableAutoNavigation` is absent on the image, removing the repeated `focus failed: 'MenuList' object has no attribute 'enableAutoNavigation'` log entries.
[/LIST]

[B]New in 1.6.16 | Fix Astra-SM unusable-file popup on 32-bit ARM (VU+ Duo 4K SE / OpenATV 8.1)[/B]
[LIST]
[*]On 32-bit ARM the bundled private Astra runtime is now detected before validating legacy image files, so a non-executable `/etc/astra/scripts/abertis` no longer raises the Astra-SM error popup every time the plugin opens.
[*]Other architectures keep the existing file validation and provisioning behavior.
[/LIST]

[B]New in 1.6.15 | Catalog v16: all available Multistream streams from KingOfSat[/B]
[LIST]
[*]Eutelsat 5W: added 19 MIS streams from KingOfSat on 12535.5 H (1, 4, 9), 12564 V (1, 3, 5, 11, 21), 12585 H (1, 11), 12606 V (4; Stream 5 remains T2-MI), 12627 H (1, 2, 3, 5) and 12690 V (1, 7, 8, 10).
[*]Eutelsat 9E: added 19 Italian MIS streams on 12111 V (1, 3, 4), 12149 V (1, 2), 12226.4 V (16, 19, 20), 12303.1 V (21, 22), 12341 V (33, 35, 36), 12379.5 V (18, 24, 25) and 12466.1 V (12, 13, 23), retaining the verified streams already present.
[*]Eutelsat 16E: added 12537.3 V stream 3 (QPSK 13917 3/4, PLS Gold 210115).
[*]Catalog upgraded automatically from v15 to v16 (89 transponders) while preserving manual/custom entries; existing T2-MI carriers and parameters were kept.
[*]Reception requires a tuner supporting Multistream MIS and the relevant beam coverage.
[/LIST]

[B]New in 1.6.14 | Catalog v15: Eutelsat 5W French Multistream and radio[/B]
[LIST]
[*]Added 12648 V 29500 8/9 8PSK — PLS Gold 121212: MIS Stream 1 and Stream 2.
[*]Added 12732 V 29500 8/9 8PSK — PLS Gold 50416: MIS Streams 1, 4 and 6. Current KingOfSat lists 12732 V rather than 12739 V.
[*]Added 11461 H (11460.80) 5780 3/4 DVB-S2 QPSK — NRJ / towerCast radio, which is a regular DVB-S2 service rather than Multistream.
[*]Automatic catalog upgrade from v14 to v15 preserves manual or customized transponders.
[*]Reception requires a tuner supporting Multistream MIS and the relevant beam coverage; scanning uses the catalog PLS and stream values.
[/LIST]

[B]New in 1.6.13 | Fix 4.8E T2-MI transponder scan returning 0 services[/B]
[LIST]
[*]Outer scans no longer pass T2-MI PLP/PID fields to eComponentScan. OpenATV forwards `t2mi_plp_id` to the driver; on some tuners (reported on Uclan/OpenATV with 4.8E 12073 H) this switches hardware T2-MI mode, so the frequency locks but no PAT/SDT services are returned. The plugin now forces normal TS mode for scanning; T2-MI extraction still uses the catalog PLP/PID in Astra.
[*]SatFinder and manual TP tuning keep their T2-MI controls.
[/LIST]

[B]New in 1.6.12 | Repair non-UTF-8 lamedb bytes (SetPicon crash)[/B]
[LIST]
[*]Scans can leave a Latin-1 degree byte (0xB0) in a lamedb provider line such as `p:DVB-S2 8PSK 12584V 330.0°E`. Plugins that read lamedb as UTF-8 (for example SetPicon on OpenPLi) then crash with UnicodeDecodeError.
[*]The plugin now repairs stray Latin-1 bytes in lamedb to valid UTF-8 on startup, after a scan reports done, and before updating feed services. Valid UTF-8 text is not changed; the lamedb backup is taken after repair.
[*]No changes to scanning, bouquets, satellite selection or TP Manager.
[/LIST]

[B]New in 1.6.11 | OpenPLi channel-list follow fix[/B]
[LIST]
[*]When new channel rows are added during scanning, the channel list now scrolls to the newest row on OpenPLi as well, using the compatible fallback when the OpenATV bottom helper is absent.
[/LIST]

[B]New in 1.6.10 | OpenPLi 10.0 / Python 3.12 compatibility[/B]
[LIST]
[*]Fixed a crash when opening the plugin on images whose MenuList lacks the OpenATV helper methods (reported on OpenPLi 10.0 with Python 3.12): list navigation and selection now fall back to getSelectionIndex/moveToIndex and up/down/pageUp/pageDown.
[*]OpenATV, Egami and old images keep using the same satellite list, OK direct scan, TP Manager and language behavior.
[/LIST]

[B]New in 1.6.9 | Full satellite list and direct scanning[/B]
[LIST]
[*]All satellites appear on first launch after upgrading, including previously hidden ones. Highlight a satellite and press OK to open the scan screen and start scanning it.
[*]Removed checkboxes. Show / hide satellites displays Visible or Hidden and saves new preferences.
[*]Press OK on "Find data PIDs in lamedb" to run detection once without affecting subsequent scans.
[/LIST]

[B]New in 1.6.7 | Remove ON/OFF and scan directly with OK[/B]
[LIST]
[*]Removed the ON/OFF toggles and multi-select from the satellite screen: the list just shows satellites, and pressing OK on the highlighted satellite enters scanning all its transponders directly (Green does the same for the highlighted satellite).
[*]No chosen-satellite state is saved and the list is never collapsed to one satellite; reopening the plugin shows all visible satellites, and old checked/selected state is ignored automatically.
[*]Show / hide satellites: choose it in the tools list, press OK on a satellite to toggle visibility, then OK on "Done" or Back to save. Hidden satellites stay out of the normal list.
[*]In TP Manager: OK on a transponder starts scanning directly, Blue edits it (Edit), Yellow syncs Enosat and MENU restores defaults.
[*]No catalog changes (remains v14) and no OSCam dependency. This release corrects the 1.6.6 satellite-screen behaviour.
[/LIST]

[B]New in 1.6.5 | Fix same-PID transponders overwriting each other[/B]
[LIST]
[*]Fixed a transponder disappearing when scanning another transponder on the same satellite: on 39°E both 11760 H and 11779 H use outer PID 4096, and several 4.8°E muxes use 4096/4097. The plugin identified the playback route by PID alone, so scanning the second transponder replaced the first route. Each transponder now gets a unique route and Lua identifier based on satellite, frequency and polarity in both astra.conf and the bouquet.
[*]Scanning multiple transponders on the same satellite now keeps the channels of all of them, and partial scans preserve routes belonging to other transponders.
[*]Automatic upgrade from old PID-only configs: rescanning a previously stored transponder replaces its legacy block with the new unique route while a saved transponder sharing the same PID stays active.
[*]No catalog changes (remains v14) and no OSCam dependency; channel names come from live broadcast tables and keys from SoftCam.Key with the existing fallback.
[/LIST]

[B]New in 1.6.4 | Restore RGE2 UHD channels on Hispasat 30°W[/B]
[LIST]
[*]Fixed missing UHD channels: 12583 V is an Abertis-encapsulated T2-MI carrier and needs the Abertis pipe before make_t2mi_decap again (restored only for this type).
[*]Direct standard T2-MI carriers (16°E Vidi TV, 39°E Cyprus DTT, 4.8°E Megogo) keep the direct input path without the pipe.
[/LIST]

[B]New in 1.6.3 | Correct tuner selection on multi-tuner receivers[/B]
[LIST]
[*]Fixed scan and signal test tuner selection to use a DVB-S tuner configured for the target satellite instead of always using the first tuner (feid=0).
[*]Example: on a DM920 with tuner A for Badr/Astra 19°E/Hotbird/Nilesat and tuner B for Hispasat 30°W, scanning 30°W now uses tuner B.
[*]If no tuner lists the target satellite, the plugin falls back to the first tuner as before.
[/LIST]

[B]New in 1.6.2 | Standard T2-MI extraction fix and updated 16°E / 39°E transponders[/B]
[LIST]
[*]Fixed T2-MI extraction on 16.0°E and 39.0°E: the scanner now feeds the streamserver transport stream directly to make_t2mi_decap, without the extra Abertis pipe that produced 0 Kbit/s.
[*]Updated 16.0°E 11402 V (Vidi TV): 17500 — 3/4 — 8PSK — PLP 0 — PID 4095.
[*]Updated 39.0°E to 11760 H and 11779 H (Cyprus DTT): 16515 — 5/6 — 8PSK — PLS Gold 242133 — PLP 0 — PID 4096.
[*]Set Roll-off 0.20 and Pilot On for these three transponders, with automatic catalog upgrade to v14.
[/LIST]

[B]New in 1.6.1 | Italian Multistream on Eutelsat 9B 9°E[/B]
Thanks to samirson75 for suggesting these three catalog entries. All use PLS Gold 262140:
[LIST]
[*]12226.40 V — 31400 — 2/3 — 16APSK — ISI 14
[*]12303.10 V — 31400 — 8/9 — 8PSK — ISI 15
[*]12466.10 V — 41950 — 2/3 — 16APSK — ISI 17
[/LIST]
Reception requires Italy beam coverage and a tuner supporting MIS and the specified modulation. Channel names come from the live scan.

[B]New in 1.6.0 | Satellite selection and MEGOGO SPORT discovery[/B]
[LIST]
[*]In TP Manager → Add or Edit, use the arrows to select a satellite instead of typing its orbital position. The offline list combines 209 OpenPLi entries with receiver and catalog positions.
[*]On Astra 4A 4.8°E, scan 12073 H 30000 2/3. The scanner keeps ordinary channels and extracts T2-MI services (PLP 0, PID 4096) when SoftCam.Key contains the correct BISS key for carrier SID 800.
[*]Ukrainian names are decoded from the live broadcast. After you confirm Save with Green, EXIT no longer cancels the save while playback starts.
[/LIST]

[B]New in 1.5.21 | Align the dish and test transponders in one screen[/B]
Thanks to حميد الناظور for suggesting a live signal meter.
[LIST]
[*]Press Yellow on the satellite selection screen to open [B]SatFinder[/B]. Left/right changes satellite; up/down changes transponder.
[*]Watch SNR, AGC and lock live. The driver may also provide dB. A ~ indicates an estimate.
[*]Inside SatFinder, press Yellow to enable the double chime. It sounds only on lock and repeats faster as SNR increases. Sound is off by default and your choice is saved.
[*]Blue lets you try a manual transponder without editing the catalog.
[*]Green tests the selected satellites. After the test, press Green on the main screen to scan only the transponders that locked.
[/LIST]

[B]Hello everyone,[/B]

I would like to share [B]Abertis / T2Mi Scanner[/B], a free Enigma2 plugin whose source is published on GitHub. It receives and scans Abertis services on Hispasat 30.0W, plus T2-MI and Multistream services on several satellites, and builds ready-to-use Favourites bouquets.

The plugin does not rely on prepared channel lists. It tunes the transponders, decapsulates T2-MI/MIS, reads the live SDT/PMT tables, and validates that every service really carries audio or video before adding it. That is why it never adds fake channels.

[B]Developer:[/B] prof-abdo / KingCS © 2026

[COLOR=red][SIZE=5][B]No OSCam required — channels play without OSCam[/B][/SIZE][/COLOR]

BISS descrambling is built into the plugin through its own private Astra instance on port 9997, and keys are read directly from SoftCam.Key. OSCam does not need to be installed, started or restarted. If OSCam is already present, the plugin adds automatic ignore rules for the Abertis services to avoid conflicts, without touching or restarting OSCam.

[COLOR=red][SIZE=5][B]No ready-made or hand-edited channel lists[/B][/SIZE][/COLOR]

The plugin performs the scan itself, reads channel names exactly as broadcast in the live SDT tables, validates PMT and real media, then builds the bouquet automatically. No prepared channel file, no StreamRelay bouquet and no manual editing are required.

[HR][/HR]

[SIZE=5][B]Key features[/B][/SIZE]

[LIST]
[*][B]Live discovery with validation:[/B] a service is added only when it has a live SDT name and real audio/video.
[*][B]Live channel names:[/B] names are read from the broadcast SDT, with no prepared or hand-edited lists.
[*][B]Fast scan:[/B] reuses exact carrier references to skip Enigma2's long SDT wait, and falls back to a native scan when nothing validates.
[*][B]Deep scan:[/B] fresh tuning and longer captures for difficult transponders.
[*][B]Real resolution:[/B] video dimensions are measured from the stream with ffprobe, for accurate UHD / HD / SD classification.
[*][B]Quality markers:[/B] UHD / 4K, HD, SD and Radio sections, optional.
[*][B]Separate radio bouquet:[/B] radio stations in their own alphabetical bouquet.
[*][B]Keep order:[/B] your manual order survives rescans; new channels are appended.
[*][B]Review before saving:[/B] Save, Retry failed PIDs or Discard.
[*][B]Smart retry:[/B] only failed PIDs are re-read, successful channels are kept.
[*][B]Backups:[/B] three complete pre-scan snapshots with one-click restore.
[*][B]Integrated BISS:[/B] private Astra on port 9997, keys from SoftCam.Key, no OSCam restart.
[*][B]MIS and T2-MI support:[/B] including Badr 26.0E MIS services.
[*][B]Multilingual UI:[/B] Arabic, French, English and German (plugin language only).
[*][B]Automatic updates:[/B] daily, with manual update and ON/OFF control.
[/LIST]

[HR][/HR]

[SIZE=5][B]Screenshots[/B][/SIZE]

[SIZE=4]Satellite selection[/SIZE]
[IMG]https://raw.githubusercontent.com/prof-abdo/Abertis-T2Mi-Scanner/main/docs/screenshots/english/01-satellites.png[/IMG]

[SIZE=4]Settings and developer credit[/SIZE]
[IMG]https://raw.githubusercontent.com/prof-abdo/Abertis-T2Mi-Scanner/main/docs/screenshots/english/02-settings.png[/IMG]

[SIZE=4]Scan and bouquet options[/SIZE]
[IMG]https://raw.githubusercontent.com/prof-abdo/Abertis-T2Mi-Scanner/main/docs/screenshots/english/03-options.png[/IMG]

[SIZE=4]Live scan[/SIZE]
[IMG]https://raw.githubusercontent.com/prof-abdo/Abertis-T2Mi-Scanner/main/docs/screenshots/english/04-scan.png[/IMG]

[SIZE=4]Scan report before saving[/SIZE]
[IMG]https://raw.githubusercontent.com/prof-abdo/Abertis-T2Mi-Scanner/main/docs/screenshots/english/05-report.png[/IMG]

[SIZE=4]Transponder manager[/SIZE]
[IMG]https://raw.githubusercontent.com/prof-abdo/Abertis-T2Mi-Scanner/main/docs/screenshots/english/06-transponders.png[/IMG]

[SIZE=4]Backups and restore[/SIZE]
[IMG]https://raw.githubusercontent.com/prof-abdo/Abertis-T2Mi-Scanner/main/docs/screenshots/english/07-restore.png[/IMG]

[HR][/HR]

[SIZE=5][B]Requirements[/B][/SIZE]

[LIST]
[*]Enigma2 receiver running OpenATV or a compatible OE-A image.
[*]Root access and an internet connection during installation.
[*]ARM 32-bit and ARM64 receivers are supported. Version 1.5.21 bundles a complete private Astra SM runtime for 32-bit ARM (BISS/T2-MI and its libraries), so no image `astra-sm` package is needed. MIPS uses the matching `astra-sm` files from the image feed.
[*]Tested on a [B]Dreambox Two[/B] with [B]OpenATV 8.1 beta[/B] (ARM64).
[/LIST]

[HR][/HR]

[SIZE=5][B]Installation methods[/B][/SIZE]

[B]Method 1 — Automatic installer (recommended):[/B]

Open Telnet or SSH as root and run:

[CODE]wget -qO- https://raw.githubusercontent.com/prof-abdo/Abertis-T2Mi-Scanner/main/installer.sh | /bin/sh[/CODE]

The installer:
[LIST]
[*]Selects the latest stable GitHub release.
[*]Verifies the IPK SHA-256 before installation.
[*]Upgrades without deleting your bouquets or settings.
[*]Skips installation when the same or a newer version is already installed.
[/LIST]

[B]Method 2 — Manual IPK (FTP or USB):[/B]

[LIST=1]
[*]Download the IPK from the releases page:
https://github.com/prof-abdo/Abertis-T2Mi-Scanner/releases/latest
[*]Copy it to /tmp over FTP, or place it on a USB stick.
[*]Install it as root, replacing the filename with your version:
[/LIST]

[CODE]opkg install /tmp/enigma2-plugin-systemplugins-abertisscanner_1.6.18_all.ipk[/CODE]

From a USB stick:

[CODE]opkg install /media/usb/enigma2-plugin-systemplugins-abertisscanner_1.6.18_all.ipk[/CODE]

[B]Method 3 — Image local installer (image dependent):[/B]

[LIST=1]
[*]Place the IPK on a USB stick.
[*]Open Setup → Software management → Advanced options → Install local extension (or Install IPK).
[*]Select the file and confirm.
[/LIST]

[B]Method 4 — Update from inside the plugin:[/B]

[LIST=1]
[*]Open the plugin, then MENU → Update.
[*]Choose Update now, or make sure Auto updates is ON.
[*]Restart the GUI after the update.
[/LIST]

[B]Optional checksum check:[/B]

[CODE]sha256sum /tmp/enigma2-plugin-systemplugins-abertisscanner_1.6.18_all.ipk[/CODE]

Compare the result with the digest published on the release page.

[B]After installation:[/B]
[LIST]
[*]Restart the GUI from Menu → Standby/Restart → Restart GUI, or from Telnet:
[/LIST]

[CODE]init 4; sleep 2; init 3[/CODE]

[LIST]
[*]Open the plugin from the Extensions menu.
[*]Enable automatic updates if you want them.
[/LIST]

[B]Notes:[/B]
[LIST]
[*]Do not uninstall the previous package manually before upgrading: its removal hook deletes generated bouquets.
[*]Make sure there is enough free space in /tmp and internal storage.
[*]If opkg reports an error, refresh the package lists first:
[/LIST]

[CODE]opkg update[/CODE]

[LIST]
[*]A GUI restart is required after an update to load the new version.
[/LIST]

[HR][/HR]

[SIZE=5][B]How to use[/B][/SIZE]

[LIST=1]
[*]Open the plugin from the Extensions menu.
[*]Choose a satellite with the arrows and press OK to scan all its transponders directly (Green also scans the highlighted satellite).
[*]To hide/show satellites, choose "Show / hide satellites", toggle with OK, then press OK on "Done" or Back; "Show all satellites" restores every hidden satellite at once.
[*]Optionally test the signal with the Yellow button.
[*]Press Green to scan.
[*]Review the report: Save, Retry failed PIDs or Discard.
[*]The bouquet appears in Favourites, named after the satellite, e.g. Abertis | 30.0W.
[*]In TP Manager: OK starts scanning the selected transponder directly, Blue edits it and Yellow syncs Enosat.
[/LIST]

[B]Satellite selection buttons:[/B]
[LIST]
[*]Red: Close (Back while managing hidden satellites)
[*]Green: Scan
[*]Yellow: SatFinder → Green: Test Signal
[*]Blue: TP Manager
[*]MENU: Settings
[/LIST]

[SIZE=5][B]Scan and bouquet options[/B][/SIZE]

[LIST]
[*][B]Deep scan:[/B] fresh tuning and longer captures.
[*][B]Markers:[/B] split the bouquet into UHD / 4K, HD, SD and Radio.
[*][B]TV A-Z:[/B] alphabetical order, disables markers.
[*][B]Separate radio:[/B] radio stations in their own bouquet.
[*][B]Keep order:[/B] preserve your manual order, append new channels.
[/LIST]

[HR][/HR]

[SIZE=5][B]Real results on Hispasat 30.0W[/B][/SIZE]

On a Dreambox Two with OpenATV 8.1:

[LIST]
[*]Transponders: 12/12
[*]Successful PIDs: 37/56
[*]Duration: about 9:42 for a fast full scan (down from 15:46 in older builds)
[*]Services: 259
[/LIST]

[LIST]
[*]UHD / 4K: 4
[*]HD: 86
[*]SD: 3
[*]Radio: 166
[/LIST]

La 1 UHD was verified playing at 3840×2160 directly from the generated bouquet.

[HR][/HR]

[SIZE=5][B]Included satellites[/B][/SIZE]

[LIST]
[*]Hispasat 30.0W — Abertis
[*]Badr 26.0E — MIS
[*]Astra 4A 4.8E — Abertis
[*]Astra 3B 23.5E — Abertis
[*]Express AM8 14.0W — Abertis
[*]Eutelsat 9B 9.0E — T2-MI / MIS
[*]Eutelsat 16A 16.0E — T2-MI
[*]Thor 0.8W — T2-MI
[*]Atlantic Bird 3 5.0W — T2-MI
[/LIST]

Transponders can be synchronised from Enosat, or added and edited manually in the TP Manager.

[HR][/HR]

[SIZE=5][B]Important notes[/B][/SIZE]

[LIST]
[*]Scanning stops live playback temporarily because it needs the tuner.
[*]A scan cannot start while a recording or another scan is running.
[*]No keys are included. The plugin uses the BISS keys already present in your SoftCam.Key.
[*]Encrypted services without a valid key are reported as failed PIDs and are not added as channels.
[*]PIDs 801 and 8009 on Hispasat carry a private data stream only, with no SDT names and no audio/video, so they are not added.
[*]OSCam is not required: the plugin plays channels through its own Astra and SoftCam keys.
[*]A GUI restart is required after an update.
[*]The plugin language is independent from the image language.
[/LIST]

[SIZE=5][B]FAQ[/B][/SIZE]

[B]No signal?[/B]
Run the signal test with Yellow and check your dish and transponder settings.

[B]A channel does not play?[/B]
Wait a few seconds after saving; the plugin restarts its playback service. Make sure the BISS key exists in SoftCam (not in OSCam).

[B]Fewer channels than expected?[/B]
Try Deep scan, or rescan a single transponder from the TP Manager.

[B]Do I need OSCam?[/B]
No. The plugin works and plays channels without OSCam, using its own Astra and SoftCam keys.

[B]Do I need a prepared channel list or StreamRelay?[/B]
No. The plugin scans by itself, reads names from the live SDT and builds the bouquet automatically.

[B]Automatic updates not working?[/B]
Check the internet connection and confirm that Auto updates is ON under MENU → Update.

[HR][/HR]

[SIZE=5][B]Changelog highlights[/B][/SIZE]

[LIST]
[*][B]1.6.5:[/B] Unique per-transponder routes for feeds sharing an outer PID (e.g. 39°E and 4.8°E), with partial-scan retention and legacy config upgrade.
[*][B]1.6.7:[/B] Remove ON/OFF from the satellite screen and scan directly with OK, hide/show satellites, and direct transponder scan in TP Manager (Edit on Blue).
[*][B]1.6.8:[/B] Fix OK in the satellite screen, show/hide markers and 30W recovery, with a "Show all satellites" action.
[*][B]1.6.9:[/B] Restore the full list once, remove checkboxes and run auto-detection directly.
[*][B]1.6.10:[/B] Fix OpenPLi 10.0 / Python 3.12 MenuList API compatibility crash.
[*][B]1.6.11:[/B] Follow new channel rows to the bottom on OpenPLi using a fallback.
[*][B]1.6.12:[/B] Repair stray Latin-1 bytes in lamedb to UTF-8 to avoid SetPicon errors.
[*][B]1.6.13:[/B] Keep outer scans in normal TS mode so OpenATV/Uclan T2-MI transponders (4.8E 12073 H) return services.
[*][B]1.6.14:[/B] Catalog v15 adds Eutelsat 5W French Multistream streams and 11461 H radio.
[*][B]1.6.15:[/B] Catalog v16 adds all KingOfSat Multistream streams for 5W, 9E and 16E (89 transponders total).
[*][B]1.6.16:[/B] Fix Astra-SM unusable helper popup on 32-bit ARM images.
[*][B]1.6.17:[/B] Fix OpenPLi SatFinder/Test Signal float-frequency tuning and focus fallback.
[*][B]1.6.18:[/B] Catalog v17 fixes Eutelsat 5W MIS pilot/roll-off, adds scan signal log and SatFinder tuner fallback.
[*][B]1.6.4:[/B] Restore the Abertis pipe for the 12583 V UHD T2-MI feed while keeping standard T2-MI direct.
[*][B]1.6.3:[/B] Select the DVB-S tuner configured for the target satellite on multi-tuner receivers.
[*][B]1.6.2:[/B] Direct T2-MI extraction on 16°E and 39°E, updated carrier parameters and catalog v14.
[*][B]1.6.1:[/B] Italian MIS streams 14, 15 and 17 on Eutelsat 9B.
[*][B]1.6.0:[/B] OpenPLi satellite picker, Astra 4A RRT discovery, Cyrillic names, save protection and preserved direct playback routes after partial scans.
[*][B]1.5.21:[/B] SatFinder and Test Signal now share the Yellow button, with manual tuning and an optional double chime that speeds up with signal quality.
[*][B]1.5.17:[/B] reduced peak memory use on 32-bit receivers: two concurrent inputs, one ffprobe at a time and automatic probe skipping when available memory is low.
[*][B]1.5.16:[/B] fix "radio channels only" on 32-bit ARM images (Vu+ Zero 4K, Zgemma H9S, Uno SE and others): the plugin now bundles its own complete Astra SM runtime with BISS, T2-MI and private libraries instead of relying on the old image-feed astra-sm build without BISS decryption.
[*][B]1.5.15:[/B] correct the Megogo transponder to 12073 H 30000 2/3 T2-MI PLP 0 (PID 4096) and retire the wrong 12072 entry automatically.
[*][B]1.5.14:[/B] add Astra 4A 12072 H 30000 (Megogo), support normal DVB-S/S2 transponders, and merge new shipped transponders once per catalog version.
[*][B]1.5.13:[/B] robust Astra-SM provisioning on 32-bit and 64-bit images (direct IPK extraction), a clear reason when Astra files are missing, and extra OpenBH/OpenPLI guards.
[*][B]1.5.11:[/B] HDR channels are grouped with UHD / 4K.
[*][B]1.5.10:[/B] developer credit prof-abdo / KingCS and Copyright © 2026 inside the plugin.
[*][B]1.5.9:[/B] complete Arabic interface, right-aligned Arabic scan report, localization test.
[*][B]1.5.7:[/B] keep the viewer's manual bouquet order.
[*][B]1.5.6:[/B] separate radio bouquet.
[*][B]1.5.5:[/B] readable regional radio names and duplicate removal.
[*][B]1.5.4:[/B] faster scans, review before saving, backups and the Telemadrid fix.
[*][B]1.5.0–1.4.x:[/B] real resolution, quality markers, MIS/T2-MI support, automatic updates.
[/LIST]

[HR][/HR]

[SIZE=5][B]Links[/B][/SIZE]

[LIST]
[*]GitHub: https://github.com/prof-abdo/Abertis-T2Mi-Scanner
[*]Latest release: https://github.com/prof-abdo/Abertis-T2Mi-Scanner/releases/latest
[/LIST]

[HR][/HR]

[SIZE=5][B]Disclaimer[/B][/SIZE]

This plugin is a scanning and reception tool for personal and educational use. It does not contain keys or any means to bypass conditional access systems. Users are responsible for respecting the laws and broadcasting rights in their country.

[HR][/HR]

[SIZE=5][B]Credits[/B][/SIZE]

[B]Developed by:[/B] prof-abdo / KingCS © 2026

Thanks to the OpenATV community, the Ciefp project for transponder data and Astra assets, and everyone who helped testing.

[I]Enjoy, and keep the copyright notice.[/I]
