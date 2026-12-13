"""Authentification sans fournisseur externe.

- Un mot de passe du foyer (APP_PASSWORD) donne accès à l'app ; chacun choisit son pseudo.
- Un second mot de passe (ADMIN_PASSWORD) active le mode admin pour 12 h.
- Les cookies sont signés (HMAC-SHA256, SECRET_KEY) : le pseudo et le statut admin ne peuvent plus être falsifiés.

Variables d'environnement :
  SECRET_KEY, APP_PASSWORD, ADMIN_PASSWORD   obligatoires en production
  DAILY_FOOD_DEV=1                           mode local : valeurs par défaut, AUCUNE sécurité
  COOKIE_SECURE=1                            cookies réservés à HTTPS (à activer derrière HTTPS)
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import time

SESSION_COOKIE = "session"
ADMIN_COOKIE = "admin_session"
SESSION_MAX_AGE = 365 * 24 * 3600
ADMIN_MAX_AGE = 12 * 3600
RESERVED_NAMES = {"seed", "recettes d'origine"}

MAX_FAILS = 5
LOCK_SECONDS = 300
_fails: dict[str, list] = {}  # ip -> [nombre d'échecs, instant de déverrouillage]
_dev_secret = secrets.token_hex(32)


def dev_mode() -> bool:
    return os.environ.get("DAILY_FOOD_DEV") == "1"


def _get(name: str, dev_default: str = "") -> str:
    value = os.environ.get(name, "")
    if not value and dev_mode():
        return dev_default
    return value


def secret_key() -> str:
    return _get("SECRET_KEY", _dev_secret)


def check_config():
    """Refuse de démarrer en production sans secrets (sinon l'app serait ouverte à tous)."""
    if dev_mode():
        print("⚠️  DAILY_FOOD_DEV=1 : authentification de développement (mot de passe « dev »). Ne pas exposer sur Internet.")
        return
    missing = [n for n in ("SECRET_KEY", "APP_PASSWORD", "ADMIN_PASSWORD") if not os.environ.get(n)]
    if missing:
        raise RuntimeError(f"Variables d'environnement manquantes : {', '.join(missing)} (ou DAILY_FOOD_DEV=1 en local)")
    if len(os.environ["SECRET_KEY"]) < 32:
        raise RuntimeError("SECRET_KEY trop courte : 32 caractères minimum (ex. : python -c 'import secrets;print(secrets.token_hex(32))')")


# ---------- cookies signés ----------

def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def sign(payload: dict) -> str:
    body = _b64(json.dumps({**payload, "t": int(time.time())}, separators=(",", ":")).encode())
    sig = _b64(hmac.new(secret_key().encode(), body.encode(), hashlib.sha256).digest())
    return f"{body}.{sig}"


def verify(token: str | None, max_age: int) -> dict | None:
    if not token or "." not in token or not secret_key():
        return None
    body, _, sig = token.partition(".")
    expected = _b64(hmac.new(secret_key().encode(), body.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        data = json.loads(_unb64(body))
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict) or time.time() - data.get("t", 0) > max_age:
        return None
    return data


def session_user(request) -> str | None:
    data = verify(request.cookies.get(SESSION_COOKIE), SESSION_MAX_AGE)
    return data.get("u") if data else None


def admin_for(request, username: str | None) -> bool:
    """Admin = cookie admin valide (12 h) émis pour CE pseudo."""
    if not username:
        return False
    data = verify(request.cookies.get(ADMIN_COOKIE), ADMIN_MAX_AGE)
    return bool(data) and data.get("u") == username and data.get("a") is True


def set_cookie(response, request, key: str, value: str, max_age: int):
    secure = os.environ.get("COOKIE_SECURE") == "1" or request.url.scheme == "https"
    response.set_cookie(key, value, max_age=max_age, httponly=True, samesite="lax", secure=secure)


# ---------- mots de passe et limitation des essais ----------

def _same(given: str, expected: str) -> bool:
    return bool(expected) and hmac.compare_digest(given.encode(), expected.encode())


def check_app_password(given: str) -> bool:
    return _same(given, _get("APP_PASSWORD", "dev"))


def check_admin_password(given: str) -> bool:
    return _same(given, _get("ADMIN_PASSWORD", "dev"))


def is_locked(ip: str) -> bool:
    entry = _fails.get(ip)
    return bool(entry) and entry[0] >= MAX_FAILS and time.time() < entry[1]


def record_failure(ip: str):
    entry = _fails.get(ip)
    if not entry or time.time() >= entry[1]:  # fenêtre glissante : on repart de zéro après LOCK_SECONDS de calme
        entry = [0, 0.0]
    entry[0] += 1
    entry[1] = time.time() + LOCK_SECONDS
    _fails[ip] = entry


def record_success(ip: str):
    _fails.pop(ip, None)


def clean_username(raw: str) -> str | None:
    name = " ".join((raw or "").split())
    if not name or len(name) > 32 or not name.isprintable() or name.lower() in RESERVED_NAMES:
        return None
    return name
