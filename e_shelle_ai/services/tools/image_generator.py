"""
e_shelle_ai/services/tools/image_generator.py
Génération d'images avec OpenAI.
Prompts enrichis pour l'esthétique africaine moderne et e-commerce.
Images enregistrées dans le stockage média de l’application.
"""
import base64
import logging
import uuid
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage

logger = logging.getLogger(__name__)

# Préfixes de style selon le contexte
STYLE_PRESETS = {
    "food": (
        "Professional food photography, "
        "vibrant and appetizing African dish, "
        "warm natural lighting, shallow depth of field, "
        "elegant plating on artisan ceramic, "
        "clean white or wooden background, "
        "shot with 85mm lens, commercial quality, "
        "realistic textures, high resolution"
    ),
    "product": (
        "Professional e-commerce product photography, "
        "clean neutral background, studio lighting, "
        "sharp focus, shadows, photorealistic, "
        "high detail, commercial quality, white backdrop"
    ),
    "banner": (
        "Professional marketing banner for African business, "
        "vibrant colors, modern African design elements, "
        "bold composition, high impact visual, "
        "digital advertising quality, 16:9 format"
    ),
    "logo": (
        "Professional logo design, clean vector style, "
        "modern African aesthetic, memorable, scalable, "
        "minimal design, strong brand identity, "
        "white background, high contrast"
    ),
    "social_media": (
        "Eye-catching social media post design, "
        "African entrepreneurship theme, vibrant colors, "
        "engaging composition, Instagram/Facebook ready, "
        "modern graphic design, lifestyle photography"
    ),
    "portrait": (
        "Professional business portrait, "
        "African entrepreneur, confident smile, "
        "modern office or urban African setting, "
        "natural lighting, shallow depth of field, "
        "high resolution, commercial photography"
    ),
    "general": (
        "High quality, photorealistic, professional photography, "
        "African context, modern aesthetic, commercial quality"
    ),
}

NEGATIVE_PROMPT_HINT = (
    "Avoid: cartoonish, low quality, blurry, distorted, "
    "watermarks, text overlays unless specified, "
    "culturally insensitive content"
)


def enhance_image_prompt(user_prompt: str, context: str = "general") -> str:
    """
    Enrichit le prompt avec des indications de style.
    Adapté au marché africain et au e-commerce.
    """
    style = STYLE_PRESETS.get(context, STYLE_PRESETS["general"])

    # Contextualisation africaine si le sujet est un plat ou produit local
    african_foods = ["ndolé", "eru", "koki", "mbongo", "nkui", "okok", "beignet",
                     "plantain", "fufu", "achu", "poulet dg", "soya", "bobolo",
                     "miondo", "kondre", "nnam ngon"]

    is_african_food = any(food in user_prompt.lower() for food in african_foods)
    if is_african_food and context == "food":
        style += (
            ", authentic Cameroonian cuisine, "
            "rich vibrant colors typical of West African food, "
            "traditional serving style with modern presentation"
        )

    enhanced = f"{user_prompt}. {style}. {NEGATIVE_PROMPT_HINT}"
    return enhanced


def image_model() -> str:
    return getattr(settings, "ESHELLE_AI_IMAGE_MODEL", "gpt-image-2.6-flare")


def generate_image(prompt: str, context: str = "general", *, client) -> dict:
    enhanced_prompt = enhance_image_prompt(prompt, context)
    try:
        response = client.with_options(timeout=75, max_retries=0).images.generate(
            model=image_model(),
            prompt=enhanced_prompt,
            size=getattr(settings, "OPENAI_IMAGE_SIZE", "1024x1024"),
            quality="medium",
            n=1,
        )
        encoded = response.data[0].b64_json if response.data else None
        if not encoded:
            raise ValueError("Le fournisseur n’a renvoyé aucune image.")
        image = base64.b64decode(encoded, validate=True)
        local_path = default_storage.save(f"ai_images/{uuid.uuid4().hex}.png", ContentFile(image))
        media_url = default_storage.url(local_path)
        return {
            "image_url": media_url,
            "local_path": local_path,
            "media_url": media_url,
            "enhanced_prompt": enhanced_prompt,
            "error": None,
        }
    except Exception as e:
        logger.error(
            "Image generation failed (%s, status=%s, code=%s)",
            type(e).__name__, getattr(e, "status_code", None), getattr(e, "code", None),
        )
        return {"error": "Le fournisseur d’images n’a pas livré de fichier."}
