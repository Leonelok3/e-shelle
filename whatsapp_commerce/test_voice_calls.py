import asyncio
import base64
import hmac
import importlib.util
import json
from array import array
from contextlib import asynccontextmanager
from datetime import timedelta
from types import SimpleNamespace
from unittest import skipUnless
from unittest.mock import AsyncMock, patch

from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from business.models import BusinessCatalogItem, BusinessProfile

from .models import BusinessWhatsAppConnection, BusinessWhatsAppContact, BusinessWhatsAppVoiceCall, BusinessWhatsAppVoiceProfile
from .voice_calls import Status, business_instructions, claim_next_call, find_offers, meta_call_action
from .voice_pilot import publish_snapshot


@override_settings(WHATSAPP_APP_SECRET="local-test-signature")
class WhatsAppVoiceQueueTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user(username="pilot-voice-owner")
        cls.other_owner = get_user_model().objects.create_user(username="another-voice-owner")
        cls.business = BusinessProfile.objects.create(
            owner=cls.owner, module=BusinessProfile.Module.SERVICES, name="Atelier pilote", name_en="Pilot Studio",
            city="Douala", plan=BusinessProfile.Plan.BUSINESS, activation_status=BusinessProfile.ActivationStatus.ACTIVE,
            subscription_expires_at=timezone.now() + timedelta(days=10),
        )
        cls.other = BusinessProfile.objects.create(
            owner=cls.other_owner, module=BusinessProfile.Module.SERVICES, name="Autre entreprise",
            plan=BusinessProfile.Plan.BUSINESS, activation_status=BusinessProfile.ActivationStatus.ACTIVE,
            subscription_expires_at=timezone.now() + timedelta(days=10),
        )
        cls.connection = BusinessWhatsAppConnection.objects.create(
            business=cls.business, waba_id="303", phone_number_id="101", webhook_subscribed=True,
            status=BusinessWhatsAppConnection.Status.ACTIVE, display_phone_number="+237 6 99 00 00 01",
        )
        cls.profile = BusinessWhatsAppVoiceProfile.objects.create(
            connection=cls.connection, enabled=True, greeting_language="en", hours_fr="Lundi à 9 h",
        )

    def post_calls(self, *events, signature=True, phone="101", waba="303"):
        payload = json.dumps({
            "object": "whatsapp_business_account", "entry": [{"id": waba, "changes": [{
                "field": "calls", "value": {"metadata": {"phone_number_id": phone}, "calls": events},
            }]}],
        }).encode()
        digest = hmac.new(b"local-test-signature", payload, "sha256").hexdigest() if signature else "bad"
        return self.client.post(
            reverse("whatsapp_agent:wa_webhook"), payload, content_type="application/json",
            HTTP_X_HUB_SIGNATURE_256=f"sha256={digest}",
        )

    def incoming(self, **changes):
        return {
            "event": "connect", "id": "wacid.incoming", "timestamp": int(timezone.now().timestamp()),
            "from_user_id": "BSUID-without-phone",
            "session": {"sdp_type": "offer", "sdp": "v=0\r\nm=audio 9 UDP/TLS/RTP/SAVPF 96\r\n"},
            **changes,
        }

    @patch("whatsapp_agent.views._handle_call_events")
    def test_webhook_authentication_opt_in_and_tenant_binding(self, staff_calls):
        event = self.incoming()
        self.assertEqual(self.post_calls(event, signature=False).status_code, 403)
        self.assertEqual(self.post_calls(event, phone="different").status_code, 200)
        self.assertEqual(self.post_calls(event, waba="different").status_code, 200)
        self.post_calls(self.incoming(direction="BUSINESS_INITIATED"))
        self.profile.enabled = False
        self.profile.save(update_fields=["enabled"])
        self.post_calls(event)
        self.assertFalse(BusinessWhatsAppVoiceCall.objects.exists())
        staff_calls.assert_not_called()

    def test_webhook_replay_worker_claim_and_hangup(self):
        event = self.incoming()
        self.assertEqual(self.post_calls(event, event).status_code, 200)
        self.assertEqual(BusinessWhatsAppVoiceCall.objects.count(), 1)
        call = claim_next_call()
        self.assertEqual(call.sdp_offer, event["session"]["sdp"])
        self.assertIsNone(claim_next_call())
        self.assertEqual(BusinessWhatsAppVoiceCall.objects.get(pk=call.pk).sdp_offer, "")
        self.post_calls({"event": "terminate", "id": event["id"]}, event)
        call.refresh_from_db()
        self.assertEqual(call.status, Status.ENDED)
        self.assertIsNone(call.answered_at)

    @override_settings(LANGUAGES=[("fr", "Français"), ("en", "English")])
    def test_pilot_requires_ownership_and_distinguishes_answered_from_ended(self):
        path = reverse("whatsapp_commerce:voice_pilot", args=[self.business.pk])
        self.assertEqual(self.client.get(path).status_code, 302)
        self.client.force_login(self.other_owner)
        self.assertEqual(self.client.get(path).status_code, 404)
        self.assertNotContains(self.client.get(self.business.get_absolute_url()), f'href="{path}"')
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(self.business.get_absolute_url()), f'href="{path}"')
        agents_url = reverse("whatsapp_commerce:agent_center", args=[self.business.pk])
        self.assertContains(self.client.get(agents_url), f'href="{path}"')
        self.post_calls({"event": "terminate", "id": "wacid.no_answer"})
        BusinessWhatsAppVoiceCall.objects.create(
            connection=self.connection, meta_call_id="wacid.former_number", phone_number_id="old",
            waba_id=self.connection.waba_id, answered_at=timezone.now(),
        )
        response = self.client.get(path, HTTP_ACCEPT_LANGUAGE="fr")
        self.assertContains(response, "Premier appel à vérifier")
        self.assertContains(response, "Terminé sans réponse enregistrée")
        self.assertEqual(len(response.context["calls"]), 1)
        self.assertContains(response, 'href="https://wa.me/237699000001"')
        self.assertContains(response, 'content="noindex, nofollow"')
        self.assertIn("no-store", response["Cache-Control"])
        self.assertNotContains(response, "wacid.")
        BusinessWhatsAppVoiceCall.objects.create(
            connection=self.connection, meta_call_id="wacid.answered", phone_number_id=self.connection.phone_number_id,
            waba_id=self.connection.waba_id, status=Status.ENDED, answered_at=timezone.now(),
        )
        response = self.client.get(path, HTTP_ACCEPT_LANGUAGE="en")
        self.assertContains(response, "Last call accepted by Meta")
        self.assertContains(response, "Ended without an answer on record")
        self.assertIsNotNone(response.context["last_answer"])

    def test_terminate_before_connect_and_expired_offer(self):
        event = self.incoming()
        stale = int((timezone.now() - timedelta(seconds=90)).timestamp())
        self.post_calls({"event": "terminate", "id": event["id"]}, event,
                        self.incoming(id="wacid.stale", timestamp=stale))
        self.assertEqual(BusinessWhatsAppVoiceCall.objects.get().status, Status.ENDED)
        self.assertIsNone(claim_next_call())

    def test_missed_call_reuses_a_consenting_contact_in_its_own_business_and_can_be_closed(self):
        phone = "+237699123004"
        BusinessWhatsAppContact.objects.create(business=self.other, phone=phone, consent_service=True)
        contact = BusinessWhatsAppContact.objects.create(
            business=self.business, phone=phone, display_name="Client pilote", consent_service=True,
        )
        self.post_calls(self.incoming(**{"from": phone}))
        self.post_calls({"event": "terminate", "id": "wacid.incoming"})
        call = BusinessWhatsAppVoiceCall.objects.get()
        self.assertEqual(call.contact_id, contact.pk)
        page = reverse("whatsapp_commerce:today", args=[self.business.pk])
        close = reverse("whatsapp_commerce:close_voice_follow_up", args=[self.business.pk, call.pk])
        self.client.force_login(self.other_owner)
        self.assertEqual(self.client.post(close).status_code, 404)
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(page), f"?contact={contact.pk}#conversation")
        self.assertEqual(self.client.get(close).status_code, 405)
        self.assertRedirects(self.client.post(close), page)
        self.assertRedirects(self.client.post(close), page)
        self.assertNotContains(self.client.get(page), "Client pilote")

    @override_settings(LANGUAGES=[("fr", "Français"), ("en", "English")])
    def test_verified_language_and_consented_results_use_only_eligible_calls(self):
        self.post_calls(self.incoming(), self.incoming(id="wacid.activity"), self.incoming(id="wacid.missed"))
        calls = BusinessWhatsAppVoiceCall.objects.filter(connection=self.connection)
        calls.update(status=Status.ENDED)
        calls.exclude(meta_call_id="wacid.missed").update(answered_at=timezone.now())
        tested = calls.get(meta_call_id="wacid.incoming")
        missed = calls.get(meta_call_id="wacid.missed")
        pilot = reverse("whatsapp_commerce:voice_pilot", args=[self.business.pk])
        verify = reverse("whatsapp_commerce:voice_pilot_verify", args=[self.business.pk, tested.pk])
        consent = reverse("whatsapp_commerce:voice_pilot_consent", args=[self.business.pk])
        public = reverse("public_agents")
        self.assertFalse(publish_snapshot(self.profile))
        self.client.force_login(self.other_owner)
        self.assertEqual(self.client.post(verify, {"language": "pt"}).status_code, 404)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(verify).status_code, 405)
        self.assertEqual(self.client.post(verify, {"language": "zz"}).status_code, 400)
        missed_verify = reverse("whatsapp_commerce:voice_pilot_verify", args=[self.business.pk, missed.pk])
        self.assertEqual(self.client.post(missed_verify, {"language": "fr"}).status_code, 404)
        self.assertRedirects(self.client.post(verify, {"language": "pt"}), pilot)
        self.assertEqual(self.client.post(verify, {"language": "fr"}).status_code, 404)
        self.assertContains(self.client.get(pilot), "Test validé · Português")
        self.assertRedirects(self.client.post(consent, {"publication": "allow"}), pilot)
        self.assertNotContains(self.client.get(public), 'id="voice-results-title"')
        self.profile.refresh_from_db()
        self.assertTrue(publish_snapshot(self.profile))
        response = self.client.get(public, HTTP_ACCEPT_LANGUAGE="en")
        self.assertContains(response, "Pilot results shared by businesses")
        self.assertContains(response, "Pilot Studio")
        [result] = response.context["voice_pilot_results"]
        self.assertEqual((result["languages"], result["calls"], result["orders"], result["bookings"]),
                         (["pt"], 1, 0, 0))
        self.assertNotContains(response, "wacid.")
        self.assertRedirects(self.client.post(consent, {"publication": "revoke"}), pilot)
        self.assertNotContains(self.client.get(public), 'id="voice-results-title"')
        self.assertFalse(publish_snapshot(self.profile))

    def test_prices_and_grounding_only_use_public_items(self):
        for business, title, active in (
            (self.business, "Thé maison", True), (self.business, "Thé privé", False),
            (self.other, "Thé autre compte", True),
        ):
            BusinessCatalogItem.objects.create(business=business, title=title, is_active=active, price_label="500 XAF")
        self.post_calls(self.incoming())
        self.assertIn("Greet briefly in English", business_instructions(claim_next_call()))
        self.assertEqual([(item["title"], item["price"]) for item in find_offers(self.business.pk, "Thé")],
                         [("Thé maison", "500 XAF")])
        self.assertEqual(find_offers(self.business.pk, "unknown"), [])

    def test_german_greeting_setting(self):
        self.client.force_login(self.business.owner)
        url = reverse("whatsapp_commerce:voice_pilot", args=[self.business.pk])
        self.assertEqual(self.client.post(url, {"greeting":"zz"}).status_code, 400)
        self.assertRedirects(self.client.post(url, {"greeting":"de"}), url)
        self.post_calls(self.incoming())
        self.assertIn("Greet briefly in German", business_instructions(claim_next_call()))

    def test_call_greeting_follows_the_portuguese_listing_unless_overridden(self):
        self.business.language = BusinessProfile.Language.PORTUGUESE
        self.business.save(update_fields=["language"])
        self.profile.greeting_language = ""
        self.profile.save(update_fields=["greeting_language"])
        self.post_calls(self.incoming())
        self.assertIn("Greet briefly in Portuguese", business_instructions(claim_next_call()))
        self.profile.greeting_language = "en"
        self.profile.save(update_fields=["greeting_language"])
        self.post_calls(self.incoming(id="wacid.override"))
        self.assertIn("Greet briefly in English", business_instructions(claim_next_call()))

    def test_portuguese_voice_message_preserves_the_published_price_and_stock(self):
        from .campaigns import _vocal_campaign_script

        product = BusinessCatalogItem.objects.create(
            business=self.business, title="Saco de café", price_label="2000 AOA", stock_quantity=3,
        )
        self.business.language = BusinessProfile.Language.PORTUGUESE
        script = _vocal_campaign_script(self.business, product, None)
        self.assertIn("Saco de café. Preço: 2000 AOA.", script)
        self.assertIn("Unidades disponíveis: 3.", script)

    @patch("whatsapp_commerce.voice_calls._request_meta", return_value={"success": True})
    def test_meta_actions_send_matching_sdp_and_account(self, request):
        self.post_calls(self.incoming())
        call = claim_next_call()
        for action in ("pre_accept", "accept"):
            meta_call_action(call, "pilot-token", action, "v=0")
            request.assert_called_with("POST", "101/calls", token="pilot-token", payload={
                "messaging_product": "whatsapp", "action": action, "call_id": "wacid.incoming",
                "messaging_account_id": "303", "session": {"sdp_type": "answer", "sdp": "v=0"},
            })

    @skipUnless(importlib.util.find_spec("aiortc") and importlib.util.find_spec("websockets"), "voice dependencies absent")
    def test_worker_releases_failed_call_when_realtime_is_unavailable(self):
        from .voice_media import VoiceError
        from .voice_worker import process_call

        self.post_calls(self.incoming())
        call = claim_next_call()
        with (
            patch.object(BusinessWhatsAppConnection, "get_access_token", return_value="pilot-token"),
            patch("whatsapp_commerce.voice_worker.connect_audio", side_effect=VoiceError("realtime_http_429")),
            patch("whatsapp_commerce.voice_worker.meta_call_action") as meta,
        ):
            async_to_sync(process_call)(call, None, "test-key", "gpt-realtime", "marin")
        call.refresh_from_db()
        self.assertEqual((call.status, call.error_code, call.sdp_offer), (Status.FAILED, "realtime_http_429", ""))
        meta.assert_called_once_with(call, "pilot-token", "reject")


@skipUnless(importlib.util.find_spec("aiortc") and importlib.util.find_spec("websockets"), "voice dependencies absent")
class WhatsAppVoiceMediaTests(SimpleTestCase):
    async def test_realtime_passes_follow_up_to_the_current_call(self):
        from .voice_media import return_tool_results

        call = SimpleNamespace()
        socket = SimpleNamespace(send=AsyncMock())
        arguments = {"kind": "quote", "need": "Menu", "timing": "", "permission": True}
        with patch("whatsapp_commerce.voice_media.save_follow_up", return_value={"saved": True}) as save:
            await return_tool_results(socket, call, [{
                "type": "function_call", "name": "save_follow_up",
                "call_id": "tool-call", "arguments": json.dumps(arguments),
            }])
        save.assert_called_once_with(call, arguments)
        output = json.loads(socket.send.call_args_list[0].args[0])
        self.assertEqual(json.loads(output["item"]["output"]), {"saved": True})

    async def test_bidirectional_webrtc_with_mocked_meta_and_realtime(self):
        from aiortc import AudioStreamTrack, RTCConfiguration, RTCPeerConnection, RTCSessionDescription

        from .voice_media import connect_audio

        class RealtimeSocket:
            def __init__(self):
                self.events = asyncio.Queue()
                self.has_input_audio = asyncio.Event()

            def __aiter__(self):
                return self

            async def __anext__(self):
                return json.dumps(await self.events.get())

            async def send(self, data):
                event = json.loads(data)
                if event["type"] == "session.update":
                    assert event["session"]["audio"]["input"]["format"]["rate"] == 24000
                    await self.events.put({"type": "session.updated"})
                elif event["type"] == "response.create":
                    pcm = (10000).to_bytes(2, "little", signed=True) * 24_000
                    await self.events.put({
                        "type": "response.output_audio.delta", "response_id": "response",
                        "item_id": "item", "content_index": 0, "delta": base64.b64encode(pcm).decode("ascii"),
                    })
                elif event["type"] == "input_audio_buffer.append":
                    assert base64.b64decode(event["audio"])
                    self.has_input_audio.set()

        socket = RealtimeSocket()
        configuration = RTCConfiguration(iceServers=[])
        caller = RTCPeerConnection(configuration)
        caller.addTrack(AudioStreamTrack())
        remote_audio = asyncio.get_running_loop().create_future()
        disconnect = asyncio.Event()
        loop = asyncio.get_running_loop()
        actions = []

        @caller.on("track")
        def on_track(track):
            remote_audio.set_result(track)

        def meta(_call, _token, action, sdp):
            actions.append(action)
            if action == "pre_accept":
                asyncio.run_coroutine_threadsafe(caller.setRemoteDescription(
                    RTCSessionDescription(sdp=sdp, type="answer"),
                ), loop).result(3)
            else:
                self.assertEqual(caller.connectionState, "connected")

        @asynccontextmanager
        async def realtime(*args, **kwargs):
            yield socket

        @asynccontextmanager
        async def loopback():
            with patch("aioice.ice.get_host_addresses", return_value=["127.0.0.1"]):
                try:
                    yield
                finally:
                    await caller.close()

        async with loopback():
            await caller.setLocalDescription(await caller.createOffer())
            call = SimpleNamespace(sdp_offer=caller.localDescription.sdp, connection=SimpleNamespace(business_id=1))
            with (
                patch("whatsapp_commerce.voice_media.connect", realtime),
                patch("whatsapp_commerce.voice_media.meta_call_action", meta),
                patch("whatsapp_commerce.voice_media.business_instructions", return_value="Pilot"),
            ):
                assistant = asyncio.create_task(connect_audio(
                    call, "meta-token", configuration, "voice-key", "gpt-realtime", "marin", {},
                    can_answer=AsyncMock(return_value=True), mark_active=AsyncMock(return_value=True),
                    wait_for_hangup=disconnect.wait,
                ))
                try:
                    async with asyncio.timeout(9):
                        await socket.has_input_audio.wait()
                        track = await remote_audio
                        for _ in range(40):
                            frame = await track.recv()
                            if max(map(abs, array("h", bytes(frame.planes[0])))) > 500:
                                break
                        else:
                            self.fail("No assistant audio decoded on the caller's WebRTC peer.")
                        self.assertEqual(actions, ["pre_accept", "accept"])
                finally:
                    disconnect.set()
                    await asyncio.wait_for(assistant, timeout=3)

    async def test_barge_in_clears_unsent_audio_and_truncates_history(self):
        from .voice_media import AssistantAudio

        audio = AssistantAudio()
        event = {"response_id": "response", "item_id": "item", "content_index": 0,
                 "delta": base64.b64encode(b"\x01\x01" * 960).decode("ascii")}
        audio.append(event)
        await audio.recv()
        self.assertEqual(audio.interrupt()["audio_end_ms"], 20)
        audio.append(event)
        self.assertEqual(audio.buffer, b"")
