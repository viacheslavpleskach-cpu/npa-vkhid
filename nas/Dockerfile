# Контейнер для щоденного оновлення архіву НПА на NAS. Автор: В'ячеслав Плескач.
FROM python:3.12-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends git tzdata ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir requests
ENV TZ=Europe/Kyiv \
    PYTHONUTF8=1 \
    PYTHONIOENCODING=utf-8 \
    HOME=/tmp \
    NPA_DATA=/data \
    NPA_ARKHIV=/data/npa-arkhiv \
    GIT_CONFIG_COUNT=4 \
    GIT_CONFIG_KEY_0=safe.directory GIT_CONFIG_VALUE_0=* \
    GIT_CONFIG_KEY_1=user.name GIT_CONFIG_VALUE_1="В'ячеслав Плескач (NAS)" \
    GIT_CONFIG_KEY_2=user.email GIT_CONFIG_VALUE_2=viacheslavpleskach-cpu@users.noreply.github.com \
    GIT_CONFIG_KEY_3=core.quotepath GIT_CONFIG_VALUE_3=false
WORKDIR /data
