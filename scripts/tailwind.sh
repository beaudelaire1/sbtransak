#!/usr/bin/env sh
# Compile le CSS avec l'exécutable autonome de Tailwind 4 (sans Node.js).
# Usage : scripts/tailwind.sh           (compilation minifiée)
#         scripts/tailwind.sh --watch   (développement)
set -eu
VERSION="v4.3.5"
BIN=".bin/tailwindcss-${VERSION}"
if [ ! -x "$BIN" ]; then
  case "$(uname -s)-$(uname -m)" in
    Linux-x86_64) ASSET="tailwindcss-linux-x64" ;;
    Linux-aarch64) ASSET="tailwindcss-linux-arm64" ;;
    Darwin-arm64) ASSET="tailwindcss-macos-arm64" ;;
    Darwin-x86_64) ASSET="tailwindcss-macos-x64" ;;
    MINGW*|MSYS*|CYGWIN*) ASSET="tailwindcss-windows-x64.exe" ;;
    *) echo "Plateforme non prise en charge" >&2; exit 1 ;;
  esac
  mkdir -p .bin
  curl -fsSL -o "$BIN" "https://github.com/tailwindlabs/tailwindcss/releases/download/${VERSION}/${ASSET}"
  chmod +x "$BIN"
fi
if [ "${1:-}" = "--watch" ]; then
  exec "$BIN" -i assets/css/input.css -o static/css/app.css --watch
fi
exec "$BIN" -i assets/css/input.css -o static/css/app.css --minify
