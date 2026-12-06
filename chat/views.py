import json
import logging

from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_http_methods

from .models import ConversationSession, Message
from business.models import BusinessProfile
from business.services import handle_ai_phone_capture
from e_shelle_ai.services.central_agent import log_central_agent_query, route_message

logger = logging.getLogger(__name__)


def get_or_create_session(request):
    """Recupere ou cree une session de conversation."""
    if request.user.is_authenticated:
        session, _ = ConversationSession.objects.get_or_create(user=request.user)
        return session

    if not request.session.session_key:
        request.session.create()
    session, _ = ConversationSession.objects.get_or_create(
        session_key=request.session.session_key
    )
    return session


def chat_view(request):
    """Page principale du chat universel."""
    session = get_or_create_session(request)
    initial_query = request.GET.get("q", "").strip()[:500]
    messages = session.messages.all()
    return render(
        request,
        "chat/chat.html",
        {"messages": messages, "session": session, "initial_query": initial_query},
    )


@require_http_methods(["POST"])
def send_message(request):
    """Recoit un message, appelle le routeur IA, sauvegarde et retourne la reponse."""
    try:
        data = json.loads(request.body or "{}")
    except (UnicodeDecodeError, ValueError):
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("message"), str):
        return JsonResponse({"error": "invalid_message"}, status=400)
    user_input = data["message"].strip()
    if not user_input or len(user_input) > 1000:
        return JsonResponse({"error": "invalid_message"}, status=400)
    business_id = data.get("business_id")
    if business_id not in (None, ""):
        digits = str(business_id)
        if not (digits.isascii() and digits.isdecimal() and len(digits) <= 19 and 0 < int(digits) < 2**63):
            return JsonResponse({"error": "invalid_business"}, status=400)
        business_id = int(digits)

    try:
        session = get_or_create_session(request)
        history = list(reversed(session.messages.order_by("-created_at", "-pk").values("role", "content")[:10]))
        Message.objects.create(session=session, role="user", content=user_input)
        user = request.user if request.user.is_authenticated else None
        ai_response = None
        if business_id:
            business = BusinessProfile.publicly_visible().filter(pk=business_id).first()
            if business:
                captured_reply = handle_ai_phone_capture(user_input, business)
                if captured_reply:
                    ai_response = {
                        "message": captured_reply,
                        "module": business.module,
                        "redirect": False,
                        "redirect_url": "",
                        "redirect_label": "",
                        "results": [],
                    }
        if ai_response is None:
            ai_response = route_message(user_input, history, user=user)

        ai_message = Message.objects.create(
            session=session,
            role="assistant",
            content=ai_response.get("message", ""),
            module_detected=ai_response.get("module", "general"),
            redirect_url=ai_response.get("redirect_url", "/"),
            results=ai_response.get("results", []),
            has_image=bool(ai_response.get("image_url")),
            image_url=ai_response.get("image_url", ""),
        )
        log_central_agent_query(
            user_input,
            ai_response,
            user=user,
            session_key=request.session.session_key or "",
        )
        _update_ai_memory(user, user_input, ai_message.content)

        return JsonResponse(
            {
                "message": ai_message.content,
                "module": ai_message.module_detected,
                "redirect": ai_response.get("redirect", False),
                "redirect_url": ai_message.redirect_url,
                "redirect_label": ai_response.get("redirect_label", ""),
                "image_url": ai_message.image_url,
                "results": ai_message.results,
            }
        )
    except Exception:
        logger.exception("Public chat response failed")
        return JsonResponse({"error": "assistant_unavailable"}, status=500)


@require_http_methods(["POST"])
def clear_session(request):
    """Efface l'historique de la conversation."""
    session = get_or_create_session(request)
    session.messages.all().delete()
    return JsonResponse({"status": "cleared"})


def _update_ai_memory(user, user_input: str, assistant_reply: str) -> None:
    if not getattr(user, "is_authenticated", False):
        return
    try:
        from e_shelle_ai.services.memory_service import MemoryService

        MemoryService().update_memory_from_message(user, user_input, assistant_reply)
    except Exception:
        pass

# Create your views here.
