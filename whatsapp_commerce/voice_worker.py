"""Dedicated asynchronous worker for the WhatsApp voice queue."""

import asyncio
import logging
import signal

from asgiref.sync import sync_to_async
from django.db import close_old_connections
from django.utils import timezone

from .models import BusinessWhatsAppVoiceCall
from .onboarding import MetaOnboardingError
from .voice_calls import Status, claim_next_call, is_eligible, maintain_call_queue, meta_call_action
from .voice_media import VoiceError, connect_audio


logger = logging.getLogger(__name__)
POLL_SECONDS = 0.5


async def process_call(call, configuration, api_key, model, voice):
    live = BusinessWhatsAppVoiceCall.objects.filter(pk=call.pk, status__in=(Status.CONNECTING, Status.ACTIVE))
    state = {"accept_attempted": False}
    outcome, error = Status.FAILED, ""
    token = ""

    async def can_answer():
        latest = await live.select_related("connection__business", "connection__call_assistant").afirst()
        return latest is not None and is_eligible(latest)

    async def mark_active():
        now = timezone.now()
        if await live.filter(status=Status.CONNECTING).aupdate(
            status=Status.ACTIVE, answered_at=now, updated_at=now,
        ):
            return True
        await BusinessWhatsAppVoiceCall.objects.filter(
            pk=call.pk, status=Status.ENDED, answered_at__isnull=True,
        ).aupdate(answered_at=now)
        return False

    async def wait_for_hangup():
        while await can_answer():
            await asyncio.sleep(POLL_SECONDS)

    try:
        if not is_eligible(call):
            raise VoiceError("connection_ineligible")
        token = call.connection.get_access_token()
        if not token:
            raise VoiceError("missing_meta_token")
        await connect_audio(
            call, token, configuration, api_key, model, voice, state,
            can_answer=can_answer, mark_active=mark_active, wait_for_hangup=wait_for_hangup,
        )
        outcome = Status.ENDED
    except asyncio.CancelledError:
        error = "worker_stopped"
        raise
    except VoiceError as exc:
        error = str(exc)
    except MetaOnboardingError as exc:
        error = f"meta_{exc.code}" if exc.code.isdecimal() else "meta_request"
    except TimeoutError:
        error = "setup_timeout"
    except Exception as exc:
        error = type(exc).__name__
    finally:
        if token and await live.aexists():
            action = "terminate" if state["accept_attempted"] else "reject"
            try:
                await asyncio.to_thread(meta_call_action, call, token, action)
            except MetaOnboardingError:
                logger.warning("WhatsApp voice call %s could not be closed on Meta", call.pk)
        await live.aupdate(status=outcome, error_code=error[:60], updated_at=timezone.now())
        if error:
            logger.warning("WhatsApp voice call %s finished with %s", call.pk, error[:60])


async def run_queue(configuration, api_key, model, voice, concurrency):
    loop = asyncio.get_running_loop()
    stop = asyncio.Event()
    previous = signal.signal(signal.SIGTERM, lambda *_: loop.call_soon_threadsafe(stop.set))
    tasks = set()
    next_maintenance = 0
    try:
        while not stop.is_set():
            for task in {task for task in tasks if task.done()}:
                tasks.remove(task)
                task.result()
            await sync_to_async(close_old_connections)()
            if loop.time() >= next_maintenance:
                await sync_to_async(maintain_call_queue)()
                next_maintenance = loop.time() + 60
            while len(tasks) < concurrency and not stop.is_set():
                call = await sync_to_async(claim_next_call)()
                if call is None:
                    break
                tasks.add(asyncio.create_task(process_call(call, configuration, api_key, model, voice)))
            try:
                await asyncio.wait_for(stop.wait(), timeout=POLL_SECONDS)
            except TimeoutError:
                pass
    finally:
        signal.signal(signal.SIGTERM, previous)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
