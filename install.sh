#!/usr/bin/env sh
set -eu

SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
PREFIX="${HOME}/.local"
BIN_DIR="${PREFIX}/bin"
SHARE_DIR="${PREFIX}/share/miqat"
APP_DIR="${PREFIX}/share/applications"
ICON_DIR="${PREFIX}/share/icons/hicolor/scalable/apps"

echo "Installing Miqat into ${PREFIX}..."

mkdir -p "${BIN_DIR}" "${SHARE_DIR}" "${APP_DIR}" "${ICON_DIR}"

# Install Python modules
install -m 0644 "${SCRIPT_DIR}/src/prayer_math.py" "${SHARE_DIR}/prayer_math.py"
install -m 0644 "${SCRIPT_DIR}/src/scheduler.py" "${SHARE_DIR}/scheduler.py"
install -m 0644 "${SCRIPT_DIR}/src/app.py" "${SHARE_DIR}/app.py"

# Create lightweight launcher in ~/.local/bin/miqat
# Routes CLI flags directly to scheduler.py without importing GTK4/Adwaita.
cat > "${BIN_DIR}/miqat" << 'EOF'
#!/usr/bin/env python3
import os
import sys

SHARE_DIR = os.path.expanduser("~/.local/share/miqat")
if SHARE_DIR not in sys.path:
    sys.path.insert(0, SHARE_DIR)

CLI_FLAGS = {"--schedule", "--trigger", "--stop-adhan", "--status", "-h", "--help"}

if len(sys.argv) > 1 and sys.argv[1] in CLI_FLAGS:
    from scheduler import main
else:
    from app import main

raise SystemExit(main())
EOF
chmod 0755 "${BIN_DIR}/miqat"

# Install desktop entry and monochrome icon
install -m 0644 "${SCRIPT_DIR}/data/miqat.desktop" "${APP_DIR}/miqat.desktop"
install -m 0644 "${SCRIPT_DIR}/data/miqat.svg" "${ICON_DIR}/miqat.svg"

# Refresh desktop and icon caches if tools are present
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "${APP_DIR}" >/dev/null 2>&1 || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -f -t "${PREFIX}/share/icons/hicolor" >/dev/null 2>&1 || true
fi

# Migrate from the former "phosh-salat" install, if one is present.
LEGACY_BIN="${BIN_DIR}/phosh-salat"
LEGACY_SHARE="${PREFIX}/share/phosh-salat"
LEGACY_DESKTOP="${APP_DIR}/phosh-salat.desktop"
LEGACY_ICON="${ICON_DIR}/phosh-salat.svg"
if [ -e "${LEGACY_BIN}" ] || [ -e "${LEGACY_SHARE}" ]; then
    echo "Removing old Phosh Salat installation (settings are kept)..."
    if command -v systemctl >/dev/null 2>&1; then
        systemctl --user disable --now phosh-salat-next.timer >/dev/null 2>&1 || true
        systemctl --user stop phosh-salat-next.service >/dev/null 2>&1 || true
        systemctl --user daemon-reload >/dev/null 2>&1 || true
    fi
    rm -f "${HOME}/.config/systemd/user/phosh-salat-next.timer" \
          "${HOME}/.config/systemd/user/phosh-salat-next.service"
    rm -f "${LEGACY_BIN}" "${LEGACY_DESKTOP}" "${LEGACY_ICON}"
    rm -rf "${LEGACY_SHARE}"
fi

# Schedule next prayer timer via systemd --user
if command -v systemctl >/dev/null 2>&1; then
    "${BIN_DIR}/miqat" --schedule || \
        echo "Warning: Could not enable systemd --user timer right now. Run 'miqat --schedule' inside your user session."
fi

echo "Done! Ensure ${BIN_DIR} is in your PATH, then launch 'Miqat' from your app grid or run 'miqat'."
