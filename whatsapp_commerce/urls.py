from django.urls import path

from . import views
from . import catalog_forwarding_views
from . import business_campaigns
from . import offer_views
from . import follow_up_views
from . import workflow_views
from . import agent_center, training, workspace
from . import order_views
from . import quote_views
from . import managed_campaigns
from . import campaign_trials
from . import campaign_demo
from . import inbox_media
from . import inbox_calls

app_name = "whatsapp_commerce"

urlpatterns = [
    path("provider-referral/", views.provider_referral_click, name="provider_referral_click"),
    path("campaigns/", business_campaigns.campaigns_home, name="campaigns_home"),
    path("campaigns/demo/", campaign_demo.demo, name="campaign_demo"),
    path("campaigns/demo/etat/", campaign_demo.demo_status, name="campaign_demo_status"),
    path("campaigns/demo/qr.png", campaign_demo.demo_qr, name="campaign_demo_qr"),
    path("campaigns/<int:business_id>/", business_campaigns.business_campaigns, name="business_campaigns"),
    path("campaigns/<int:business_id>/essai/", campaign_trials.campaign_trial, name="campaign_trial"),
    path("campaigns/<int:business_id>/accompagnees/", managed_campaigns.managed_campaigns, name="managed_campaigns"),
    path(
        "campaigns/<int:business_id>/import/",
        business_campaigns.import_business_campaign_contacts,
        name="business_campaign_import",
    ),
    path(
        "campaigns/<int:business_id>/create/",
        business_campaigns.create_business_campaign,
        name="business_campaign_create",
    ),
    path(
        "campaigns/<int:business_id>/<int:campaign_id>/",
        business_campaigns.business_campaign_detail,
        name="business_campaign_detail",
    ),
    path(
        "campaigns/<int:business_id>/<int:campaign_id>/launch/",
        business_campaigns.launch_business_campaign,
        name="business_campaign_launch",
    ),
    path("tech-provider/", views.tech_provider_dashboard, name="tech_provider_dashboard"),
    path("tech-provider/<int:connection_id>/refresh/", views.tech_provider_refresh, name="tech_provider_refresh"),
    path("tech-provider/<int:connection_id>/resubscribe/", views.tech_provider_resubscribe, name="tech_provider_resubscribe"),
    path("tech-provider/<int:connection_id>/deregister/", views.tech_provider_deregister, name="tech_provider_deregister"),
    path("inbox/", views.business_whatsapp_inbox, name="inbox"),
    path("business/<int:business_id>/", views.business_whatsapp_dashboard, name="business_dashboard"),
    path("business/<int:business_id>/agents/pilotage/", workspace.center, name="workspace"),
    path("business/<int:business_id>/agents/entrainement/", training.center, name="training"),
    path("business/<int:business_id>/agents/", agent_center.agent_center, name="agent_center"),
    path("business/<int:business_id>/agents/appels/", agent_center.voice_pilot, name="voice_pilot"),
    path("business/<int:business_id>/agents/appels/<int:call_id>/valider/", agent_center.verify_voice_call, name="voice_pilot_verify"),
    path("business/<int:business_id>/agents/appels/publication/", agent_center.voice_pilot_consent, name="voice_pilot_consent"),
    path("business/<int:business_id>/agents/qualite/", agent_center.quality_checks, name="quality_checks"),
    path("business/<int:business_id>/agents/recapitulatif/", agent_center.send_pilot_digest, name="agent_digest"),
    path("business/<int:business_id>/catalogue/historique/", agent_center.catalog_history, name="catalog_history"),
    path("business/<int:business_id>/commandes/", order_views.order_operations, name="order_operations"),
    path("business/<int:business_id>/commandes/<int:draft_id>/", order_views.update_order_operations, name="order_operations_update"),
    path("recu/<str:token>/", order_views.payment_receipt, name="order_receipt"),
    path("business/<int:business_id>/devis/", quote_views.quotes, name="quotes"),
    path("business/<int:business_id>/devis/<int:quote_id>/", quote_views.update_quote, name="quote_update"),
    path("business/<int:business_id>/devis/<int:quote_id>/relance/", quote_views.quote_reminder, name="quote_reminder"),
    path("business/<int:business_id>/offres/", offer_views.offer_report, name="offer_report"),
    path("business/<int:business_id>/a-reprendre/", follow_up_views.follow_up_list, name="follow_up_list"),
    path("business/<int:business_id>/aujourdhui/", follow_up_views.today, name="today"),
    path("business/<int:business_id>/aujourdhui/appels/<int:call_id>/terminer/", follow_up_views.close_voice_follow_up, name="close_voice_follow_up"),
    path("business/<int:business_id>/a-reprendre/<slug:kind>/<int:case_id>/traiter/", follow_up_views.close_follow_up, name="follow_up_close"),
    path("business/<int:business_id>/automatisations/", workflow_views.business_workflows, name="business_workflows"),
    path("business/<int:business_id>/automatisations/<slug:subject>/<int:record_id>/terminer/", workflow_views.record_workflow_completion, name="workflow_complete"),
    path("offres/<slug:public_slug>/<int:item_id>/", offer_views.catalogue_offer, name="catalogue_offer"),
    path("offres/<slug:public_slug>/<int:item_id>/whatsapp/", offer_views.catalogue_offer_whatsapp, name="catalogue_offer_whatsapp"),
    path("business/<int:business_id>/imports/", catalog_forwarding_views.catalogue, name="catalog_forwarding"),
    path("business/<int:business_id>/imports/<int:submission_id>/", catalog_forwarding_views.review, name="catalog_forward_review"),
    path("business/<int:business_id>/imports/<int:submission_id>/image/", catalog_forwarding_views.image, name="catalog_forward_image"),
    path("business/<int:business_id>/imports/<int:submission_id>/rattacher/", catalog_forwarding_views.photo_attachment, name="catalog_forward_attach"),
    path("business/<int:business_id>/connect/", views.start_business_connection, name="business_connect"),
    path(
        "business/<int:business_id>/sync-existing/",
        views.sync_existing_waba_for_business,
        name="business_sync_existing_waba",
    ),
    path("business/<int:business_id>/complete/", views.complete_business_connection, name="business_connect_complete"),
    path("business/<int:business_id>/retry/", views.retry_business_connection, name="business_connect_retry"),
    path("business/<int:business_id>/catalog/sync/", views.sync_business_catalog, name="business_catalog_sync"),
    path("business/<int:business_id>/agent/configure/", views.configure_sales_agent, name="business_agent_configure"),
    path("business/<int:business_id>/draft-orders/<int:draft_id>/", views.update_whatsapp_draft_order, name="draft_order_update"),
    path("business/<int:business_id>/templates/", views.business_approved_templates, name="business_approved_templates"),
    path("business/<int:business_id>/contacts/<int:contact_id>/update/", views.update_business_contact, name="business_contact_update"),
    path("business/<int:business_id>/contacts/<int:contact_id>/consent/", views.update_business_contact_consent, name="business_contact_consent"),
    path("business/<int:business_id>/contacts/<int:contact_id>/schedule/", views.schedule_business_template_follow_up, name="business_contact_schedule"),
    path("business/<int:business_id>/contacts/<int:contact_id>/scheduled/<int:scheduled_id>/cancel/", views.cancel_business_template_follow_up, name="business_contact_schedule_cancel"),
    path("business/<int:business_id>/contacts/<int:contact_id>/reply/", views.reply_to_business_contact, name="business_contact_reply"),
    path("business/<int:business_id>/messages/<int:message_id>/fichier/", inbox_media.attachment, name="business_message_attachment"),
    path("business/<int:business_id>/contacts/<int:contact_id>/appeler/", inbox_calls.contact_call, name="business_contact_call"),
    path("click/<int:product_id>/", views.whatsapp_order_click, name="whatsapp_order_click"),
    path("view/<int:product_id>/", views.product_view_ping, name="product_view_ping"),
]
