"""Uploads d'images et téléchargement distant : vrai type, taille, SSRF."""
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import images  # noqa: E402
from app import UPLOAD_DIR, app  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 32


# ---------- détection du type et URL acceptées ----------

@pytest.mark.parametrize("data,ext", [
    (PNG, ".png"), (JPG, ".jpg"), (b"GIF89a" + b"\0" * 10, ".gif"),
    (b"RIFF\0\0\0\0WEBPVP8 ", ".webp"), (b"\0\0\0\x1cftypavif" + b"\0" * 4, ".avif"),
    (b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>", None),
    (b"<html><script>alert(1)</script></html>", None), (b"MZ\x90\x00", None), (b"", None),
])
def test_detect_image_ext(data, ext):
    assert images.detect_image_ext(data[:16]) == ext


@pytest.mark.parametrize("url,ok", [
    ("/static/img/recipes/poulet-yassa.jpg", True), ("/static/uploads/ab12.png", True),
    ("https://upload.wikimedia.org/a/b.jpg", True), ("http://exemple.fr/x.png", True),
    ("/static/../.env.prod", False), ("/static/img/../../app.py", False), ("/etc/passwd", False),
    ("javascript:alert(1)", False), ("data:text/html,<script>", False), ("file:///etc/passwd", False),
    ("//evil.example/x.png", False), ("", False), (None, False),
])
def test_clean_image_url(url, ok):
    result = images.clean_image_url(url)
    assert (result is not None) is ok
    assert result in (None, url)


def test_save_image_ignores_filename_and_checks_content(tmp_path):
    path = images.save_image(PNG, str(tmp_path))
    assert path.startswith("/static/uploads/") and path.endswith(".png")
    assert len(os.listdir(tmp_path)) == 1
    with pytest.raises(images.ImageError):
        images.save_image(b"<?php system($_GET[0]); ?>", str(tmp_path))
    with pytest.raises(images.ImageError):
        images.save_image(PNG + b"\0" * images.MAX_IMAGE_BYTES, str(tmp_path))


# ---------- SSRF ----------

@pytest.mark.parametrize("url", [
    "http://127.0.0.1/x.png", "http://localhost/x.png", "http://169.254.169.254/latest/meta-data/",
    "http://10.0.0.5/x.png", "http://192.168.1.1/x.png", "http://172.16.0.1/x.png", "http://[::1]/x.png",
    "http://[::ffff:127.0.0.1]/x.png", "http://0.0.0.0/x.png", "http://2130706433/x.png",
    "http://127.0.0.1:22/x.png", "https://example.com:8080/x.png",
    "http://user:pass@example.com/x.png", "ftp://example.com/x.png", "file:///etc/passwd",
])
def test_fetch_blocks_internal_targets(url):
    with pytest.raises(images.ImageError):
        images.fetch_image_bytes(url)


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/ok.png":
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")  # le Content-Type ment : seul le contenu compte
            self.end_headers()
            self.wfile.write(PNG)
        elif self.path == "/page.html":
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"<html>pas une image</html>")
        elif self.path == "/redirect-internal":
            self.send_response(302)
            self.send_header("Location", "http://169.254.169.254/latest/meta-data/")
            self.end_headers()
        elif self.path == "/redirect-file":
            self.send_response(302)
            self.send_header("Location", "file:///etc/passwd")
            self.end_headers()
        elif self.path == "/huge":
            self.send_response(200)
            self.end_headers()
            self.wfile.write(PNG + b"\0" * (images.MAX_IMAGE_BYTES + 10))

    def log_message(self, *a):
        pass


@pytest.fixture()
def local_server(monkeypatch):
    """Serveur sur 127.0.0.1 autorisé UNIQUEMENT pour ces tests ; toute autre adresse reste soumise à la vraie règle."""
    srv = HTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    real_check, real_ports = images._check_public, images.ALLOWED_PORTS
    monkeypatch.setattr(images, "_check_public", lambda ip: None if ip == "127.0.0.1" else real_check(ip))
    monkeypatch.setattr(images, "ALLOWED_PORTS", set(real_ports) | {srv.server_port})
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def test_fetch_happy_path_ignores_content_type(local_server, tmp_path):
    assert images.download_image(local_server + "/ok.png", str(tmp_path)).endswith(".png")


def test_fetch_rejects_non_image_and_oversize(local_server, tmp_path):
    for path in ("/page.html", "/huge"):
        with pytest.raises(images.ImageError):
            images.download_image(local_server + path, str(tmp_path))
    assert os.listdir(tmp_path) == []


@pytest.mark.parametrize("path", ["/redirect-internal", "/redirect-file"])
def test_fetch_blocks_redirects_to_internal_targets(local_server, path):
    with pytest.raises(images.ImageError):
        images.fetch_image_bytes(local_server + path)


# ---------- via l'application ----------

@pytest.fixture()
def admin():
    c = TestClient(app, follow_redirects=False)
    c.post("/login", data={"username": "test", "password": "maison"})
    c.post("/admin/toggle", data={"password": "chef"})
    return c


def test_admin_upload_rejects_fake_image(admin):
    r = admin.post("/admin/meals/1/image", files={"file": ("photo.png", b"<?php evil(); ?>", "image/png")})
    assert r.status_code == 400


def test_admin_upload_accepts_real_image_and_renames(admin):
    r = admin.post("/admin/meals/1/image", files={"file": ("../../evil.php", PNG, "image/png")})
    assert r.status_code == 200
    url = r.json()["image_url"]
    assert url.startswith("/static/uploads/") and url.endswith(".png") and "evil" not in url
    os.remove(os.path.join(UPLOAD_DIR, os.path.basename(url)))


def test_admin_download_blocks_ssrf(admin):
    r = admin.post("/admin/meals/1/image", data={"url": "http://169.254.169.254/latest/meta-data/", "download": "1"})
    assert r.status_code == 400


def test_admin_rejects_javascript_url(admin):
    assert admin.post("/admin/meals/1/image", data={"url": "javascript:alert(1)"}).status_code == 400


def test_import_sanitizes_image_url_and_limits_size(admin):
    import json
    r = admin.post("/import", data={"data": json.dumps([{"name": "Plat piégé xyz", "image_url": "/static/../.env.prod"}])})
    assert r.status_code == 303
    page = admin.get("/meals?q=Plat+pi%C3%A9g%C3%A9+xyz")
    assert ".env.prod" not in page.text
    big = admin.post("/import", files={"file": ("x.json", b"[" + b" " * (10 * 1024 * 1024 + 1) + b"]")})
    assert big.status_code == 413


def test_nosniff_header(admin):
    assert admin.get("/login").headers["x-content-type-options"] == "nosniff"
