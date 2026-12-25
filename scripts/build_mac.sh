#!/bin/bash
# Usage: ./scripts/build_mac.sh from a macOS checkout with uv or Python 3.10+.
# Build on each target CPU separately. Only the build needs network access.
set -euo pipefail
cd "$(dirname "$0")/.."
root="$PWD"
arch="$(uname -m)"
case "$(uname -s)-$arch" in
    Darwin-arm64|Darwin-x86_64) ;;
    *) echo "Build on an Apple Silicon or Intel Mac." >&2; exit 1 ;;
esac
unset PYTHONPATH PYTHONHOME QT_PLUGIN_PATH QT_QPA_PLATFORM_PLUGIN_PATH QT_QPA_PLATFORM DYLD_FRAMEWORK_PATH DYLD_LIBRARY_PATH
mkdir -p build dist
work="$(mktemp -d "$root/build/mac-release.XXXXXXXX")"
trap 'rm -rf "$work"' EXIT
python="$work/venv/bin/python"
if command -v uv >/dev/null; then
    uv venv --python 3.13 "$work/venv"
else
    if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
        echo "Install uv or Python 3.10+ from python.org and retry." >&2
        exit 1
    fi
    python3 -m venv "$work/venv"
fi
if [[ "$("$python" -c 'import platform; print(platform.machine())')" != "$arch" ]]; then
    echo "Use a $arch Python installation and run the build in a matching terminal." >&2
    exit 1
fi
# Install the checkout and its declared dependencies in isolation.
if command -v uv >/dev/null; then
    uv pip install --python "$python" "$root" 'pyinstaller>=6.12,<7'
else
    "$python" -m pip install --upgrade pip
    "$python" -m pip install "$root" 'pyinstaller>=6.12,<7'
fi
cd "$work"
version="$("$python" -c 'import brush_bridge; print(brush_bridge.__version__)')"
name="BrushBridge-$version-macOS-$arch"
sips -s format icns "$root/brush_bridge/gui/icon.png" --out BrushBridge.icns
cat > launcher.py <<'PY'
import sys
from brush_bridge.gui.app import main

if __name__ == "__main__":
    if sys.argv[1:] == ["--smoke-test"]:
        from pathlib import Path
        import brush_bridge
        from PySide6.QtWidgets import QApplication
        base = Path(brush_bridge.__file__).parent
        for item in ("gui/icon.png", "formats/csp_material_template.json"):
            if not (base / item).is_file():
                raise FileNotFoundError(item)
        from brush_bridge.gui.app import MainWindow, STYLE, load_plugins
        app = QApplication(sys.argv)
        app.setStyle("Fusion")
        app.setStyleSheet(STYLE)
        load_plugins()
        window = MainWindow()
        window.show()
        app.processEvents()
        if not window.isVisible() or window.tabs.count() != 3:
            raise RuntimeError("Brush Bridge failed its window check")
        window.close()
        sys.exit(0)
    sys.exit(main())
PY
"$python" -m PyInstaller --noconfirm --clean --windowed --onedir \
    --name BrushBridge --target-arch "$arch" --icon BrushBridge.icns \
    --osx-bundle-identifier com.canderflower.brushbridge \
    --collect-submodules brush_bridge --collect-data brush_bridge \
    --add-data "$root/LICENSE:." --exclude-module tkinter \
    --exclude-module PySide6.QtWebEngineCore --exclude-module PySide6.QtQuick \
    --exclude-module PySide6.QtQml --exclude-module PySide6.QtMultimedia launcher.py
mkdir stage
app="$work/stage/BrushBridge.app"
ditto dist/BrushBridge.app "$app"
plist="$app/Contents/Info.plist"
for key in CFBundleShortVersionString CFBundleVersion; do
    plutil -replace "$key" -string "$version" "$plist"
done
plutil -lint "$plist"
# Apple Silicon requires an ad hoc executable signature. No identity or notarization.
codesign --force --sign - --timestamp=none "$app"
codesign --verify --deep --strict "$app"
ln -s /Applications stage/Applications
cp "$root/LICENSE" stage/LICENSE.txt
# Run outside the source tree without any build environment or network setup.
mkdir test-home
env -i PATH=/usr/bin:/bin HOME="$work/test-home" TMPDIR="${TMPDIR:-/tmp}" \
    QT_QPA_PLATFORM=offscreen "$app/Contents/MacOS/BrushBridge" --smoke-test
hdiutil create -volname "Brush Bridge" -srcfolder stage -format UDZO -fs HFS+ "$name.dmg"
hdiutil verify "$name.dmg"
shasum -a 256 "$name.dmg" > "$name.dmg.sha256"
mv "$name.dmg" "$name.dmg.sha256" "$root/dist/"
# Publish the same app that passed the smoke test and went into the image.
if [[ -e "$root/dist/BrushBridge.app" ]]; then
    mv "$root/dist/BrushBridge.app" "$work/previous.app"
fi
if ! mv "$app" "$root/dist/BrushBridge.app"; then
    if [[ -d "$work/previous.app" ]]; then
        mv "$work/previous.app" "$root/dist/BrushBridge.app"
    fi
    exit 1
fi
echo "Offline release ready in $root/dist/$name.dmg"
