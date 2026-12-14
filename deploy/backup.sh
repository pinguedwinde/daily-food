#!/usr/bin/env bash
# Sauvegarde complète (base + photos) vers ./backups, en gardant les 14 dernières.
# À lancer depuis le dossier du projet sur le serveur. Exemple cron (tous les jours à 3h) :
#   0 3 * * * cd /home/ubuntu/daily-food && ./deploy/backup.sh >> backups/backup.log 2>&1
set -euo pipefail
cd "$(dirname "$0")/.."
KEEP="${KEEP:-14}"
mkdir -p backups
docker compose --env-file .env.remote exec -T app rm -rf /tmp/bk
docker compose --env-file .env.remote exec -T app python backup.py create /tmp/bk
docker compose --env-file .env.remote cp app:/tmp/bk/. backups/
docker compose --env-file .env.remote exec -T app rm -rf /tmp/bk
ls -1t backups/daily-food-*.tar.gz | tail -n +$((KEEP + 1)) | xargs -r rm --
echo "$(date -Iseconds) OK : $(ls -1t backups/daily-food-*.tar.gz | head -1)"
