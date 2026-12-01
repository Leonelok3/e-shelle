"""Relecture de séance et publication des relevés individuels."""

from collections import defaultdict
from hashlib import sha256
import json

from django.core import signing
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import AuditLog, Membership, Notification, SessionStatement, StatementReview
from .services import FundReconciliationService


REVIEW_SALT = "njangi.session-close"


def _line(kind, pk, label, amount, direction, detail=""):
    return {
        "key": f"{kind}-{pk}",
        "label": label,
        "amount": int(amount),
        "direction": direction,
        "detail": str(detail),
    }


def _source_rows(session):
    group = session.group
    contributions = list(session.contributions.filter(membership__group=group).order_by("pk"))
    shares = list(session.session_beneficiaries.filter(membership__group=group).order_by("pk"))
    recorded_hand = sum(share.amount for share in shares)
    if not shares and session.beneficiary_id and session.beneficiary.group_id == session.group_id:
        recorded_hand = (
            session.hand_amount if session.status == "completed"
            else sum(row.amount_paid for row in contributions if row.status == "paid")
        )

    rows = defaultdict(list)
    balances = {}
    for item in contributions:
        rows[item.membership_id].append(_line(
            "contribution", item.pk, "Cotisation enregistrée", item.amount_paid, "paid", item.get_status_display(),
        ))
        balances[item.membership_id] = max(0, int(item.balance_due)) if item.status != "excused" else 0
    for share in shares:
        rows[share.membership_id].append(_line("hand", share.pk, "Main de tontine", share.amount, "received"))
    if not shares and recorded_hand:
        rows[session.beneficiary_id].append(_line("hand", session.pk, "Main de tontine", recorded_hand, "received"))
    for item in session.repayments_made.order_by("pk"):
        rows[item.loan.membership_id].append(_line("repayment", item.pk, "Remboursement de prêt", item.amount_paid, "paid"))
    for item in session.deposits.filter(membership__group=group).order_by("pk"):
        rows[item.membership_id].append(_line("deposit", item.pk, "Dépôt au fonds commun", item.amount, "paid", item.get_status_display()))
    for item in session.base_fund_deposits.filter(membership__group=group).order_by("pk"):
        rows[item.membership_id].append(_line("base", item.pk, "Versement au fonds de caisse", item.amount, "paid"))
    for item in session.loans_granted.filter(membership__group=group, status__in=("active", "completed", "defaulted")).order_by("pk"):
        rows[item.membership_id].append(_line("loan", item.pk, "Prêt décaissé", item.amount_approved, "received"))

    return contributions, shares, recorded_hand, rows, balances


def closing_preview(session):
    contributions, shares, recorded_hand, rows, balances = _source_rows(session)
    members = list(Membership.objects.filter(group=session.group).filter(
        Q(is_active=True) | Q(pk__in=rows),
    ).select_related("user").order_by("pk"))
    reconciliation = FundReconciliationService.reconcile(session.group)
    due = [row for row in contributions if row.status in {"pending", "partial", "late"} and row.balance_due > 0]
    names = {member.pk: member.user.get_full_name() or member.user.get_username() for member in members}
    beneficiaries = [(names.get(share.membership_id, "Membre du groupe"), share.amount) for share in shares]
    if not beneficiaries and recorded_hand:
        beneficiaries = [(names.get(session.beneficiary_id, "Membre du groupe"), recorded_hand)]
    state = {
        "session": session.pk,
        "date": session.date.isoformat(),
        "cycle": session.cycle,
        "number": session.session_number,
        "members": list(names),
        "rows": dict(rows),
        "balances": balances,
        "contributions": [(row.pk, row.presence, row.payment_method, int(row.penalty_amount), int(row.amount_due)) for row in contributions],
        "notes": session.notes,
        "proposals": session.proposals,
        "cash": [int(session.cash_returned_manual), int(session.penalties_collected), int(recorded_hand)],
        "journal": reconciliation["tx_balance"],
        "issues": reconciliation["issues"],
    }
    digest = sha256(json.dumps(state, sort_keys=True, default=str).encode()).hexdigest()
    return {
        "digest": digest,
        "token": signing.dumps(digest, salt=REVIEW_SALT),
        "owed": [(names.get(row.membership_id, "Membre du groupe"), row.balance_due, row.get_status_display()) for row in due],
        "missing": [names[member.pk] for member in members if member.is_active and member.pk not in balances],
        "beneficiaries": beneficiaries,
        "total_contributed": sum(row.amount_paid for row in contributions),
        "statement_count": len(members),
        "issues": reconciliation["issues"],
        "journal_balance": reconciliation["tx_balance"],
    }


def review_matches(token, preview):
    try:
        return signing.loads(token, salt=REVIEW_SALT, max_age=1800) == preview["digest"]
    except signing.BadSignature:
        return False


def publish_statements(session):
    _, _, _, rows, balances = _source_rows(session)
    members = Membership.objects.filter(group=session.group).filter(Q(is_active=True) | Q(pk__in=rows))
    for member_id in members.values_list("pk", flat=True):
        _, created = SessionStatement.objects.get_or_create(
            session=session, membership_id=member_id,
            defaults={"rows": rows[member_id], "contributed_balance": balances.get(member_id)},
        )
        if created:
            Notification.objects.create(
                membership_id=member_id, reference_session=session, type="session_statement",
                title="Votre relevé de séance est disponible",
                body=f"{session.group.name} · Séance n° {session.session_number} du {session.date:%d/%m/%Y}.",
            )


@transaction.atomic
def answer_review(review, user, response):
    review = StatementReview.objects.select_for_update().select_related("statement__session", "statement__membership").get(pk=review.pk)
    if review.answered_at is not None:
        return False
    review.response = response
    review.answered_by = user
    review.answered_at = timezone.now()
    review.save(update_fields=["response", "answered_by", "answered_at"])
    Notification.objects.create(
        membership=review.statement.membership, reference_session=review.statement.session,
        type="statement_review", title="Réponse à votre demande de vérification",
        body="Le bureau a répondu. Retrouvez sa réponse dans votre relevé de séance.",
    )
    AuditLog.log(
        review.statement.session.group, "other", "Réponse à une demande de vérification de relevé.",
        user=user, model_name="StatementReview", object_id=review.pk,
    )
    return True
