#!/usr/bin/env bash
# Sauvegarde complète (base + photos) vers ./backups, en gardant les 14 dernières.
# À lancer depuis le dossier du projet sur le serveur. Exemple cron (tous les jours à 3h) :
#   0 3 * * * cd /home/ubuntu/daily-food && ./deploy/backup.sh >> backups/backup.log 2>&1
set -euo pipefail
cd "$(dirname "$0")/.."
KEEP="${KEEP:-14}"
mkdir -p backups
# /data est un volume (docker cp ne lit pas les tmpfs) : on crée l'archive dedans, on la copie, on nettoie
C="docker compose --env-file .env.remote"
$C exec -T app rm -rf /data/.bk
$C exec -T app python backup.py create /data/.bk
$C cp app:/data/.bk/. backups/
$C exec -T app rm -rf /data/.bk
ls -1t backups/daily-food-*.tar.gz | tail -n +$((KEEP + 1)) | xargs -r rm --
echo "$(date -Iseconds) OK : $(ls -1t backups/daily-food-*.tar.gz | head -1)"
