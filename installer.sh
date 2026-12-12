#!/bin/sh
# Abertis / T2Mi Scanner for OpenATV. Run as root on the receiver.
set -eu

version=1.0.48
package=enigma2-plugin-systemplugins-titaniumabertis
file="${package}_${version}_all.ipk"
url="https://github.com/prof-abdo/Abertis-T2Mi-Scanner/releases/download/v${version}/${file}"
sha256=d828fe2c1179adbd5661c103fcee232320a192a875208db2b2954a4321b3d292

fail() { echo "Abertis / T2Mi Scanner: $*" >&2; exit 1; }
idle() {
    [ ! -e /tmp/titaniumabertis.scan.lock ] || fail "Scan in progress. Try again after it finishes."
}

[ "$(id -u)" = 0 ] || fail "Run as root."
for cmd in opkg wget sha256sum mktemp; do
    command -v "$cmd" >/dev/null || fail "Missing command: $cmd"
done
[ -d /usr/lib/enigma2/python/Plugins/SystemPlugins ] || fail "OpenATV Enigma2 required."
case "$(uname -m)" in
    aarch64|arm64|arm*|mips*) ;;
    *) fail "Unsupported receiver architecture." ;;
esac
idle
installed=$(opkg list-installed "$package" | awk -v pkg="$package" '$1 == pkg { print $3; exit }')
if [ -n "$installed" ] && opkg compare-versions "$installed" '>=' "$version"; then
    echo "Abertis / T2Mi Scanner $installed already installed."
    exit 0
fi

dir=$(mktemp -d /tmp/titanium.XXXXXX)
trap 'rm -f "$dir/$file"; rmdir "$dir"' EXIT
trap 'exit 1' HUP INT TERM
echo "Downloading Abertis / T2Mi Scanner $version..."
wget -q -T 30 -t 2 -O "$dir/$file" "$url" || fail "Download failed."
echo "$sha256  $dir/$file" | sha256sum -c - || fail "Invalid IPK checksum."
idle
opkg install "$dir/$file"
echo "Restart the GUI, then open Abertis / T2Mi Scanner in Plugins."
