from django import template

from business.models import HomeAdSlide


register = template.Library()


@register.simple_tag
def page_demo(page):
    return HomeAdSlide.featured_demo(page)
