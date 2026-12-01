import sqlite3
from pathlib import Path

import requests
from django.core.management.base import BaseCommand, CommandError

from seo_agent.indexnow import default_state_file, indexnow_key, submit_catalogue_changes
from seo_agent.services import search_catalogue_status


class Command(BaseCommand):
    help = "Vérifie les fiches publiées et peut signaler leurs changements à IndexNow."

    def add_arguments(self, parser):
        parser.add_argument("--submit", action="store_true", help="Envoie un lot à IndexNow.")
        parser.add_argument("--state", type=Path, default=default_state_file())
        parser.add_argument("--batch-size", type=int, default=1000)

    def handle(self, *args, **options):
        status = search_catalogue_status()
        self.stdout.write(f"Fiches en base : {status['total']}")
        self.stdout.write(f"Fiches publiques : {status['providers']}")
        self.stdout.write(f"Fiches dont la visibilité est échue : {status['expired']}")
        self.stdout.write(f"Offres publiques : {status['offers']}")
        if not options["submit"]:
            return

        key = indexnow_key()
        if not key:
            raise CommandError("Configurez INDEXNOW_KEY avant l’envoi.")
        batch_size = options["batch_size"]
        if not 1 <= batch_size <= 10000:
            raise CommandError("--batch-size doit être compris entre 1 et 10000.")
        try:
            sent, pending = submit_catalogue_changes(options["state"], key, batch_size)
        except (ValueError, OSError, sqlite3.Error, requests.RequestException) as error:
            if isinstance(error, requests.RequestException):
                raise CommandError("IndexNow est inaccessible. Le lot reste à envoyer.") from error
            raise CommandError(str(error)) from error
        self.stdout.write(f"URL transmises : {sent}. En attente : {pending}.")
