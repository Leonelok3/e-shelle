from django import template

from business.demo_tracking import demo_button_label
from business.models import HomeAdSlide


register = template.Library()
register.simple_tag(demo_button_label)


@register.simple_tag
def page_demo(page):
    return HomeAdSlide.featured_demo(page)
