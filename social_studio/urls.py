from django.urls import path

from . import creator_partner, creator_views, editorial, opportunity_views, planner, reporting, weekly

app_name = "social_studio"

urlpatterns = [
    path("diffusion/", editorial.distribution, name="distribution"),
    path("creator/", creator_views.home, name="creator_home"),
    path("creator/brand/", creator_views.brand, name="creator_brand"),
    path("creator/series/new/", creator_views.new_series, name="creator_new"),
    path("creator/series/<int:pk>/", creator_views.series_detail, name="creator_series"),
    path("creator/content/<int:pk>/", creator_views.edit_content, name="creator_content"),
    path("creator/content/<int:pk>/result/", creator_views.save_result, name="creator_result"),
    path("creator/content/<int:pk>/draft/", creator_views.social_draft, name="creator_draft"),
    path("creator/content/<int:pk>/export/", creator_views.export, name="creator_export"),
    path("creator/partner/", creator_partner.partner, name="creator_partner"),
    path("creator/ref/<str:ref_code>/", creator_partner.partner_ref, name="creator_ref"),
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
