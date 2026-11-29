from django.urls import path

from . import editorial, opportunity_views, planner, reporting, weekly

app_name = "social_studio"

urlpatterns = [
    path("", planner.index, name="index"),
    path("resultats/", reporting.results, name="results"),
    path("opportunites/", opportunity_views.index, name="opportunities"),
    path("opportunites/preparer/", opportunity_views.prepare, name="prepare_opportunity"),
    path("briefs/", editorial.briefs, name="briefs"),
    path("briefs/nouveau/", editorial.new_brief, name="new_brief"),
    path("briefs/<int:pk>/", editorial.brief_detail, name="brief"),
    path("briefs/<int:pk>/canaux/", editorial.add_channels, name="add_channels"),
    path("briefs/<int:pk>/semaine/", weekly.week, name="week"),
    path("contenus/<int:pk>/", editorial.edit_post, name="post"),
    path("contenus/<int:pk>/publication/", editorial.confirm_publication, name="publish"),
    path("contenus/<int:pk>/facebook/", editorial.send_to_facebook, name="facebook"),
    path("contenus/<int:pk>/variante/", editorial.duplicate_version, name="duplicate"),
    path("contenus/<int:pk>/rouvrir/", editorial.reopen_facebook, name="reopen"),
]
