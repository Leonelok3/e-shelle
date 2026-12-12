import uuid

from django.db import models
from django.db.models import F, Q

class HospitalityProfile(models.Model):
    class Kind(models.TextChoices):
        HOTEL = "hotel", "Hôtel"
        FURNISHED = "furnished", "Appartement meublé ou résidence"

    business = models.OneToOneField("business.BusinessProfile", on_delete=models.CASCADE, related_name="hospitality")
    kind = models.CharField(max_length=12, choices=Kind.choices)
    enabled = models.BooleanField(default=False)


class StayUnit(models.Model):
    profile = models.ForeignKey(HospitalityProfile, on_delete=models.CASCADE, related_name="units")
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True, max_length=1500)
    photo = models.ImageField(upload_to="business/stays/", blank=True)
    nightly_rate = models.PositiveIntegerField(help_text="Prix indicatif par nuit en FCFA")
    capacity = models.PositiveSmallIntegerField()
    active = models.BooleanField(default=True)
    calendar_key = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)

    class Meta:
        ordering = ["name", "pk"]
        constraints = [models.CheckConstraint(condition=Q(capacity__gt=0), name="stay_unit_capacity_positive")]

    def __str__(self):
        return self.name


class StayRequest(models.Model):
    class Status(models.TextChoices):
        NEW = "new", "À traiter"
        OFFER = "offer", "Offre envoyée"
        CONFIRMED = "confirmed", "Confirmée"
        DECLINED = "declined", "Refusée"

    profile = models.ForeignKey(HospitalityProfile, on_delete=models.CASCADE, related_name="requests")
    unit = models.ForeignKey(StayUnit, on_delete=models.RESTRICT, related_name="requests")
    reference = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    arrival = models.DateField()
    departure = models.DateField()
    guests = models.PositiveSmallIntegerField()
    guest_name = models.CharField(max_length=120)
    guest_phone = models.CharField(max_length=16)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.NEW)
    quoted_total = models.PositiveIntegerField(default=0)
    deposit_amount = models.PositiveIntegerField(default=0)
    first_response_at = models.DateTimeField(null=True, blank=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        indexes = [models.Index(fields=["unit", "status", "arrival", "departure"], name="stay_availability_idx")]
        constraints = [
            models.CheckConstraint(condition=Q(departure__gt=F("arrival")), name="stay_departure_after_arrival"),
            models.CheckConstraint(condition=Q(guests__gt=0), name="stay_guests_positive"),
            models.CheckConstraint(condition=Q(quoted_total__gte=F("deposit_amount")), name="stay_deposit_within_total"),
        ]

    @property
    def nights(self):
        return (self.departure - self.arrival).days

    @property
    def short_reference(self):
        return self.reference.hex[:8].upper()


class StayCalendarBlock(models.Model):
    unit = models.ForeignKey(StayUnit, on_delete=models.CASCADE, related_name="calendar_blocks")
    arrival = models.DateField()
    departure = models.DateField()
    source = models.CharField(max_length=60, blank=True)

    class Meta:
        ordering = ["arrival", "pk"]
        indexes = [models.Index(fields=["unit", "arrival", "departure"], name="stay_blocks_dates_idx")]
        constraints = [models.CheckConstraint(condition=Q(departure__gt=F("arrival")), name="stay_block_valid_dates")]


class StayDeposit(models.Model):
    stay = models.ForeignKey(StayRequest, on_delete=models.PROTECT, related_name="payments")
    payment = models.OneToOneField("payments.Transaction", on_delete=models.PROTECT, related_name="stay_deposit")
    created_at = models.DateTimeField(auto_now_add=True)
