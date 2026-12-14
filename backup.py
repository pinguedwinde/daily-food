"""Sauvegarde / restauration complète de Daily Food, indépendante de l'hébergeur.

Une archive .tar.gz contient :
  - daily_food.db   : instantané cohérent de la base SQLite (API backup, sûr même app en marche)
  - uploads/        : photos ajoutées par l'utilisateur (static/uploads)
  - manifest.json   : date, version du format, nombre de lignes par table

Usage :
  python backup.py create [dossier]        -> backups/daily-food-AAAAMMJJ-HHMMSS.tar.gz
  python backup.py restore archive.tar.gz  -> remplace la base et les uploads (l'existant est mis de côté à côté de la base)
"""
import io
import json
import os
import shutil
import sqlite3
import sys
import tarfile
import tempfile
from datetime import datetime

from database import BASE_DIR, DB_PATH

UPLOAD_DIR = os.path.join(BASE_DIR, "static", "uploads")
FORMAT_VERSION = 1


def snapshot_db(dest_path):
    """Copie cohérente de la base (fonctionne pendant que l'app écrit)."""
    src = sqlite3.connect(DB_PATH)
    dst = sqlite3.connect(dest_path)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


def table_counts(db_path):
    conn = sqlite3.connect(db_path)
    try:
        names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        return {n: conn.execute(f'SELECT COUNT(*) FROM "{n}"').fetchone()[0] for n in names}
    finally:
        conn.close()


def create_backup(fileobj_or_path):
    """Écrit l'archive dans un chemin ou un objet fichier ; renvoie le manifest."""
    with tempfile.TemporaryDirectory() as tmp:
        db_copy = os.path.join(tmp, "daily_food.db")
        snapshot_db(db_copy)
        manifest = {
            "format": FORMAT_VERSION,
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "tables": table_counts(db_copy),
        }
        kwargs = {"fileobj": fileobj_or_path} if hasattr(fileobj_or_path, "write") else {"name": fileobj_or_path}
        with tarfile.open(mode="w:gz", **kwargs) as tar:
            tar.add(db_copy, arcname="daily_food.db")
            if os.path.isdir(UPLOAD_DIR):
                tar.add(UPLOAD_DIR, arcname="uploads")
            data = json.dumps(manifest, ensure_ascii=False, indent=2).encode()
            info = tarfile.TarInfo("manifest.json")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return manifest


def backup_filename():
    return f"daily-food-{datetime.now().strftime('%Y%m%d-%H%M%S')}.tar.gz"


def restore_backup(archive_path):
    """Remplace la base et les uploads par ceux de l'archive. L'existant est mis de côté (.before-restore)."""
    with tempfile.TemporaryDirectory() as tmp:
        with tarfile.open(archive_path, "r:gz") as tar:
            names = tar.getnames()
            if "daily_food.db" not in names or "manifest.json" not in names:
                raise SystemExit("Archive invalide : daily_food.db ou manifest.json manquant")
            for m in tar.getmembers():  # refuse tout chemin suspect (../, absolu, liens)
                if m.name.startswith(("/", "..")) or ".." in m.name.split("/") or not (m.isfile() or m.isdir()):
                    raise SystemExit(f"Archive refusée : entrée suspecte {m.name!r}")
            tar.extractall(tmp, filter="data")
        check = sqlite3.connect(os.path.join(tmp, "daily_food.db"))
        try:
            if check.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise SystemExit("Base de l'archive corrompue, restauration annulée")
        finally:
            check.close()

        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        if os.path.exists(DB_PATH):
            shutil.move(DB_PATH, f"{DB_PATH}.before-restore-{stamp}")
        for ext in ("-wal", "-shm"):
            if os.path.exists(DB_PATH + ext):
                os.remove(DB_PATH + ext)
        shutil.copy2(os.path.join(tmp, "daily_food.db"), DB_PATH)

        new_uploads = os.path.join(tmp, "uploads")
        if os.path.isdir(new_uploads):
            os.makedirs(UPLOAD_DIR, exist_ok=True)
            old_files = os.listdir(UPLOAD_DIR)
            if old_files:
                # UPLOAD_DIR peut être un point de montage (Docker) : on archive son contenu au lieu de le déplacer
                with tarfile.open(f"{DB_PATH}.before-restore-{stamp}.uploads.tar.gz", "w:gz") as tar:
                    for name in old_files:
                        tar.add(os.path.join(UPLOAD_DIR, name), arcname=f"uploads/{name}")
                for name in old_files:
                    path = os.path.join(UPLOAD_DIR, name)
                    shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)
            shutil.copytree(new_uploads, UPLOAD_DIR, dirs_exist_ok=True)
    return table_counts(DB_PATH)


def main(argv):
    if len(argv) >= 2 and argv[1] == "create":
        out_dir = argv[2] if len(argv) > 2 else os.path.join(BASE_DIR, "backups")
        os.makedirs(out_dir, exist_ok=True)
        path = os.path.join(out_dir, backup_filename())
        manifest = create_backup(path)
        print(f"Sauvegarde créée : {path} ({os.path.getsize(path) // 1024} Ko)")
        print("Contenu :", ", ".join(f"{k}={v}" for k, v in manifest["tables"].items()))
    elif len(argv) == 3 and argv[1] == "restore":
        counts = restore_backup(argv[2])
        print("Restauration terminée :", ", ".join(f"{k}={v}" for k, v in counts.items()))
        print("Redémarre l'application pour qu'elle relise la base.")
    else:
        print(__doc__)
        sys.exit(1)


if __name__ == "__main__":
    main(sys.argv)
