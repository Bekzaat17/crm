import os
import secrets
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR.parent / ".env")
# По умолчанию рабочий режим: локальный .env явно включает CRM_DEBUG=1.
DEBUG = os.getenv("CRM_DEBUG", "0") == "1"
SECRET_KEY = os.getenv("CRM_SECRET_KEY", "")
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured("Задайте CRM_SECRET_KEY перед запуском.")
    SECRET_KEY = secrets.token_urlsafe(48)

ALLOWED_HOSTS = os.getenv("CRM_ALLOWED_HOSTS", "localhost,127.0.0.1,testserver").split(
    ","
)
INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.staticfiles",
    "crm",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "crm.middleware.PrivateResponseMiddleware",
]
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
AUTH_USER_MODEL = "crm.User"
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 10},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
if os.getenv("CRM_DB_ENGINE", "sqlite") == "postgres":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.getenv("CRM_DB_NAME", "rehubpro_crm"),
            "USER": os.getenv("CRM_DB_USER", "rehubpro_crm"),
            "PASSWORD": os.environ["CRM_DB_PASSWORD"],
            "HOST": os.getenv("CRM_DB_HOST", "127.0.0.1"),
            "PORT": os.getenv("CRM_DB_PORT", "5432"),
            "CONN_MAX_AGE": 60,
        }
    }
else:
    if not DEBUG:
        raise ImproperlyConfigured("Для рабочего окружения используйте PostgreSQL.")
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
            # Панель и фоновый импорт одновременно обновляют счётчик запросов.
            "OPTIONS": {"transaction_mode": "IMMEDIATE"},
        }
    }

LANGUAGE_CODE = "ru"
TIME_ZONE = "Asia/Almaty"
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
SESSION_COOKIE_NAME = "rehubcrm_session"
CSRF_COOKIE_NAME = "rehubcrm_csrf"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = 60 * 60 * 12
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
CSRF_TRUSTED_ORIGINS = os.getenv(
    "CRM_TRUSTED_ORIGINS", "http://127.0.0.1:3100,http://localhost:3100"
).split(",")
CSRF_FAILURE_VIEW = "crm.accounts.views.csrf_failure"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
SECURE_SSL_REDIRECT = not DEBUG
DATA_UPLOAD_MAX_MEMORY_SIZE = 16 * 1024
FRONTEND_URL = os.getenv("CRM_FRONTEND_URL", "http://127.0.0.1:3100").rstrip("/")
EMAIL_BACKEND = os.getenv(
    "CRM_EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend"
)
EMAIL_HOST = os.getenv("CRM_EMAIL_HOST", "localhost")
EMAIL_PORT = int(os.getenv("CRM_EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.getenv("CRM_EMAIL_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("CRM_EMAIL_PASSWORD", "")
EMAIL_USE_TLS = os.getenv("CRM_EMAIL_TLS", "1") == "1"
EMAIL_TIMEOUT = 10
DEFAULT_FROM_EMAIL = os.getenv("CRM_FROM_EMAIL", "RehubPro CRM <noreply@localhost>")
if not DEBUG and EMAIL_BACKEND != "django.core.mail.backends.smtp.EmailBackend":
    raise ImproperlyConfigured("Для рабочего окружения настройте отправку почты SMTP.")
PASSWORD_RESET_TIMEOUT = 60 * 60

# Ключ шифрования хранится отдельно от базы и должен сохраняться при переносе CRM.
INTEGRATION_ENCRYPTION_KEY = os.getenv("CRM_INTEGRATION_KEY", "")
if not INTEGRATION_ENCRYPTION_KEY:
    if not DEBUG:
        raise ImproperlyConfigured("Задайте CRM_INTEGRATION_KEY перед запуском.")
    # Только разработка: ключ живёт до перезапуска, сохранённые данные не расшифровать.
    from cryptography.fernet import Fernet

    INTEGRATION_ENCRYPTION_KEY = Fernet.generate_key().decode()
CENTER_ALLOWED_DOMAINS = tuple(
    x.strip().lower()
    for x in os.getenv("CRM_CENTER_ALLOWED_DOMAINS", "rehubpro.kz").split(",")
    if x.strip()
)

# ИИ-помощник (crm/assistant). Без провайдера помощник выключен.
# ollama — модель на своём сервере (CRM_AI_BASE_URL, по умолчанию
# http://127.0.0.1:11434/v1); openai и anthropic — внешние: компания включает их
# отдельным согласием. Распознавание звонков — OpenAI-совместимый сервис.
CRM_AI = {
    "provider": os.getenv("CRM_AI_PROVIDER", "").strip().lower(),
    "model": os.getenv("CRM_AI_MODEL", "").strip(),
    "base_url": os.getenv("CRM_AI_BASE_URL", "").strip(),
    "api_key": os.getenv("CRM_AI_API_KEY", ""),
    "transcribe_url": os.getenv("CRM_AI_TRANSCRIBE_URL", "").strip(),
    "transcribe_model": os.getenv("CRM_AI_TRANSCRIBE_MODEL", "").strip(),
    "transcribe_api_key": os.getenv("CRM_AI_TRANSCRIBE_API_KEY", ""),
    "timeout": float(os.getenv("CRM_AI_TIMEOUT", "180")),
}

# Версия Graph API для WhatsApp Business Cloud API (кабинет Meta → API Setup).
CRM_WHATSAPP_API_VERSION = os.getenv("CRM_WHATSAPP_API_VERSION", "v23.0")
CRM_INSTAGRAM_API_VERSION = os.getenv("CRM_INSTAGRAM_API_VERSION", "v23.0")

# Уведомления. Без токена или VAPID-ключей соответствующий канал выключен.
TELEGRAM_BOT_TOKEN = os.getenv("CRM_TELEGRAM_BOT_TOKEN", "")
TELEGRAM_BOT_USERNAME = os.getenv("CRM_TELEGRAM_BOT_USERNAME", "").lstrip("@")
VAPID_PUBLIC_KEY = os.getenv("CRM_VAPID_PUBLIC_KEY", "")
VAPID_PRIVATE_KEY = os.getenv("CRM_VAPID_PRIVATE_KEY", "")
VAPID_SUBJECT = os.getenv("CRM_VAPID_SUBJECT", "mailto:noreply@localhost")
# Письма со ссылками уходят через очередь; отправитель заменяется в тестах.
CRM_MAILER = "crm.notifications.mail.OutboxMailer"

# Расширения, которым CRM выдаёт доступ при входе (ID из chrome://extensions).
EXTENSION_IDS = tuple(
    x.strip()
    for x in os.getenv("CRM_EXTENSION_IDS", "bmpbpohmpkpikemmocmchnhccmcneolc").split(
        ","
    )
    if x.strip()
)

# Прокси, которым разрешено передавать адрес клиента в X-Forwarded-For.
TRUSTED_PROXIES = tuple(
    x.strip()
    for x in os.getenv("CRM_TRUSTED_PROXIES", "127.0.0.1,::1").split(",")
    if x.strip()
)

# Только серверные адреса выделенных экземпляров WAHA Core.
WAHA_NODES = os.getenv("CRM_WAHA_NODES", "{}")
WAHA_CALLBACK = os.getenv("CRM_WAHA_CALLBACK", FRONTEND_URL).rstrip("/")

# Денежные лимиты задаются оператором и не редактируются компаниями.
AI_POLICY = os.getenv("CRM_AI_POLICY", "{}")
AI_BRIDGE_KEYS = os.getenv("CRM_AI_BRIDGE_KEYS", "{}")

RAG_PGVECTOR = os.getenv("CRM_RAG_PGVECTOR", "0") == "1"
RAG_MODEL_DIR = Path(os.getenv("CRM_RAG_MODEL_DIR", BASE_DIR.parent / ".local" / "e5"))
AI_COMMERCIAL = os.getenv("CRM_AI_COMMERCIAL", "0" if DEBUG else "1") != "0"
AI_PROFILES = os.getenv("CRM_AI_PROFILES", "{}")

# Совместимость со старыми клиентами API сопровождения.
LEGACY_AFTERCARE = os.getenv("CRM_LEGACY_AFTERCARE", "0") == "1"
