"""Response and diagnostic defaults shared by the Django applications."""
import logging
import re

from django.utils.cache import patch_cache_control, patch_vary_headers


class PrivateResponseMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        content = response.get("Content-Type", "").partition(";")[0].strip().lower()
        if content in {"text/html", "application/xhtml+xml"}:
            response.setdefault("Content-Security-Policy", "base-uri 'self'; object-src 'none'; frame-ancestors 'self'")
        response.setdefault("X-Permitted-Cross-Domain-Policies", "none")
        response.setdefault("Permissions-Policy", "camera=(self), microphone=(self), geolocation=(self), usb=()")
        # Do not force authentication or session access on anonymous public pages.
        private = (
            bool(request.COOKIES.get(self.session_cookie))
            or self.session_cookie in response.cookies
            or bool(request.META.get("HTTP_AUTHORIZATION"))
            or request.path_info.startswith(("/admin/", "/accounts/", "/payments/", "/paiements/", "/dashboard/"))
        )
        if private:
            if response.get("Cache-Control", "").strip().lower() != "no-store":
                patch_cache_control(response, private=True, no_store=True, max_age=0, must_revalidate=True)
            patch_vary_headers(response, ["Cookie"])
            if response.get("Referrer-Policy") != "no-referrer":
                response["Referrer-Policy"] = "same-origin"
        return response

    @property
    def session_cookie(self):
        from django.conf import settings
        return settings.SESSION_COOKIE_NAME


class RedactedFormatter(logging.Formatter):
    """Sanitize rendered exceptions too, without changing records for other handlers."""
    headers = re.compile(r"""(?im)\b(authorization|cookie|set-cookie|x-api-key|x-hub-signature-256)\b["']?\s*[:=]\s*[^\r\n]+""")
    credentials = re.compile(
        r"""(?i)\b(access_token|refresh_token|id_token|token|password|passwd|api_key|secret|client_secret|signature|sessionid|csrftoken|code)\b["']?\s*[:=]\s*(?:"[^"\n]*"|'[^'\n]*'|[^\s&,;]+)"""
    )
    bearer = re.compile(r"(?i)\b(Bearer|Basic)\s+\S+")
    userinfo = re.compile(r"(?i)([a-z][a-z0-9+.-]*://)[^/\s@]+@")
    signed = re.compile(r"(?<![\w.-])[\w.-]{8,}:[a-zA-Z0-9]{4,}:[\w-]{20,}")

    def format(self, record):
        value = super().format(record)
        value = self.headers.sub(r"\1=[redacted]", value)
        value = self.credentials.sub(r"\1=[redacted]", value)
        value = self.bearer.sub(r"\1 [redacted]", value)
        value = self.userinfo.sub(r"\1[redacted]@", value)
        return self.signed.sub("[redacted]", value)
