"""Private media routed through the WhatsApp account connected to this inbox."""

import logging
import mimetypes
import re
from tempfile import SpooledTemporaryFile

import requests
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.files import File
from django.http import FileResponse, Http404, HttpResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.http import require_safe

from whatsapp_agent.media import MB, private_storage, retrieve_media, save_private, validate_upload

from .models import BusinessWhatsAppConnection, BusinessWhatsAppContact, BusinessWhatsAppMessage
from .onboarding import MetaOnboardingError, _graph_url, _request_meta

logger = logging.getLogger(__name__)
INLINE_TYPES = {
    "application/pdf", "image/jpeg", "image/png", "image/webp", "audio/mpeg", "audio/mp4",
    "audio/aac", "audio/amr", "audio/ogg", "video/mp4", "video/3gpp",
}


def send_business_attachment(connection, token, contact, upload, caption):
    if connection.business_id != contact.business_id:
        raise MetaOnboardingError("Contact indisponible pour cette fiche.")
    try:
        metadata = validate_upload(upload)
    except ValidationError as exc:
        raise MetaOnboardingError(exc.messages[0]) from exc
    kind = metadata["kind"]
    if len(caption) > 1024:
        raise MetaOnboardingError("La légende d’une pièce jointe est limitée à 1024 caractères.")
    if kind == "audio" and caption:
        raise MetaOnboardingError("Envoie le fichier audio seul, puis écris ton texte dans un autre message.")

    account = connection.phone_number_id
    uploaded = _request_meta(
        "POST", f"{account}/media", token=token,
        form_data={"messaging_product": "whatsapp", "type": metadata["mime"]},
        files={"file": (metadata["filename"], upload, metadata["mime"])},
    )
    media_id = str(uploaded.get("id") or "")
    if not media_id or len(media_id) > 80:
        raise MetaOnboardingError("Meta n’a pas confirmé le transfert du fichier.")
    media = {"id": media_id}
    if kind == "document":
        media["filename"] = metadata["filename"]
    if caption:
        media["caption"] = caption
    result = _request_meta("POST", f"{account}/messages", token=token, payload={
        "messaging_product": "whatsapp", "recipient_type": "individual", "to": contact.phone.lstrip("+"),
        "type": kind, kind: media,
    })
    message_id = next((row.get("id") for row in result.get("messages", []) if row.get("id")), "")
    if not message_id:
        raise MetaOnboardingError("Meta n’a pas confirmé l’envoi. Vérifie la conversation avant de réessayer.")
    message = BusinessWhatsAppMessage.objects.create(
        contact=contact, wa_message_id=message_id, direction=BusinessWhatsAppMessage.Direction.OUTBOUND,
        message_type=kind, body=caption, status="sent", meta_timestamp=timezone.now(),
        media_id=media_id, media_phone_number_id=account, media_filename=metadata["filename"],
        media_mime_type=metadata["mime"],
    )
    try:
        upload.seek(0)
        message.media_file = save_private(upload, metadata["filename"])
        message.save(update_fields=["media_file"])
    except OSError:
        logger.warning("Could not retain business WhatsApp attachment %s", message.pk)
    BusinessWhatsAppContact.objects.filter(pk=contact.pk).update(last_activity_at=timezone.now())
    return message_id


def _download_from_meta(message, connection):
    token = connection.get_access_token() if connection else ""
    phone_id = connection.phone_number_id if connection else ""
    if not token or (message.media_phone_number_id and message.media_phone_number_id != phone_id):
        return
    try:
        with SpooledTemporaryFile(max_size=2 * MB) as buffer:
            mime = retrieve_media(
                message.media_id, token, buffer, max_bytes=100 * MB, phone_number_id=phone_id,
                graph_base=_graph_url("").rstrip("/"),
            )
            if not mime:
                return
            extension = mimetypes.guess_extension(mime) or ".bin"
            name = message.media_filename or f"{message.message_type}{extension}"
            path = save_private(File(buffer, name=name), name)
            fields = {"media_file": path, "media_mime_type": mime, "media_filename": name,
                      "media_phone_number_id": phone_id}
            if not BusinessWhatsAppMessage.objects.filter(pk=message.pk, media_file=message.media_file).update(**fields):
                private_storage().delete(path.removeprefix("private:"))
            message.refresh_from_db(fields=fields.keys())
    except (OSError, ValueError, requests.RequestException, MetaOnboardingError):
        logger.warning("Could not retrieve business WhatsApp attachment %s", message.pk)


class _FileSlice:
    def __init__(self, file, start, length):
        self.file = file
        self.start = start
        self.length = length

    def __iter__(self):
        self.file.seek(self.start)
        remaining = self.length
        while remaining:
            chunk = self.file.read(min(remaining, 64 * 1024))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk

    def close(self):
        self.file.close()


def _inline_player_response(file, mime, range_header):
    """Serve the byte ranges that browser audio and video players request."""
    size = file.size
    match = re.fullmatch(r"bytes=(\d{0,18})-(\d{0,18})", range_header)
    if match and size and any(match.groups()):
        start_value, end_value = match.groups()
        if start_value:
            start = int(start_value)
            end = min(int(end_value), size - 1) if end_value else size - 1
        else:
            start, end = max(0, size - int(end_value)), size - 1
        if start <= end:
            length = end - start + 1

            response = StreamingHttpResponse(_FileSlice(file, start, length), status=206, content_type=mime)
            response["Content-Range"] = f"bytes {start}-{end}/{size}"
            response["Content-Length"] = str(length)
            return response
    file.close()
    response = HttpResponse(status=416)
    response["Content-Range"] = f"bytes */{size}"
    return response


@login_required
@require_safe
def attachment(request, business_id, message_id):
    message = get_object_or_404(
        BusinessWhatsAppMessage,
        pk=message_id, contact__business_id=business_id, contact__business__owner=request.user,
        is_activation_test=False,
    )
    if not message.media_id and not message.media_file:
        raise Http404
    storage = private_storage()

    def open_file():
        if message.media_file.startswith("private:"):
            try:
                return storage.open(message.media_file.removeprefix("private:"), "rb")
            except FileNotFoundError:
                return None
        return None

    file = open_file()
    if file is None and message.media_id:
        connection = BusinessWhatsAppConnection.objects.filter(
            business_id=business_id, status=BusinessWhatsAppConnection.Status.ACTIVE,
        ).first()
        _download_from_meta(message, connection)
        file = open_file()
    if file is None:
        response = HttpResponse(
            "Ce fichier est temporairement inaccessible ou a expiré chez Meta. Demande au contact de le renvoyer.",
            content_type="text/plain; charset=utf-8", status=404,
        )
    else:
        mime = message.media_mime_type
        inline = request.GET.get("inline") == "1" and mime in INLINE_TYPES
        player_media = inline and mime.startswith(("audio/", "video/"))
        if player_media and request.headers.get("Range"):
            response = _inline_player_response(file, mime, request.headers["Range"])
        else:
            response = FileResponse(
                file, filename=message.media_filename or "fichier",
                content_type=mime if inline else "application/octet-stream", as_attachment=not inline,
            )
        if player_media:
            response["Accept-Ranges"] = "bytes"
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    response["Cross-Origin-Resource-Policy"] = "same-origin"
    response["Referrer-Policy"] = "no-referrer"
    return response
