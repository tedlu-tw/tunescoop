#!/bin/bash
# Build dist/Tunescoop.app: the menu bar app with an embedded Python engine,
# for Apple silicon and Intel in one bundle.
#
# Usage: packaging/build_app.sh
#
# Needs: Xcode or the Command Line Tools, network access on the first run,
# and Rosetta (to install the Intel engine on an Apple silicon Mac).
#
# Settings come from the environment, or from the repo's .env for the
# Spotify values:
#   SPOTIFY_CLIENT_ID      built into the app's Info.plist; set it to
#                          "none" to build an app without one, where each
#                          person signs in with a Spotify app of their own
#   SPOTIFY_REDIRECT_URI   default http://127.0.0.1:8888/callback
#   TUNESCOOP_BUNDLE_ID    default tw.tedlu.tunescoop
#   TUNESCOOP_SIGN_IDENTITY  codesign identity; default "-" (ad-hoc)
#
# The Spotify client ID is not a secret with the PKCE flow, but the app it
# goes into lives under dist/, which git ignores.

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

# Read KEY from the environment, else from the repo's .env (without sourcing it).
setting() {
    local key="$1" default="${2:-}" value
    value="${!key:-}"
    if [ -z "$value" ] && [ -f "$ROOT/.env" ]; then
        value="$(grep -E "^${key}=" "$ROOT/.env" | tail -1 | cut -d= -f2- | tr -d '"'"'" | xargs || true)"
    fi
    echo "${value:-$default}"
}

SPOTIFY_CLIENT_ID="$(setting SPOTIFY_CLIENT_ID)"
SPOTIFY_REDIRECT_URI="$(setting SPOTIFY_REDIRECT_URI "http://127.0.0.1:8888/callback")"
[ -n "$SPOTIFY_CLIENT_ID" ] || fail "SPOTIFY_CLIENT_ID is not set (environment or $ROOT/.env); use SPOTIFY_CLIENT_ID=none to build without one"
[ "$SPOTIFY_CLIENT_ID" = "none" ] && SPOTIFY_CLIENT_ID=""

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

build_swift() {
    log "Building the Swift app for $ARCHS"
    local slices=()
    for arch in $ARCHS; do
        (cd "$ROOT/app" && swift build -c release --triple "$arch-apple-macosx$MIN_MACOS" 2>&1 | grep -E "error|warning:|Build complete" || true)
        local bin="$ROOT/app/.build/$arch-apple-macosx/release/$APP_NAME"
        [ -f "$bin" ] || fail "Swift build for $arch produced no binary"
        slices+=("$bin")
    done
    lipo -create -output "$BUILD/$APP_NAME" "${slices[@]}"
    echo "   universal binary: $(lipo -archs "$BUILD/$APP_NAME")"
}

client_id_entry() {
    [ -n "$SPOTIFY_CLIENT_ID" ] || return 0
    printf '    <key>TunescoopSpotifyClientID</key>\n    <string>%s</string>' "$SPOTIFY_CLIENT_ID"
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
$(client_id_entry)
    <key>TunescoopSpotifyRedirectURI</key>
    <string>$SPOTIFY_REDIRECT_URI</string>
</dict>
</plist>
PLIST
    plutil -lint "$APP/Contents/Info.plist" >/dev/null
}

assemble() {
    log "Assembling $APP"
    rm -rf "$APP"
    mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources/engine"
    cp "$BUILD/$APP_NAME" "$APP/Contents/MacOS/$APP_NAME"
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
    sign "${flags[@]}" --entitlements "$ents/app.entitlements" --identifier "$BUNDLE_ID" "$APP"
    codesign --verify --strict --deep "$APP"
    echo "   verified: $(codesign -dv "$APP" 2>&1 | grep -o 'flags=[^ ]*')"
}

main() {
    log "Tunescoop $VERSION ($BUILD_NUMBER), bundle ID $BUNDLE_ID"
    if [ -n "$SPOTIFY_CLIENT_ID" ]; then
        echo "   Spotify client ID: ${SPOTIFY_CLIENT_ID:0:4}… (from environment or .env)"
    else
        echo "   No Spotify client ID: people will sign in with their own Spotify app"
    fi
    mkdir -p "$BUILD" "$DIST"
    build_engine_wheel
    for arch in $ARCHS; do
        build_engine "$arch"
    done
    build_swift
    assemble
    sign_app
    log "Done"
    echo "   $APP"
    du -sh "$APP" | awk '{print "   size: " $1}'
    for arch in $ARCHS; do
        du -sh "$APP/Contents/Resources/engine/$arch" | awk -v a="$arch" '{print "   engine " a ": " $1}'
    done
}

main "$@"
