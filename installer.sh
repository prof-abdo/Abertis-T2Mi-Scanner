#!/bin/sh
# Abertis / T2Mi Scanner for OpenATV. Run as root on the receiver.
set -eu

repo=prof-abdo/Abertis-T2Mi-Scanner
package=enigma2-plugin-systemplugins-titaniumabertis

fail() { echo "Abertis / T2Mi Scanner: $*" >&2; exit 1; }
idle() {
    [ ! -e /tmp/titaniumabertis.scan.lock ] || fail "Scan in progress. Try again after it finishes."
}

[ "$(id -u)" = 0 ] || fail "Run as root."
for cmd in opkg wget python3 sha256sum mktemp; do
    command -v "$cmd" >/dev/null || fail "Missing command: $cmd"
done
[ -d /usr/lib/enigma2/python/Plugins/SystemPlugins ] || fail "OpenATV Enigma2 required."
case "$(uname -m)" in
    aarch64|arm64|arm*|mips*) ;;
    *) fail "Unsupported receiver architecture." ;;
esac
idle
# Resolve the version and checksum together so a new release during the
# download cannot change which file is verified.
echo "Checking the latest stable Abertis / T2Mi Scanner release..."
release=$(wget -q -T 30 -t 2 -O - "https://api.github.com/repos/$repo/releases/latest" |
    python3 -c '
import json, re, sys
try:
    release = json.load(sys.stdin)
    tag = re.fullmatch(r"v([0-9]+\.[0-9]+\.[0-9]+)", release["tag_name"])
    if not tag or release.get("prerelease") or release.get("draft"):
        sys.exit(1)
    version = tag.group(1)
    name = sys.argv[1] + "_" + version + "_all.ipk"
    asset, = [a for a in release["assets"] if a["name"] == name]
    digest = re.fullmatch(r"sha256:([0-9a-f]{64})", asset["digest"])
    if not digest:
        sys.exit(1)
    print(version, digest.group(1))
except (KeyError, TypeError, ValueError):
    sys.exit(1)
' "$package") || fail "Could not verify the latest GitHub release. Try again later."
version=${release% *}
sha256=${release#* }
file="${package}_${version}_all.ipk"
url="https://github.com/$repo/releases/download/v${version}/${file}"
packages=$(opkg list-installed "$package") || fail "Cannot read installed packages."
installed=$(echo "$packages" | awk -v pkg="$package" '$1 == pkg { print $3; exit }')
if [ "${1:-}" = "--stage" ] && [ -z "$installed" ]; then
    fail "Scanner is no longer installed."
fi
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
if [ "${1:-}" = "--stage" ]; then
    mv "$dir/$file" "$2/scanner.ipk"
    exit 0
fi
opkg install "$dir/$file"
echo "Restart the GUI, then open Abertis / T2Mi Scanner in Plugins."
