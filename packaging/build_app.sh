#!/bin/bash
# Build dist/Tunescoop.app: the menu bar app with an embedded Python engine,
# for Apple silicon and Intel in one bundle. Also writes dist/Tunescoop.dmg,
# the disk image to attach to a release, and its SHA-256.
#
# Usage: packaging/build_app.sh
#
# Needs: Xcode or the Command Line Tools, network access on the first run,
# and Rosetta (to install the Intel engine on an Apple silicon Mac).
#
# Settings come from the environment:
#   SPOTIFY_REDIRECT_URI     default http://127.0.0.1:8888/callback; each
#                            person's Spotify app must list it
#   TUNESCOOP_BUNDLE_ID      default tw.tedlu.tunescoop
#   TUNESCOOP_SIGN_IDENTITY  codesign identity; default "-" (ad-hoc)
#   TUNESCOOP_UPDATE_REPO    GitHub repository the app checks for newer
#                            releases; default tedlu-tw/tunescoop, empty
#                            to leave the check out
#
# No Spotify client ID goes into the app, and .env is not read: everyone,
# including you, signs in with a Spotify app of their own, entered in the
# app.

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP_NAME="Tunescoop"
BUNDLE_ID="${TUNESCOOP_BUNDLE_ID:-tw.tedlu.tunescoop}"
SIGN_IDENTITY="${TUNESCOOP_SIGN_IDENTITY:--}"
MIN_MACOS="14.0"
ARCHS="arm64 x86_64"

# Embedded Python: python-build-standalone, pinned with checksums.
PY_RELEASE="20261201"
PY_VERSION="3.13.18"
PY_MINOR="3.13"

CACHE="$ROOT/packaging/.cache"
BUILD="$ROOT/build/packaging"
DIST="$ROOT/dist"
APP="$DIST/$APP_NAME.app"

log() { printf '\n==> %s\n' "$*" >&2; }
fail() { printf 'error: %s\n' "$*" >&2; exit 1; }

py_triple() {
    case "$1" in
        arm64) echo "aarch64-apple-darwin" ;;
        x86_64) echo "x86_64-apple-darwin" ;;
        *) fail "unknown arch $1" ;;
    esac
}

py_sha256() {
    case "$1" in
        arm64) echo "268742d897c489ab565f7d6d00079ddf27cf5960abae4901dfb9abe51a774474" ;;
        x86_64) echo "da5273ffab2c8ea9dcade58c3f9fbf9df8cc43c7838b7d1e65b0a00b8c2e4e06" ;;
    esac
}

SPOTIFY_REDIRECT_URI="${SPOTIFY_REDIRECT_URI:-http://127.0.0.1:8888/callback}"
UPDATE_REPO="${TUNESCOOP_UPDATE_REPO-tedlu-tw/tunescoop}"

VERSION="$(grep -E '^version *=' "$ROOT/engine/pyproject.toml" | head -1 | cut -d'"' -f2)"
BUILD_NUMBER="$(git -C "$ROOT" rev-list --count HEAD 2>/dev/null || echo 1)"

fetch_python() {
    local arch="$1" triple name url file expected actual
    triple="$(py_triple "$arch")"
    name="cpython-${PY_VERSION}+${PY_RELEASE}-${triple}-install_only_stripped.tar.gz"
    url="https://github.com/astral-sh/python-build-standalone/releases/download/${PY_RELEASE}/cpython-${PY_VERSION}%2B${PY_RELEASE}-${triple}-install_only_stripped.tar.gz"
    file="$CACHE/$name"
    expected="$(py_sha256 "$arch")"
    mkdir -p "$CACHE"
    if [ ! -f "$file" ]; then
        log "Downloading Python $PY_VERSION for $arch"
        curl -fsSL --retry 3 -o "$file.part" "$url"
        mv "$file.part" "$file"
    fi
    actual="$(shasum -a 256 "$file" | cut -d' ' -f1)"
    if [ "$actual" != "$expected" ]; then
        rm -f "$file"
        fail "checksum mismatch for $name (got $actual)"
    fi
    echo "$file"
}

build_engine_wheel() {
    log "Building the tunescoop wheel"
    rm -rf "$BUILD/wheels"
    mkdir -p "$BUILD/wheels"
    "$ROOT/engine/.venv/bin/pip" wheel --quiet --no-deps --wheel-dir "$BUILD/wheels" "$ROOT/engine"
    rm -rf "$ROOT/engine/build"   # setuptools' scratch folder
    ls "$BUILD"/wheels/tunescoop-*.whl >/dev/null
}

build_engine() {
    local arch="$1" tarball dest py site
    tarball="$(fetch_python "$arch")"
    dest="$BUILD/engine-$arch"
    log "Installing the engine into Python for $arch"
    rm -rf "$dest"
    mkdir -p "$dest"
    tar -xzf "$tarball" -C "$dest"   # creates $dest/python
    py="$dest/python/bin/python3"
    # Run the target Python itself (under Rosetta for x86_64) so pip picks
    # wheels for that architecture. Prebuilt wheels only: nothing compiles.
    arch "-$arch" "$py" -I -m pip install --quiet --no-cache-dir --disable-pip-version-check \
        --only-binary=:all: --no-compile "$BUILD"/wheels/tunescoop-*.whl
    # PyObjC is only used for the microphone permission check, which the
    # packaged app does itself. Its 13.1 Intel slice of _CoreMedia also
    # cannot load (it links @rpath/libswiftCoreMedia.dylib with no rpath),
    # so leave it out; the engine treats the missing module as "unknown".
    local pyobjc
    pyobjc="$(arch "-$arch" "$py" -I -m pip list --format=freeze 2>/dev/null | grep -i '^pyobjc' | cut -d= -f1 || true)"
    if [ -n "$pyobjc" ]; then
        # shellcheck disable=SC2086
        arch "-$arch" "$py" -I -m pip uninstall --quiet -y $pyobjc
    fi
    arch "-$arch" "$py" -I -m pip uninstall --quiet -y pip

    # Drop parts of the standard library and packages the engine never uses.
    local lib="$dest/python/lib/python$PY_MINOR"
    rm -rf "$lib/test" "$lib/idlelib" "$lib/tkinter" "$lib/turtledemo" "$lib/ensurepip" \
        "$lib"/lib-dynload/_tkinter*.so "$dest"/python/lib/tcl* "$dest"/python/lib/tk* \
        "$dest"/python/lib/libtcl* "$dest"/python/lib/libtk* "$dest"/python/lib/thread* \
        "$dest"/python/lib/itcl* "$dest/python/lib/pkgconfig" "$dest"/python/bin/idle* \
        "$dest"/python/bin/pydoc* "$dest/python/share"
    # (redis stays: spotipy imports it at load time for an optional cache.)
    site="$lib/site-packages"
    find "$site/numpy" -type d -name tests -prune -exec rm -rf {} +
    find "$dest/python" -type d -name __pycache__ -prune -exec rm -rf {} +

    # Precompile with hash-based .pyc files, which stay valid after the app
    # is copied or unzipped (timestamps change; contents do not). The app
    # runs Python with -B, so nothing is written into the bundle later.
    arch "-$arch" "$py" -I -m compileall -q -j 0 --invalidation-mode unchecked-hash "$lib" >/dev/null

    log "Checking the $arch engine imports"
    arch "-$arch" "$py" -I -B -c '
import platform, numpy, sounddevice, shazamio, spotipy
import tunescoop.ipc.server
from tunescoop.audio import mic
assert mic._av_status() is None, "PyObjC should not be bundled"
print("   ok:", platform.machine(), "python", platform.python_version(), "numpy", numpy.__version__,
      "| PortAudio", sounddevice.get_portaudio_version()[1].split(",")[0])
'
}

# The app and TunescoopSystemAudio, the helper that records the Mac's audio.
SWIFT_PRODUCTS="$APP_NAME TunescoopSystemAudio"

build_swift() {
    log "Building the Swift app for $ARCHS"
    local product arch
    for arch in $ARCHS; do
        (cd "$ROOT/app" && swift build -c release --triple "$arch-apple-macosx$MIN_MACOS" 2>&1 | grep -E "error|warning:|Build complete" || true)
    done
    for product in $SWIFT_PRODUCTS; do
        local slices=()
        for arch in $ARCHS; do
            local bin="$ROOT/app/.build/$arch-apple-macosx/release/$product"
            [ -f "$bin" ] || fail "Swift build for $arch produced no $product"
            slices+=("$bin")
        done
        lipo -create -output "$BUILD/$product" "${slices[@]}"
        echo "   $product: $(lipo -archs "$BUILD/$product")"
    done
}

write_info_plist() {
    cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleIdentifier</key>
    <string>$BUNDLE_ID</string>
    <key>CFBundleName</key>
    <string>$APP_NAME</string>
    <key>CFBundleDisplayName</key>
    <string>$APP_NAME</string>
    <key>CFBundleExecutable</key>
    <string>$APP_NAME</string>
    <key>CFBundleIconFile</key>
    <string>AppIcon</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>CFBundleShortVersionString</key>
    <string>$VERSION</string>
    <key>CFBundleVersion</key>
    <string>$BUILD_NUMBER</string>
    <key>CFBundleInfoDictionaryVersion</key>
    <string>6.0</string>
    <key>LSMinimumSystemVersion</key>
    <string>$MIN_MACOS</string>
    <key>LSUIElement</key>
    <true/>
    <key>NSHighResolutionCapable</key>
    <true/>
    <key>NSMicrophoneUsageDescription</key>
    <string>Tunescoop listens through the microphone to identify the songs playing around you.</string>
    <key>NSAudioCaptureUsageDescription</key>
    <string>Tunescoop records the audio your Mac is playing to identify the songs in it.</string>
    <key>TunescoopSpotifyRedirectURI</key>
    <string>$SPOTIFY_REDIRECT_URI</string>
    <key>TunescoopUpdateRepo</key>
    <string>$UPDATE_REPO</string>
</dict>
</plist>
PLIST
    plutil -lint "$APP/Contents/Info.plist" >/dev/null
}

# The app icon, drawn by packaging/icon/draw_icon.swift, in every size
# macOS uses.
make_icon() {
    local set="$BUILD/AppIcon.iconset" png="$BUILD/AppIcon-1024.png" size
    log "Drawing the app icon"
    rm -rf "$set"
    mkdir -p "$set"
    swift "$ROOT/packaging/icon/draw_icon.swift" "$png"
    for size in 16 32 128 256 512; do
        sips -z "$size" "$size" "$png" --out "$set/icon_${size}x${size}.png" >/dev/null
        sips -z $((size * 2)) $((size * 2)) "$png" --out "$set/icon_${size}x${size}@2x.png" >/dev/null
    done
    iconutil -c icns -o "$BUILD/AppIcon.icns" "$set"
}

assemble() {
    log "Assembling $APP"
    rm -rf "$APP"
    mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources/engine"
    cp "$BUILD/$APP_NAME" "$APP/Contents/MacOS/$APP_NAME"
    cp "$BUILD/TunescoopSystemAudio" "$APP/Contents/MacOS/TunescoopSystemAudio"
    cp "$ROOT/LICENSE" "$APP/Contents/Resources/LICENSE"
    cp "$BUILD/AppIcon.icns" "$APP/Contents/Resources/AppIcon.icns"
    for arch in $ARCHS; do
        mkdir -p "$APP/Contents/Resources/engine/$arch"
        ditto "$BUILD/engine-$arch/python" "$APP/Contents/Resources/engine/$arch/python"
    done
    write_info_plist
    printf 'APPL????' > "$APP/Contents/PkgInfo"
}

# Sign from the inside out: every library and extension module, then each
# engine's Python, then the app. All with the hardened runtime. Ad-hoc by
# default; Gatekeeper then asks testers to approve the app once.
# codesign, quiet unless it fails.
sign() {
    local out
    out="$(codesign "$@" 2>&1)" || { printf '%s\n' "$out" >&2; fail "codesign failed for ${*: -1}"; }
}

sign_app() {
    local ents="$ROOT/packaging/entitlements" count=0 flags f
    flags=(--force --sign "$SIGN_IDENTITY" --options runtime)
    [ "$SIGN_IDENTITY" = "-" ] || flags+=(--timestamp)
    log "Signing (identity: $SIGN_IDENTITY)"
    while IFS= read -r -d '' f; do
        case "$f" in */bin/python$PY_MINOR) continue ;; esac
        file -h -b "$f" | grep -q '^Mach-O' || continue
        sign "${flags[@]}" "$f"
        count=$((count + 1))
    done < <(find "$APP/Contents/Resources" -type f \( -name '*.so' -o -name '*.dylib' -o -perm -u+x \) -print0)
    echo "   $count libraries"
    for arch in $ARCHS; do
        sign "${flags[@]}" --entitlements "$ents/python.entitlements" \
            "$APP/Contents/Resources/engine/$arch/python/bin/python$PY_MINOR"
    done
    # The helper runs as a child of the engine; macOS asks about recording
    # the Mac's audio on behalf of the app, with the app's usage text.
    sign "${flags[@]}" --entitlements "$ents/app.entitlements" \
        --identifier "$BUNDLE_ID.system-audio" "$APP/Contents/MacOS/TunescoopSystemAudio"
    sign "${flags[@]}" --entitlements "$ents/app.entitlements" --identifier "$BUNDLE_ID" "$APP"
    codesign --verify --strict --deep "$APP"
    echo "   verified: $(codesign -dv "$APP" 2>&1 | grep -o 'flags=[^ ]*')"
}

# A Python with dmgbuild, in packaging/.cache. Rebuilt when the pinned
# requirements change.
dmgbuild_python() {
    local venv="$CACHE/dmgbuild-venv" req="$ROOT/packaging/dmg-requirements.txt"
    if ! cmp -s "$req" "$venv/requirements.txt" 2>/dev/null; then
        log "Installing dmgbuild"
        rm -rf "$venv"
        "$ROOT/engine/.venv/bin/python" -m venv "$venv"
        "$venv/bin/pip" install --quiet --disable-pip-version-check \
            --require-hashes --only-binary=:all: -r "$req"
        cp "$req" "$venv/requirements.txt"
    fi
    echo "$venv/bin/python"
}

# The disk image testers download: open it and drag Tunescoop onto the
# Applications link. Then mount it and check the app's signature, both in
# the image and in a copy taken out of it.
make_dmg() {
    local dmg="$DIST/$APP_NAME.dmg" py mount check="$BUILD/dmg-check"
    py="$(dmgbuild_python)"
    log "Making the disk image"
    rm -f "$dmg" "$dmg.sha256" "$DIST/$APP_NAME.zip" "$DIST/$APP_NAME.zip.sha256"
    "$py" -I -m dmgbuild -s "$ROOT/packaging/dmg_settings.py" -D app="$APP" -D icon="$BUILD/AppIcon.icns" \
        "$APP_NAME" "$dmg" >/dev/null || fail "dmgbuild failed"

    rm -rf "$check"
    mkdir -p "$check"
    mount="$check/mount"
    hdiutil attach -quiet -readonly -nobrowse -noautoopen -mountpoint "$mount" "$dmg"
    local ok=1
    codesign --verify --strict --deep "$mount/$APP_NAME.app" || ok=0
    [ "$(readlink "$mount/Applications")" = "/Applications" ] || ok=0
    [ -f "$mount/.DS_Store" ] || ok=0
    ditto "$mount/$APP_NAME.app" "$check/$APP_NAME.app"
    codesign --verify --strict --deep "$check/$APP_NAME.app" || ok=0
    hdiutil detach -quiet "$mount"
    rm -rf "$check"
    [ "$ok" = 1 ] || fail "disk image check failed"

    (cd "$DIST" && shasum -a 256 "$APP_NAME.dmg" > "$APP_NAME.dmg.sha256")
    echo "   $dmg ($(( $(stat -f%z "$dmg") / 1000000 )) MB)"
    echo "   sha256 $(cut -d' ' -f1 "$dmg.sha256")"
}

main() {
    log "Tunescoop $VERSION ($BUILD_NUMBER), bundle ID $BUNDLE_ID"
    echo "   Spotify redirect URI: $SPOTIFY_REDIRECT_URI"
    echo "   update check: ${UPDATE_REPO:-off}"
    mkdir -p "$BUILD" "$DIST"
    build_engine_wheel
    for arch in $ARCHS; do
        build_engine "$arch"
    done
    build_swift
    make_icon
    assemble
    sign_app
    make_dmg
    log "Done"
    echo "   $APP"
    du -sh "$APP" | awk '{print "   size: " $1}'
    for arch in $ARCHS; do
        du -sh "$APP/Contents/Resources/engine/$arch" | awk -v a="$arch" '{print "   engine " a ": " $1}'
    done
}

main "$@"
