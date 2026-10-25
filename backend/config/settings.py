import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
DEBUG = os.environ.get("DJANGO_DEBUG", "false").lower() == "true"
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    raise ImproperlyConfigured("Set DJANGO_SECRET_KEY in the environment.")
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
CSRF_TRUSTED_ORIGINS = [
    value.strip()
    for value in os.environ.get("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",")
    if value.strip()
]
INSTALLED_APPS = [
    # До админки: шаблон admin/base_site.html кабинета подменяет стандартный.
    "apps.cabinet",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "drf_spectacular",
    "apps.accounts",
    "apps.companies",
    "apps.news",
    "apps.summaries",
    "apps.analysis",
    "apps.datasets",
    "apps.payments",
    "apps.quality",
    "apps.jury",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "config.urls"
ASGI_APPLICATION = "config.asgi.application"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]

if os.environ.get("DATABASE_ENGINE") == "sqlite":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": os.environ.get("SQLITE_PATH", str(BASE_DIR / "db.sqlite3")),
            # Темы грузятся в несколько потоков, и каждый пишет статьи. По умолчанию SQLite
            # ждёт блокировку 5 секунд, и на большой базе шаг сводки падал с «database is locked».
            "OPTIONS": {"timeout": 20},
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ.get("POSTGRES_DB", "news_analytics"),
            "USER": os.environ.get("POSTGRES_USER", "news_analytics"),
            "PASSWORD": os.environ.get("POSTGRES_PASSWORD", ""),
            "HOST": os.environ.get("POSTGRES_HOST", "localhost"),
            "PORT": os.environ.get("POSTGRES_PORT", "5432"),
            "CONN_MAX_AGE": 0,
            "OPTIONS": {
                "connect_timeout": 5,
                # Пул: поток берёт соединение на время работы с базой и возвращает, а не
                # открывает новое. Размер — на процесс: потоки загрузки тем, сводок, запросов.
                "pool": {
                    "min_size": 2,
                    "max_size": int(os.environ.get("DB_POOL_SIZE", "60")),
                    "timeout": 10,
                },
            },
        }
    }
CACHES = {
    "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"},
    # Ответы модели: тот же запрос получает тот же ответ, и одинаковый бриф даёт одинаковую
    # сводку. Кэш в памяти процесса; при нескольких процессах подключите общий (Redis, база).
    # LLM_CACHE_SECONDS=0 — не кэшировать.
    "llm": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "llm-replies",
        "TIMEOUT": int(os.environ.get("LLM_CACHE_SECONDS", str(24 * 60 * 60))),
        "OPTIONS": {"MAX_ENTRIES": 5000},
    },
}
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LANGUAGE_CODE = "ru-ru"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True
STATIC_URL = "/static/"
STATIC_ROOT = Path(os.environ.get("STATIC_ROOT", str(BASE_DIR / "staticfiles")))
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
REST_FRAMEWORK = {
    # Токен первым: тогда неавторизованный запрос получает 401, а не 403.
    # Basic здесь нет: через него пароль можно подбирать мимо лимита на вход.
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "apps.accounts.authentication.BearerTokenAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    # Поиск может ходить во внешние источники, поэтому у него свой лимит на пользователя.
    "DEFAULT_THROTTLE_RATES": {
        "news_search": os.environ.get("NEWS_SEARCH_RATE", "60/min"),
        "login": os.environ.get("LOGIN_RATE", "10/min"),
        # Сводка гоняет парсер и агента — дорогая операция, поэтому лимит в час.
        "summaries": os.environ.get("SUMMARY_RATE", "30/hour"),
        "questions": os.environ.get("QUESTION_RATE", "120/hour"),
        # Переподключения к стриму редки; лимит не даёт открыть сотни потоков разом.
        "streams": os.environ.get("STREAM_RATE", "300/hour"),
        "feedback": os.environ.get("FEEDBACK_RATE", "300/hour"),
    },
}

# За HTTPS-прокси: cookie только по HTTPS и схема из заголовка nginx.
if os.environ.get("DJANGO_SECURE_COOKIES", "false").lower() == "true":
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SPECTACULAR_SETTINGS = {
    "TITLE": "News analytics API",
    "DESCRIPTION": "Профили компаний и новости по их темам для кейса Альфа-Банка.",
    "VERSION": "0.1.0",
    "SERVE_INCLUDE_SCHEMA": False,
    # Документация раскрывает устройство API, поэтому она только для сотрудников.
    # Basic первым: браузер сам спросит логин и пароль.
    "SERVE_PERMISSIONS": ["rest_framework.permissions.IsAdminUser"],
    "SERVE_AUTHENTICATION": [
        "rest_framework.authentication.BasicAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "COMPONENT_SPLIT_REQUEST": True,
}

ACCOUNTS = {
    "TOKEN_TTL_MINUTES": int(os.environ.get("ACCOUNTS_TOKEN_TTL_MINUTES", "60")),
    # Список демо-клиентов на экране входа. На стенде для жюри удобно, в бою — выключить.
    "SHOW_DEMO_ACCOUNTS": os.environ.get("DEMO_ACCOUNTS_VISIBLE", "false").lower() == "true",
}
# Пароль демо-клиентов. Пусто — команда create_demo_clients их не создаёт.
DEMO_CLIENT_PASSWORD = os.environ.get("DEMO_CLIENT_PASSWORD", "")
# Учётка жюри в админке. Пусто — команда create_jury её не создаёт.
JURY_LOGIN = os.environ.get("JURY_LOGIN", "jury")
JURY_PASSWORD = os.environ.get("JURY_PASSWORD", "")

# Вход из интернет-банка по подписанной ссылке (apps/accounts/bank_sso.py). Секрет общий
# с банком; пусто — вход по ссылке выключен.
BANK_SSO_SECRET = os.environ.get("BANK_SSO_SECRET", "")
if BANK_SSO_SECRET and len(BANK_SSO_SECRET) < 32:
    raise ImproperlyConfigured("BANK_SSO_SECRET must be at least 32 characters.")
# Демо-банк стенда сам подписывает ссылки за банк — только для демо-клиентов.
BANK_DEMO_ENABLED = os.environ.get("BANK_DEMO_ENABLED", "false").lower() == "true"
# Адрес модуля для ссылок из админки, например https://alfa-news.ru. Если админка на своём
# поддомене, вход клиентом в модуле не выкидывает сотрудника из админки: cookie у адресов
# разные. Пусто — тот же адрес, что у админки.
PUBLIC_URL = os.environ.get("PUBLIC_URL", "").rstrip("/")
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
    # Парсер делает сотни запросов; строка на каждый из них только засоряет лог.
    "loggers": {
        "httpx": {"level": "WARNING"},
        "httpcore": {"level": "WARNING"},
        # На каждую страницу без текста trafilatura пишет «discarding data»; итог загрузки
        # статьи парсер записывает сам.
        "trafilatura": {"level": "ERROR"},
    },
}

# Исходные CSV кейса лежат в data/raw (см. data/README.md).
DATA_DIR = Path(os.environ.get("DATA_DIR", str(BASE_DIR.parent / "data")))
# Фронт: с корня — лендинг команды (готовая сборка React), по /app/ — модуль «Анализ бизнеса».
# В разработке их раздаёт Django (config/urls.py), в Docker — nginx.
LANDING_DIR = Path(os.environ.get("LANDING_DIR", str(BASE_DIR.parent / "landing" / "dist")))
FRONTEND_DIR = Path(os.environ.get("FRONTEND_DIR", str(BASE_DIR.parent / "frontend")))

NEWS = {
    "TOPIC_TTL_MINUTES": int(os.environ.get("NEWS_TOPIC_TTL_MINUTES", "60")),
    "WINDOW_DAYS": int(os.environ.get("NEWS_WINDOW_DAYS", "30")),
    "SEARCH_BUDGET_SECONDS": float(os.environ.get("NEWS_SEARCH_BUDGET_SECONDS", "8")),
    "HTTP_TIMEOUT_SECONDS": float(os.environ.get("NEWS_HTTP_TIMEOUT_SECONDS", "15")),
    "ENRICH_TOP_N": int(os.environ.get("NEWS_ENRICH_TOP_N", "10")),
    "WARMUP_ENABLED": os.environ.get("NEWS_WARMUP_ENABLED", "false").lower() == "true",
    # Пользователи считают дни по Москве, поэтому и фильтр по датам — по Москве.
    "TIMEZONE": os.environ.get("NEWS_TIMEZONE", "Europe/Moscow"),
    "RETENTION_DAYS": int(os.environ.get("NEWS_RETENTION_DAYS", "90")),
}

ANALYSIS_REPORTS_DIR = Path(
    os.environ.get("ANALYSIS_REPORTS_DIR", str(BASE_DIR.parent / "artifacts" / "reports"))
)

# Эксперт разбирает каждое событие отдельным вызовом модели (~17 тыс. токенов), поэтому 20
# событий — больше миллиона токенов и полчаса; шесть дают полную сводку примерно за 9 минут.
SUMMARY_EVENTS_FOR_AGENT = int(os.environ.get("SUMMARY_EVENTS_FOR_AGENT", "6"))
if not 1 <= SUMMARY_EVENTS_FOR_AGENT <= 20:
    raise ImproperlyConfigured("SUMMARY_EVENTS_FOR_AGENT must be between 1 and 20.")

BANK_MATERIALS_DIR = Path(
    os.environ.get("BANK_MATERIALS_DIR", str(DATA_DIR / "raw" / "analyzy-alfa"))
)
BANK_SEARCH_DIR = Path(
    os.environ.get("BANK_SEARCH_DIR", str(DATA_DIR / "processed" / "bank-search"))
)
BANK_SEARCH_MIN_SCORE = float(os.environ.get("BANK_SEARCH_MIN_SCORE", "-3"))
