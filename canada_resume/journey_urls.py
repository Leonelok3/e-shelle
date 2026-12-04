from django.urls import path
from . import views_journey as views
from . import cad_pass, opportunities

app_name = 'canada_journey'
urlpatterns = [
    path('pass/', cad_pass.pricing, name='cad_pass'),
    path('pass/payer/', cad_pass.checkout, name='cad_pass_checkout'),
    path('pass/retour/', cad_pass.payment_return, name='cad_pass_return'),
    path('pass/stripe/webhook/', cad_pass.webhook, name='cad_pass_webhook'),
    path('parcours/', views.dashboard, name='dashboard'),
    path('bienvenue/', views.onboarding, name='onboarding'),
    path('bilan/', views.assessment, name='assessment'),
    path('bilan/appliquer/', views.apply_assessment, name='apply_assessment'),
    path('dossier/', views.dossier, name='dossier'),
    path('dossier/avancement/', views.checklist_update, name='checklist_update'),
    path('dossier/resultats-langue/', views.save_exam_results, name='save_exam_results'),
    path('mes-opportunites/', opportunities.tracking, name='opportunities'),
    path('mes-opportunites/enregistrer/<slug:kind>/<int:source_id>/', opportunities.save_opportunity, name='save_opportunity'),
    path('mes-opportunites/<int:pk>/', opportunities.update_opportunity, name='update_opportunity'),
    path('recu/<int:pk>/', views.payment_receipt, name='payment_receipt'),
    path('brouillon/<int:exercise_id>/', views.draft, name='draft'),
]
