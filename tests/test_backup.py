"""Sauvegarde / restauration complète."""
import os
import sys
import tempfile

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)

import sqlite3  # noqa: E402
import tarfile  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402

import backup  # noqa: E402
from app import app  # noqa: E402


def test_endpoint_disabled_without_token(monkeypatch):
    monkeypatch.delenv("BACKUP_TOKEN", raising=False)
    with TestClient(app) as c:
        assert c.get("/backup/download").status_code == 404
        assert c.get("/backup/download", headers={"Authorization": "Bearer "}).status_code == 404


def test_endpoint_rejects_bad_token_and_serves_good_one(monkeypatch):
    monkeypatch.setenv("BACKUP_TOKEN", "s3cret")
    with TestClient(app) as c:
        assert c.get("/backup/download", headers={"Authorization": "Bearer nope"}).status_code == 404
        r = c.get("/backup/download", headers={"Authorization": "Bearer s3cret"})
        assert r.status_code == 200
        path = os.path.join(tempfile.mkdtemp(), "b.tar.gz")
        open(path, "wb").write(r.content)
        assert "daily_food.db" in tarfile.open(path).getnames()


def test_roundtrip_restore(tmp_path):
    with TestClient(app):
        pass  # init_db
    archive = str(tmp_path / "a.tar.gz")
    manifest = backup.create_backup(archive)
    assert manifest["tables"]["meals"] > 0
    conn = sqlite3.connect(backup.DB_PATH)
    conn.execute("DELETE FROM meals")
    conn.commit()
    conn.close()
    counts = backup.restore_backup(archive)
    assert counts["meals"] == manifest["tables"]["meals"]


def test_restore_replaces_uploads_and_keeps_previous_ones(tmp_path, monkeypatch):
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    (uploads / "a.png").write_bytes(b"A")
    monkeypatch.setattr(backup, "UPLOAD_DIR", str(uploads))
    archive = str(tmp_path / "u.tar.gz")
    backup.create_backup(archive)
    (uploads / "a.png").unlink()
    (uploads / "nouvelle.png").write_bytes(b"N")
    backup.restore_backup(archive)
    assert sorted(os.listdir(uploads)) == ["a.png"]  # état de la sauvegarde, dossier conservé (point de montage Docker)
    kept = [f for f in os.listdir(os.path.dirname(backup.DB_PATH)) if f.endswith(".uploads.tar.gz")]
    assert kept, "les photos remplacées doivent être archivées à côté de la base"
