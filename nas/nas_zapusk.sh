#!/bin/bash
# Один запуск на NAS (автор: В'ячеслав Плескач):
# позначки «надіслано» з npa-vkhid → npa_avto.py (денна порція) → завершені дні в npa-vkhid.
set -u
cd /data || exit 1
python -I /data/nas/vkhid.py pryiniaty || echo "[попередження] позначки з npa-vkhid не отримано"
python -I /data/npa_avto/npa_avto.py
rc=$?
python -I /data/nas/vkhid.py vidpravyty || rc=3
exit $rc
