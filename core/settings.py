import importlib.util
import os
from pathlib import Path
from urllib.parse import unquote, urlparse

# Cargar variables de entorno usando django-environ o python-dotenv
try:
    import environ
    env = environ.Env()
    env_file = Path(__file__).resolve().parent.parent / '.env'
    if env_file.exists():
        environ.Env.read_env(str(env_file))
except ImportError:
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass


BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.environ.get('SECRET_KEY', 'django-insecure-$v(prxi2pmb4!#_1m14jqku+xgtqfc+^2_wyshu#6afow+$7ap')

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = os.environ.get('DEBUG', 'True').strip().lower() in ('true', '1', 'yes')

ALLOWED_HOSTS = [h.strip() for h in os.environ.get('ALLOWED_HOSTS', '*').split(',') if h.strip()]

CSRF_TRUSTED_ORIGINS = [
    o.strip() for o in os.environ.get(
        'CSRF_TRUSTED_ORIGINS',
        'http://localhost:8000,http://127.0.0.1:8000,https://*.onrender.com'
    ).split(',') if o.strip()
]

RENDER_EXTERNAL_HOSTNAME = os.environ.get('RENDER_EXTERNAL_HOSTNAME', '').strip()
if RENDER_EXTERNAL_HOSTNAME:
    if '*' not in ALLOWED_HOSTS and RENDER_EXTERNAL_HOSTNAME not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(RENDER_EXTERNAL_HOSTNAME)
    _render_origin = f'https://{RENDER_EXTERNAL_HOSTNAME}'
    if _render_origin not in CSRF_TRUSTED_ORIGINS:
        CSRF_TRUSTED_ORIGINS.append(_render_origin)




# Application definition

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.humanize',
    'crispy_forms',
    'crispy_bootstrap5',
    'auditlog',
    'django_htmx',
    'App',
    'autenticacion',
]

HAS_WHITENOISE = importlib.util.find_spec('whitenoise') is not None
WHITENOISE_USE_FINDERS = True

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    *(['whitenoise.middleware.WhiteNoiseMiddleware'] if HAS_WHITENOISE else []),
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'auditlog.middleware.AuditlogMiddleware',
    'django_htmx.middleware.HtmxMiddleware',
]

ROOT_URLCONF = 'core.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.template.context_processors.media',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'App.utils.lista_notificaciones_global',
            ],
        },
    },
]

WSGI_APPLICATION = 'core.wsgi.application'


# Configuración de Base de Datos (soporta DATABASE_URL de Render, DB_ENGINE de Docker y SQLite local)
DATABASE_URL = os.environ.get('DATABASE_URL', '').strip()
DB_ENGINE = os.environ.get(
    'DB_ENGINE',
    'django.db.backends.sqlite3'
)

if DATABASE_URL:
    _parsed_db = urlparse(DATABASE_URL)
    if _parsed_db.scheme in ('postgres', 'postgresql', 'pgsql'):
        DATABASES = {
            'default': {
                'ENGINE': 'django.db.backends.postgresql',
                'NAME': unquote(_parsed_db.path.lstrip('/')),
                'USER': unquote(_parsed_db.username or ''),
                'PASSWORD': unquote(_parsed_db.password or ''),
                'HOST': _parsed_db.hostname or 'localhost',
                'PORT': str(_parsed_db.port or 5432),
                'CONN_MAX_AGE': 600,
            }
        }
    else:
        DATABASES = {
            'default': {
                'ENGINE': 'django.db.backends.sqlite3',
                'NAME': BASE_DIR / 'db.sqlite3',
            }
        }
elif DB_ENGINE == 'django.db.backends.postgresql':
    DATABASES = {
        'default': {
            'ENGINE': DB_ENGINE,
            'NAME': os.environ.get('DB_NAME'),
            'USER': os.environ.get('DB_USER', 'postgres'),
            'PASSWORD': os.environ.get('DB_PASSWORD', ''),
            'HOST': os.environ.get('DB_HOST', 'localhost'),
            'PORT': os.environ.get('DB_PORT', '5432'),
        }
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
        }
    }

# Cache Configuration (utilizada por django-ratelimit para limitar tasa de peticiones)
CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'mng-web-ratelimit-cache',
    }
}

# Password validation
# https://docs.djangoproject.com/en/6.0/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]


# Internationalization
# https://docs.djangoproject.com/en/6.0/topics/i18n/

LANGUAGE_CODE = 'es-co'

TIME_ZONE = 'America/Bogota'

USE_I18N = True
USE_TZ = True


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/6.0/howto/static-files/

STATIC_URL = '/static/'
STATICFILES_DIRS = [
    BASE_DIR / 'static',
]
STATIC_ROOT = BASE_DIR / 'staticfiles'


# Media files (User uploads and dynamic assets)
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

AUTH_USER_MODEL = 'App.Usuario'
CRISPY_ALLOWED_TEMPLATE_PACKS = "bootstrap5"
CRISPY_TEMPLATE_PACK = "bootstrap5"
LOGIN_URL = 'login'

# Configuración de Correo Electrónico (Gmail SMTP)
EMAIL_BACKEND = os.environ.get('EMAIL_BACKEND', 'django.core.mail.backends.smtp.EmailBackend')
EMAIL_HOST = 'smtp.gmail.com'
EMAIL_PORT = 587
EMAIL_USE_TLS = True
EMAIL_HOST_USER = os.environ.get('EMAIL_HOST_USER', 'monaguamongua@gmail.com')
EMAIL_HOST_PASSWORD = os.environ.get('EMAIL_HOST_PASSWORD', 'ccrolchemrlyhqqh').replace(' ', '')
DEFAULT_FROM_EMAIL = f"Monagua <{EMAIL_HOST_USER}>"
EMAIL_TIMEOUT = 25

# ==========================================
# CONFIGURACIONES DE SEGURIDAD (PRODUCCIÓN Y GLOBAL)
# ==========================================

# Variable de días para sesiones y tokens (configurable vía entorno)
DIAS_EXPIRACION_SESION = int(os.environ.get('DIAS_EXPIRACION_SESION', 7))
SESSION_COOKIE_AGE = DIAS_EXPIRACION_SESION * 24 * 60 * 60

DIAS_EXPIRACION_TOKEN_PASSWORD = int(os.environ.get('DIAS_EXPIRACION_TOKEN_PASSWORD', 1))
PASSWORD_RESET_TIMEOUT = DIAS_EXPIRACION_TOKEN_PASSWORD * 24 * 60 * 60

# Seguridad de Cookies de Sesión y CSRF
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_SAMESITE = 'Lax'
SESSION_SAVE_EVERY_REQUEST = True
SESSION_EXPIRE_AT_BROWSER_CLOSE = False

# Prevenir ataques de confusión MIME en toda la página
SECURE_CONTENT_TYPE_NOSNIFF = True

# Asistente Virtual Cóndy (opcional: clave de Google Gemini AI para inteligencia híbrida)
GEMINI_API_KEY = os.environ.get('GEMINI_API_KEY', '').strip()

# Protección estricta contra Clickjacking (impide que se incruste tu sitio en un iframe)
X_FRAME_OPTIONS = 'DENY'

# Habilitar filtro XSS en el navegador
SECURE_BROWSER_XSS_FILTER = True

# Política de Referrer para no filtrar información sensible a sitios externos
SECURE_REFERRER_POLICY = 'strict-origin-when-cross-origin'

# Soporte para proxy inverso TLS (Render, Nginx, etc.) evitando bucles de redirección
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
USE_X_FORWARDED_HOST = True

# Configuraciones que solo deben aplicarse en producción para no romper el desarrollo local
if not DEBUG:
    _default_ssl_redirect = 'True' if os.environ.get('RENDER') else 'False'
    SECURE_SSL_REDIRECT = os.environ.get('SECURE_SSL_REDIRECT', _default_ssl_redirect).strip().lower() in ('true', '1', 'yes')

    if SECURE_SSL_REDIRECT:
        # HTTP Strict Transport Security (HSTS)
        SECURE_HSTS_SECONDS = 31536000  # 1 año
        SECURE_HSTS_INCLUDE_SUBDOMAINS = True
        SECURE_HSTS_PRELOAD = True

    # Cookies de sesión y CSRF solo por HTTPS cuando SSL está activo
    SESSION_COOKIE_SECURE = SECURE_SSL_REDIRECT
    CSRF_COOKIE_SECURE = SECURE_SSL_REDIRECT

