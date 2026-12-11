from django.utils.translation import gettext as _

from adgen.models import AdContent

from .models import Channel


# Adaptation de départ. Les informations viennent du brief ou d’une campagne détenue par le compte.
CHANNEL_GUIDES = {
    Channel.FACEBOOK: "Présentez l’offre, puis expliquez comment en profiter.",
    Channel.INSTAGRAM: "Associez une photo ou une vidéo et ouvrez avec une phrase courte.",
    Channel.TIKTOK: "Ouvrez avec une accroche et montrez le produit ou la prestation en action.",
    Channel.LINKEDIN: "Donnez un contexte professionnel et un exemple concret.",
    Channel.YOUTUBE: "Présentez ce que la vidéo montre et ajoutez un lien utile.",
    Channel.WHATSAPP: "Gardez un message court. Utilisez le parcours de campagne pour vos contacts consentants.",
    Channel.NEWSLETTER: "Ajoutez un objet clair et une action à la fin du message.",
    Channel.X: "Gardez une idée principale par publication.",
}

ADGEN_FIELDS = {
    Channel.FACEBOOK: "facebook_post",
    Channel.INSTAGRAM: "instagram_post",
    Channel.TIKTOK: "tiktok_script",
    Channel.WHATSAPP: "whatsapp_message",
}


def make_draft(brief, channel, offer=None):
    action = brief.call_to_action
    message = brief.message
    campaign = brief.adgen_campaign
    generated = ""
    if not offer and campaign and campaign.user_id == brief.owner_id:
        try:
            content = campaign.content
        except AdContent.DoesNotExist:
            pass
        else:
            field = ADGEN_FIELDS.get(channel)
            generated = getattr(content, field) if field else ""

    if generated.strip():
        return generated.strip()
    if offer:
        facts = f"{offer.title} · {offer.price}"
        message = "\n".join(filter(None, (facts, message)))
    if channel == Channel.NEWSLETTER:
        return "\n\n".join(filter(None, [_("Objet : %(title)s") % {"title": brief.title}, message, action]))
    if channel == Channel.TIKTOK:
        details = [_("Accroche : %(title)s") % {"title": brief.title}]
        if message:
            details.append(_("À montrer : %(message)s") % {"message": message})
        if action:
            details.append(_("Action finale : %(action)s") % {"action": action})
        return "\n\n".join(details)
    return "\n\n".join(filter(None, [brief.title, message, action]))
