#!/bin/zsh
# Install the audio.cpp engine (Metal) into engine/. No sudo, nothing outside this folder.
#   ./install_engine.sh           install the pinned version (skips if it is already there)
#   ./install_engine.sh --force   download and install it again
# The version is pinned and checked by hash. ACE Music v1 Flash needs 0.9.9: Homebrew's formula may be older.
set -eu
cd "$(dirname "$0")"
VERSION=0.9.9
SHA256=bf02f66333e74a22cf30423e9780e4a00f6de9c61ca3236073895c3ef4098e25
NAME="audio-v$VERSION-bin-macos-arm64-metal.tar.gz"
URL="https://github.com/0xShug0/audio.cpp/releases/download/v$VERSION/$NAME"

[[ "$(uname -sm)" == "Darwin arm64" ]] || { echo "OffBeat needs a Mac with Apple silicon." >&2; exit 1; }
if [[ "${1:-}" != "--force" ]] && [[ -x engine/audiocpp_cli ]] && engine/audiocpp_cli --version | grep -q "audio.cpp $VERSION"; then
  echo "audio.cpp $VERSION is already installed in engine/"; exit 0
fi

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
echo "Downloading audio.cpp $VERSION (45 MB)…"
curl -fL --retry 3 --progress-bar -o "$TMP/$NAME" "$URL"
echo "$SHA256  $TMP/$NAME" | shasum -a 256 -c - >/dev/null || { echo "The download does not match its expected hash. Nothing was installed." >&2; exit 1; }
mkdir "$TMP/engine"
tar -xzf "$TMP/$NAME" -C "$TMP/engine"
"$TMP/engine/audiocpp_cli" --version | grep -q "audio.cpp $VERSION" || { echo "The engine does not run on this Mac." >&2; exit 1; }
rm -rf engine
mv "$TMP/engine" engine
echo "Installed: $(engine/audiocpp_cli --version | head -1) → engine/"
