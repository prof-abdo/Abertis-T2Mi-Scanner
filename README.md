# Abertis / T2Mi Scanner

Scan live Abertis and T2-MI services on OpenATV and create a bouquet for
each satellite, sorted by UHD, HD, SD and radio. Channel names come from
the live SDT tables and every entry is validated against real media, so no
prebuilt or hand-edited channel list is required.

## Installation

Upgrading from a version before 1.4.0? Close the scanner and use the command
below once to migrate the package and its settings. Do not uninstall the
previous package first: its removal hook deletes generated bouquets.

Run the same command as root for a fresh install or an update. It selects
the latest stable GitHub release, checks the IPK's SHA-256 before installation
and skips installation if the same or a newer version is already installed:

```sh
wget -qO- https://raw.githubusercontent.com/prof-abdo/Abertis-T2Mi-Scanner/main/installer.sh | /bin/sh
```

Restart the GUI, then open **Plugins → Abertis / T2Mi Scanner**.
Playback uses its own configuration on port 9997. 32-bit ARM receivers
(OpenATV / OE-A 8.x, including Vu+ Zero 4K, Zgemma H9S and Vu+ Uno SE) use
the complete Astra SM runtime bundled inside the plugin, with BISS and T2-MI
support and its private libraries; no image feed package is needed. On other
architectures the scanner checks for five system Astra files, installs
missing components and preserves existing files.

### Manual IPK

Download the IPK from the
[latest release](https://github.com/prof-abdo/Abertis-T2Mi-Scanner/releases/latest),
copy it to `/tmp` or a USB stick, then install it as root and restart the GUI:

```sh
sha256sum /tmp/enigma2-plugin-systemplugins-abertisscanner_*_all.ipk
opkg install /tmp/enigma2-plugin-systemplugins-abertisscanner_*_all.ipk
```

Compare the digest with the one shown on the release page. Images that offer
a local-extension installer can also install the same file from
**Setup → Software management → Advanced options**.

### Missing TV channels (Astra-SM)

If a scan returns only native radio stations, check
`/tmp/abertisscanner.log` for `Astra-SM missing` or `no named services`.
OpenATV's 32-bit `astra-sm` feed build is an old Astra SM 0.2 package without
BISS decryption, so on 32-bit ARM the scanner now uses its own bundled
Astra SM runtime (including OpenSSL, libdvbcsa and libaio) from
`/usr/lib/abertisscanner/arm/`. Do not replace it with `opkg install
astra-sm`; restart the GUI after updating and run a normal scan. On other
architectures the scanner still unpacks the image's `astra-sm` package
directly and installs the Abertis helper even when the package manager
rejects the offline architecture.

### No OSCam required

Playback and BISS descrambling run inside the plugin's private Astra on
port 9997. Keys are read directly from `SoftCam.Key`; OSCam is never
installed, started or restarted. If OSCam is already present, the scanner
adds the Abertis SIDs to its ignore list without restarting it. Clear
channels play without any key, and encrypted ones only need the correct
BISS key in `SoftCam.Key`.

Press **MENU** on satellite selection for **About**, **Version**, **Language**
and **Update**. Choose English, French, Arabic or German with **OK**.
The language is saved for the scanner only. Under **Update**, select
**Update now** to check and install the latest stable release or use **OK**
on **Auto updates** to toggle daily checks.

**Auto updates** is on by default. The plugin checks one minute after GUI
startup and daily thereafter. It defers updates while the scanner is open,
during scans or recordings, and retries after 15 minutes. After a successful
update, restart the GUI at your convenience to load the new version.

Highlight a satellite and press **OK** or **Green** to scan it directly.
**Find data PIDs in lamedb** runs once when you press **OK**.
Version 1.6.9 restores the full satellite list once on upgrade. Use
**Show / hide satellites** to save new visibility preferences.
Press **Blue** for TP Manager, then **OK** to scan a transponder or **Blue** to edit it.

### SatFinder

Press **Yellow → SatFinder** on the satellite selection screen. Playback
pauses while the tuner measures the selected carrier. Left/right changes
satellite, up/down changes transponder, and OK retunes. Selection
tunes automatically using the receiver's satellite configuration.

**Green → Test Signal** checks reception with live meters. After a successful
test, the scanner filters the tested satellite to locked transponders.
Exit cancels without applying partial results.

Blue opens **Manual TP** (MHz, kSym/s, H/V, FEC, DVB-S/S2, modulation,
roll-off, pilot, MIS/PLS and T2-MI). Press green to try the settings
without editing the scan catalog. Set unused stream and PLP IDs to -1.
The screen shows lock, SNR and AGC; dB depends on the driver and `~`
marks an estimate. Yellow toggles the beep (off by default). It sounds
only on lock and speeds up with SNR. A continuous GStreamer DVB audio
stream keeps HDMI active between tones, with local WAV playback as fallback.
Red or Exit releases the tuner and restores playback. SatFinder also yields
the tuner when the next scheduled recording is within 90 seconds. The last selection
and sound setting are stored in `/etc/abertisscanner/satfinder.json`.

### Scan and review

Under **MENU → Scan & bouquets**, leave **Deep scan** off for fast discovery
or enable it for fresh tuning and longer captures. The scanner uses `ffprobe`
when available to read dimensions from captured video. The probe is
serialized and skipped automatically when available memory is low (for
example on 1 GB 32-bit ARM receivers) to reduce peak memory use; in that case
it uses DVB signalling, codecs and the channel name instead. If the sample has
no usable dimensions, it also falls back to DVB signalling and the channel
name.

**Markers** groups channels by UHD / 4K, HD, SD and Radio. Empty groups are
skipped. **TV A–Z** sorts TV alphabetically before radio and disables markers.
Settings apply when the next scan is saved.

Review the proposed totals before saving. **Green** saves, **Yellow** retries
failed inputs only, and **Red** discards the proposed bouquet. Previous
playable entries retained after a failed input are included in the totals.
**MENU → Restore** offers the last three pre-scan snapshots of scanner
bouquets and private playback routes. Restoring restarts private playback.

An AGC percentage prefixed with `~` is an SNR-based display estimate using
OpenATV's `FrontendInfo.getAGC` curve, not measured RF strength. It is only
shown with a tuner lock and usable SNR when the frontend does not provide
usable AGC (including the small counts returned by Si2166D/Si2169D).

Tested on Dreambox Two (ARM64) with OpenATV 8.1 beta and by community
testers on 32-bit ARM images. The bundled 32-bit ARM runtime requires glibc
2.33 or newer (OpenATV 8.x and current OE-A images). MIPS receivers use the
compatible binaries in the image's `astra-sm` feed.

## Author

Developed by **prof-abdo / KingCS**. © 2026. Keep the copyright notice in
copies and derivative distributions.

## Development

Run `python -m unittest discover -s tests` to test the scanner.
Build with `python build_ipk.py`. To refresh the pinned runtime
assets from CiefpSettingsT2miAbertis, run `python tools/fetch_ciefp_astra.py`.
The archive URL, revision and checksums are recorded in
`AbertisScanner/usr/share/abertisscanner/astra-sm/SOURCE.json`. The bundled
32-bit ARM runtime packages and checksums are recorded in
`AbertisScanner/usr/share/abertisscanner/astra-sm/OPENVISION-ARM.json`.
