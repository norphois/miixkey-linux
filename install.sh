#!/usr/bin/env bash
# Builds the RPM (in a container) and installs it with dnf, which pulls in
# every dependency automatically. Run as your normal user; sudo is asked for.
#   ./install.sh            build + install / upgrade
#   ./install.sh --remove   uninstall
set -euo pipefail
cd "$(dirname "$0")"
if [[ "${1:-}" == "--remove" ]]; then
  sudo dnf remove -y miixkey; exit 0
fi
./packaging/build-rpm.sh
RPM=$(ls -t dist/miixkey-*.noarch.rpm | head -1)
sudo dnf install -y "$RPM"
echo
echo "Installiert: $(rpm -q miixkey)"
echo "MiixKey neu einstecken; Zeitsync-Log: journalctl -u miixkey-timesync"
