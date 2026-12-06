"""Bridge Meta's WebRTC audio to a server-side OpenAI Realtime session."""

import asyncio
import base64
import json
import re
from fractions import Fraction
from urllib.parse import urlencode

from aiortc import AudioStreamTrack, RTCConfiguration, RTCIceServer, RTCPeerConnection, RTCSessionDescription
from asgiref.sync import sync_to_async
from av import AudioFrame, AudioResampler
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

from .voice_calls import MAX_CALL_SECONDS, business_instructions, find_offers, meta_call_action, save_follow_up


RATE = 24_000
SAMPLES = 480
FRAME_BYTES = SAMPLES * 2


class VoiceError(RuntimeError):
    pass


def realtime_error(event, fallback):
    code = event.get("error", {}).get("code")
    return f"realtime_{code}" if isinstance(code, str) and re.fullmatch(r"[a-z0-9_]{1,44}", code) else fallback


class AssistantAudio(AudioStreamTrack):
    def __init__(self):
        super().__init__()
        self.buffer = bytearray()
        self.pts = 0
        self.next_frame = None
        self.response_id = None
        self.item_id = None
        self.content_index = 0
        self.played_bytes = 0
        self.interrupted_response = None

    def append(self, event):
        if event["response_id"] == self.interrupted_response:
            return
        if self.item_id != event["item_id"]:
            self.buffer.clear()
            self.played_bytes = 0
        self.response_id = event["response_id"]
        self.item_id = event["item_id"]
        self.content_index = event["content_index"]
        self.buffer.extend(base64.b64decode(event["delta"], validate=True))
        if len(self.buffer) > RATE * 2 * 30:
            raise VoiceError("audio_buffer_limit")

    def interrupt(self):
        if self.item_id is None:
            return None
        self.interrupted_response = self.response_id
        event = {
            "type": "conversation.item.truncate", "item_id": self.item_id,
            "content_index": self.content_index, "audio_end_ms": self.played_bytes * 1000 // (2 * RATE),
            "event_id": f"truncate_{self.item_id}",
        }
        self.buffer.clear()
        self.item_id = None
        return event

    async def recv(self):
        loop = asyncio.get_running_loop()
        now = loop.time()
        if self.next_frame is None or self.next_frame < now - 0.1:
            self.next_frame = now
        await asyncio.sleep(max(0, self.next_frame - now))
        self.next_frame += SAMPLES / RATE
        data = bytes(self.buffer[:FRAME_BYTES])
        del self.buffer[:FRAME_BYTES]
        self.played_bytes += len(data)
        frame = AudioFrame(format="s16", layout="mono", samples=SAMPLES)
        frame.planes[0].update(data.ljust(FRAME_BYTES, b"\0"))
        frame.pts = self.pts
        frame.sample_rate = RATE
        frame.time_base = Fraction(1, RATE)
        self.pts += SAMPLES
        return frame


async def send_event(socket, event):
    await socket.send(json.dumps(event, ensure_ascii=False))


async def configure_session(socket, call, voice):
    pcm = {"type": "audio/pcm", "rate": RATE}
    await send_event(socket, {
        "type": "session.update",
        "session": {
            "type": "realtime", "output_modalities": ["audio"], "max_output_tokens": 350,
            "instructions": business_instructions(call),
            "audio": {
                "input": {
                    "format": pcm, "noise_reduction": {"type": "near_field"},
                    "turn_detection": {
                        "type": "server_vad", "prefix_padding_ms": 300, "silence_duration_ms": 460,
                        "create_response": True, "interrupt_response": True,
                    },
                },
                "output": {"format": pcm, "voice": voice},
            },
            "tools": [{
                "type": "function", "name": "find_offer",
                "description": (
                    "Find public products, meals or services and their published prices. "
                    "Pass short product keywords, or an empty query to browse the first few offers."
                ),
                "parameters": {
                    "type": "object", "properties": {"query": {"type": "string"}},
                    "required": ["query"], "additionalProperties": False,
                },
            }, {
                "type": "function", "name": "save_follow_up",
                "description": "Save one short note for the team after the caller explicitly agrees.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "kind": {"type": "string", "enum": ["quote", "booking", "order"]},
                        "need": {"type": "string", "description": "Brief requested service or product without personal data."},
                        "timing": {"type": "string", "description": "Stated deadline, or an empty string."},
                        "permission": {"type": "boolean"},
                    },
                    "required": ["kind", "need", "timing", "permission"],
                    "additionalProperties": False,
                },
            }],
        },
    })
    async with asyncio.timeout(5):
        async for packet in socket:
            event = json.loads(packet)
            if event["type"] == "error":
                raise VoiceError(realtime_error(event, "realtime_configuration"))
            if event["type"] == "session.updated":
                return
    raise VoiceError("realtime_closed")


async def receive_caller(socket, track):
    resampler = AudioResampler(format="s16", layout="mono", rate=RATE)
    while True:
        for frame in resampler.resample(await track.recv()):
            audio = bytes(frame.planes[0])[:frame.samples * 2]
            await send_event(socket, {
                "type": "input_audio_buffer.append", "audio": base64.b64encode(audio).decode("ascii"),
            })


async def receive_assistant(socket, audio, call):
    async for packet in socket:
        event = json.loads(packet)
        kind = event["type"]
        if kind == "response.output_audio.delta":
            audio.append(event)
        elif kind == "input_audio_buffer.speech_started":
            truncate = audio.interrupt()
            if truncate is not None:
                await send_event(socket, truncate)
        elif kind == "response.done":
            response = event["response"]
            if response.get("status") == "failed":
                raise VoiceError(realtime_error(response.get("status_details") or {}, "realtime_response"))
            if response.get("status") == "completed":
                await return_tool_results(socket, call, response.get("output", []))
        elif kind == "error":
            # A truncate can race with a response being cancelled on the server.
            source = event.get("error", {}).get("event_id") or ""
            if not source.startswith("truncate_"):
                raise VoiceError(realtime_error(event, "realtime_event_error"))
    raise VoiceError("realtime_closed")


async def return_tool_results(socket, call, items):
    tool_calls = [item for item in items if item["type"] == "function_call"]
    for item in tool_calls:
        try:
            arguments = json.loads(item["arguments"])
        except (ValueError, TypeError):
            arguments = {}
        arguments = arguments if isinstance(arguments, dict) else {}
        if item["name"] == "find_offer":
            query = arguments.get("query")
            offers = await sync_to_async(find_offers)(call.connection.business_id, query) if isinstance(query, str) else []
            results = {"offers": offers}
        elif item["name"] == "save_follow_up":
            results = await sync_to_async(save_follow_up)(call, arguments)
        else:
            results = {"error": "unsupported_tool"}
        await send_event(socket, {
            "type": "conversation.item.create", "item": {
                "type": "function_call_output", "call_id": item["call_id"],
                "output": json.dumps(results, ensure_ascii=False),
            },
        })
    if tool_calls:
        await send_event(socket, {"type": "response.create"})


async def connect_audio(
    call, token, configuration, api_key, model, voice, state, *, can_answer, mark_active, wait_for_hangup,
):
    """Accept only after the Realtime session and WebRTC transport are ready."""
    peer = RTCPeerConnection(configuration)
    incoming = asyncio.get_running_loop().create_future()
    transport_ready = asyncio.Event()
    transport_closed = asyncio.Event()
    outgoing = AssistantAudio()

    @peer.on("track")
    def on_track(track):
        if track.kind == "audio" and not incoming.done():
            incoming.set_result(track)

    @peer.on("connectionstatechange")
    def on_connection_state():
        if peer.connectionState == "connected":
            transport_ready.set()
        elif peer.connectionState in {"failed", "closed"}:
            transport_closed.set()
            transport_ready.set()

    try:
        url = "wss://api.openai.com/v1/realtime?" + urlencode({"model": model})
        async with connect(url, additional_headers={"Authorization": f"Bearer {api_key}"},
                           open_timeout=5, close_timeout=1, proxy=None) as socket:
            await configure_session(socket, call, voice)
            async with asyncio.timeout(7):
                await peer.setRemoteDescription(RTCSessionDescription(sdp=call.sdp_offer, type="offer"))
                if not incoming.done():
                    raise VoiceError("missing_audio")
                peer.addTrack(outgoing)
                await peer.setLocalDescription(await peer.createAnswer())
            sdp = peer.localDescription.sdp
            if not await can_answer():
                return
            await asyncio.to_thread(meta_call_action, call, token, "pre_accept", sdp)
            async with asyncio.timeout(8):
                await transport_ready.wait()
            if transport_closed.is_set():
                raise VoiceError("webrtc_transport")
            if not await can_answer():
                return
            state["accept_attempted"] = True
            await asyncio.to_thread(meta_call_action, call, token, "accept", sdp)
            if not await mark_active():
                return
            await send_event(socket, {
                "type": "response.create",
                "response": {"instructions": business_instructions(call) + " Greet the caller now and ask how you can help."},
            })
            tasks = [
                asyncio.create_task(receive_caller(socket, incoming.result())),
                asyncio.create_task(receive_assistant(socket, outgoing, call)),
                asyncio.create_task(transport_closed.wait()),
                asyncio.create_task(wait_for_hangup()),
            ]
            try:
                done, _ = await asyncio.wait(tasks, timeout=MAX_CALL_SECONDS, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    task.result()
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
    except InvalidStatus as exc:
        raise VoiceError(f"realtime_http_{exc.response.status_code}") from exc
    finally:
        await peer.close()
