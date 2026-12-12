#!/bin/sh
# Abertis / T2Mi Scanner for OpenATV. Run as root on the receiver.
set -eu

repo=prof-abdo/Abertis-T2Mi-Scanner
package=enigma2-plugin-systemplugins-abertisscanner
plugin=/usr/lib/enigma2/python/Plugins/SystemPlugins/Abertis
previous=

fail() { echo "Abertis / T2Mi Scanner: $*" >&2; exit 1; }
idle() {
    [ ! -e /tmp/abertisscanner.scan.lock ] || fail "Scan in progress. Try again after it finishes."
    [ -z "$previous" ] || [ ! -e "/tmp/$previous.scan.lock" ] || fail "Scan in progress. Try again after it finishes."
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
# Discover the previous package from its owned files, not a fixed version.
if [ "${1:-}" != "--stage" ] && [ -f "$plugin/plugin.py" ]; then
    owner=$(opkg search "$plugin/plugin.py" | awk 'NR == 1 {print $1}')
    case "$owner" in
        "$package")
            # Resume if power was lost after opkg transferred the files.
            for init in /etc/init.d/astra-*abertis; do
                [ -f "$init" ] || continue
                candidate=${init##*/astra-}
                old="enigma2-plugin-systemplugins-$candidate"
                if opkg files "$old" 2>/dev/null | grep -Fxq "/usr/lib/$candidate/scripts/abertis"; then
                    previous=$candidate
                    break
                fi
            done
            ;;
        enigma2-plugin-systemplugins-*abertis)
            previous=${owner#enigma2-plugin-systemplugins-}
            opkg files "$owner" | grep -Fxq "/etc/init.d/astra-$previous" ||
                fail "Unrecognized scanner package."
            ;;
        *) fail "Cannot verify ownership of the existing scanner." ;;
    esac
fi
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
    if [ -n "$previous" ]; then
        idle
        python3 "$plugin/migrate.py" "$previous"
        echo "Migration complete. Restart the GUI."
        exit 0
    fi
    echo "Abertis / T2Mi Scanner $installed already installed."
    exit 0
fi

dir=$(mktemp -d /tmp/scanner.XXXXXX)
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
if [ -n "$previous" ]; then
    # Transfer the shared plugin files before retiring the old package.
    opkg --force-overwrite install "$dir/$file"
    idle
    python3 "$plugin/migrate.py" "$previous"
else
    opkg install "$dir/$file"
fi
echo "Restart the GUI, then open Abertis / T2Mi Scanner in Plugins."
