from decimal import Decimal, InvalidOperation

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from billing.models import Commission

from social_studio.creator_affiliation import adjust_commission


class Command(BaseCommand):
    help = "Record a verified refund, cancellation, or confirmed dispute against a creator commission."

    def add_arguments(self, parser):
        parser.add_argument("commission_id", type=int)
        parser.add_argument("--staff-id", type=int, required=True)
        parser.add_argument("--reference", required=True, help="Unique finance or provider reconciliation reference")
        parser.add_argument("--kind", choices=("refund", "cancel", "dispute"), required=True)
        parser.add_argument("--amount-xaf", required=True)

    def handle(self, *args, **options):
        users = get_user_model().objects
        actor = users.filter(pk=options["staff_id"]).first()
        if not actor:
            raise CommandError("Staff account not found.")
        try:
            adjustment = adjust_commission(
                commission_id=options["commission_id"], reference=options["reference"],
                kind=options["kind"], reversed_base=Decimal(options["amount_xaf"]), actor=actor,
            )
        except (Commission.DoesNotExist, InvalidOperation, ValueError) as error:
            raise CommandError(str(error)) from error
        self.stdout.write(f"Adjustment #{adjustment.pk}: {adjustment.commission_delta} XAF")
