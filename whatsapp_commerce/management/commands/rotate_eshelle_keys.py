"""Maintenance only. Stop all web and worker processes before using --apply."""
import json
import os
import secrets
import tempfile
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.test.utils import override_settings
from dotenv import dotenv_values

from whatsapp_commerce.models import BusinessWhatsAppConnection, WhatsAppProviderConfig
from whatsapp_commerce.security import decrypt_access_token, encrypt_access_token


MODELS = (BusinessWhatsAppConnection, WhatsAppProviderConfig)


def atomic_write(path, data):
    fd, temp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def rotate(env, backup):
    if env.is_symlink() or not env.is_file() or (os.name == "posix" and env.stat().st_mode & 0o077):
        raise CommandError("A regular, private environment file is required.")
    original = env.read_bytes()
    config = dotenv_values(env)
    if any(k in config or k in os.environ for k in ("DJANGO_SECRET_KEY", "WHATSAPP_TOKEN_KEY")):
        raise CommandError("Initial migration only. Existing managed keys will not be overwritten.")
    if backup.exists() or not backup.is_absolute() or backup.resolve().is_relative_to(env.parent.resolve()):
        raise CommandError("Provide an unused absolute backup path outside the app.")
    backup.mkdir(mode=0o700)
    signing = secrets.token_urlsafe(64)
    encryption = secrets.token_urlsafe(64)
    new_env = original + f"\nDJANGO_SECRET_KEY={signing}\nWHATSAPP_TOKEN_KEY={encryption}\n".encode()
    replaced = False
    try:
        with transaction.atomic():
            rows = []
            for model in MODELS:
                for row in model.objects.select_for_update().exclude(access_token_encrypted=""):
                    token = row.get_access_token()
                    if not token:
                        raise CommandError("Unreadable token. Nothing was changed.")
                    rows.append((row, token))
            atomic_write(backup / "environment.before", original)
            atomic_write(backup / "tokens.before.json", json.dumps([
                [row._meta.label, row.pk, row.access_token_encrypted] for row, _ in rows
            ]).encode())
            atomic_write(backup / "environment.after", new_env)
            with override_settings(SECRET_KEY=signing, WHATSAPP_TOKEN_KEY=encryption):
                for row, token in rows:
                    row.access_token_encrypted = encrypt_access_token(token)
                    row.save(update_fields=["access_token_encrypted"])
                    row.refresh_from_db(fields=["access_token_encrypted"])
                    if decrypt_access_token(row.access_token_encrypted) != token:
                        raise CommandError("Token verification failed.")
            if env.read_bytes() != original:
                raise CommandError("Environment file changed during maintenance.")
            atomic_write(env, new_env)
            replaced = True
            values = dotenv_values(env)
            if values.get("DJANGO_SECRET_KEY") != signing or values.get("WHATSAPP_TOKEN_KEY") != encryption:
                raise CommandError("Key verification failed.")
    except BaseException:
        if replaced:
            atomic_write(env, original)
        raise
    return len(rows)


class Command(BaseCommand):
    help = "Initial migration from the legacy key. Requires offline maintenance and a private backup directory."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--backup-dir", type=Path)

    def handle(self, *args, **options):
        if os.name != "posix" or not options["apply"] or not options["backup_dir"]:
            raise CommandError("Stop the workers and web service, then specify --apply and --backup-dir.")
        count = rotate(Path(settings.BASE_DIR) / ".env", options["backup_dir"])
        self.stdout.write(f"Rotation complete. Verified {count} encrypted credentials.")
