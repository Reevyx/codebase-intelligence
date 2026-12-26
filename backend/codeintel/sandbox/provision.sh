#!/bin/bash
# Prepara la distribución dedicada a ejecutar código ajeno. La ejecuta scripts/sandbox.ps1 como root, solo dentro de ella.
# Se puede repetir: completa una instalación que se cortó a medias.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8
[ "${WSL_DISTRO_NAME:-}" = "codeintel-sandbox" ] || { echo "este guion solo se ejecuta en codeintel-sandbox" >&2; exit 2; }

# Sin discos de Windows, sin lanzar programas de Windows, sin GPU y sin servicios.
cat > /etc/wsl.conf <<'CONF'
[automount]
enabled=false
mountFsTab=false
[interop]
enabled=false
appendWindowsPath=false
[gpu]
enabled=false
[boot]
systemd=false
[user]
default=ejecutor
CONF

# En un disco USB cada volcado cuesta mucho y dpkg hace miles. La distribución se puede rehacer, así que se omiten al instalar.
echo force-unsafe-io > /etc/dpkg/dpkg.cfg.d/codeintel
mount -o remount,barrier=0,commit=120 / || true
trap 'sync; mount -o remount,barrier=1,commit=5 / || true' EXIT

echo "== reparar"; dpkg --configure -a --force-confold || true
apt-get install -f -y -q
echo "== instalar"; apt-get update -q
apt-get install -y -q --no-install-recommends bubblewrap python3 python3-venv python3-pip python3-pytest ca-certificates util-linux
id ejecutor >/dev/null 2>&1 || useradd --system --create-home --home-dir /var/lib/codeintel --shell /usr/sbin/nologin ejecutor
install -d -o ejecutor -g ejecutor -m 700 /var/lib/codeintel /var/lib/codeintel/envs /var/lib/codeintel/runs
apt-get clean
rm -rf /var/lib/apt/lists/*
[ -z "$(dpkg --audit)" ] || { dpkg --audit; exit 3; }
echo "== listo"; python3 -c 'import sys, pytest; print("python", sys.version.split()[0], "pytest", pytest.__version__)'
bwrap --version
