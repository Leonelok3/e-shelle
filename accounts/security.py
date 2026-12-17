"""Second factor and per-account sessions shared by all Django login flows."""
import base64
import hashlib
import hmac
import io
import secrets
import time
from datetime import timedelta
from urllib.parse import quote

from cryptography.fernet import Fernet, InvalidToken
from django.contrib.auth import get_user_model
from django.contrib.auth.signals import user_logged_out
from django.dispatch import receiver
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.utils.deprecation import MiddlewareMixin
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from .models import AccountProtection, AccountSession, SignInWindow


def digest(purpose, value):
    return salted_hmac("accounts." + purpose, str(value), algorithm="sha256").hexdigest()


def cipher():
    return Fernet(base64.urlsafe_b64encode(bytes.fromhex(digest("totp", "v1"))))


def otp(secret, step):
    mac = hmac.digest(base64.b32decode(secret), step.to_bytes(8, "big"), hashlib.sha1)
    start = mac[-1] & 15
    return "%06d" % ((int.from_bytes(mac[start:start + 4], "big") & 0x7fffffff) % 1000000)


def consume(factor, code):
    if not code or not code.isascii():
        return False
    recovery = digest("recovery", code.lower())
    if recovery in factor.recovery:
        factor.recovery.remove(recovery)
        return True
    step = int(time.time()) // 30
    try:
        secret = cipher().decrypt(factor.secret.encode()).decode()
    except InvalidToken:
        return False
    for candidate in (step, step - 1, step + 1):
        if candidate > factor.last_step and secrets.compare_digest(otp(secret, candidate), code):
            factor.last_step = candidate
            return True
    return False


@transaction.atomic
def limited(key):
    now = timezone.now()
    window, _ = SignInWindow.objects.select_for_update().get_or_create(
        digest=digest("limit", key), defaults={"expires": now + timedelta(minutes=10)}
    )
    if window.expires <= now:
        window.attempts = 0
        window.expires = now + timedelta(minutes=10)
    if window.attempts >= 8:
        return True
    window.attempts += 1
    window.save()
    return False


def blocked():
    return HttpResponse("Trop de tentatives. Réessaie dans dix minutes.", status=429,
                        headers={"Retry-After": "600", "Cache-Control": "no-store"})


def device(request):
    ua = request.headers.get("User-Agent", "")[:512]
    browser = next((x for x in ("Edg", "Firefox", "Chrome", "Safari") if x in ua), "Navigateur")
    os = next((x for x in ("Android", "iPhone", "iPad", "Windows", "Macintosh", "Linux") if x in ua), "autre")
    return f"{browser} · {os}"


def proof(factor):
    return digest("proof", f"{factor.user_id}:{factor.secret}")


@receiver(user_logged_out)
def close_session(sender, request, user, **kwargs):
    if request and user and request.session.session_key:
        fp = digest("session", f"{user.pk}:{request.session.session_key}")
        AccountSession.objects.filter(user=user, fingerprint=fp).update(revoked=True)


class AccountSecurityMiddleware(MiddlewareMixin):
    def process_view(self, request, view, args, kwargs):
        path = request.path_info
        if request.method == "POST" and path.rstrip("/") in ("/accounts/login", "/admin/login", "/accounts/verify"):
            identity = (request.POST.get("username") or request.POST.get("login") or
                        request.session.get("verif_user_id") or request.session.session_key or "anonymous")
            if limited("login:" + str(identity).strip().casefold()[:254]):
                return blocked()
        if not request.user.is_authenticated or path == "/accounts/logout/":
            return
        uid = request.user.pk
        now = timezone.now()
        fp = digest("session", f"{uid}:{request.session.session_key}")
        row = AccountSession.objects.filter(fingerprint=fp, user_id=uid).first()
        if row and (row.revoked or row.expires <= now):
            logout(request)
            return redirect("accounts:login")
        factor = AccountProtection.objects.filter(user_id=uid).first()
        request.factor = factor
        if request.user.is_staff and path.startswith("/admin/"):
            if row and now - row.seen > timedelta(minutes=30):
                logout(request)
                return redirect("accounts:login")
            if not factor and not request.session.get("warned_admin"):
                messages.warning(request, "Active la double authentification dans Sécurité de mon compte.")
                request.session["warned_admin"] = True
            if factor and time.time() - request.session.get("verified_at", 0) > 1800:
                request.session.pop("proof", None)
        if factor and request.session.get("proof") != proof(factor):
            if view == verify:
                return
            if request.method == "GET" and path.startswith("/") and not path.startswith("//"):
                request.session["after_otp"] = path
            return redirect("accounts:verify_security")
        if not row:
            label = device(request)
            others = AccountSession.objects.filter(user_id=uid, revoked=False, expires__gt=now)
            if others.exists() and not others.filter(device=label).exists():
                messages.warning(request, "Nouvel appareil détecté. Vérifie tes sessions dans Sécurité de mon compte.")
            row, _ = AccountSession.objects.get_or_create(fingerprint=fp, defaults={
                "user_id": uid, "device": label, "seen": now, "expires": request.session.get_expiry_date(),
            })
        elif now - row.seen > timedelta(minutes=2):
            AccountSession.objects.filter(pk=row.pk).update(seen=now, expires=request.session.get_expiry_date())
        request.account_session = row
        if secrets.randbelow(500) == 0:
            SignInWindow.objects.filter(expires__lt=now).delete()
            AccountSession.objects.filter(expires__lt=now).delete()


def mark_verified(request, factor):
    request.session.cycle_key()
    request.session["proof"] = proof(factor)
    request.session["verified_at"] = time.time()


@never_cache
@login_required
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
def verify(request):
    if not request.factor:
        return redirect("accounts:security")
    error = ""
    if request.method == "POST":
        if limited(f"otp:{request.user.pk}"):
            return blocked()
        with transaction.atomic():
            factor = AccountProtection.objects.select_for_update().get(user=request.user)
            if consume(factor, request.POST.get("code", "").strip()):
                factor.save()
                mark_verified(request, factor)
                target = request.session.pop("after_otp", "/")
                return redirect(target if target.startswith("/") and not target.startswith("//") and "\\" not in target else "/")
        error = "Code incorrect ou déjà utilisé."
    return render(request, "accounts/security.html", {"challenge": True, "error": error})


@never_cache
@login_required
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
def center(request):
    user = request.user
    sessions = AccountSession.objects.filter(user=user, revoked=False, expires__gt=timezone.now())
    others = sessions.exclude(pk=request.account_session.pk)
    context = {
        "sessions": sessions.order_by("-seen"), "enabled": bool(request.factor),
        "recent": AccountSession.objects.filter(
            user=user, created__gt=request.account_session.created,
        ).exclude(device=request.account_session.device).order_by("-created")[:5],
    }
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "revoke":
            pk = request.POST.get("session", "")
            if pk == "others":
                others.update(revoked=True)
            elif pk.isascii() and pk.isdigit() and len(pk) < 19:
                others.filter(pk=int(pk)).update(revoked=True)
            return redirect("accounts:security")
        if limited(f"setup:{user.pk}"):
            return blocked()
        if action == "start" and not request.factor and user.check_password(request.POST.get("password", "")):
            secret = base64.b32encode(secrets.token_bytes(20)).decode()
            request.session["pending_totp"] = cipher().encrypt(secret.encode()).decode()
            return redirect("accounts:security")
        if action == "disable" and request.factor and user.check_password(request.POST.get("password", "")):
            with transaction.atomic():
                factor = AccountProtection.objects.select_for_update().get(user=user)
                if consume(factor, request.POST.get("code", "").strip()):
                    factor.delete()
                    others.update(revoked=True)
                    request.session.pop("proof", None)
                    return redirect("accounts:security")
        context["error"] = "Vérifie ton mot de passe ou le code fourni."
    pending = request.session.get("pending_totp")
    if pending and not request.factor:
        try:
            secret = cipher().decrypt(pending.encode(), ttl=600).decode()
        except InvalidToken:
            request.session.pop("pending_totp", None)
            return redirect("accounts:security")
        factor = AccountProtection(user=user, secret=pending)
        if request.method == "POST" and action == "confirm" and consume(factor, request.POST.get("code", "").strip()):
            codes = [secrets.token_hex(8) for _ in range(8)]
            factor.recovery = [digest("recovery", code) for code in codes]
            with transaction.atomic():
                get_user_model()._default_manager.select_for_update().get(pk=user.pk)
                if AccountProtection.objects.filter(user=user).exists():
                    return redirect("accounts:security")
                factor.save()
                sessions.update(revoked=True)
            request.session.pop("pending_totp")
            mark_verified(request, factor)
            return render(request, "accounts/security.html", {"codes": codes})
        import qrcode
        image = io.BytesIO()
        uri = f"otpauth://totp/E-Shelle:{quote(user.get_username(), safe='')}?secret={secret}&issuer=E-Shelle"
        qrcode.make(uri).save(image, format="PNG")
        context.update(secret=secret, qr=base64.b64encode(image.getvalue()).decode())
    return render(request, "accounts/security.html", context)
