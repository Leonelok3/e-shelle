from urllib.parse import urlencode

from django import template
from django.urls import reverse

from whatsapp_agent.public_opt_in import SOURCES, WebsiteOptInForm, opt_in_number

register = template.Library()


@register.inclusion_tag("whatsapp_agent/opt_in_card.html")
def whatsapp_opt_in(source, popup=False):
    return {
        "form": WebsiteOptInForm(initial={"source": source}, auto_id=f"wa_opt_in_{source}_%s")
        if source in SOURCES and opt_in_number() else None,
        "opt_in_section_id": f"whatsapp-opt-in-{source}",
        "popup": popup,
    }


@register.inclusion_tag("whatsapp_agent/opt_in_cta.html")
def whatsapp_opt_in_cta(source, css_class="", inline=False):
    if source not in SOURCES or not opt_in_number():
        return {}
    if inline:
        destination = f"#whatsapp-opt-in-{source}"
    else:
        destination = f"{reverse('whatsapp_agent:wa_website_opt_in')}?{urlencode({'source': source})}"
    return {"destination": destination, "css_class": css_class, "source": source}
