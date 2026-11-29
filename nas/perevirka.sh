#!/bin/bash
# Перевірка встановлення на NAS (автор: В'ячеслав Плескач). Архів не потрібен і не змінюється.
set -e
echo "Час у контейнері: $(date '+%d.%m.%Y %H:%M:%S %Z')"
python --version
git --version
python -c "import requests; print('requests', requests.__version__)"
[ -s /data/.secrets/gh_token ] || { echo "Немає ключа /data/.secrets/gh_token"; exit 1; }
python -I /data/nas/vkhid.py test
