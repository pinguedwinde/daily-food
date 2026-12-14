"""Entrées d'images sécurisées : détection du vrai type, limites de taille, téléchargement protégé contre le SSRF."""
import http.client
import ipaddress
import os
import re
import secrets
import socket
import ssl
import urllib.error
import urllib.parse
import urllib.request

MAX_IMAGE_BYTES = 8 * 1024 * 1024
FETCH_TIMEOUT = 15
MAX_REDIRECTS = 3
ALLOWED_PORTS = {80, 443}
UA = "daily-food/1.0 (usage personnel)"


class ImageError(ValueError):
    """Erreur lisible par l'utilisateur (message en français)."""


def detect_image_ext(head: bytes) -> str | None:
    """Type réel d'après les premiers octets (jamais d'après le nom de fichier ni le Content-Type). SVG volontairement exclu (XSS)."""
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ".webp"
    if head[4:8] == b"ftyp" and head[8:12] in (b"avif", b"avis"):
        return ".avif"
    return None


def save_image(data: bytes, upload_dir: str) -> str:
    """Vérifie les octets puis écrit sous un nom aléatoire ; l'extension vient du contenu détecté."""
    if len(data) > MAX_IMAGE_BYTES:
        raise ImageError("Image trop lourde (8 Mo max)")
    ext = detect_image_ext(data[:16])
    if not ext:
        raise ImageError("Format d'image non supporté (JPEG, PNG, WebP, GIF ou AVIF)")
    name = f"{secrets.token_hex(12)}{ext}"
    with open(os.path.join(upload_dir, name), "wb") as f:
        f.write(data)
    return f"/static/uploads/{name}"


def read_upload(fileobj, limit: int = MAX_IMAGE_BYTES) -> bytes:
    """Lit un fichier téléversé par blocs et s'arrête dès que la limite est dépassée."""
    chunks, total = [], 0
    while True:
        chunk = fileobj.read(64 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise ImageError("Image trop lourde (8 Mo max)")
        chunks.append(chunk)
    return b"".join(chunks)


# ---------- URL d'image acceptées en base ----------

_SAFE_LOCAL = re.compile(r"^/static/(img|uploads)/[A-Za-z0-9._/-]+$")


def clean_image_url(url) -> str | None:
    """Une image est soit un chemin local sûr, soit une URL http(s). Tout le reste est écarté."""
    url = (url or "").strip()
    if not url:
        return None
    if url.startswith("/"):
        return url if _SAFE_LOCAL.match(url) and ".." not in url.split("/") else None
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme in ("http", "https") and parsed.hostname and len(url) <= 2000:
        return url
    return None


# ---------- téléchargement distant protégé (SSRF) ----------

def _check_public(ip_text: str):
    ip = ipaddress.ip_address(ip_text)
    if getattr(ip, "ipv4_mapped", None):
        ip = ip.ipv4_mapped
    if not ip.is_global:  # privé, loopback, link-local (métadonnées cloud 169.254.x), CGNAT, réservé…
        raise ImageError("Adresse non autorisée")


def _connect_public(host: str, port: int):
    """Résout le nom, refuse toute adresse non publique, puis se connecte à l'IP vérifiée (anti DNS-rebinding)."""
    if port not in ALLOWED_PORTS:
        raise ImageError("Port non autorisé")
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror:
        raise ImageError("Nom de domaine introuvable")
    for _, _, _, _, sockaddr in infos:
        _check_public(sockaddr[0])
    last = None
    for family, stype, proto, _, sockaddr in infos:
        try:
            s = socket.socket(family, stype, proto)
            s.settimeout(FETCH_TIMEOUT)
            s.connect(sockaddr)
            return s
        except OSError as e:
            last = e
    raise ImageError(f"Connexion impossible ({last})")


class _SafeHTTPConnection(http.client.HTTPConnection):
    def connect(self):
        self.sock = _connect_public(self.host, self.port)


class _SafeHTTPSConnection(http.client.HTTPSConnection):
    def connect(self):
        sock = _connect_public(self.host, self.port)
        self.sock = ssl.create_default_context().wrap_socket(sock, server_hostname=self.host)


class _HTTP(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_SafeHTTPConnection, req)


class _HTTPS(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_SafeHTTPSConnection, req)


class _Redirects(urllib.request.HTTPRedirectHandler):
    max_redirections = MAX_REDIRECTS

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlparse(newurl).scheme not in ("http", "https"):
            raise ImageError("Redirection non autorisée")
        return super().redirect_request(req, fp, code, msg, headers, newurl)  # chaque saut repasse par _connect_public


def fetch_image_bytes(url: str) -> bytes:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ImageError("URL invalide")
    if parsed.username or parsed.password:
        raise ImageError("URL invalide")
    opener = urllib.request.build_opener(_HTTP, _HTTPS, _Redirects)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with opener.open(req, timeout=FETCH_TIMEOUT) as r:
            data = r.read(MAX_IMAGE_BYTES + 1)
    except ImageError:
        raise
    except urllib.error.HTTPError:
        raise ImageError("Le site distant a refusé le téléchargement")
    except Exception as e:  # réseau, TLS, redirections trop nombreuses…
        cause = e.reason if isinstance(e, urllib.error.URLError) else e
        if isinstance(cause, ImageError):
            raise cause
        raise ImageError("Téléchargement impossible")
    if len(data) > MAX_IMAGE_BYTES:
        raise ImageError("Image trop lourde (8 Mo max)")
    return data


def download_image(url: str, upload_dir: str) -> str:
    return save_image(fetch_image_bytes(url), upload_dir)
