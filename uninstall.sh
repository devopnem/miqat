#!/usr/bin/env sh
set -eu

PREFIX="${HOME}/.local"
BIN_PATH="${PREFIX}/bin/miqat"
SHARE_DIR="${PREFIX}/share/miqat"
DESKTOP_FILE="${PREFIX}/share/applications/miqat.desktop"
ICON_FILE="${PREFIX}/share/icons/hicolor/scalable/apps/miqat.svg"
SYSTEMD_DIR="${HOME}/.config/systemd/user"
CONFIG_DIR="${HOME}/.config/miqat"

echo "Uninstalling Miqat..."

# Stop any playing Adhan
if [ -x "${BIN_PATH}" ]; then
    "${BIN_PATH}" --stop-adhan >/dev/null 2>&1 || true
fi

# Disable and remove systemd --user units
if command -v systemctl >/dev/null 2>&1; then
    systemctl --user disable --now miqat-next.timer >/dev/null 2>&1 || true
    systemctl --user stop miqat-next.service >/dev/null 2>&1 || true
fi
rm -f "${SYSTEMD_DIR}/miqat-next.timer" "${SYSTEMD_DIR}/miqat-next.service"
if command -v systemctl >/dev/null 2>&1; then
    systemctl --user daemon-reload >/dev/null 2>&1 || true
fi

# Remove installed files (and leftovers from the former "phosh-salat" name)
rm -f "${BIN_PATH}" "${DESKTOP_FILE}" "${ICON_FILE}"
rm -f "${PREFIX}/bin/phosh-salat" \
      "${PREFIX}/share/applications/phosh-salat.desktop" \
      "${PREFIX}/share/icons/hicolor/scalable/apps/phosh-salat.svg" \
      "${SYSTEMD_DIR}/phosh-salat-next.timer" \
      "${SYSTEMD_DIR}/phosh-salat-next.service"
rm -rf "${SHARE_DIR}" "${PREFIX}/share/phosh-salat"

if [ "${1:-}" = "--purge" ]; then
    rm -rf "${CONFIG_DIR}"
    echo "Removed configuration directory ${CONFIG_DIR}."
else
    echo "Preserved configuration in ${CONFIG_DIR} (pass --purge to remove)."
fi

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "${PREFIX}/share/applications" >/dev/null 2>&1 || true
fi

echo "Miqat uninstalled."
