#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' || {
    echo "Serve Python 3.11+ (trovato: $(python3 -V 2>&1))"
    exit 1
}

python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt

echo
echo "Installazione completata. Avvia con ./run.sh"
echo "Opzionali: playerctl (musica), bluetoothctl (Bluetooth), ffmpeg, libreoffice."
