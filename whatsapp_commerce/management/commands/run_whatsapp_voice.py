import asyncio
import json
import os

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from whatsapp_commerce.models import BusinessWhatsAppConnection
from whatsapp_commerce.onboarding import MetaOnboardingError, _request_meta


class Command(BaseCommand):
    help = "Run the Meta WhatsApp voice assistant worker, or check a pilot connection."

    def add_arguments(self, parser):
        parser.add_argument("--check", action="store_true", help="Validate the local worker configuration.")
        parser.add_argument("--connection", type=int, help="Check calling settings for this connection ID.")
        parser.add_argument("--enable-meta", action="store_true", help="Enable Calling on the selected Meta number.")

    def handle(self, *args, **options):
        if options["enable_meta"] and options["connection"] is None:
            raise CommandError("--enable-meta requires --connection.")
        try:
            from aiortc import RTCConfiguration, RTCIceServer

            from whatsapp_commerce.voice_worker import run_queue
        except ImportError as exc:
            raise CommandError("Install requirements-voice.txt in the application virtualenv.") from exc
        api_key = settings.OPENAI_API_KEY.strip()
        if not api_key:
            raise CommandError("OPENAI_API_KEY is required for WhatsApp calls.")
        if not getattr(settings, "WHATSAPP_APP_SECRET", "").strip():
            raise CommandError("WHATSAPP_APP_SECRET is required to verify the Meta webhook.")
        try:
            ice = json.loads(os.environ.get("WHATSAPP_VOICE_ICE_SERVERS", '[{"urls":"stun:stun.l.google.com:19302"}]'))
            if not isinstance(ice, list):
                raise ValueError
            configuration = RTCConfiguration(iceServers=[RTCIceServer(**server) for server in ice])
            concurrency = int(os.environ.get("WHATSAPP_VOICE_CONCURRENCY", "2"))
            if not 1 <= concurrency <= 16:
                raise ValueError
        except (ValueError, TypeError) as exc:
            raise CommandError("Invalid WHATSAPP_VOICE_ICE_SERVERS or WHATSAPP_VOICE_CONCURRENCY.") from exc
        model = os.environ.get("WHATSAPP_VOICE_MODEL", "gpt-realtime")
        voice = os.environ.get("WHATSAPP_VOICE_NAME", "marin")
        if options["connection"] is not None:
            self.check_meta(options["connection"], options["enable_meta"])
        elif options["check"]:
            self.stdout.write(self.style.SUCCESS("Local voice worker configuration is valid."))
        else:
            self.stdout.write("WhatsApp voice worker started.")
            asyncio.run(run_queue(configuration, api_key, model, voice, concurrency))

    def check_meta(self, connection_id, enable):
        connection = BusinessWhatsAppConnection.objects.select_related("business", "call_assistant").filter(
            pk=connection_id, status=BusinessWhatsAppConnection.Status.ACTIVE, webhook_subscribed=True,
        ).first()
        if connection is None:
            raise CommandError("Select an active Meta connection subscribed to the E-Shelle webhook.")
        assistant = getattr(connection, "call_assistant", None)
        if enable and not (assistant and assistant.enabled and connection.business.is_published):
            raise CommandError("The pilot requires a published listing and an enabled WhatsApp call assistant.")
        try:
            token = connection.get_access_token()
            if not token:
                raise CommandError("No token stored for this Meta connection.")
            path = f"{connection.phone_number_id}/settings"
            result = _request_meta("GET", path, token=token)
            if enable:
                if result.get("calling", {}).get("sip", {}).get("status") == "ENABLED":
                    raise CommandError("This number uses SIP. Select a Graph/WebRTC pilot number.")
                _request_meta("POST", path, token=token, payload={"calling": {"status": "ENABLED"}})
                result = _request_meta("GET", path, token=token)
        except MetaOnboardingError as exc:
            raise CommandError(f"Meta could not read or change Calling settings ({exc.code or 'unavailable'}).") from exc
        calling = result.get("calling", {})
        status = calling.get("status") if isinstance(calling, dict) else None
        if status not in {"ENABLED", "DISABLED"}:
            raise CommandError("Meta did not report the Calling status.")
        self.stdout.write(f"Meta Calling: {status}")
        if enable and status != "ENABLED":
            raise CommandError("Meta Calling is not enabled.")
