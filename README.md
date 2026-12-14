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
Keep the receiver online during first launch. The scanner checks for five
system Astra files, installs missing components and preserves existing files.
Playback uses its own configuration on port 9997.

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
`/tmp/abertisscanner.log` for `Astra-SM missing`. The scanner now unpacks
the image's `astra-sm` package directly and installs the Abertis helper even
when the package manager rejects the offline architecture. On 32-bit images
you can also run `opkg install astra-sm` and restart the GUI.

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

Select satellites with **OK**, check signal with **Yellow**, start scanning
with **Green** or manage transponders with **Blue**.

### Scan and review

Under **MENU → Scan & bouquets**, leave **Deep scan** off for fast discovery
or enable it for fresh tuning and longer captures. The scanner uses `ffprobe`
when available to read dimensions from captured video. If the sample has no
usable dimensions, it uses DVB signalling and the channel name.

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

Tested on Dreambox Two (ARM64) with OpenATV 8.1 beta. ARM and MIPS
receivers require compatible binaries in the image's `astra-sm` feed.

## Author

Developed by **prof-abdo / KingCS**. © 2026. Keep the copyright notice in
copies and derivative distributions.

## Development

Run `python -m unittest discover -s tests` to test the scanner.
Build with `python build_ipk.py`. To refresh the pinned runtime
assets from CiefpSettingsT2miAbertis, run `python tools/fetch_ciefp_astra.py`.
The archive URL, revision and checksums are recorded in
`AbertisScanner/usr/share/abertisscanner/astra-sm/SOURCE.json`.
