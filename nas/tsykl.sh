#!/bin/bash
# Постійний цикл у контейнері (автор: В'ячеслав Плескач): щогодини о :50 з 07:50 до 22:50 за Києвом —
# один запуск nas_zapusk.sh. npa_avto.py сам виходить, якщо порцію дня вже завершено, тож зайві
# запуски тривають секунди; пропущений через відключення світла ранок доганяється наступної години.
# Нічні години пропущено навмисно: з 00:00 до ~03:00 сервер повертає DocumentDate попереднім днем.
LOG=/data/out_v41/nas_zhurnal.txt
mkdir -p /data/out_v41
echo "=== $(date '+%d.%m.%Y %H:%M:%S') цикл запущено" >> "$LOG"
while true; do
  h=$(date +%-H); m=$(date +%-M)
  if [ "$m" -eq 50 ] && [ "$h" -ge 7 ] && [ "$h" -le 22 ]; then
    echo "=== $(date '+%d.%m.%Y %H:%M:%S') запуск" >> "$LOG"
    bash /data/nas/nas_zapusk.sh >> "$LOG" 2>&1
    echo "=== $(date '+%d.%m.%Y %H:%M:%S') exit=$?" >> "$LOG"
    sleep 61
  fi
  sleep 20
done
