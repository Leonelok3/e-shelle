from django.contrib import admin
from django.template.response import TemplateResponse
from django.views.decorators.http import require_safe


@require_safe
def admin_guide(request):
    request.current_app = admin.site.name
    context = {**admin.site.each_context(request), "title": "Guide administrateur"}
    return TemplateResponse(request, "admin/eshelle_guide.html", context)
