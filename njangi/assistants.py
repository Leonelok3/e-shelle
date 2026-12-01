"""Assistants Njangi fondés sur les données enregistrées dans le groupe."""

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Callable
import re
import unicodedata

from django.db import models, transaction
from django.urls import reverse

from .models import Contribution, Loan, Membership, Notification, Session
from .models.session import SessionBeneficiary
from .services import FundReconciliationService


REMINDER_TYPE = "assistant_contribution"


def money(amount):
    return f"{amount:,.0f}".replace(",", "\u202f") + " F CFA"


def date_label(value):
    return value.strftime("%d/%m/%Y") if value else "Date à confirmer"


def bureau_link(group, route, label, **kwargs):
    return label, reverse(f"njangi:{route}", kwargs={"slug": group.slug, **kwargs})


def member_link(route, label):
    return label, reverse(f"njangi:{route}")


def draft_text(*lines):
    return "\n".join(str(line) for line in lines if line)


@dataclass(frozen=True)
class AssistantContext:
    membership: Membership
    session: Session | None
    today: date

    @property
    def group(self):
        return self.membership.group

    @property
    def is_bureau(self):
        return self.membership.is_bureau

    def contributions(self):
        records = Contribution.objects.filter(
            membership__group=self.group,
            session__group=self.group,
        ).exclude(session__status="cancelled")
        return records if self.is_bureau else records.filter(membership=self.membership)

    def loans(self):
        records = Loan.objects.filter(membership__group=self.group)
        return records if self.is_bureau else records.filter(membership=self.membership)


def session_overview(ctx):
    if not ctx.session:
        links = [bureau_link(ctx.group, "session_create", "Planifier une séance")] if ctx.is_bureau else []
        return {"message": "Aucune séance à afficher.", "links": links}
    session = ctx.session
    facts = [("Date", date_label(session.date)), ("Statut", session.get_status_display()), ("Cycle", session.cycle)]
    if not ctx.is_bureau:
        own = ctx.contributions().filter(session=session).first()
        facts.append(("Ma cotisation", own.get_status_display() if own else "À consulter auprès du bureau"))
        return {"facts": facts, "links": [member_link("member_contributions", "Voir mes cotisations")]}

    roster = ctx.group.memberships.filter(is_active=True).count()
    rows = ctx.contributions().filter(session=session, membership__is_active=True).count()
    facts.extend([("Membres actifs", roster), ("Fiches de cotisation prêtes", rows)])
    return {
        "facts": facts,
        "message": "Vérifiez les cotisations des membres et les bénéficiaires dans la fiche de séance.",
        "links": [bureau_link(ctx.group, "session_detail", "Ouvrir la séance", pk=session.pk)],
    }


def pending_contributions(rows):
    return rows.filter(status__in=("pending", "late", "partial"), amount_due__gt=models.F("amount_paid"))


def contributions_overview(ctx):
    rows = pending_contributions(ctx.contributions())
    current = rows.filter(session__date__lte=ctx.today)
    balance = current.aggregate(amount=models.Sum(models.F("amount_due") - models.F("amount_paid")))["amount"]
    facts = [
        ("Cotisations à vérifier jusqu’à aujourd’hui", current.count()),
        ("Reste enregistré sur ces cotisations", money(balance or 0)),
        ("Cotisations sur des séances à venir", rows.filter(session__date__gt=ctx.today).count()),
    ]
    source = bureau_link(ctx.group, "bureau_sessions", "Voir les fiches de séance") if ctx.is_bureau else member_link("member_contributions", "Voir mes cotisations")
    rows_to_check = current.select_related("session", "membership__user").order_by("session__date", "pk")[:8]
    items = []
    for record in rows_to_check:
        label = f"Séance du {date_label(record.session.date)}"
        if ctx.is_bureau:
            user = record.membership.user
            label = f"{user.get_full_name() or user.get_username()} · {label}"
        items.append((label, money(record.balance_due)))
    return {"facts": facts, "items": items, "links": [source]}


def deadlines(ctx):
    loans = ctx.loans()
    outstanding = loans.filter(status__in=("active", "defaulted"), total_due__gt=models.F("total_repaid"))
    late = outstanding.filter(due_date__lt=ctx.today)
    upcoming = outstanding.filter(due_date__range=(ctx.today, ctx.today + timedelta(days=7)))
    facts = [
        ("Échéances dépassées avec un solde dû", late.count()),
        ("À échéance dans les 7 prochains jours", upcoming.count()),
        ("Échéances à renseigner", outstanding.filter(due_date__isnull=True).count()),
    ]
    if ctx.is_bureau:
        facts.append(("Demandes de prêt à examiner", loans.filter(status="pending").count()))
        source = bureau_link(ctx.group, "bureau_loans", "Consulter les prêts du groupe")
    else:
        source = member_link("member_loans", "Voir mes prêts")
    items = []
    due_soon = outstanding.filter(due_date__lte=ctx.today + timedelta(days=7))
    for loan in due_soon.select_related("membership__user").order_by("due_date", "pk")[:8]:
        label = f"Échéance du {date_label(loan.due_date)}"
        if ctx.is_bureau:
            user = loan.membership.user
            label = f"{user.get_full_name() or user.get_username()} · {label}"
        items.append((label, money(loan.balance_remaining)))
    return {"facts": facts, "items": items, "links": [source]}


def rotation(ctx):
    if not ctx.is_bureau:
        return {
            "facts": [
                ("Ma position enregistrée", ctx.membership.hand_order or "À confirmer auprès du bureau"),
                ("Total de mes mains reçues", money(ctx.membership.total_received)),
            ],
            "links": [member_link("member_dashboard", "Retour à mon espace")],
        }
    if not ctx.session:
        return {"message": "Sélectionnez une séance pour consulter son tour de caisse."}
    session = ctx.session
    assigned = list(SessionBeneficiary.objects.filter(
        session=session, membership__group=ctx.group,
    ).select_related("membership__user"))
    names = [share.membership.user.get_full_name() or share.membership.user.get_username() for share in assigned]
    if not names and session.beneficiary and session.beneficiary.group_id == ctx.group.pk:
        user = session.beneficiary.user
        names = [user.get_full_name() or user.get_username()]
    return {
        "facts": [("Bénéficiaires enregistrés", ", ".join(names) or "Aucun bénéficiaire enregistré"), ("Main enregistrée", money(session.hand_amount))],
        "links": [bureau_link(ctx.group, "session_detail", "Vérifier les bénéficiaires", pk=session.pk)],
    }


def treasury(ctx):
    report = FundReconciliationService.reconcile(ctx.group)
    facts = [("Solde du journal", money(report["tx_balance"])), ("Opérations enregistrées", report["tx_count"])]
    facts.extend((item["label"], money(item["amount"])) for item in report["issues"])
    return {
        "facts": facts,
        "message": "Vérifiez les écarts dans le rapprochement." if report["issues"] else "Le rapport de rapprochement ne signale aucun écart.",
        "links": [bureau_link(ctx.group, "fund_reconciliation", "Ouvrir le rapprochement")],
    }


def wallet(ctx):
    membership = ctx.membership
    return {
        "facts": [
            ("Mes dépôts actifs", money(membership.active_deposit_balance)),
            ("Mon fonds de caisse", money(membership.base_fund_balance)),
            ("Manque à combler sur le fonds de caisse", money(membership.base_fund_deficit)),
        ],
        "links": [member_link("member_wallet", "Ouvrir mon portefeuille")],
    }


def minutes(ctx):
    if not ctx.session:
        return {"message": "Planifiez une séance pour préparer son ordre du jour."}
    session = ctx.session
    header = f"{ctx.group.name} · Séance n° {session.session_number} · {date_label(session.date)}"
    if session.status == "completed":
        presence = ctx.contributions().filter(session=session)
        draft = draft_text(
            header,
            "Brouillon de compte rendu",
            f"Présences enregistrées : {presence.filter(presence='present').count()} présent(s), "
            f"{presence.filter(presence='absent').count()} absent(s), {presence.filter(presence='excused').count()} absence(s) signalée(s).",
            f"Total clôturé : {money(session.total_collected)}.",
            f"Main enregistrée : {money(session.hand_amount)}.",
            f"Propositions : {session.proposals.strip()}" if session.proposals.strip() else "",
            f"Notes enregistrées : {session.notes.strip()}" if session.notes.strip() else "",
        )
    else:
        draft = draft_text(
            header,
            "Brouillon d’ordre du jour",
            "1. Confirmer les présences et les cotisations.",
            "2. Vérifier les bénéficiaires et les mouvements de caisse enregistrés.",
            "3. Examiner les échéances et les propositions des membres.",
            f"Propositions déjà saisies : {session.proposals.strip()}" if session.proposals.strip() else "",
        )
    return {"draft": draft, "links": [bureau_link(ctx.group, "session_detail", "Vérifier la fiche de séance", pk=session.pk)]}


def reminder_rows(session):
    sent = Notification.objects.filter(
        membership_id=models.OuterRef("membership_id"),
        reference_session=session, type=REMINDER_TYPE,
    )
    return pending_contributions(
        Contribution.objects.filter(session=session, membership__group_id=session.group_id, membership__is_active=True)
    ).filter(~models.Exists(sent)).order_by("pk")


def reminders(ctx):
    if not ctx.session:
        return {"message": "Sélectionnez une séance pour préparer les rappels de cotisation."}
    session = ctx.session
    count = reminder_rows(session).count()
    return {
        "facts": [("Membres pouvant recevoir un rappel", count)],
        "recipient_count": count,
        "draft": reminder_message(session),
        "meeting_draft": (
            f"{ctx.group.name} · Rendez-vous pour la séance n° {session.session_number} du {date_label(session.date)}. "
            "Merci de vérifier l’heure et le lieu auprès du bureau."
        ) if session.status == "planned" else "",
        "reminder_session": session,
    }


def reminder_message(session):
    return (
        f"{session.group.name} · Séance n° {session.session_number} du {date_label(session.date)}. "
        "Votre cotisation présente un solde à vérifier. Consultez le montant enregistré dans Mon espace Njangi."
    )


@transaction.atomic
def send_contribution_reminders(group, session_id):
    session = Session.objects.select_for_update().select_related("group").filter(
        pk=session_id, group=group,
    ).exclude(status="cancelled").first()
    if not session:
        return None
    recipients = list(reminder_rows(session).select_for_update(of=("self",)).values_list("membership_id", flat=True))
    Notification.objects.bulk_create([
        Notification(
            membership_id=member_id, reference_session=session, type=REMINDER_TYPE,
            title="Rappel de cotisation", body=reminder_message(session),
        )
        for member_id in recipients
    ], ignore_conflicts=True)
    return len(recipients)


@dataclass(frozen=True)
class Assistant:
    key: str
    title: str
    purpose: str
    keywords: tuple[str, ...]
    handler: Callable[[AssistantContext], dict]
    bureau_only: bool = False


ASSISTANTS = (
    Assistant("seance", "Séances", "Retrouvez la date, la situation et les préparatifs.", ("seance", "seances", "reunion", "reunions"), session_overview),
    Assistant("cotisations", "Cotisations", "Consultez les montants enregistrés et les soldes.", ("cotisation", "cotisations", "cotise", "payer", "paye", "impaye"), contributions_overview),
    Assistant("echeances", "Échéances", "Retrouvez les prêts et les dates de remboursement à suivre.", ("pret", "prets", "echeance", "echeances", "remboursement", "retard"), deadlines),
    Assistant("tour", "Tour de caisse", "Vérifiez les positions et les mains enregistrées.", ("tour de caisse", "tour", "rotation", "main", "mains", "beneficiaire"), rotation),
    Assistant("portefeuille", "Mon portefeuille", "Retrouvez vos dépôts et votre fonds de caisse.", ("portefeuille", "mon solde", "mes depots", "depot"), wallet),
    Assistant("tresorerie", "Trésorerie", "Consultez le solde du journal et les écarts de rapprochement.", ("caisse", "tresorerie", "ecart", "depots", "solde"), treasury, True),
    Assistant("compte-rendu", "Secrétariat", "Préparez l’ordre du jour ou le compte rendu d’une séance.", ("compte rendu", "ordre du jour", "notes", "pv", "propositions"), minutes, True),
    Assistant("rappels", "Rappels", "Préparez et publiez les rappels dans l’espace des membres.", ("relance", "relancer", "rappel", "rappels", "notifier"), reminders, True),
)


def available_assistants(membership):
    return [assistant for assistant in ASSISTANTS if membership.is_bureau or not assistant.bureau_only]


def match_assistant(question, assistants):
    normalized = unicodedata.normalize("NFKD", question.casefold())
    normalized = "".join(char for char in normalized if not unicodedata.combining(char))
    words = set(re.findall(r"\b\w+\b", normalized))
    phrases = f" {' '.join(re.findall(r'\w+', normalized))} "

    def score(assistant):
        return sum(3 if " " in keyword else 1 for keyword in assistant.keywords if (
            f" {keyword} " in phrases if " " in keyword else keyword in words
        ))

    # Les demandes de rappel et de compte rendu priment sur les mots usuels du thème.
    ranked = [(score(assistant), assistant) for assistant in reversed(assistants)]
    best, assistant = max(ranked, key=lambda result: result[0])
    return assistant if best else None
