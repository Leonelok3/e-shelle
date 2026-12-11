from django.urls import path

from . import views
from .public_opt_in import website_opt_in

app_name = "whatsapp_agent"

urlpatterns = [
    path("inscription/", website_opt_in, name="wa_website_opt_in"),
    path("r/<str:short_code>/", views.campaign_redirect, name="campaign_redirect"),
    path("api/templates-meta/", views.api_templates_meta, name="wa_api_templates_meta"),
    path("campagnes/<int:pk>/modele/", views.selectionner_modele, name="wa_modele"),
    path("campagnes/", views.dashboard_campagnes, name="wa_dashboard"),
    path("api/campagnes/audience/", views.api_business_campaign_audience, name="wa_business_campaign_audience"),
    path("api/campagnes/contacts/", views.api_official_campaign_contacts, name="wa_api_official_campaign_contacts"),
    path("inbox/", views.inbox_whatsapp, name="wa_inbox"),
    path("contacts/", views.contacts_whatsapp, name="wa_contacts"),
    path("contacts/campagne/", views.creer_campagne_contacts, name="wa_contacts_campagne"),
    path("contacts/importer/", views.importer_contacts, name="wa_import_contacts"),
    path("campagnes/creer/", views.creer_campagne, name="wa_creer"),
    path("campagnes/<int:pk>/", views.detail_campagne, name="wa_detail"),
    path("campagnes/<int:pk>/lancer/", views.lancer_campagne, name="wa_lancer"),
    path("campagnes/<int:pk>/test/", views.envoyer_test_campagne, name="wa_test"),
    path("campagnes/<int:pk>/dupliquer/", views.dupliquer_campagne, name="wa_dupliquer"),
    path("campagnes/<int:pk>/relancer/", views.relancer_non_repondants, name="wa_relancer"),
    path("campagnes/<int:pk>/export/", views.export_csv, name="wa_export"),
    path("api/conversations/", views.api_conversations_list, name="wa_api_conversations"),
    path("api/conversations/<int:pk>/", views.api_conversation_detail, name="wa_api_conv_detail"),
    path("api/conversations/<int:pk>/calls/", views.api_conversation_calls, name="wa_api_calls"),
    path("api/calls/pending/", views.api_pending_calls, name="wa_api_pending_calls"),
    path("api/conversations/<int:pk>/call-permission/", views.api_request_call_permission, name="wa_api_call_permission"),
    path("api/conversations/<int:pk>/call/", views.api_start_call, name="wa_api_start_call"),
    path("api/calls/<int:pk>/action/", views.api_call_action, name="wa_api_call_action"),
    path("api/conversations/<int:pk>/repondre/", views.api_envoyer_reponse, name="wa_api_repondre"),
    path("api/conversations/<int:pk>/ia-reponse/", views.api_generer_reponse_ia, name="wa_api_ia_reponse"),
    path("api/conversations/<int:pk>/statut/", views.api_update_conversation_statut, name="wa_api_conv_statut"),
    path("api/generer-variations/", views.api_generer_variations, name="wa_api_generer_variations"),
    path("api/simuler-reponse/", views.api_simuler_message_entrant, name="wa_api_simuler"),
    path("api/generer-message/", views.api_generer_message, name="wa_api_generer"),
    path("api/apercu-contacts/", views.api_apercu_contacts, name="wa_api_apercu"),
    path("api/import-contact/", views.api_import_contact, name="wa_api_import_contact"),
    path("media/<int:pk>/", views.serve_whatsapp_media, name="wa_media"),
    path("webhook/", views.webhook_meta, name="wa_webhook"),
]
