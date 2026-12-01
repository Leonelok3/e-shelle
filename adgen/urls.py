"""
AdGen — URLs
"""
from django.urls import path
from . import views
from . import studio_views
from . import film_views
from audio_studio.views import DashboardView as AudioDashboardView

app_name = "adgen"

urlpatterns = [
    path("films/", film_views.FilmHomeView.as_view(), name="films"),
    path("films/clip/", film_views.FilmQuickView.as_view(), name="film_quick"),
    path("films/projets/<int:pk>/", film_views.FilmProjectView.as_view(), name="film_project"),
    path("films/avatars/<int:pk>/portrait/", film_views.FilmAvatarPortraitView.as_view(), name="film_avatar_portrait"),
    path("films/episodes/<int:pk>/", film_views.FilmEpisodeView.as_view(), name="film_episode"),
    path("films/episodes/<int:pk>/scenes/<int:scene_pk>/", film_views.FilmSceneView.as_view(), name="film_scene"),
    path("films/episodes/<int:pk>/plans/<int:shot_pk>/", film_views.FilmShotView.as_view(), name="film_shot"),
    path("films/episodes/<int:pk>/fichiers/<slug:asset>/", film_views.FilmDownloadView.as_view(), name="film_download"),
    path("films/episodes/<int:pk>/prises/<int:take_pk>/", film_views.FilmDownloadView.as_view(), {"asset": "take"}, name="film_take"),
    path("studio/audio/", AudioDashboardView.as_view(), name="studio_audio"),
    path("studio/abonnements/", studio_views.StudioPricingView.as_view(), name="studio_pricing"),
    path("<int:pk>/studio/media/", studio_views.StudioMediaView.as_view(), name="studio_media"),
    path("<int:pk>/studio/cinema/", studio_views.StudioCinemaView.as_view(), name="studio_cinema"),
    path("<int:pk>/studio/cinema/preview/", studio_views.StudioCinemaPreviewView.as_view(), name="studio_cinema_preview"),
    path("",                      views.DashboardView.as_view(),      name="dashboard"),
    path("create/",               views.CampaignCreateView.as_view(), name="create"),
    path("campaigns/",            views.CampaignListView.as_view(),   name="list"),
    path("<int:pk>/",             views.CampaignDetailView.as_view(), name="detail"),
    path("<int:pk>/generate/",    views.GenerateView.as_view(),       name="generate"),
    path("<int:pk>/export/",      views.ExportContentView.as_view(),  name="export"),
    path("<int:pk>/download-video/", views.DownloadVideoView.as_view(), name="download_video"),
    path("api/<int:pk>/generate/",views.GenerateAPIView.as_view(),    name="api_generate"),
    path("api/<int:pk>/generate-video/start/", studio_views.StudioRenderView.as_view(), name="api_generate_video_start"),
    path("api/<int:pk>/generate-video/sora/start/", studio_views.StudioSoraRetiredView.as_view(), name="api_generate_video_sora_start"),
    path("api/<int:pk>/generate-video/poll/",  views.PollAdVideoView.as_view(),  name="api_generate_video_poll"),
]
