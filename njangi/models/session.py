"""
Njangi+ — Modèles Séance & Cotisation
"""
from django.db import models, transaction
from django.utils import timezone


class Session(models.Model):
    """Séance de tontine — réunion périodique du groupe."""

    STATUS_CHOICES = [
        ("planned",    "Planifiée"),
        ("in_progress","En cours"),
        ("completed",  "Clôturée"),
        ("cancelled",  "Annulée"),
    ]

    group          = models.ForeignKey("njangi.Group", on_delete=models.CASCADE, related_name="sessions")
    session_number = models.PositiveIntegerField(verbose_name="Numéro de séance")
    cycle          = models.PositiveIntegerField(default=1, verbose_name="Cycle")
    date           = models.DateField(verbose_name="Date de la séance")
    beneficiary    = models.ForeignKey(
        "njangi.Membership", on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="sessions_as_beneficiary",
        verbose_name="Bénéficiaire de la main"
    )

    # Montants
    total_collected  = models.DecimalField(max_digits=14, decimal_places=0, default=0, verbose_name="Total collecté (FCFA)")
    hand_amount      = models.DecimalField(max_digits=14, decimal_places=0, default=0, verbose_name="Main versée (FCFA)")
    main_raised_amount = models.DecimalField(
        max_digits=14, decimal_places=0, default=0,
        verbose_name="Main levée de la séance (FCFA)"
    )
    loan_fund_available = models.DecimalField(
        max_digits=14, decimal_places=0, default=0,
        verbose_name="Fond disponible pour prêt (FCFA)"
    )
    loan_interest_rate = models.DecimalField(
        max_digits=5, decimal_places=2, null=True, blank=True,
        verbose_name="Taux d'intérêt (%)"
    )
    loan_due_date = models.DateField(
        null=True, blank=True,
        verbose_name="Date butoire de remboursement"
    )
    repayment_amount_manual = models.DecimalField(
        max_digits=14, decimal_places=0, default=0,
        verbose_name="Montant remboursements (FCFA)"
    )
    repayment_members_manual = models.TextField(
        blank=True,
        verbose_name="Membres remboursant (séparés par des virgules)"
    )
    cash_returned_manual = models.DecimalField(
        max_digits=14, decimal_places=0, default=0,
        verbose_name="Retour en caisse (FCFA)"
    )
    penalties_collected = models.DecimalField(max_digits=12, decimal_places=0, default=0, verbose_name="Pénalités collectées (FCFA)")

    status     = models.CharField(max_length=15, choices=STATUS_CHOICES, default="planned")
    proposals  = models.TextField(blank=True, verbose_name="Propositions et divers")
    notes      = models.TextField(blank=True, verbose_name="Notes / PV de séance")
    opened_at  = models.DateTimeField(null=True, blank=True)
    closed_at  = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        "accounts.CustomUser", on_delete=models.SET_NULL, null=True,
        related_name="njangi_sessions_created"
    )

    class Meta:
        verbose_name = "Séance"
        verbose_name_plural = "Séances"
        ordering = ["-date", "-session_number"]
        unique_together = ("group", "session_number", "cycle")

    def __str__(self):
        return f"{self.group.name} — Séance #{self.session_number} ({self.date})"

    def open(self, user):
        self.status = "in_progress"
        self.opened_at = timezone.now()
        self.created_by = user
        self.save(update_fields=["status", "opened_at", "created_by"])

    @transaction.atomic
    def close(self, user):
        """Clôture la séance : calcule totaux et verse la main."""
        from njangi.models.fund import FundTransaction
        from njangi.models.group import Membership
        from django.db.models import F
        from njangi.closing import publish_statements

        locked = Session.objects.select_for_update().get(pk=self.pk)
        if locked.status != "in_progress":
            return
        contributions = locked.contributions.filter(status="paid", membership__group=locked.group)
        self.total_collected = sum(c.amount_paid for c in contributions)
        beneficiaries = list(locked.session_beneficiaries.filter(membership__group=locked.group))
        legacy_beneficiary = locked.beneficiary if locked.beneficiary_id else None
        if beneficiaries:
            self.hand_amount = sum(b.amount for b in beneficiaries)
        else:
            self.hand_amount = self.total_collected if legacy_beneficiary and legacy_beneficiary.group_id == locked.group_id else 0
        self.closed_at = timezone.now()
        self.status = "completed"
        self.save(update_fields=["total_collected", "hand_amount", "closed_at", "status"])

        # Mise à jour des totaux du bénéficiaire
        for beneficiary in beneficiaries:
            Membership.objects.filter(pk=beneficiary.membership_id).update(
                total_received=F("total_received") + beneficiary.amount,
            )
        if not beneficiaries and self.hand_amount:
            Membership.objects.filter(pk=legacy_beneficiary.pk).update(
                total_received=F("total_received") + self.hand_amount,
            )

        # Enregistrement dans le fond commun (pénalités)
        if locked.penalties_collected > 0:
            FundTransaction.objects.create(
                group=self.group,
                type="penalty_in",
                amount=locked.penalties_collected,
                description=f"Pénalités séance #{self.session_number}",
                created_by=user,
            )
        locked.status = self.status
        locked.hand_amount = self.hand_amount
        publish_statements(locked)
        from njangi.models.audit import AuditLog
        AuditLog.log(
            locked.group, "session_closed", f"Séance n° {locked.session_number} clôturée.",
            user=user, model_name="Session", object_id=locked.pk,
        )

    @property
    def attendance_rate(self):
        total = self.contributions.count()
        paid = self.contributions.filter(status="paid").count()
        return round(paid / total * 100) if total else 0

    @property
    def formatted_hand(self):
        return f"{int(self.hand_amount):,}".replace(",", " ") + " FCFA"

    @property
    def estimated_total(self):
        from django.db.models import Sum
        return self.contributions.aggregate(total=Sum("amount_due"))["total"] or (self.group.contribution_amount * self.group.member_count)

    @property
    def total_contributions_paid(self):
        return sum(c.amount_paid for c in self.contributions.filter(status="paid"))

    @property
    def total_repayments(self):
        from django.db.models import Sum
        return self.repayments_made.aggregate(total=Sum("amount_paid"))["total"] or 0

    @property
    def main_raised_members(self):
        return self.contributions.filter(status="paid").select_related("membership__user").order_by("membership__hand_order")

    @property
    def cash_returned(self):
        hand = self.hand_amount if self.status == 'completed' else 0
        return self.total_contributions_paid + self.total_repayments - hand

    @property
    def total_deposits(self):
        return sum(d.amount for d in self.deposits.filter(status="active"))

    @property
    def total_loan_resources(self):
        return self.total_deposits + self.total_repayments

    @property
    def repayments_made(self):
        from njangi.models.loan import LoanRepayment
        from django.db.models import Q
        query = Q(session=self)
        # Legacy repayments without a session are included only on an unambiguous date.
        if not self.group.sessions.filter(date=self.date).exclude(pk=self.pk).exists():
            query |= Q(session__isnull=True, paid_at__date=self.date)
        return LoanRepayment.objects.filter(
            query, loan__membership__group=self.group,
        ).select_related("loan__membership__user")

    @property
    def repayment_members_list(self):
        return [name.strip() for name in self.repayment_members_manual.split(",") if name.strip()]

    @property
    def repayment_members_display(self):
        return ", ".join(self.repayment_members_list)

    @property
    def repayment_members(self):
        """Retourne les memberships correspondant aux noms saisis manuellement."""
        names = self.repayment_members_list
        if not names:
            return []
        members = list(self.group.memberships.filter(is_active=True).select_related("user"))
        lookup = {
            (m.user.get_full_name() or m.user.username): m
            for m in members
        }
        lookup.update({m.user.username: m for m in members})
        return [lookup.get(name) for name in names if lookup.get(name)]


class Contribution(models.Model):
    """Cotisation d'un membre à une séance."""

    STATUS_CHOICES = [
        ("pending", "En attente"),
        ("paid",    "Payée"),
        ("late",    "En retard"),
        ("partial", "Partielle"),
        ("excused", "Excusée"),
    ]
    PAYMENT_METHOD_CHOICES = [
        ("mtn_momo",    "MTN Mobile Money"),
        ("orange_money","Orange Money"),
        ("cash",        "Espèces"),
        ("transfer",    "Virement"),
    ]

    membership = models.ForeignKey("njangi.Membership", on_delete=models.CASCADE, related_name="contributions")
    session    = models.ForeignKey(Session, on_delete=models.CASCADE, related_name="contributions")

    amount_due  = models.DecimalField(max_digits=12, decimal_places=0, verbose_name="Montant dû (FCFA)")
    amount_paid = models.DecimalField(max_digits=12, decimal_places=0, default=0, verbose_name="Montant payé (FCFA)")

    paid_at           = models.DateTimeField(null=True, blank=True)
    payment_method    = models.CharField(max_length=20, choices=PAYMENT_METHOD_CHOICES, blank=True)
    transaction_ref   = models.CharField(max_length=100, blank=True, verbose_name="Référence transaction")

    is_late       = models.BooleanField(default=False)
    days_late     = models.PositiveSmallIntegerField(default=0)
    penalty_amount = models.DecimalField(max_digits=10, decimal_places=0, default=0, verbose_name="Pénalité (FCFA)")
    penalty_paid  = models.BooleanField(default=False)

    PRESENCE_CHOICES = [
        ("present", "Présent"),
        ("absent",  "Absent"),
        ("excused", "Absence Signalée"),
    ]
    presence = models.CharField(
        max_length=10,
        choices=PRESENCE_CHOICES,
        default="present",
        verbose_name="Présence"
    )

    status     = models.CharField(max_length=10, choices=STATUS_CHOICES, default="pending")
    created_at = models.DateTimeField(auto_now_add=True)
    recorded_by = models.ForeignKey(
        "accounts.CustomUser", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="njangi_contributions_recorded"
    )

    class Meta:
        verbose_name = "Cotisation"
        verbose_name_plural = "Cotisations"
        unique_together = ("membership", "session")
        ordering = ["-session__date"]

    def __str__(self):
        return f"{self.membership.user} — {self.session} ({self.get_status_display()})"

    def mark_paid(self, amount, method, ref="", user=None):
        from django.utils import timezone
        self.amount_paid = amount
        self.payment_method = method
        self.transaction_ref = ref
        self.paid_at = timezone.now()
        self.status = "paid" if amount >= self.amount_due else "partial"
        self.recorded_by = user
        self.save()

        # Mettre à jour les totaux du membre
        self.membership.total_contributed += amount
        self.membership.save(update_fields=["total_contributed"])

    def toggle_paid(self, user=None):
        from django.utils import timezone
        if self.status == "paid":
            # Repasser en attente
            amount_to_subtract = self.amount_paid
            self.amount_paid = 0
            self.payment_method = ""
            self.transaction_ref = ""
            self.paid_at = None
            self.status = "pending"
            self.recorded_by = None
            self.save()
            
            # Mettre a jour les totaux du membre
            self.membership.total_contributed = max(0, self.membership.total_contributed - amount_to_subtract)
            self.membership.save(update_fields=["total_contributed"])
        else:
            # Marquer comme payee
            amount_to_add = self.amount_due
            self.amount_paid = amount_to_add
            self.payment_method = "cash"
            self.transaction_ref = "Valide par le bureau"
            self.paid_at = timezone.now()
            self.status = "paid"
            self.recorded_by = user
            self.save()
            
            # Mettre a jour les totaux du membre
            self.membership.total_contributed += amount_to_add
            self.membership.save(update_fields=["total_contributed"])

    @property
    def balance_due(self):
        return self.amount_due - self.amount_paid

    @property
    def formatted_amount_due(self):
        return f"{int(self.amount_due):,}".replace(",", " ") + " FCFA"


class SessionBeneficiary(models.Model):
    """Enregistre un bénéficiaire et le montant de la main versée lors d'une séance."""
    session    = models.ForeignKey(Session, on_delete=models.CASCADE, related_name="session_beneficiaries")
    membership = models.ForeignKey("njangi.Membership", on_delete=models.CASCADE, related_name="beneficiary_shares")
    amount     = models.DecimalField(max_digits=14, decimal_places=0, verbose_name="Montant de la main (FCFA)")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = "Bénéficiaire de séance"
        verbose_name_plural = "Bénéficiaires de séances"
        unique_together = ("session", "membership")

    def __str__(self):
        return f"{self.membership.user.username} - {self.amount} FCFA"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        self.session.hand_amount = sum(b.amount for b in self.session.session_beneficiaries.all())
        self.session.save(update_fields=["hand_amount"])

    def delete(self, *args, **kwargs):
        session = self.session
        super().delete(*args, **kwargs)
        session.hand_amount = sum(b.amount for b in session.session_beneficiaries.all())
        session.save(update_fields=["hand_amount"])
