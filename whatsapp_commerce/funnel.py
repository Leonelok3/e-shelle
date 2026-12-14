"""Qualification and response sequencing for the WhatsApp sales assistant."""

import re

from .brain import generate_sales_decision

_AMOUNT = r"\d[\d.,]*(?:[ \u00a0\u202f]\d{3})*(?:\s*(?:k|millions?))?"
_BUDGET = re.compile(rf"\b(?:budget(?: de)?|maximum|max)\s*[:=]?\s*({_AMOUNT})\b|\b({_AMOUNT})\s*(?:fcfa|xaf|francs?)\b", re.I)
_URGENCY = re.compile(r"\b(urgent|aujourd'hui|maintenant|cette semaine|demain|plus tard)\b", re.I)
_GREETING = re.compile(r"(?:bonjour|salut|bonsoir)[.!\s]*", re.I)


def _catalog_intro(connection):
	business = connection.business
	items = list(
		connection.agent_catalog_items.filter(
			business=business,
			is_active=True,
		).order_by("order", "-created_at")[:2]
	)
	if not items:
		items = list(business.catalog_items.filter(is_active=True).order_by("order", "-created_at")[:2])
	if not items:
		return ""
	lines = ["Voici deux options de notre catalogue E-Shelle :"]
	for item in items:
		price = item.price_label or "prix à confirmer"
		lines.append(f"• {item.title} — {price}")
	return "\n".join(lines)


def _update_qualification(contact, message):
	fields = contact.custom_fields if isinstance(contact.custom_fields, dict) else {}
	qualification = fields.get("qualification", {})
	if not isinstance(qualification, dict):
		qualification = {}
	need = qualification.get("need")
	if not isinstance(need, str) or not need.strip() or _GREETING.fullmatch(need):
		qualification["need"] = message[:500]
	budget_match = _BUDGET.search(message)
	if budget_match:
		qualification["budget"] = next(value for value in budget_match.groups() if value is not None).strip()
	urgency_match = _URGENCY.search(message)
	if urgency_match:
		qualification["urgency"] = urgency_match.group(1).lower()
	qualification.setdefault("city", "")
	fields["qualification"] = qualification
	contact.custom_fields = fields
	contact.save(update_fields=["custom_fields", "last_activity_at"])


def build_funnel_reply(connection, contact, inbound_message, *, offer_click=None):
	"""Keep the grounded response when the customer has already asked a question."""
	decision = generate_sales_decision(connection, contact, inbound_message.body, offer_click=offer_click)
	if decision.get("pending_action", {}).get("status") == "awaiting_confirmation" or (offer_click and decision.get("pending_action")):
		return decision
	body = inbound_message.body.strip()
	if body and not _GREETING.fullmatch(body):
		_update_qualification(contact, body)
		return decision
	if _GREETING.fullmatch(body) and not contact.messages.filter(direction="inbound", is_activation_test=False).exclude(pk=inbound_message.pk).exists():
		intro = _catalog_intro(connection)
		question = "Bonjour ! Qu’est-ce que vous recherchez ?"
		reply = "\n\n".join(part for part in (intro, question) if part)
		return {**decision, "reponse": reply, "action_next": "qualifier"}
	return decision
