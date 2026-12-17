"""Minimise personal information passed to external text models."""
import re

PRIVATE = re.compile(
    r"[\w.+-]+@[\w.-]+\.\w+|https?://\S+|(?:\+?\d[ ().-]*){8,}\d"
    r"|\b(?:otp|pin|code|mot de passe|password|token|passeport)\s*[:=#-]?\s+[\w.-]+"
    r"|\b(?:otp|pin|code|password|token|passeport)[:=#-][\w.-]+|\b\d{6}\b", re.I
)


def minimise(value):
    if isinstance(value, str):
        return PRIVATE.sub("[masqué]", value)
    if isinstance(value, list):
        return [minimise(item) for item in value]
    if isinstance(value, dict):
        return {key: minimise(item) for key, item in value.items()}
    return value
