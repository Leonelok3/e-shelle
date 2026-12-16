"""
Configuration Celery pour E-Shelle.
Lance les workers avec: celery -A edu_cm worker -l info
Lance le scheduler avec: celery -A edu_cm beat -l info
"""

import os
from celery import Celery
from celery.schedules import crontab

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "edu_cm.settings")

app = Celery("edu_cm")

# Charger la config depuis Django settings (clé CELERY_*)
app.config_from_object("django.conf:settings", namespace="CELERY")

# Autodécouverte des tâches dans tous les apps installées
app.autodiscover_tasks()


@app.task(bind=True, ignore_result=True)
def debug_task(self):
    print(f"Request: {self.request!r}")


# ── Facebook Agent IA — Beat Schedule ─────────────────────────────
app.conf.beat_schedule = {
    "adgen-film-production": {
        "task": "adgen.tasks.dispatch_due_films",
        "schedule": 15.0,
        "options": {"expires": 14},
    },
    "phone-ocr-cleanup": {
        "task": "phone_ocr_agent.tasks.cleanup_ocr_jobs",
        "schedule": 600.0,
    },
    # Publications automatiques par section
    # Annonces : 9h, 14h, 20h
    "fb-annonces-matin": {
        "task": "facebook_agent.tasks.generate_and_publish_post",
        "schedule": crontab(hour=9,  minute=0),
        "args": ("annonces",),
    },
    "fb-annonces-midi": {
        "task": "facebook_agent.tasks.generate_and_publish_post",
        "schedule": crontab(hour=14, minute=0),
        "args": ("annonces",),
    },
    "fb-annonces-soir": {
        "task": "facebook_agent.tasks.generate_and_publish_post",
        "schedule": crontab(hour=20, minute=0),
        "args": ("annonces",),
    },

    # Immobilier : 10h30 (1x/jour)
    "fb-immobilier-quotidien": {
        "task": "facebook_agent.tasks.generate_and_publish_post",
        "schedule": crontab(hour=10, minute=30),
        "args": ("immobilier",),
    },

    # Auto : 11h (1x/jour)
    "fb-auto-quotidien": {
        "task": "facebook_agent.tasks.generate_and_publish_post",
        "schedule": crontab(hour=11, minute=0),
        "args": ("auto",),
    },

    # Agro : 7h30 (marchés du matin, 1x/jour)
    "fb-agro-matin": {
        "task": "facebook_agent.tasks.generate_and_publish_post",
        "schedule": crontab(hour=7, minute=30),
        "args": ("agro",),
    },

    # Rencontres Love : 8h et 21h
    "fb-rencontres-matin": {
        "task": "facebook_agent.tasks.generate_and_publish_post",
        "schedule": crontab(hour=8,  minute=0),
        "args": ("rencontres",),
    },
    "fb-rencontres-soir": {
        "task": "facebook_agent.tasks.generate_and_publish_post",
        "schedule": crontab(hour=21, minute=0),
        "args": ("rencontres",),
    },

    # Njangi : 18h
    "fb-njangi-soir": {
        "task": "facebook_agent.tasks.generate_and_publish_post",
        "schedule": crontab(hour=18, minute=0),
        "args": ("njangi",),
    },

    # Promo : lundi, mercredi, vendredi à 12h
    "fb-promo-semaine": {
        "task": "facebook_agent.tasks.generate_and_publish_post",
        "schedule": crontab(hour=12, minute=0, day_of_week="1,3,5"),
        "args": ("promo",),
    },

    # Général : 19h (tous les jours)
    "fb-general-soir": {
        "task": "facebook_agent.tasks.generate_and_publish_post",
        "schedule": crontab(hour=19, minute=0),
        "args": ("general",),
    },

    # Croissance Douala — services à forte demande
    "fb-chat-ai-matin": {
        "task": "facebook_agent.tasks.generate_and_publish_post",
        "schedule": crontab(hour=8, minute=30),
        "args": ("chat_ai",),
    },
    "fb-gaz-matin": {
        "task": "facebook_agent.tasks.generate_and_publish_post",
        "schedule": crontab(hour=7, minute=0),
        "args": ("gaz",),
    },
    "fb-gaz-soir": {
        "task": "facebook_agent.tasks.generate_and_publish_post",
        "schedule": crontab(hour=21, minute=0),
        "args": ("gaz",),
    },
    "fb-resto-midi": {
        "task": "facebook_agent.tasks.generate_and_publish_post",
        "schedule": crontab(hour=11, minute=30),
        "args": ("resto",),
    },
    "fb-pressing-matin": {
        "task": "facebook_agent.tasks.generate_and_publish_post",
        "schedule": crontab(hour=7, minute=45),
        "args": ("pressing",),
    },
    "fb-sante-soir": {
        "task": "facebook_agent.tasks.generate_and_publish_post",
        "schedule": crontab(hour=19, minute=30),
        "args": ("sante",),
    },
    "fb-jobs-apres-midi": {
        "task": "facebook_agent.tasks.generate_and_publish_post",
        "schedule": crontab(hour=15, minute=0),
        "args": ("jobs",),
    },
    "fb-business-soir": {
        "task": "facebook_agent.tasks.generate_and_publish_post",
        "schedule": crontab(hour=18, minute=30),
        "args": ("business",),
    },

    # Maintenance — vérifier les posts planifiés toutes les 5 minutes
    "fb-process-scheduled": {
        "task": "facebook_agent.tasks.process_pending_scheduled_posts",
        "schedule": crontab(minute="*/5"),
    },

    # Sync statistiques Facebook toutes les 6h
    "fb-sync-stats": {
        "task": "facebook_agent.tasks.sync_post_stats",
        "schedule": crontab(hour="*/6", minute=0),
    },

    # Vérification du token chaque matin à 6h
    "fb-check-token": {
        "task": "facebook_agent.tasks.check_token_validity",
        "schedule": crontab(hour=6, minute=0),
    },

    # Stats journalières toutes les heures (à H+30)
    "fb-update-daily-stats": {
        "task": "facebook_agent.tasks.update_daily_stats",
        "schedule": crontab(minute=30),
    },
    # Prépare le résumé quotidien en attente d'approbation humaine à 18h.
    "fb-daily-summary-draft": {
        "task": "facebook_agent.tasks.create_daily_summary_draft",
        "schedule": crontab(hour=17, minute=45),
    },

    # ── Njangi Digital — Tontine & Fond commun ──────────────────────────────

    # Calcul intérêts mensuels — 1er de chaque mois à 2h00
    "njangi-monthly-interests": {
        "task": "njangi.tasks.calculate_monthly_interests_all",
        "schedule": crontab(hour=2, minute=0, day_of_month=1),
    },

    # Application des pénalités de retard — chaque jour à 6h30
    "njangi-daily-penalties": {
        "task": "njangi.tasks.apply_penalties_all",
        "schedule": crontab(hour=6, minute=30),
    },

    # Vérification défauts de prêts — chaque jour à 7h30
    "njangi-check-defaults": {
        "task": "njangi.tasks.check_loan_defaults",
        "schedule": crontab(hour=7, minute=30),
    },

    # Mise à jour scores de fiabilité — chaque dimanche à 3h
    "njangi-reliability-scores": {
        "task": "njangi.tasks.update_reliability_scores",
        "schedule": crontab(hour=3, minute=0, day_of_week=0),
    },

    # ── Germany Opportunities — Recherche quotidien d'Ausbildung ──────────────
    "germany-clean-expired": {
        "task": "germany_opportunities.tasks.clean_expired_germany",
        "schedule": crontab(hour="1,9,17", minute=0),
    },
    "germany-fetch-ausbildung": {
        "task": "germany_opportunities.tasks.fetch_ausbildung_offers",
        "schedule": crontab(hour=6, minute=0),
    },
    "germany-enrich-offers-ai": {
        "task": "germany_opportunities.tasks.enrich_offers_with_ai",
        "schedule": crontab(hour=6, minute=30),
    },
    # ── GermanPrepApp — Agents IA cours, leçons, exercices, examens blancs ──
    # 6h45 : s'assure que le hub Goethe A1-C2 reste visible meme si la base est vide
    "germanprep-ensure-exam-catalog": {
        "task": "GermanPrepApp.tasks.ensure_german_exam_catalog",
        "schedule": crontab(hour=6, minute=45),
    },
    # 7h05 : complete progressivement les cours et QCM utilises par les simulations
    "germanprep-generate-learning-content": {
        "task": "GermanPrepApp.tasks.generate_german_learning_content",
        "schedule": crontab(hour=7, minute=5),
    },
    # 7h35 : complete le test de niveau A1-C2
    "germanprep-generate-placement": {
        "task": "GermanPrepApp.tasks.generate_german_placement_questions",
        "schedule": crontab(hour=7, minute=35),
    },
    # 7h55 : genere les audios manquants pour les lecons Horen
    "germanprep-generate-horen-audio": {
        "task": "GermanPrepApp.tasks.generate_german_horen_audio",
        "schedule": crontab(hour=7, minute=55),
    },
    # 8h10 : genere des examens blancs telechargeables avec corrige
    "germanprep-generate-mock-exams": {
        "task": "GermanPrepApp.tasks.generate_german_mock_exams",
        "schedule": crontab(hour=8, minute=10),
    },

    # ── Canada Opportunities — Recherche quotidien d'emplois ──────────────────
    # 3h30 (heure Douala/Cameroun) : les offres sont prêtes avant le départ au travail
    "canada-fetch-jobs": {
        "task": "jobs.tasks.fetch_canada_jobs_task",
        "schedule": crontab(hour=3, minute=30),
    },

    # Bourses d'études Canada — recherche quotidienne à 6h45
    "canada-fetch-scholarships": {
        "task": "jobs.tasks.fetch_canada_scholarships_task",
        "schedule": crontab(hour=6, minute=45),
    },
    # Opportunites visiteur Canada — conferences, seminaires, certifications
    "canada-fetch-visitor-opps": {
        "task": "jobs.tasks.fetch_canada_visitor_opps_task",
        "schedule": crontab(hour=7, minute=0),
    },
    # Actualites Canada — immigration, tirages, communiques officiels
    "canada-fetch-news": {
        "task": "jobs.tasks.fetch_canada_news_task",
        "schedule": crontab(hour=7, minute=15),
    },

    # ── Business — Cycle de vie abonnement/essai ───────────────────────────
    "business-morning-news": {
        "task": "business.tasks.refresh_morning_news",
        "schedule": crontab(hour=7, minute=0),
        "options": {"expires": 10800},
    },
    # Rappel avant expiration (essai ou abonnement) — chaque jour à 8h
    "business-remind-expiring": {
        "task": "business.tasks.remind_expiring_businesses",
        "schedule": crontab(hour=8, minute=0),
    },
    # Retour en Gratuit des fiches expirées — chaque jour à 8h15
    "business-downgrade-expired": {
        "task": "business.tasks.downgrade_expired_businesses",
        "schedule": crontab(hour=8, minute=15),
    },
    "business-first-confirmed-result": {
        "task": "business.tasks.notify_first_business_results",
        "schedule": crontab(minute=15, hour="*/2"),
    },
    "business-weekly-summary": {
        "task": "business.tasks.notify_weekly_business_summary",
        "schedule": crontab(hour=8, minute=20, day_of_week="monday"),
    },
    "business-search-discovery": {
        "task": "seo_agent.tasks.notify_public_catalogue_changes",
        "schedule": crontab(minute="*/15"),
        "options": {"expires": 840},
    },
    # Relances CRM planifiées : la tâche reste sans effet si WhatsApp Commerce est désactivé.
    "business-whatsapp-expire-briefs": {
        "task": "whatsapp_commerce.tasks.expire_sales_briefs",
        "schedule": crontab(hour=2, minute=15),
    },
    "business-whatsapp-follow-ups": {
        "task": "whatsapp_commerce.tasks.process_due_business_whatsapp_follow_ups",
        "schedule": crontab(minute="*/1"),
    },
    "business-whatsapp-replies": {
        "task": "whatsapp_commerce.tasks.dispatch_business_whatsapp_replies",
        "schedule": 5.0,
        "options": {"expires": 10},
    },
    "business-whatsapp-catalog-imports": {
        "task": "whatsapp_commerce.tasks.dispatch_whatsapp_catalog_submissions",
        "schedule": 10.0,
        "options": {"expires": 20},
    },
}
