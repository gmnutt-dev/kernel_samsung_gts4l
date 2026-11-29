#!/usr/bin/env bash
set -euo pipefail
mkdir -p "${1:?output directory required}"
dest="$(cd "$1" && pwd)"
src="$(cd "$(dirname "$0")/graphics-cache" && pwd)"
rm -f "$dest/TabS4-GraphicsCache-Compat.zip"
(cd "$src" && zip -q "$dest/TabS4-GraphicsCache-Compat.zip" module.prop system.prop customize.sh)
unzip -t "$dest/TabS4-GraphicsCache-Compat.zip"
