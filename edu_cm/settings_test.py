import os
import secrets

# Never sign test links or encrypt test fixtures with production keys.
os.environ["DJANGO_SECRET_KEY"] = secrets.token_urlsafe(64)
os.environ["WHATSAPP_TOKEN_KEY"] = secrets.token_urlsafe(64)

os.environ["DATABASE_URL"] = ""
os.environ["USE_SQLITE"] = "true"
os.environ["WHATSAPP_DRY_RUN"] = "false"

from .settings import *

DEBUG = True
DATABASE_URL = ""
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}

EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
CAMPAY_MODE = "sandbox"
CAMPAY_TOKEN = ""
CHARIOW_API_KEY = ""
CAMPAY_USERNAME = ""
CAMPAY_PASSWORD = ""
OPENAI_API_KEY = ""
INDEXNOW_KEY = ""
ELEVENLABS_API_KEY = ""
HF_API_KEY = ""
HEYGEN_API_KEY = ""
ADGEN_STUDIO_CLONING_ENABLED = False
GOOGLE_API_KEY = ""
GEMINI_SEARCH_API_KEY = ""
GCP_VERTEX_KEY_PATH = ""
# The Google adapter also checks the environment when the Django keys are empty.
os.environ["GOOGLE_API_KEY"] = ""
os.environ["GEMINI_SEARCH_API_KEY"] = ""
FACEBOOK_AGENT_AUTO_PUBLISH_ENABLED = False
FACEBOOK_AUTO_SHARE_ENABLED = False
WHATSAPP_TOKEN = ""
WHATSAPP_DRY_RUN = True
WHATSAPP_VERIFY_TOKEN = ""
WHATSAPP_APP_SECRET = ""
WHATSAPP_CONFIG_READY = False
WHATSAPP_COMMERCE_ENABLED = False
WHATSAPP_BUSINESS_AUTOMATIONS_ENABLED = False
WHATSAPP_COMMERCE_AI_ENABLED = False
CELERY_TASK_ALWAYS_EAGER = True
