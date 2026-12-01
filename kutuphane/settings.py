import json
import os
import secrets
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

from .phone_access import LocalHosts

BASE_DIR = Path(__file__).resolve().parent.parent
MODE = os.environ.get("LIBRARY_MODE", "development")
if MODE not in {"development", "local", "production"}:
    raise ImproperlyConfigured("Geçersiz uygulama çalışma modu.")
DEBUG = MODE == "development"
LOCAL_BROWSER = MODE == "local"
USE_NETWORK_TLS = MODE == "production"
DATA_HOME = Path(os.environ.get("LIBRARY_HOME", BASE_DIR / "instance")).resolve()
config_path = os.environ.get("LIBRARY_CONFIG")
CONFIG = json.loads(Path(config_path).read_text()) if config_path else {}
SECRET_KEY = CONFIG.get("secret_key") or (secrets.token_urlsafe(48) if DEBUG else "")
if not SECRET_KEY or (not DEBUG and len(SECRET_KEY) < 50):
    raise ImproperlyConfigured("Üretim için güçlü bir uygulama anahtarı gerekli.")
HOSTNAME = CONFIG.get("hostname", "")
HTTPS_PORT = int(CONFIG.get("https_port", 8443))
ALLOWED_HOSTS = (
    ["127.0.0.1", "localhost", "[::1]"] if DEBUG else
    LocalHosts(DATA_HOME) if LOCAL_BROWSER else [HOSTNAME, "localhost"]
)
if USE_NETWORK_TLS and not HOSTNAME:
    raise ImproperlyConfigured("Üretim için yerel sunucu adı gerekli.")

INSTALLED_APPS = [
    "django.contrib.auth", "django.contrib.contenttypes",
    "django.contrib.sessions", "django.contrib.messages", "django.contrib.staticfiles",
    "accounts", "catalog", "operations",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "kutuphane.middleware.ResponseHeaders",
    "kutuphane.middleware.MaintenanceGate",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.auth.middleware.LoginRequiredMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "kutuphane.urls"
WSGI_APPLICATION = "kutuphane.wsgi.application"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [BASE_DIR / "templates"],
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
    ]},
}]
DATABASES = {"default": {
    "ENGINE": "django.db.backends.sqlite3",
    "NAME": DATA_HOME / "live" / "library.sqlite3",
    "OPTIONS": {"timeout": 8, "transaction_mode": "IMMEDIATE"},
}}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LANGUAGE_CODE = "tr"
TIME_ZONE = "Europe/Istanbul"
USE_TZ = True
STATIC_URL = "/statik/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = DATA_HOME / "collected"
MEDIA_ROOT = DATA_HOME / "live" / "covers"
BACKUP_ROOT = DATA_HOME / "backups"
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "dashboard"
LOGOUT_REDIRECT_URL = "login"
CSRF_FAILURE_VIEW = "accounts.views.csrf_failure"
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
     "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Strict"
SESSION_COOKIE_SECURE = USE_NETWORK_TLS
SESSION_COOKIE_AGE = 12 * 60 * 60
SESSION_SAVE_EVERY_REQUEST = False
SESSION_COOKIE_NAME = "kutuphane_session"
CSRF_COOKIE_SECURE = USE_NETWORK_TLS
CSRF_COOKIE_HTTPONLY = True
CSRF_COOKIE_SAMESITE = "Strict"
CSRF_TRUSTED_ORIGINS = [] if not USE_NETWORK_TLS else [
    f"https://{HOSTNAME}:{HTTPS_PORT}", f"https://localhost:{HTTPS_PORT}",
]
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https") if USE_NETWORK_TLS else None
SECURE_SSL_REDIRECT = USE_NETWORK_TLS
SECURE_REFERRER_POLICY = "same-origin"
SECURE_HSTS_SECONDS = 86400 if USE_NETWORK_TLS else 0
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
DATA_UPLOAD_MAX_MEMORY_SIZE = 256 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 256 * 1024
FILE_UPLOAD_TEMP_DIR = None
COVER_UPLOAD_MAX_BYTES = 12 * 1024 * 1024
EXTERNAL_ISBN_APPROVED = CONFIG.get("external_isbn_approved") is True
GOOGLE_BOOKS_KEY = CONFIG.get("google_books_key", "")
OPEN_LIBRARY_CONTACT = CONFIG.get("open_library_contact", "")
EXTERNAL_BACKUP_PATH = CONFIG.get("external_backup_path", "")
