"""
SpeakUp AI — Django settings.

Values come from environment variables (or the .env file next to manage.py).
Defaults are safe for local development: SQLite, in-memory channel layer, DEBUG on.
"""
from datetime import timedelta
import json
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    """Tiny .env reader (KEY=VALUE lines) so no extra package is needed."""
    if not path.exists():
        return
    for raw in path.read_text(encoding='utf-8').splitlines():
        line = raw.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(BASE_DIR / '.env')


def env(name: str, default: str = '') -> str:
    return os.environ.get(name, default)


def env_bool(name: str, default: bool = False) -> bool:
    return env(name, str(default)).lower() in {'1', 'true', 'yes', 'on'}


def env_list(name: str, default: str = '') -> list[str]:
    return [x.strip() for x in env(name, default).split(',') if x.strip()]


DEBUG = env_bool('DJANGO_DEBUG', True)
SECRET_KEY = env('DJANGO_SECRET_KEY', 'dev-only-insecure-key-change-me-0123456789abcdefghij')
# 40+ characters: a generated 256-bit key (e.g. Render's generateValue) is 44 characters long.
if not DEBUG and (SECRET_KEY.startswith(('dev-only', 'change-me')) or len(SECRET_KEY) < 40):
    raise RuntimeError('Set a random DJANGO_SECRET_KEY (40+ characters) when DJANGO_DEBUG is off.')

ALLOWED_HOSTS = env_list('DJANGO_ALLOWED_HOSTS', 'localhost,127.0.0.1')
if env('RENDER_EXTERNAL_HOSTNAME'):  # Render.com sets the service's public host name
    ALLOWED_HOSTS.append(env('RENDER_EXTERNAL_HOSTNAME'))

INSTALLED_APPS = [
    'daphne',  # `manage.py runserver` serves ASGI (HTTP + WebSocket)
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'rest_framework',
    'rest_framework_simplejwt.token_blacklist',
    'corsheaders',
    'channels',
    'apps.core',
    'apps.accounts',
    'apps.learning',
    'apps.safety',
    'apps.billing',
    'apps.live',
]

MIDDLEWARE = [
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

try:  # serves the built frontend and admin static files; optional so an older .venv still starts
    import whitenoise  # noqa: F401

    MIDDLEWARE.insert(2, 'whitenoise.middleware.WhiteNoiseMiddleware')
    HAS_WHITENOISE = True
except ImportError:
    HAS_WHITENOISE = False

ROOT_URLCONF = 'config.urls'
WSGI_APPLICATION = 'config.wsgi.application'
ASGI_APPLICATION = 'config.asgi.application'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

# --- Database: SQLite by default, PostgreSQL when POSTGRES_DB is set (pip install "psycopg[binary]").
if env('POSTGRES_DB'):
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': env('POSTGRES_DB'),
            'USER': env('POSTGRES_USER', 'postgres'),
            'PASSWORD': env('POSTGRES_PASSWORD'),
            'HOST': env('POSTGRES_HOST', '127.0.0.1'),
            'PORT': env('POSTGRES_PORT', '5432'),
        }
    }
else:
    DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': BASE_DIR / 'db.sqlite3'}}

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
AUTH_USER_MODEL = 'accounts.User'

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
]

LANGUAGE_CODE = 'uz'
LANGUAGES = [('uz', 'Oʻzbekcha'), ('ru', 'Русский'), ('en', 'English')]
TIME_ZONE = env('DJANGO_TIME_ZONE', 'Asia/Tashkent')
USE_I18N = True
USE_TZ = True

STATIC_URL = 'static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
MEDIA_URL = 'media/'
MEDIA_ROOT = BASE_DIR / 'media'

# Built frontend (`npm run build` in frontend/) is served from the same server: http://<host>:8010/
FRONTEND_DIST = Path(env('FRONTEND_DIST', str(BASE_DIR.parent / 'frontend' / 'dist')))
WHITENOISE_ROOT = FRONTEND_DIST if FRONTEND_DIST.exists() else None
WHITENOISE_AUTOREFRESH = DEBUG
WHITENOISE_MAX_AGE = 0 if DEBUG else 3600
WHITENOISE_MIMETYPES = {'.webmanifest': 'application/manifest+json'}  # installable app (Add to Home Screen)
STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {
        'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage' if (HAS_WHITENOISE and not DEBUG)
        else 'django.contrib.staticfiles.storage.StaticFilesStorage',
    },
}

# --- Security (production: DJANGO_DEBUG=0 behind HTTPS)
# Own cookie names: browsers share localhost cookies between ports, so another local Django project
# (also on localhost) would otherwise overwrite our admin login and CSRF cookie, and we theirs.
SESSION_COOKIE_NAME = 'speakup_sessionid'
CSRF_COOKIE_NAME = 'speakup_csrftoken'
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'
SECURE_REFERRER_POLICY = 'strict-origin-when-cross-origin'
if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
    SECURE_SSL_REDIRECT = env_bool('SECURE_SSL_REDIRECT', True)
    SESSION_COOKIE_SECURE = env_bool('SECURE_COOKIES', True)
    CSRF_COOKIE_SECURE = env_bool('SECURE_COOKIES', True)
    SECURE_HSTS_SECONDS = int(env('SECURE_HSTS_SECONDS', '31536000'))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool('SECURE_HSTS_INCLUDE_SUBDOMAINS', False)
    DATA_UPLOAD_MAX_MEMORY_SIZE = 20 * 1024 * 1024

# --- REST framework
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': ['rest_framework_simplejwt.authentication.JWTAuthentication'],
    'DEFAULT_PERMISSION_CLASSES': ['rest_framework.permissions.IsAuthenticated'],
    'DEFAULT_RENDERER_CLASSES': ['rest_framework.renderers.JSONRenderer']
    + (['rest_framework.renderers.BrowsableAPIRenderer'] if DEBUG else []),
    'DEFAULT_PARSER_CLASSES': [
        'rest_framework.parsers.JSONParser',
        'rest_framework.parsers.MultiPartParser',
        'rest_framework.parsers.FormParser',
    ],
    'EXCEPTION_HANDLER': 'apps.core.exceptions.problem_exception_handler',
    'DEFAULT_THROTTLE_CLASSES': ['rest_framework.throttling.ScopedRateThrottle'],
    'DEFAULT_THROTTLE_RATES': {'otp': env('OTP_THROTTLE', '100/hour' if DEBUG else '10/hour'), 'ai': env('AI_THROTTLE', '120/hour')},
    'UNAUTHENTICATED_USER': None,
}

SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(minutes=int(env('JWT_ACCESS_MINUTES', '30'))),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=int(env('JWT_REFRESH_DAYS', '30'))),
    'ROTATE_REFRESH_TOKENS': True,
    'BLACKLIST_AFTER_ROTATION': True,
    'UPDATE_LAST_LOGIN': True,
    'USER_ID_FIELD': 'id',
    'USER_ID_CLAIM': 'user_id',
    'AUTH_HEADER_TYPES': ('Bearer',),
}

# --- CORS: the Vite dev server proxies /api and /ws, so CORS is only needed for other origins.
CORS_ALLOWED_ORIGINS = env_list('CORS_ALLOWED_ORIGINS', 'http://localhost:5180,http://127.0.0.1:5180')
CORS_ALLOW_HEADERS = [
    'accept', 'accept-language', 'authorization', 'content-type', 'idempotency-key', 'x-requested-with',
]
CSRF_TRUSTED_ORIGINS = env_list('CSRF_TRUSTED_ORIGINS', 'http://localhost:5180,http://127.0.0.1:5180')

# --- Sharing through a temporary HTTPS tunnel (Start-Share.cmd), so a second laptop can join live calls.
# The tunnel ends TLS and forwards to 127.0.0.1:8010 with X-Forwarded-Proto: https.
SHARE_TUNNEL = env_bool('SHARE_TUNNEL', False)
if SHARE_TUNNEL:
    ALLOWED_HOSTS += ['.trycloudflare.com']
    CSRF_TRUSTED_ORIGINS += ['https://*.trycloudflare.com']
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

# --- Channels (WebSocket /ws/match/). Redis for several processes: REDIS_URL=redis://127.0.0.1:6379/0
if env('REDIS_URL'):
    CHANNEL_LAYERS = {
        'default': {'BACKEND': 'channels_redis.core.RedisChannelLayer', 'CONFIG': {'hosts': [env('REDIS_URL')]}}
    }
else:
    CHANNEL_LAYERS = {'default': {'BACKEND': 'channels.layers.InMemoryChannelLayer'}}

# --- Product settings (TZ)
SPEAKUP = {
    # OTP code is returned in the response so it can be tested without an SMS gateway. Never in production.
    'OTP_DEV_CODE': env_bool('OTP_DEV_CODE', DEBUG),
    'OTP_TTL_SECONDS': 5 * 60,
    'OTP_MAX_TRIES': 5,
    # Google/Apple sign-in without a real provider token (development only).
    'SOCIAL_SANDBOX': env_bool('SOCIAL_SANDBOX', DEBUG),
    # OneID / document check completes immediately (development only).
    'AGE_VERIFICATION_SANDBOX': env_bool('AGE_VERIFICATION_SANDBOX', DEBUG),
    # Payme / Click / card checkout is marked paid at once (development only).
    'PAYMENTS_SANDBOX': env_bool('PAYMENTS_SANDBOX', DEBUG),
    # Demo partners join the live queue when no real learner is waiting (development only).
    'DEMO_PARTNERS': env_bool('DEMO_PARTNERS', DEBUG),
    'DEMO_PARTNER_WAIT_SECONDS': float(env('DEMO_PARTNER_WAIT_SECONDS', '3')),
    # The demo role switch in Settings (learner / moderator / methodist / admin).
    'ALLOW_ROLE_SWITCH': env_bool('ALLOW_ROLE_SWITCH', DEBUG),
    # WebRTC: STUN is enough on most networks; add a TURN server for strict NATs (RTC_ICE_SERVERS as JSON).
    'RTC_ICE_SERVERS': json.loads(env('RTC_ICE_SERVERS', '[{"urls": ["stun:stun.l.google.com:19302", "stun:stun1.l.google.com:19302"]}]')),
    # TURN relay credentials API (needed between different networks), e.g. Metered / Open Relay:
    # https://<app>.metered.live/api/v1/turn/credentials?apiKey=...  — see apps/live/turn.py
    'TURN_CREDENTIALS_URL': env('TURN_CREDENTIALS_URL', ''),
    # AI: rules by default; a real model when ANTHROPIC_API_KEY is set (AI_PROVIDER=auto|heuristic|anthropic).
    'AI_PROVIDER': env('AI_PROVIDER', 'auto'),
    'ANTHROPIC_API_KEY': env('ANTHROPIC_API_KEY'),
    'AI_MODEL': env('AI_MODEL', 'claude-haiku-5-5'),
    'AI_TIMEOUT_SECONDS': float(env('AI_TIMEOUT_SECONDS', '20')),
    # Server speech recognition (Whisper, local CPU). Model: tiny.en (fast) | base.en (default) | small.en (accurate, slower).
    'STT_ENABLED': env_bool('STT_ENABLED', True),
    'STT_MODEL': env('STT_MODEL', 'base.en'),
    'STT_THREADS': int(env('STT_THREADS', '0')),
    'ACCOUNT_DELETE_DAYS': 30,
    'EVIDENCE_DAYS': 30,
    'APPEAL_DAYS': 14,
    'T2_CLEAN_SESSIONS': 10,
    'FREE_AI_MINUTES_PER_DAY': 15,
    'FREE_LIVE_CALLS_PER_DAY': 3,
    'SKIP_LIMIT': 10,
    'SKIP_WINDOW_SECONDS': 10 * 60,
    'SKIP_COOLDOWN_SECONDS': 5 * 60,
}

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {'console': {'class': 'logging.StreamHandler'}},
    'root': {'handlers': ['console'], 'level': 'INFO'},
    'loggers': {'django.db.backends': {'level': 'WARNING'}},
}
