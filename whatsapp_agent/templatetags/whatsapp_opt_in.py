from django import template

from whatsapp_agent.public_opt_in import WebsiteOptInForm, opt_in_number

register = template.Library()


@register.inclusion_tag("whatsapp_agent/opt_in_card.html")
def whatsapp_opt_in(source):
    return {
        "form": WebsiteOptInForm(initial={"source": source}, auto_id=f"wa_opt_in_{source}_%s")
        if opt_in_number() else None,
    }
