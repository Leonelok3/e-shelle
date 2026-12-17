from pathlib import Path
import os
from urllib.parse import urlparse
from dotenv import load_dotenv
from django.core.exceptions import ImproperlyConfigured
from core.branding import ESHELLE_WHATSAPP_NUMBER

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / '.env')

# CamPay credentials are server-side only. Sandbox is the safe default.
CAMPAY_MODE = os.getenv("CAMPAY_MODE", "sandbox").strip().lower()
CAMPAY_TOKEN = os.getenv("CAMPAY_TOKEN", "").strip()
CAMPAY_USERNAME = os.getenv("CAMPAY_USERNAME", "").strip()
CAMPAY_PASSWORD = os.getenv("CAMPAY_PASSWORD", "").strip()
CAMPAY_PUBLIC_BASE_URL = os.getenv("CAMPAY_PUBLIC_BASE_URL", "").strip().rstrip("/")
HOSPITALITY_CAMPAY_BUSINESS_IDS = os.getenv("HOSPITALITY_CAMPAY_BUSINESS_IDS", "")

# Sécurité
from .security import runtime_keys

DEBUG = os.getenv("DJANGO_DEBUG", "False").lower() in ("1", "true", "yes")
SECRET_KEY, WHATSAPP_TOKEN_KEY = runtime_keys(os.environ, debug=DEBUG)
CHARIOW_API_KEY = os.getenv("CHARIOW_API_KEY", "").strip()
INTERNAL_WHATSAPP_SECRET = os.getenv("INTERNAL_WHATSAPP_SECRET", "").strip()

ALLOWED_HOSTS = [h.strip() for h in os.getenv(
    "DJANGO_ALLOWED_HOSTS",
    "localhost,127.0.0.1,e-shelle.com,www.e-shelle.com"
).split(",") if h.strip()]
RENDER_EXTERNAL_HOSTNAME = os.getenv("RENDER_EXTERNAL_HOSTNAME", "")
if RENDER_EXTERNAL_HOSTNAME:
    ALLOWED_HOSTS.append(RENDER_EXTERNAL_HOSTNAME)
RAILWAY_PUBLIC_DOMAIN = os.getenv("RAILWAY_PUBLIC_DOMAIN", "")
if RAILWAY_PUBLIC_DOMAIN:
    ALLOWED_HOSTS.append(RAILWAY_PUBLIC_DOMAIN)

DEFAULT_CSRF_ORIGINS = [
    "https://e-shelle.com",
    "https://www.e-shelle.com",
]
DEFAULT_CSRF_ORIGINS += [
    origin.strip()
    for origin in os.getenv(
        "DJANGO_CSRF_TRUSTED_ORIGINS",
        os.getenv("MAPEX_CSRF_TRUSTED_ORIGINS", "")
    ).split(",")
    if origin.strip()
]
DEFAULT_CSRF_ORIGINS += [
    origin.strip()
    for origin in os.getenv("ESHELLE_SUBDOMAIN_CSRF_TRUSTED_ORIGINS", "").split(",")
    if origin.strip()
]
if RENDER_EXTERNAL_HOSTNAME:
    DEFAULT_CSRF_ORIGINS.append(f"https://{RENDER_EXTERNAL_HOSTNAME}")
if RAILWAY_PUBLIC_DOMAIN:
    DEFAULT_CSRF_ORIGINS.append(f"https://{RAILWAY_PUBLIC_DOMAIN}")
DEFAULT_CSRF_ORIGINS += [
    origin.strip()
    for origin in os.getenv(
        "RAILWAY_CSRF_TRUSTED_ORIGINS",
        "https://*.up.railway.app"
    ).split(",")
    if origin.strip()
]
CSRF_TRUSTED_ORIGINS = list(dict.fromkeys(DEFAULT_CSRF_ORIGINS))

# Dedicated Canada domain shares this deployment and the existing accounts.
ALLOWED_HOSTS = list(dict.fromkeys(ALLOWED_HOSTS + ["immigration97.com", "www.immigration97.com"]))
CSRF_TRUSTED_ORIGINS += ["https://immigration97.com", "https://www.immigration97.com"]

# Headers / cookies de sécurité communs
SECURE_REFERRER_POLICY = os.getenv("SECURE_REFERRER_POLICY", "strict-origin-when-cross-origin")
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_BROWSER_XSS_FILTER = True
X_FRAME_OPTIONS = "DENY"
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = False
SESSION_COOKIE_SAMESITE = os.getenv("SESSION_COOKIE_SAMESITE", "Lax")
CSRF_COOKIE_SAMESITE = os.getenv("CSRF_COOKIE_SAMESITE", "Lax")
SESSION_COOKIE_DOMAIN = os.getenv("SESSION_COOKIE_DOMAIN", None)
CSRF_COOKIE_DOMAIN = os.getenv("CSRF_COOKIE_DOMAIN", None)

# Apps
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "cloudinary_storage",
    "django.contrib.staticfiles",
    "cloudinary",

    "rest_framework",
    "rest_framework.authtoken",

    "accounts.apps.AccountsConfig",
    "curriculum.apps.CurriculumConfig",
    "content.apps.ContentConfig",
    "progress.apps.ProgressConfig",
    "api.apps.ApiConfig",

    # Modules E-Shelle SaaS
    "formations.apps.FormationsConfig",
    "boutique.apps.BoutiqueConfig",
    "services.apps.ServicesConfig",
    "artisans.apps.ArtisansConfig",
    "dashboard.apps.DashboardConfig",
    "ai_engine.apps.AiEngineConfig",
    "payments.apps.PaymentsConfig",

    # Abonnements / paiements avancés
    "billing.apps.BillingConfig",

    # MathCM — Mathématiques secondaire MINESEC
    "math_cm.apps.MathCmConfig",

    # Cours de langues E-Shelle Canada
    "EnglishPrepApp.apps.EnglishprepappConfig",
    "GermanPrepApp.apps.GermanprepappConfig",
    "italian_courses.apps.ItalianCoursesConfig",
    "preparation_tests.apps.PreparationTestsConfig",
    "immobilier_cameroun.apps.ImmobilierCamerounConfig",
    "auto_cameroun.apps.AutoCamerounConfig",
    "auto_ecole.apps.AutoEcoleConfig",
    "annonces_cam.apps.AnnoncesCamConfig",

    # Sites framework (utilisé pour les URLs absolues de partage)
    "django.contrib.sites",

    # ── E-Shelle Love — Application de rencontres ──────────────────
    "rencontres.apps.RencontresConfig",

    # ── E-Shelle Agro — Marketplace Agroalimentaire Africaine ───────
    "agro.apps.AgroConfig",
    "salonhub.apps.SalonhubConfig",
    "salonhub.salons.apps.SalonsConfig",
    "salonhub.bookings.apps.BookingsConfig",
    "salonhub.dashboard.apps.DashboardConfig",

    # ── EduCam Pro — Plateforme E-Learning ───────────────────────
    "edu_platform.apps.EduPlatformConfig",

    # ── E-Shelle Resto — Découverte de restaurants au Cameroun ───
    "resto.apps.RestoConfig",

    # ── Njangi Digital — Tontine & Fond commun numérique ──────────
    "njangi.apps.NjangiConfig",

    # ── AdGen — Générateur de publicités IA ───────────────────────
    "adgen.apps.AdgenConfig",

    # ── E-Shelle Gaz — Livraison de gaz domestique ────────────────
    "gaz.apps.GazConfig",

    # ── E-Shelle Pharma — Annuaire pharmacies & médicaments ───────
    "pharma.apps.PharmaConfig",

    # ── E-Shelle Pressing — Pressing & Blanchisserie ──────────────
    "pressing.apps.PressingConfig",

    # ── E-Shelle Jobs — Emplois, stages & missions ───────────────
    "jobs.apps.JobsConfig",

    # ── E-Shelle Transport — Covoiturage & trajets interurbains ───
    "transport_core.apps.TransportCoreConfig",

    # ── E-Shelle Santé — Produits santé & professionnels ──────────
    "sante.apps.SanteConfig",

    # ── E-Shelle AI — Agent Intelligent Central ────────────────────
    "e_shelle_ai.apps.EshelleAiConfig",
    "chat.apps.ChatConfig",
    "business.apps.BusinessConfig",
    "whatsapp_commerce.apps.WhatsappCommerceConfig",

    # ── Facebook Agent IA — Auto-publication sur la page Facebook ──
    "facebook_agent.apps.FacebookAgentConfig",
    "social_studio.apps.SocialStudioConfig",

    # ── WhatsApp Agent IA — Campagnes Meta WhatsApp Business ───────
    "whatsapp_agent.apps.WhatsappAgentConfig",

    # ── Agent Commercial IA — Pipeline ventes E-Shelle ─────────────
    "commercial_agent.apps.CommercialAgentConfig",

    # ── Phone OCR Agent — Extraction locale de numeros depuis images ─
    "phone_ocr_agent.apps.PhoneOcrAgentConfig",

    # ── SEO Agent IA — Audit, GEO, schema, CTA et indexation Google ─
    "seo_agent.apps.SeoAgentConfig",

    # ── Audio Studio IA — Voix-off, voix enregistrees et musiques video ─
    "audio_studio.apps.AudioStudioConfig",

    # ── LEBELAGE Importer — Scraping produit vers Shopify ───────────
    "lebelage_importer.apps.LebelageImporterConfig",

    # ── Shelle Premium — Cartes prestataires autonomes ─────────────
    "shelle_premium.apps.ShellePremiumConfig",

    # ── TIBO — Dropshipping premium Canada ────────────────────────
    "apps.tibo.apps.TiboConfig",

    # ── OCD LIVE — Les Opportunités C'est Dehors ─────────────────
    "ocd_live.apps.OcdLiveConfig",

    # ── Celery Beat — Scheduler persistant en base ──────────────────
    "django_celery_beat",
    "django_celery_results",

    # ── Social Auth (Google, Facebook) ─────────────────────────────
    "allauth",
    "allauth.account",
    "allauth.socialaccount",
    "allauth.socialaccount.providers.google",
    "allauth.socialaccount.providers.facebook",

    # ── E-Shelle Allemagne — Immigrations / Ausbildung / Lebenslauf ─
    "germany_opportunities.apps.GermanyOpportunitiesConfig",
    "lebenslauf.apps.LebenslaufConfig",
    "canada_resume.apps.CanadaResumeConfig",

    # ── Artist Hub (Group Opus / Fashion Week Douala) ───────────────
    "artist_hub.apps.ArtistHubConfig",
]

# ── E-Shelle AI — Configuration ─────────────────────────────────────
OPENAI_CHAT_MODEL         = "gpt-4o"
CREATOR_STUDIO_ENABLED = os.getenv("CREATOR_STUDIO_ENABLED", "").lower() in {"1", "true", "yes"}
# Set explicitly in deployment settings after the commercial policy is approved.
CREATOR_STUDIO_COMMISSION_POLICY = None
OPENAI_IMAGE_MODEL        = "dall-e-3"
ESHELLE_AI_IMAGE_MODEL    = os.getenv("ESHELLE_AI_IMAGE_MODEL", "gpt-image-2.6-flare")
OPENAI_IMAGE_SIZE         = "1024x1024"
OPENAI_IMAGE_QUALITY      = "hd"
AI_MAX_CONTEXT_MESSAGES   = 20   # Nb messages gardés dans le contexte GPT
AI_MEMORY_SUMMARY_THRESHOLD = 40 # Résumé auto après N messages

# AdGen
ADGEN_MAX_CAMPAIGNS_FREE = 5
ADGEN_MAX_TOKENS_FREE    = 50000

SITE_ID = 1

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "edu_cm.immigration_domain.ImmigrationDomainMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",

    "edu_cm.security.PrivateResponseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "edu_cm.language.SiteLocaleMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "accounts.security.AccountSecurityMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",

    # ── EduCam Pro : verrouillage appareil (/edu/ uniquement) ────
    "edu_platform.middleware.device_lock_middleware.DeviceLockMiddleware",

    # ── Allauth (social login) ────────────────────────────────────
    "allauth.account.middleware.AccountMiddleware",
    "apps.tibo.middleware.security.TiboSecurityHeadersMiddleware",
     # test de francais 
]

ROOT_URLCONF = "edu_cm.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.template.context_processors.i18n",
                "django.contrib.auth.context_processors.auth",
                "django.template.context_processors.media",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.eshelle_public_urls",
                "core.context_processors.seo_canonical_context",
                # ── E-Shelle Resto ────────────────────────────────────
                "resto.context_processors.resto_globals",
                # ── Abonnements globaux (injecte user_subs dans tous les templates)
                "accounts.context_processors.subscription_context",
                "accounts.context_processors.social_login_context",
                "accounts.context_processors.german_profile_context",
                "accounts.context_processors.french_profile_context",
                # allauth context processor — non requis pour social login
            ],
        },
    },
]

WSGI_APPLICATION = "edu_cm.wsgi.application"

# Base de données — SQLite en dev, PostgreSQL en prod (via DATABASE_URL)
USE_SQLITE = os.getenv("USE_SQLITE", "").lower() in ("1", "true", "yes")
USE_POSTGRES = os.getenv("USE_POSTGRES", "").lower()
DATABASE_URL = os.getenv("DATABASE_URL", "")

if DATABASE_URL and not USE_SQLITE and (not DEBUG or USE_POSTGRES == "true"):
    import urllib.parse as _up
    _u = _up.urlparse(DATABASE_URL)
    DATABASES = {
        "default": {
            "ENGINE":   "django.db.backends.postgresql",
            "NAME":     _u.path.lstrip("/"),
            "USER":     _u.username,
            "PASSWORD": _u.password,
            "HOST":     _u.hostname,
            "PORT":     str(_u.port or 5432),
            "CONN_MAX_AGE": 60,
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

# Mot de passe
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Langue / Heure
LANGUAGE_CODE = "fr"
LANGUAGES = [
    ("fr", "Français"),
]
LOCALE_PATHS = [
    BASE_DIR / "locale",
]
TIME_ZONE = "Africa/Douala"
USE_I18N = True
USE_TZ = True

# Static / Media
STATIC_URL = "/static/"

STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    },
}
STATICFILES_STORAGE = STORAGES["staticfiles"]["BACKEND"]
WHITENOISE_MAX_AGE = 31536000 if not DEBUG else 0

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ✅ Custom User (IMPORTANT)
AUTH_USER_MODEL = "accounts.CustomUser"

# Auth redirects
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "dashboard:index"
LOGOUT_REDIRECT_URL = "accounts:login"

# ── Backends d'authentification ───────────────────────────────────────
AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
]

# ── django-allauth configuration ──────────────────────────────────────
ACCOUNT_ADAPTER          = "accounts.adapters.AccountAdapter"
SOCIALACCOUNT_ADAPTER    = "accounts.adapters.SocialAccountAdapter"

# Connexion par email ou username
ACCOUNT_LOGIN_METHODS      = {"username", "email"}
ACCOUNT_EMAIL_VERIFICATION = "none"       # pas de vérif email via allauth (on gère)
# Champs requis à l'inscription (format allauth 65+)
ACCOUNT_SIGNUP_FIELDS      = ["email*", "password1*", "password2*"]

# Social signup automatique — pas de page intermédiaire
SOCIALACCOUNT_AUTO_SIGNUP       = True
SOCIALACCOUNT_LOGIN_ON_GET      = True    # démarre OAuth sur clic direct
SOCIALACCOUNT_EMAIL_AUTHENTICATION = True
SOCIALACCOUNT_EMAIL_AUTHENTICATION_AUTO_CONNECT = True  # fusionne si email connu

GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "")
IMMIGRATION97_GOOGLE_CLIENT_ID = os.getenv("IMMIGRATION97_GOOGLE_CLIENT_ID", "")
IMMIGRATION97_GOOGLE_CLIENT_SECRET = os.getenv("IMMIGRATION97_GOOGLE_CLIENT_SECRET", "")
FACEBOOK_APP_ID = os.getenv("FACEBOOK_APP_ID", "")
FACEBOOK_APP_SECRET = os.getenv("FACEBOOK_APP_SECRET", "")

SOCIALACCOUNT_PROVIDERS = {
    "google": {
        "SCOPE": ["profile", "email"],
        "AUTH_PARAMS": {"access_type": "online"},
        "OAUTH_PKCE_ENABLED": True,
        "FETCH_USERINFO": True,
    },
    "facebook": {
        "METHOD": "oauth2",
        "SCOPE": ["email", "public_profile"],
        "FIELDS": ["id", "email", "name", "first_name", "last_name", "picture"],
        "EXCHANGE_TOKEN": True,
        "VERSION": "v18.0",
    },
}

if GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET:
    SOCIALACCOUNT_PROVIDERS["google"]["APP"] = {
        "client_id": GOOGLE_CLIENT_ID,
        "secret": GOOGLE_CLIENT_SECRET,
        "key": ""
    }

if FACEBOOK_APP_ID and FACEBOOK_APP_SECRET and FACEBOOK_APP_ID != "VOTRE_APP_ID_ICI":
    SOCIALACCOUNT_PROVIDERS["facebook"]["APP"] = {
        "client_id": FACEBOOK_APP_ID,
        "secret": FACEBOOK_APP_SECRET,
        "key": ""
    }


# OpenAI (EnglishPrepApp, GermanPrepApp, italian_courses)
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
ELEVENLABS_API_KEY = os.getenv("ELEVENLABS_API_KEY", "")

# Google GenAI / Vertex AI
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY", "")
GOOGLE_VIDEO_MODEL = os.getenv("GOOGLE_VIDEO_MODEL", "veo-2.0-generate-001")
VIDEO_PROVIDER = os.getenv("VIDEO_PROVIDER", "google").lower()
OPENAI_VIDEO_MODEL = os.getenv("OPENAI_VIDEO_MODEL", "sora-2")
OPENAI_VIDEO_SECONDS = int(os.getenv("OPENAI_VIDEO_SECONDS", "4"))
ADGEN_VIDEO_FAST_MODE = os.getenv("ADGEN_VIDEO_FAST_MODE", "1").lower() in {"1", "true", "yes", "on"}
ADGEN_VIDEO_FAST_WIDTH = int(os.getenv("ADGEN_VIDEO_FAST_WIDTH", "1080"))
ADGEN_VIDEO_FAST_HEIGHT = int(os.getenv("ADGEN_VIDEO_FAST_HEIGHT", "1920"))
ADGEN_RUNWAY_API_KEY = os.getenv("ADGEN_RUNWAY_API_KEY", "").strip()
HF_API_KEY = os.getenv("HF_API_KEY", "").strip()
HEYGEN_API_KEY = os.getenv("HEYGEN_API_KEY", "").strip()
ADGEN_STUDIO_CLONING_ENABLED = os.getenv("ADGEN_STUDIO_CLONING_ENABLED", "0").lower() in {"1", "true", "yes", "on"}
ADGEN_FILM_MEDIA_ROOT = os.getenv("ADGEN_FILM_MEDIA_ROOT", "").strip()
ADGEN_FILM_QUEUE = os.getenv("ADGEN_FILM_QUEUE", "adgen-film").strip() or "adgen-film"
GCP_VERTEX_KEY_PATH = os.getenv("GCP_VERTEX_KEY_PATH", str(BASE_DIR / "gcp_vertex_key.json"))
GEMINI_SEARCH_API_KEY = os.getenv("GEMINI_SEARCH_API_KEY", "")
GOOGLE_SITE_VERIFICATION = os.getenv("GOOGLE_SITE_VERIFICATION", "")
GOOGLE_ANALYTICS_ID = os.getenv("GOOGLE_ANALYTICS_ID", "")
CRON_SECRET = os.getenv("CRON_SECRET", "eshelle_secret_cron_2026")


# Email (dev : console, prod : SMTP)
EMAIL_BACKEND = os.getenv("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
EMAIL_HOST     = os.getenv("EMAIL_HOST", "smtp.gmail.com")
EMAIL_PORT     = int(os.getenv("EMAIL_PORT", "587"))
EMAIL_USE_TLS  = True
EMAIL_HOST_USER     = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
DEFAULT_FROM_EMAIL  = os.getenv("DEFAULT_FROM_EMAIL", "noreply@e-shelle.com")

# Sécurité HTTPS (activée quand DEBUG=False)
if not DEBUG:
    SECURE_SSL_REDIRECT = os.getenv("SECURE_SSL_REDIRECT", "True").lower() == "true"
    SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "True").lower() == "true"
    CSRF_COOKIE_SECURE = os.getenv("CSRF_COOKIE_SECURE", "True").lower() == "true"
    SECURE_HSTS_SECONDS = int(os.getenv("SECURE_HSTS_SECONDS", "63072000"))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_REDIRECT_EXEMPT = os.getenv("SECURE_REDIRECT_EXEMPT", "").split(",") if os.getenv("SECURE_REDIRECT_EXEMPT") else []
    
    # Partage de session et cookies sur les sous-domaines en production
    if SESSION_COOKIE_DOMAIN is None:
        SESSION_COOKIE_DOMAIN = ".e-shelle.com"
    if CSRF_COOKIE_DOMAIN is None:
        CSRF_COOKIE_DOMAIN = ".e-shelle.com"

# Taille max upload (fichiers produits digitaux)
DATA_UPLOAD_MAX_MEMORY_SIZE = 52428800   # 50 Mo
FILE_UPLOAD_MAX_MEMORY_SIZE = 2621440  # Spool larger files to disk instead of worker memory.

# ── Immobilier Cameroun ─────────────────────────────────────────
IMMOBILIER_MAX_PHOTOS_PAR_BIEN  = 10
IMMOBILIER_MAX_BIENS_GRATUIT    = 3
IMMOBILIER_TAILLE_MAX_IMAGE_MB  = 5
IMMO_WHATSAPP_CONTACT           = f"+{ESHELLE_WHATSAPP_NUMBER}"

# ── Auto Cameroun ────────────────────────────────────────────────
AUTO_MAX_VEHICULES_GRATUIT  = 3
AUTO_TAILLE_MAX_IMAGE_MB    = 5
AUTO_WHATSAPP_CONTACT       = f"+{ESHELLE_WHATSAPP_NUMBER}"

# DRF
# ── Rencontres ────────────────────────────────────────────────────
RENCONTRES_SETTINGS = {
    'MAX_PHOTOS_FREE': 6,
    'MAX_PHOTOS_PREMIUM': 12,
    'LIKES_PAR_JOUR_FREE': 15,
    'SUPER_LIKES_PAR_JOUR_FREE': 1,
    'MESSAGES_PAR_JOUR_FREE': -1,
    'AGE_MINIMUM': 18,
    'BOOST_DUREE_MINUTES': 30,
}

# ── E-Shelle Agro ────────────────────────────────────────────────
AGRO_SETTINGS = {
    'PRODUITS_PAR_PAGE':        24,
    'PHOTOS_MAX_PAR_PRODUIT':   8,
    'TAILLE_MAX_PHOTO_MB':      5,
    'MODERATION_AUTO':          False,   # True = publication directe sans validation
    'DEVISE_DEFAUT':            'XAF',
    'PAYS_DEFAUT':              'CM',
    'LANGUES_SUPPORTEES':       ['fr', 'en', 'pt', 'es', 'ar'],
    'WHATSAPP_SUPPORT':         f'+{ESHELLE_WHATSAPP_NUMBER}',
}

# ── EduCam Pro ────────────────────────────────────────────────────
EDU_PLATFORM = {
    'SITE_NAME': 'EduCam Pro',
    'CURRENCY': 'XAF',
    'ORANGE_MONEY_API_KEY':      os.getenv('ORANGE_MONEY_API_KEY', ''),
    'ORANGE_MONEY_API_SECRET':   os.getenv('ORANGE_MONEY_API_SECRET', ''),
    'ORANGE_MONEY_MERCHANT_KEY': os.getenv('ORANGE_MONEY_MERCHANT_KEY', ''),
    'MTN_MOMO_SUBSCRIPTION_KEY': os.getenv('MTN_MOMO_SUBSCRIPTION_KEY', ''),
    'MTN_MOMO_API_USER':         os.getenv('MTN_MOMO_API_USER', ''),
    'MTN_MOMO_API_KEY':          os.getenv('MTN_MOMO_API_KEY', ''),
    'MTN_MOMO_ENVIRONMENT':      os.getenv('MTN_MOMO_ENVIRONMENT', 'sandbox'),
    'WEBHOOK_HMAC_SECRET':       os.getenv('EDU_WEBHOOK_HMAC_SECRET', ''),
    'MAX_DEVICES_PER_CODE': 1,
    'SMS_PROVIDER': os.getenv('SMS_PROVIDER', 'twilio'),
    'SEND_CODE_BY_EMAIL': True,
    'SEND_CODE_BY_SMS': True,
}

# URL de base pour les webhooks Mobile Money
ESHELLE_SUBDOMAIN_PUBLIC_PATHS = {
    "adgen.e-shelle.com": "/pub/",
    "agro.e-shelle.com": "/agro/",
    "ai.e-shelle.com": "/ai/",
    "allemand.e-shelle.com": "/allemand/",
    "anglais.e-shelle.com": "/anglais/",
    "annonces.e-shelle.com": "/annonces/",
    "auto.e-shelle.com": "/auto/",
    "boutique.e-shelle.com": "/boutique/",
    "exprod.e-shelle.com": "/lebelage-importer/",
    "formations.e-shelle.com": "/formations/",
    "gaz.e-shelle.com": "/gaz/",
    "immobilier.e-shelle.com": "/immobilier/",
    "italien.e-shelle.com": "/italien/",
    "jobs.e-shelle.com": "/jobs/",
    "langues.e-shelle.com": "/langues/",
    "love.e-shelle.com": "/rencontres/",
    "mapex.e-shelle.com": "/edu/",
    "market.e-shelle.com": "/annonces/",
    "maths.e-shelle.com": "/maths/",
    "njangi.e-shelle.com": "/njangi/",
    "pharma.e-shelle.com": "/pharma/",
    "prep.e-shelle.com": "/prep/",
    "pressing.e-shelle.com": "/pressing/",
    "resto.e-shelle.com": "/resto/",
    "salonhub.e-shelle.com": "/salons/",
    "sante.e-shelle.com": "/sante/",
    "services.e-shelle.com": "/services/",
    "simplo.e-shelle.com": "/simplo/",
    "tchaslucpay.e-shelle.com": "/tchaslucpay/",
    "transport.e-shelle.com": "/transport/",
}


def _public_url(name, default, local_default=None):
    value = os.getenv(name, default)
    parsed = urlparse(value)
    host = (parsed.hostname or "").lower()
    if host in ESHELLE_SUBDOMAIN_PUBLIC_PATHS:
        public_path = ESHELLE_SUBDOMAIN_PUBLIC_PATHS[host]
        return parsed.path if parsed.path.startswith(public_path) else public_path
    if DEBUG and parsed.netloc.endswith(".e-shelle.com"):
        return local_default or parsed.path or "/"
    return value


SITE_URL = os.getenv('SITE_URL', 'https://e-shelle.com')
INDEXNOW_KEY = os.getenv("INDEXNOW_KEY", "").strip()
META_TECH_PROVIDER_LABEL = "E-Shelle est Tech Provider Meta (App ID 1841260056892991)"
SHOW_PARTNER_LOGOS = False
SHOW_TESTIMONIALS = False
SHOW_HOME_WHATSAPP_ACADEMY = False
SHOW_HOME_APPLICATION_GRID = False
# Each verified testimonial may define: name, business, city, date, quote, proof_url (WhatsApp or capture).
HOME_TESTIMONIALS = []
FORMATIONS_PUBLIC_URL = _public_url("FORMATIONS_PUBLIC_URL", "/formations/")
BOUTIQUE_PUBLIC_URL = _public_url("BOUTIQUE_PUBLIC_URL", "/boutique/")
SERVICES_PUBLIC_URL = _public_url("SERVICES_PUBLIC_URL", "/services/")
MATHS_PUBLIC_URL = _public_url("MATHS_PUBLIC_URL", "/maths/")
LANGUES_PUBLIC_URL = _public_url("LANGUES_PUBLIC_URL", "/langues/")
ANGLAIS_PUBLIC_URL = _public_url("ANGLAIS_PUBLIC_URL", "/anglais/")
ALLEMAND_PUBLIC_URL = _public_url("ALLEMAND_PUBLIC_URL", "/allemand/")
ITALIEN_PUBLIC_URL = _public_url("ITALIEN_PUBLIC_URL", "/italien/")
PREP_PUBLIC_URL = _public_url("PREP_PUBLIC_URL", "/prep/")
IMMOBILIER_PUBLIC_URL = _public_url("IMMOBILIER_PUBLIC_URL", "/immobilier/")
AUTO_PUBLIC_URL = _public_url("AUTO_PUBLIC_URL", "/auto/")
ANNONCES_PUBLIC_URL = _public_url("ANNONCES_PUBLIC_URL", "/annonces/")
MARKET_PUBLIC_URL = _public_url("MARKET_PUBLIC_URL", ANNONCES_PUBLIC_URL, "/annonces/")
LOVE_PUBLIC_URL = _public_url("LOVE_PUBLIC_URL", "/rencontres/")
RENCONTRES_PUBLIC_ORIGIN = os.getenv("RENCONTRES_PUBLIC_ORIGIN", SITE_URL).rstrip("/")
AGRO_PUBLIC_URL = _public_url("AGRO_PUBLIC_URL", "/agro/")
SALONHUB_PUBLIC_URL = _public_url("SALONHUB_PUBLIC_URL", "/salons/")
RESTO_PUBLIC_URL = _public_url("RESTO_PUBLIC_URL", "/resto/")
NJANGI_PUBLIC_URL = _public_url("NJANGI_PUBLIC_URL", "/njangi/")
ADGEN_PUBLIC_URL = _public_url("ADGEN_PUBLIC_URL", "/pub/")
GAZ_PUBLIC_URL = _public_url("GAZ_PUBLIC_URL", "/gaz/")
PHARMA_PUBLIC_URL = _public_url("PHARMA_PUBLIC_URL", "/pharma/")
PRESSING_PUBLIC_URL = _public_url("PRESSING_PUBLIC_URL", "/pressing/")
AI_PUBLIC_URL = _public_url("AI_PUBLIC_URL", "/ai/")
JOBS_PUBLIC_URL = _public_url("JOBS_PUBLIC_URL", "/jobs/")
TRANSPORT_PUBLIC_URL = _public_url("TRANSPORT_PUBLIC_URL", "/transport/")
SANTE_PUBLIC_URL = _public_url("SANTE_PUBLIC_URL", "/sante/")
TCHASLUCPAY_PUBLIC_URL = _public_url("TCHASLUCPAY_PUBLIC_URL", "/tchaslucpay/")
SIMPLO_PUBLIC_URL = _public_url("SIMPLO_PUBLIC_URL", "/simplo/")
MAPEX_PUBLIC_URL = _public_url("MAPEX_PUBLIC_URL", "/edu/")
EXPROD_PUBLIC_URL = _public_url("EXPROD_PUBLIC_URL", "/lebelage-importer/")
OCD_LIVE_PUBLIC_URL = _public_url("OCD_LIVE_PUBLIC_URL", "/ocd-live/")

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.TokenAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
}

# ── E-Shelle Resto ────────────────────────────────────────────────
RESTO_FREE_TRIAL_DAYS = 30

# ── Facebook Agent IA & Auto-Share Page ───────────────────────────
FACEBOOK_APP_ID     = os.getenv("FACEBOOK_APP_ID", "")
FACEBOOK_APP_SECRET = os.getenv("FACEBOOK_APP_SECRET", "")
FACEBOOK_PAGE_ID    = os.getenv("FACEBOOK_PAGE_ID", "1316700031522892")
FACEBOOK_PAGE_ACCESS_TOKEN = os.getenv("FACEBOOK_PAGE_ACCESS_TOKEN", "")
FACEBOOK_MAX_POSTS_PER_DAY = max(1, int(os.getenv("FACEBOOK_MAX_POSTS_PER_DAY", "3")))
FACEBOOK_AGENT_AUTO_PUBLISH_ENABLED = os.getenv("FACEBOOK_AGENT_AUTO_PUBLISH_ENABLED", "false").lower() in ("1", "true", "yes")
FACEBOOK_AGENT_MAX_POSTS_PER_DAY = FACEBOOK_MAX_POSTS_PER_DAY
FACEBOOK_AUTO_SHARE_ENABLED = os.getenv("FACEBOOK_AUTO_SHARE_ENABLED", "true").lower() in ("1", "true", "yes")

# ── WhatsApp Agent IA — Meta WhatsApp Business API ────────────────
WHATSAPP_TOKEN = os.getenv("WHATSAPP_TOKEN", "")
WHATSAPP_PHONE_ID = os.getenv("WHATSAPP_PHONE_ID", "")
WHATSAPP_MARKETING_OPT_IN_NUMBER = f"+{ESHELLE_WHATSAPP_NUMBER}"
WHATSAPP_WABA_ID = os.getenv("WHATSAPP_WABA_ID", "")
WHATSAPP_PHONE_NUMBER_ID = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "")
WHATSAPP_ACCESS_TOKEN = os.getenv("WHATSAPP_ACCESS_TOKEN", "")
WHATSAPP_BUSINESS_ID = os.getenv("WHATSAPP_BUSINESS_ID", "")
WHATSAPP_API_URL = os.getenv(
    "WHATSAPP_API_URL",
    f"https://graph.facebook.com/v19.0/{WHATSAPP_PHONE_ID}/messages",
)
WHATSAPP_VERIFY_TOKEN = os.getenv("WHATSAPP_VERIFY_TOKEN", "")
WHATSAPP_DRY_RUN = os.getenv("WHATSAPP_DRY_RUN", "True").lower() in ("1", "true", "yes")
if DATABASE_URL.strip() and WHATSAPP_DRY_RUN:
    raise ImproperlyConfigured(
        "WHATSAPP_DRY_RUN must be disabled when DATABASE_URL is configured."
    )
WHATSAPP_APP_SECRET = os.getenv("WHATSAPP_APP_SECRET", "")
WHATSAPP_CONFIG_READY = bool(
    WHATSAPP_TOKEN
    and WHATSAPP_PHONE_ID
    and WHATSAPP_VERIFY_TOKEN
    and WHATSAPP_APP_SECRET
)
WHATSAPP_DEFAULT_TEMPLATE = os.getenv("WHATSAPP_DEFAULT_TEMPLATE", "deutsch_space_decouverte")
WHATSAPP_TEMPLATE_LANGUAGE = os.getenv("WHATSAPP_TEMPLATE_LANGUAGE", "fr")
WHATSAPP_FORCE_TEMPLATE = os.getenv("WHATSAPP_FORCE_TEMPLATE", "False").lower() in ("1", "true", "yes")
WHATSAPP_TECH_PROVIDER_APP_ID = os.getenv("WHATSAPP_TECH_PROVIDER_APP_ID", "")
WHATSAPP_TECH_PROVIDER_APP_SECRET = os.getenv("WHATSAPP_TECH_PROVIDER_APP_SECRET", "")
WHATSAPP_EMBEDDED_SIGNUP_CONFIG_ID = os.getenv(
    "WHATSAPP_EMBEDDED_SIGNUP_CONFIG_ID",
    "3123772387813404",
)
WHATSAPP_GRAPH_API_VERSION = os.getenv("WHATSAPP_GRAPH_API_VERSION", "v25.0")
WHATSAPP_COMMERCE_ENABLED = os.getenv("WHATSAPP_COMMERCE_ENABLED", "False").lower() in ("1", "true", "yes")
WHATSAPP_COMMERCE_SITE_URL = os.getenv("WHATSAPP_COMMERCE_SITE_URL", "https://e-shelle.com")
WHATSAPP_BUSINESS_AUTOMATIONS_ENABLED = os.getenv(
    "WHATSAPP_BUSINESS_AUTOMATIONS_ENABLED",
    "False",
).lower() in ("1", "true", "yes")
WHATSAPP_COMMERCE_AI_ENABLED = os.getenv("WHATSAPP_COMMERCE_AI_ENABLED", "True").lower() in ("1", "true", "yes")
IMMIGRATION97_WHATSAPP_AGENT_ENABLED = os.getenv("IMMIGRATION97_WHATSAPP_AGENT_ENABLED", "False").lower() in ("1", "true", "yes")
IMMIGRATION97_WHATSAPP_PILOT_PHONE = os.getenv("IMMIGRATION97_WHATSAPP_PILOT_PHONE", "").strip()
IMMIGRATION97_WHATSAPP_PUBLIC_ENABLED = os.getenv("IMMIGRATION97_WHATSAPP_PUBLIC_ENABLED", "False").lower() in ("1", "true", "yes")
WHATSAPP_CAMPAY_BUSINESS_IDS = os.getenv("WHATSAPP_CAMPAY_BUSINESS_IDS", "")
WHATSAPP_INBOUND_VOICE_ENABLED = os.getenv("WHATSAPP_INBOUND_VOICE_ENABLED", "false").lower() in ("1", "true", "yes")
WHATSAPP_CATALOG_IMPORT_WABA_ID = os.getenv("WHATSAPP_CATALOG_IMPORT_WABA_ID", "").strip()
WHATSAPP_CATALOG_IMPORT_PHONE_ID = os.getenv("WHATSAPP_CATALOG_IMPORT_PHONE_ID", "").strip()
WHATSAPP_CATALOG_IMPORT_NUMBER = os.getenv("WHATSAPP_CATALOG_IMPORT_NUMBER", "").strip()
WHATSAPP_CATALOG_IMPORT_TOKEN = os.getenv("WHATSAPP_CATALOG_IMPORT_TOKEN", "").strip()
WHATSAPP_COMMERCE_FOLLOW_UP_TEMPLATES = {
    f"j{day}": {
        "name": os.getenv(f"WHATSAPP_COMMERCE_FOLLOW_UP_J{day}_TEMPLATE", ""),
        "language": os.getenv(f"WHATSAPP_COMMERCE_FOLLOW_UP_J{day}_LANGUAGE", "fr"),
    }
    for day in (1, 3, 7)
}

# ── Celery — Broker & Backend ──────────────────────────────────────
CELERY_BROKER_URL         = os.getenv("CELERY_BROKER_URL", "redis://localhost:6379/0")
CELERY_RESULT_BACKEND     = "django-db"          # stockage résultats en base Django
CELERY_CACHE_BACKEND      = "default"
CELERY_ACCEPT_CONTENT     = ["json"]
CELERY_TASK_SERIALIZER    = "json"
CELERY_RESULT_SERIALIZER  = "json"
CELERY_TIMEZONE           = TIME_ZONE
CELERY_BEAT_SCHEDULER     = "django_celery_beat.schedulers:DatabaseScheduler"

# Celery Beat — planning défini dans edu_cm/celery.py (app.conf.beat_schedule)

# ── Logging — capture les erreurs Django en production ─────────────────────────
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "class": "edu_cm.security.RedactedFormatter",
            "format": "{asctime} {levelname} {name} {message}",
            "style": "{",
        },
    },
    "handlers": {
        "django_errors": {
            "level": "ERROR",
            "class": "logging.FileHandler",
            "filename": os.getenv("DJANGO_LOG_FILE", "/tmp/django_errors.log"),
            "formatter": "verbose",
        },
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": "WARNING",
    },
    "loggers": {
        "django": {
            "handlers": ["django_errors", "console"],
            "level": "ERROR",
            "propagate": False,
        },
        "django.request": {
            "handlers": ["django_errors", "console"],
            "level": "ERROR",
            "propagate": False,
        },
    },
}
# Cloudinary configuration
CLOUDINARY_CLOUD_NAME = os.getenv("CLOUDINARY_CLOUD_NAME", "")
CLOUDINARY_UPLOAD_PRESET = os.getenv("CLOUDINARY_UPLOAD_PRESET", "")
CLOUDINARY_API_KEY = os.getenv("CLOUDINARY_API_KEY", "")
CLOUDINARY_API_SECRET = os.getenv("CLOUDINARY_API_SECRET", "")

if CLOUDINARY_CLOUD_NAME and CLOUDINARY_API_KEY and CLOUDINARY_API_SECRET:
    CLOUDINARY_STORAGE = {
        "CLOUD_NAME": CLOUDINARY_CLOUD_NAME,
        "API_KEY": CLOUDINARY_API_KEY,
        "API_SECRET": CLOUDINARY_API_SECRET,
    }
    DEFAULT_FILE_STORAGE = "cloudinary_storage.storage.MediaCloudinaryStorage"

# Shared per-account daily allowance for E-Shelle Canada AI requests.
IMMIGRATION97_DAILY_AI_LIMIT = int(os.getenv("IMMIGRATION97_DAILY_AI_LIMIT", "20"))
IMMIGRATION97_STRIPE_SECRET_KEY = os.getenv("IMMIGRATION97_STRIPE_SECRET_KEY", "")
IMMIGRATION97_STRIPE_WEBHOOK_SECRET = os.getenv("IMMIGRATION97_STRIPE_WEBHOOK_SECRET", "")
IMMIGRATION97_INTRO_UNTIL = os.getenv("IMMIGRATION97_INTRO_UNTIL", "2026-12-31")

# Dedicated sender, when configured and authorized by the mail provider.
