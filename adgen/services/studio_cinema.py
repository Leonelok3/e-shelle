"""Plans cinéma de cinq secondes à valider avant le montage."""

import base64
import io
import tempfile
import uuid
from urllib.parse import urlsplit

import requests
from django.conf import settings
from django.core.files import File
from PIL import Image, ImageOps

API = "https://api.dev.runwayml.com/v1"
HIGGSFIELD_API = "https://api.higgsfield.ai"
HIGGSFIELD_MODEL = "bytedance/seedance-2.5/image-to-video"
MODEL = "gen4_turbo"
DURATION = 5
PROVIDER_COST_CREDITS = 25
MAX_OUTPUT = 25 * 1024 * 1024
PROMPT = (
    "Slow commercial camera push toward the subject in the source photograph. "
    "Preserve its appearance, shape, colours, proportions and setting. "
    "No new objects, people, signs, labels, writing or added branding."
)


def provider_options():
    options = []
    if getattr(settings, "HF_API_KEY", ""):
        options.append({"key": "higgsfield", "name": "Higgsfield · Seedance 2.5", "cost": "environ 3,26 USD", "resolution": "1080p"})
    if getattr(settings, "ADGEN_RUNWAY_API_KEY", ""):
        options.append({"key": "runway", "name": "Runway · Gen-4 Turbo", "cost": f"{PROVIDER_COST_CREDITS} crédits Runway", "resolution": "720p"})
    return options


def enabled(provider):
    return any(option["key"] == provider for option in provider_options())


def _headers():
    return {"Authorization": f"Bearer {settings.ADGEN_RUNWAY_API_KEY}", "X-Runway-Version": "2024-11-06"}


def _photo_jpeg(photo, size=(720, 1280)):
    with photo.open("rb") as source, Image.open(source) as image:
        image = ImageOps.exif_transpose(image).convert("RGB")
        image.thumbnail(size)
        canvas = Image.new("RGB", size, "#171717")
        canvas.paste(image, ((720 - image.width) // 2, (1280 - image.height) // 2))
        buffer = io.BytesIO()
        canvas.save(buffer, format="JPEG", quality=88)
    return buffer.getvalue()


def _photo_payload(photo):
    return "data:image/jpeg;base64," + base64.b64encode(_photo_jpeg(photo)).decode("ascii")


def start_clip(clip, image):
    response = requests.post(f"{API}/image_to_video", headers=_headers(), allow_redirects=False, timeout=20, json={
        "model": MODEL, "duration": DURATION, "ratio": "720:1280", "promptImage": image,
        "promptText": PROMPT,
    })
    if response.status_code != 200 and response.status_code != 201 and response.status_code != 202:
        raise ValueError("Runway a refusé la demande.")
    clip.task_id = uuid.UUID(response.json()["id"])
    clip.state = "pending"
    clip.save(update_fields=["task_id", "state"])


def _check_asset_url(url, domains):
    if not isinstance(url, str):
        raise ValueError("Adresse média incorrecte.")
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    if (parsed.scheme != "https" or parsed.username or parsed.password or parsed.port not in (None, 443)
            or not any(host == domain or host.endswith("." + domain) for domain in domains)):
        raise ValueError("Stockage du fournisseur inconnu.")


def _download(url, clip, domains=("cloudfront.net", "runwayml.cloud", "runwayml.com"), max_output=MAX_OUTPUT):
    _check_asset_url(url, domains)
    with requests.get(url, stream=True, allow_redirects=False, timeout=(5, 20)) as response, tempfile.TemporaryFile() as asset:
        if response.status_code != 200:
            raise ValueError("Le plan n’est pas téléchargeable.")
        size = 0
        for chunk in response.iter_content(65536):
            size += len(chunk)
            if size > max_output:
                raise ValueError("Le plan Runway dépasse la taille autorisée.")
            asset.write(chunk)
        asset.seek(0)
        if asset.read(8)[4:8] != b"ftyp":
            raise ValueError("Le fournisseur n’a pas renvoyé de fichier MP4.")
        asset.seek(0)
        clip.video.save(f"{uuid.uuid4().hex}.mp4", File(asset), save=False)


def refresh_clip(clip):
    response = requests.get(f"{API}/tasks/{clip.task_id}", headers=_headers(), allow_redirects=False, timeout=15)
    if response.status_code != 200:
        raise ValueError("État du plan indisponible.")
    status = response.json()
    state = status.get("status")
    if state == "SUCCEEDED":
        _download(status["output"][0], clip)
        clip.state = "review"
        clip.save(update_fields=["video", "state"])
    if state in {"FAILED", "CANCELLED"}:
        clip.state = "failed"
        clip.save(update_fields=["state"])


HIGGSFIELD_ASSET_DOMAINS = ("higgsfield.ai", "higgs.ai", "cloudfront.net")


def _higgsfield_headers():
    return {"Authorization": f"Key {settings.HF_API_KEY}"}


def _higgsfield_upload(image):
    response = requests.post(
        f"{HIGGSFIELD_API}/files/generate-upload-url", json={"content_type": "image/jpeg"},
        headers=_higgsfield_headers(), allow_redirects=False, timeout=(5, 15),
    )
    if not 200 <= response.status_code < 300:
        raise ValueError("Higgsfield a refusé la préparation de l’image.")
    upload = response.json()
    _check_asset_url(upload["upload_url"], (*HIGGSFIELD_ASSET_DOMAINS, "amazonaws.com", "r2.cloudflarestorage.com"))
    _check_asset_url(upload["public_url"], (*HIGGSFIELD_ASSET_DOMAINS, "amazonaws.com", "r2.dev"))
    result = requests.put(
        upload["upload_url"], data=image, headers=upload["upload_headers"],
        allow_redirects=False, timeout=(5, 20),
    )
    if not 200 <= result.status_code < 300:
        raise ValueError("L’image n’a pas pu être transférée à Higgsfield.")
    return upload["public_url"]


def start_higgsfield_clip(clip, image):
    try:
        image_url = _higgsfield_upload(image)
    except (OSError, ValueError, KeyError, TypeError):
        clip.state = "upload_failed"
        clip.save(update_fields=["state"])
        raise
    response = requests.post(
        f"{HIGGSFIELD_API}/{HIGGSFIELD_MODEL}",
        headers=_higgsfield_headers(), allow_redirects=False, timeout=(5, 20),
        json={"image_url": image_url, "prompt": PROMPT, "duration": DURATION,
              "resolution": "1080p", "output_format": "mp4", "generate_audio": False},
    )
    if not 200 <= response.status_code < 300:
        if response.status_code in {400, 401, 402, 403, 404, 422, 429}:
            clip.state = "failed"
            clip.save(update_fields=["state"])
        raise ValueError("Higgsfield a refusé la génération du plan.")
    clip.task_id = uuid.UUID(response.json()["request_id"])
    clip.state = "pending"
    clip.save(update_fields=["task_id", "state"])


def refresh_higgsfield_clip(clip):
    response = requests.get(
        f"{HIGGSFIELD_API}/requests/{clip.task_id}/status", headers=_higgsfield_headers(),
        allow_redirects=False, timeout=(5, 15),
    )
    if response.status_code != 200:
        raise ValueError("État Higgsfield indisponible.")
    status = response.json()
    if status.get("status") == "completed":
        _download(status["video"]["url"], clip, HIGGSFIELD_ASSET_DOMAINS)
        clip.state = "review"
        clip.save(update_fields=["video", "state"])
    elif status.get("status") in {"failed", "nsfw", "canceled"}:
        clip.state = "failed"
        clip.save(update_fields=["state"])
