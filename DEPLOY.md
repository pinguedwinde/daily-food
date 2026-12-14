# Déploiement sur Oracle Cloud Always Free

Architecture : une VM, Docker Compose, Caddy (HTTPS automatique) devant l'app. Les données vivent dans deux volumes Docker (`data` = base SQLite, `uploads` = photos).

## 1. Créer la VM (dans la console Oracle)
- Image **Ubuntu 22.04/24.04**, forme **Always Free** (Ampere A1 ARM ou AMD micro) ; l'image Docker `python:3.13-slim` et `caddy:2` existent pour les deux architectures.
- Ajoute ta clé SSH publique à la création.
- Réseau → Security List du sous-réseau : autoriser en entrée **TCP 80 et 443** depuis `0.0.0.0/0` (le 22 est déjà ouvert).
- Note l'**IP publique**.

## 2. Un nom de domaine (gratuit)
Pas besoin d'en acheter un : `sslip.io` fait pointer `IP-AVEC-TIRETS.sslip.io` vers l'IP, et Caddy obtient un vrai certificat.
Exemple : IP `129.80.1.2` → `DOMAIN=129-80-1-2.sslip.io`. Avec ton propre domaine, crée un enregistrement A vers l'IP.

## 3. Préparer le serveur
```bash
ssh ubuntu@IP
curl -fsSL https://get.docker.com | sudo sh && sudo usermod -aG docker ubuntu   # puis se reconnecter
# L'image Ubuntu d'Oracle bloque aussi 80/443 dans iptables :
sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 80 -j ACCEPT
sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 443 -j ACCEPT
sudo netfilter-persistent save
```

## 4. Envoyer le code et la configuration (depuis ton Mac)
```bash
git push   # ou : rsync -av --exclude venv --exclude .git --exclude 'data/images' --exclude backups ./ ubuntu@IP:daily-food/
ssh ubuntu@IP 'git clone <URL-du-dépôt> daily-food'     # si tu passes par git
```
Édite `.env.remote` en local : renseigne `DOMAIN` et vérifie les mots de passe, puis :
```bash
scp .env.remote ubuntu@IP:daily-food/.env.remote   # le fichier n'est jamais dans git
```

## 5. Démarrer
```bash
ssh ubuntu@IP
cd daily-food
docker compose --env-file .env.remote up -d --build
docker compose --env-file .env.remote logs -f      # attendre « certificate obtained »
```
Ouvre `https://TON-DOMAINE`. Premier démarrage : la base se crée avec toutes les recettes d'origine.

## 6. Reprendre tes données actuelles (plans, historique, photos)
Sur ton Mac : `python backup.py create` → `backups/daily-food-….tar.gz`.
```bash
scp backups/daily-food-XXXX.tar.gz ubuntu@IP:daily-food/restore.tar.gz
ssh ubuntu@IP 'cd daily-food && docker compose --env-file .env.remote run --rm -v $PWD/restore.tar.gz:/in.tar.gz:ro app python backup.py restore /in.tar.gz && docker compose --env-file .env.remote restart app'
```
L'ancienne base du serveur est conservée à côté (`/data/daily_food.db.before-restore-…`).

## 7. Sauvegardes (indépendantes de l'hébergeur)
Sur le serveur, tous les jours à 3 h (garde les 14 dernières) :
```bash
chmod +x deploy/backup.sh && (crontab -l 2>/dev/null; echo "0 3 * * * cd $HOME/daily-food && ./deploy/backup.sh >> backups/backup.log 2>&1") | crontab -
```
Rapatrier chez toi quand tu veux, sans accès au serveur ni à Docker :
```bash
curl -H "Authorization: Bearer $BACKUP_TOKEN" https://TON-DOMAINE/backup/download -o sauvegarde.tar.gz
# ou : scp -r ubuntu@IP:daily-food/backups ./
```
Changer de fournisseur = refaire les étapes 3 à 6 avec la dernière archive.

## 8. Mise à jour
```bash
cd daily-food && git pull && docker compose --env-file .env.remote up -d --build
```
Les volumes (base, photos) sont conservés.

## Sécurité en place
HTTPS + HSTS (Caddy), app non exposée directement, conteneur sans privilèges (utilisateur non-root, système de fichiers en lecture seule, `cap_drop: ALL`), cookies `Secure`, mots de passe en variables d'environnement, blocage des essais par IP réelle.
