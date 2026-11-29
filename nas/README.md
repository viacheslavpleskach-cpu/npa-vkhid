# Оновлення архіву НПА на NAS

Автор: В'ячеслав Плескач.

Тека на NAS: `/Volume1/npa` (у контейнері — `/data`).

| Шлях | Що це |
|---|---|
| `nas/Dockerfile` | образ `npa-nas`: Python 3.12, git, requests, київський час |
| `nas/tsykl.sh` | постійний цикл: щогодини о :50 з 07:50 до 22:50 — один запуск |
| `nas/nas_zapusk.sh` | один запуск: позначки з npa-vkhid → `npa_avto.py` → дні в npa-vkhid |
| `nas/vkhid.py` | обмін з приватним репозиторієм `npa-vkhid` (`pryiniaty`, `vidpravyty`, `test`) |
| `nas/perevirka.sh` | перевірка встановлення (час, Python, git, ключ, тестовий push) |
| `npa_avto/npa_avto.py` | денна порція оновлення (той самий файл, що на ПК) |
| `npa-arkhiv/` | робоча копія архіву (переноситься з ПК під час перемикання) |
| `out_v41/legacy/` | результати днів (як на ПК); `out_v41/nas_zhurnal.txt` — журнал циклу |
| `vkhid/` | клон `npa-vkhid` |
| `.secrets/gh_token` | fine-grained token лише на `npa-vkhid` (Contents: Read and write) |

Команди (у SSH на NAS):

```sh
docker build -t npa-nas /Volume1/npa/nas                       # зібрати образ
docker run --rm --user "$(id -u):$(id -g)" -v /Volume1/npa:/data npa-nas bash /data/nas/perevirka.sh
docker run -d --name npa-nas --restart unless-stopped --user "$(id -u):$(id -g)" \
  -v /Volume1/npa:/data npa-nas bash /data/nas/tsykl.sh        # увімкнути (фаза 3)
docker ps --filter name=npa-nas                                 # чи працює
tail -n 40 /Volume1/npa/out_v41/nas_zhurnal.txt                 # журнал
docker stop npa-nas && docker rm npa-nas                        # вимкнути
```
