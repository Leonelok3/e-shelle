"""
AdGen — Vues class-based
"""
import json
import logging
import urllib.parse
from datetime import date

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import JsonResponse, HttpResponse, FileResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views.generic import ListView, DetailView, CreateView, View, TemplateView
from django.utils import timezone
from django.conf import settings

from accounts.models import AppSubscription
from .models import AdCampaign, AdContent, AdModule, AdUsageStat, SoraCreditWallet, STATUS_CHOICES
from .forms import CampaignForm
from .services.studio_usage import StudioLimitError

logger = logging.getLogger(__name__)


# ── Mixin limite d'utilisation ─────────────────────────────────────────────────

class UsageLimitMixin:
    """Bloque si l'utilisateur a atteint la limite quotidienne de générations."""

    DAILY_LIMIT = 10

    def check_daily_limit(self, user):
        today = date.today()
        count = AdCampaign.objects.filter(
            user=user,
            created_at__date=today,
            status__in=["done", "processing"],
        ).count()
        return count < self.DAILY_LIMIT


class PaidAdGenRequiredMixin(LoginRequiredMixin):
    """Authenticated access with a lifetime trial, then a paid subscription."""

    allow_after_trial = False
    paid_message = "Vos 3 utilisations gratuites sont épuisées. Choisissez un abonnement pour continuer."

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()

        if request.user.is_superuser or request.user.is_staff:
            return super().dispatch(request, *args, **kwargs)

        from .services.studio_usage import has_paid_access, trial_remaining
        if self.allow_after_trial or has_paid_access(request.user) or trial_remaining(request.user) > 0:
            return super().dispatch(request, *args, **kwargs)

        if request.path.startswith("/pub/api/"):
            return JsonResponse({"error": self.paid_message, "payment_required": True}, status=402)

        messages.warning(request, self.paid_message)
        upgrade_url = reverse("accounts:upgrade")
        query = urllib.parse.urlencode({"app": "adgen", "next": request.get_full_path()})
        return redirect(f"{upgrade_url}?{query}")


# ── Dashboard ──────────────────────────────────────────────────────────────────

class DashboardView(PaidAdGenRequiredMixin, TemplateView):
    allow_after_trial = True
    template_name = "adgen/dashboard.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        user = self.request.user
        campaigns = AdCampaign.objects.filter(user=user).order_by("-created_at")
        stat, _ = AdUsageStat.objects.get_or_create(user=user)

        ctx.update({
            "campaigns": campaigns[:6],
            "stat": stat,
            "total": campaigns.count(),
            "done": campaigns.filter(status="done").count(),
            "failed": campaigns.filter(status="failed").count(),
            "modules": AdModule.get_active_modules(),
        })
        from .services.studio_usage import summary_for
        ctx["studio_usage"] = summary_for(user)
        from audio_studio.models import VoiceOverJob
        ctx["studio_voice_count"] = VoiceOverJob.objects.filter(user=user, status="done").count()
        ctx["studio_subscription"] = AppSubscription.get_active_for_user(user, "adgen")
        return ctx


# ── Création campagne ──────────────────────────────────────────────────────────

class CampaignCreateView(PaidAdGenRequiredMixin, UsageLimitMixin, CreateView):
    model         = AdCampaign
    form_class    = CampaignForm
    template_name = "adgen/campaign_create.html"

    def get_offer(self):
        from .services.studio_offers import owned_offers
        key = self.request.POST.get("offer") if self.request.method == "POST" else self.request.GET.get("offer")
        return next(iter(owned_offers(self.request.user, key)), None) if key else None

    def get_initial(self):
        initial = super().get_initial()
        allowed = {"nom_produit", "description", "prix", "cible", "ville"}
        for field in allowed:
            value = self.request.GET.get(field, "").strip()
            if value:
                initial[field] = value
        if self.request.GET.get("source") == "arsenal_ia":
            initial.setdefault("prix", "A confirmer")
            initial.setdefault("cible", "Clients locaux")
        offer = self.get_offer()
        if offer:
            description = offer.description.strip()
            if len(description) < 20:
                description = f"{offer.title}. Offre proposée par {offer.business.display_name}."
            initial.update(nom_produit=offer.title, description=description[:2000], prix=offer.price[:50],
                           cible=offer.business.clean_whatsapp_number or "Voir la fiche E-Shelle")
            if offer.city.lower() in dict(self.form_class.base_fields["ville"].choices):
                initial["ville"] = offer.city.lower()
        return initial

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        if self.get_offer():
            form.fields["prix"].widget.attrs["readonly"] = True
        return form

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        modules = list(AdModule.get_active_modules())
        ctx["modules"] = modules
        ctx["selected_modules"] = (
            self.request.POST.getlist("modules") if self.request.method == "POST"
            else [module.slug for module in modules if not module.is_premium]
        )
        from .services.studio_offers import owned_offers
        ctx["offers"] = owned_offers(self.request.user)
        ctx["selected_offer"] = self.get_offer()
        return ctx

    def form_valid(self, form):
        if AdCampaign.objects.filter(user=self.request.user, created_at__date=timezone.localdate()).count() >= self.DAILY_LIMIT:
            form.add_error(None, "Vous avez déjà créé 10 projets aujourd’hui. Réutilisez un projet existant ou revenez demain.")
            return self.form_invalid(form)
        if not self.check_daily_limit(self.request.user):
            messages.error(self.request, "Limite journalière atteinte (10 générations/jour).")
            return self.form_invalid(form)

        modules_selected = self.request.POST.getlist("modules")
        if not modules_selected:
            messages.error(self.request, "Sélectionnez au moins un module.")
            return self.form_invalid(form)

        campaign = form.save(commit=False)
        campaign.user = self.request.user
        campaign.modules_selected = modules_selected
        if self.request.POST.get("offer"):
            from .services.studio_offers import copy_offer_photos
            offer = self.get_offer()
            if not offer:
                form.add_error(None, "Cette offre n’est plus disponible sur une de tes fiches publiques.")
                return self.form_invalid(form)
            if len(offer.price) > 50:
                form.add_error("prix", "Le tarif de cette offre est trop long. Raccourcis-le dans le catalogue.")
                return self.form_invalid(form)
            campaign.offer_kind, campaign.offer_id = offer.kind, offer.pk
            campaign.prix = offer.price
            try:
                copy_offer_photos(offer, campaign)
            except (OSError, ValueError) as exc:
                form.add_error(None, str(exc) if isinstance(exc, ValueError) else "Une photo de l’offre est indisponible.")
                return self.form_invalid(form)
        campaign.save()

        messages.success(self.request, "Campagne créée. Génération en cours...")
        return redirect("adgen:generate", pk=campaign.pk)


# ── Liste des campagnes ────────────────────────────────────────────────────────

class CampaignListView(PaidAdGenRequiredMixin, ListView):
    allow_after_trial = True
    model               = AdCampaign
    template_name       = "adgen/campaign_list.html"
    context_object_name = "campaigns"
    paginate_by         = 20

    def get_queryset(self):
        self.search_query = self.request.GET.get("q", "").strip()[:100]
        status = self.request.GET.get("status", "")
        self.selected_status = status if status in dict(STATUS_CHOICES) else ""
        campaigns = AdCampaign.objects.filter(user=self.request.user).order_by("-created_at", "-pk")
        if self.search_query:
            campaigns = campaigns.filter(nom_produit__icontains=self.search_query)
        if self.selected_status:
            campaigns = campaigns.filter(status=self.selected_status)
        return campaigns

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(search_query=self.search_query, selected_status=self.selected_status, status_choices=STATUS_CHOICES)
        return context


# ── Détail campagne ────────────────────────────────────────────────────────────

class CampaignDetailView(PaidAdGenRequiredMixin, DetailView):
    allow_after_trial = True
    model               = AdCampaign
    template_name       = "adgen/campaign_detail.html"
    context_object_name = "campaign"

    def get_queryset(self):
        return AdCampaign.objects.filter(user=self.request.user)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        try:
            ctx["content"] = self.object.content
        except AdContent.DoesNotExist:
            ctx["content"] = None
        ctx["sora_wallet"], _ = SoraCreditWallet.objects.get_or_create(user=self.request.user)
        from .studio_views import StudioMediaForm
        content = ctx["content"]
        ctx["studio_media_form"] = StudioMediaForm(user=self.request.user, initial={
            "voice": content.studio_voice_id if content else None,
            "music": content.studio_music_id if content else None,
        })
        from .models import StudioUsage
        from .services.studio_storyboard import transcription_available
        from .services.studio_offers import source_for, variant_summary
        jobs = StudioUsage.objects.filter(campaign=self.object, resource="video").order_by("-pk")
        ctx["studio_render"] = job = jobs.first()
        ctx["storyboard"] = storyboard = job.payload.get("storyboard", {}) if job else {}
        ctx["editable_captions"] = "\n".join(f"{start} - {end} | {line}" for start, end, line in storyboard.get("captions", []))
        ctx["can_transcribe"] = transcription_available()
        ctx["source_offer"] = offer = source_for(self.object)
        ctx["variants"] = variant_summary(offer, jobs) if offer else []
        from .services import studio_cinema
        if self.request.user.is_staff:
            ctx["cinema_providers"] = studio_cinema.provider_options()
            ctx["cinema_clip"] = getattr(self.object, "cinema_clip", None)
        return ctx


# ── Génération IA (redirige vers detail après) ────────────────────────────────

import threading
from django.db import connection, transaction

class GenerateView(PaidAdGenRequiredMixin, UsageLimitMixin, View):
    """Déclenche la génération IA de façon asynchrone (thread arrière-plan) puis redirige immédiatement."""

    def get(self, request, pk):
        campaign = get_object_or_404(AdCampaign, pk=pk, user=request.user)

        if campaign.status == "done":
            return redirect("adgen:detail", pk=pk)

        if campaign.status == "processing":
            messages.info(request, "Génération déjà en cours...")
            return redirect("adgen:detail", pk=pk)

        if not self.check_daily_limit(request.user):
            messages.error(request, "Vous avez atteint votre limite journalière de générations (10/jour).")
            return redirect("adgen:detail", pk=pk)

        # Passer le statut à "processing" immédiatement
        campaign.status = "processing"
        campaign.save(update_fields=["status", "updated_at"])

        # Lancer le traitement lourd dans un thread d'arrière-plan
        def bg_run(campaign_id):
            # Fermer la connexion actuelle pour que le thread en ouvre une nouvelle propre
            connection.close()
            try:
                from .services.module_engine import ModuleEngine
                # Recharger l'instance dans ce thread pour éviter les conflits d'état Django
                t_campaign = AdCampaign.objects.get(pk=campaign_id)
                engine = ModuleEngine(t_campaign)
                engine.run()
            except Exception as e:
                logger.error(f"[AdGen Background Thread] Échec de la génération #{campaign_id}: {e}")
                try:
                    t_campaign = AdCampaign.objects.get(pk=campaign_id)
                    t_campaign.status = "failed"
                    t_campaign.save(update_fields=["status", "updated_at"])
                except Exception:
                    pass
            finally:
                connection.close()

        thread = threading.Thread(target=bg_run, args=(campaign.pk,))
        thread.daemon = True
        thread.start()

        messages.info(request, "Génération de votre campagne lancée en arrière-plan...")
        return redirect("adgen:detail", pk=pk)


# ── API JSON (AJAX) ────────────────────────────────────────────────────────────

class GenerateAPIView(PaidAdGenRequiredMixin, UsageLimitMixin, View):
    """Endpoint AJAX POST — retourne JSON avec le contenu généré."""

    def post(self, request, pk):
        campaign = get_object_or_404(AdCampaign, pk=pk, user=request.user)

        if not self.check_daily_limit(request.user):
            return JsonResponse({"error": "Limite journalière atteinte."}, status=429)

        if campaign.status == "processing":
            return JsonResponse({"error": "Génération déjà en cours."}, status=409)

        try:
            from .services.module_engine import ModuleEngine
            engine = ModuleEngine(campaign)
            content = engine.run()

            return JsonResponse({
                "status": "done",
                "campaign_id": campaign.pk,
                "tokens_used": content.tokens_used,
                "content": {
                    "titles":      content.titles,
                    "description": content.description_generated,
                    "benefits":    content.benefits,
                    "facebook":    content.facebook_post,
                    "instagram":   content.instagram_post,
                    "whatsapp":    content.whatsapp_message,
                    "hashtags":    content.hashtags,
                    "tiktok":      content.tiktok_script,
                    "chatbot":     content.chatbot_reply,
                }
            })
        except StudioLimitError as e:
            return JsonResponse({"error": str(e), "quota_exceeded": True}, status=429)
        except Exception as e:
            return JsonResponse({"error": str(e), "status": "failed"}, status=500)


# ── Export JSON ────────────────────────────────────────────────────────────────

class ExportContentView(PaidAdGenRequiredMixin, View):
    allow_after_trial = True
    """Télécharge le contenu de la campagne en JSON."""

    def get(self, request, pk):
        campaign = get_object_or_404(AdCampaign, pk=pk, user=request.user)
        try:
            content = campaign.content
        except AdContent.DoesNotExist:
            messages.error(request, "Aucun contenu généré pour cette campagne.")
            return redirect("adgen:detail", pk=pk)

        export = {
            "produit": campaign.nom_produit,
            "pays": campaign.pays_label,
            "ville": campaign.ville_label,
            "modules": campaign.modules_selected,
            "generated_at": content.generated_at.isoformat(),
            "titles": content.titles,
            "description": content.description_generated,
            "benefits": content.benefits,
            "facebook": content.facebook_post,
            "instagram": content.instagram_post,
            "whatsapp": content.whatsapp_message,
            "hashtags": content.hashtags,
            "tiktok_script": content.tiktok_script,
            "chatbot_reply": content.chatbot_reply,
        }

        filename = f"adgen_{campaign.pk}_{campaign.nom_produit[:20].replace(' ', '_')}.json"
        response = HttpResponse(
            json.dumps(export, ensure_ascii=False, indent=2),
            content_type="application/json",
        )
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response


# ─── Génération Vidéo Publicitaire ───────────────────────────────────────────
from e_shelle_ai.services.tools.google_media_generator import start_google_video, check_google_video_status
from e_shelle_ai.services.tools.openai_video_generator import start_openai_video, check_openai_video_status
from e_shelle_ai.services.quota_service import QuotaService
import base64
import os
import requests
import subprocess
import urllib.parse
import struct
import wave
import math

def generate_ad_music(output_filepath, duration=30.0, style="piano"):
    """
    Génère un fond sonore synthétique haut de gamme de la durée demandée
    avec plusieurs styles sélectionnables (piano, acoustic, synth, jazz).
    """
    import math
    import struct
    import wave
    
    sample_rate = 44100
    num_samples = int(sample_rate * duration)
    samples = [0.0] * num_samples
    
    # Dictionnaire global des notes
    notes = {
        # Basses
        'E2': 82.41, 'G2': 98.00, 'A2': 110.00, 'C3': 130.81, 'D3': 146.83, 'E3': 164.81, 'F3': 174.61, 'G3': 196.00,
        # Medium
        'A3': 220.00, 'B3': 246.94, 'C4': 261.63, 'D4': 293.66, 'E4': 329.63, 'F4': 349.23, 'G4': 392.00,
        # Aigus
        'A4': 440.00, 'B4': 493.88, 'C5': 523.25, 'D5': 587.33, 'E5': 659.25, 'F#4': 369.99, 'G5': 783.99, 'B4_high': 493.88
    }
    
    if style == "acoustic":
        # Progression Guitare Acoustique Gmaj7 -> Cadd9 -> Em7 -> D
        chords = [
            # Gmaj7
            [('G2', 0.0, 0.4), ('D3', 0.15, 0.3), ('G3', 0.3, 0.3), ('B3', 0.45, 0.3), ('F#4', 0.6, 0.25), ('B3', 1.0, 0.2), ('G3', 1.5, 0.2), ('D3', 2.0, 0.2)],
            # Cadd9
            [('C3', 0.0, 0.4), ('G3', 0.15, 0.3), ('C4', 0.3, 0.3), ('D4', 0.45, 0.3), ('E4', 0.6, 0.25), ('D4', 1.0, 0.2), ('C4', 1.5, 0.2), ('G3', 2.0, 0.2)],
            # Em7
            [('E2', 0.0, 0.4), ('B2', 0.15, 0.3), ('D3', 0.3, 0.3), ('G3', 0.45, 0.3), ('B3', 0.6, 0.25), ('G3', 1.0, 0.2), ('D3', 1.5, 0.2), ('B2', 2.0, 0.2)],
            # D
            [('D3', 0.0, 0.4), ('A3', 0.15, 0.3), ('D4', 0.3, 0.3), ('F#4', 0.45, 0.3), ('D4', 0.6, 0.25), ('A3', 1.0, 0.2), ('D3', 1.5, 0.2), ('A3', 2.0, 0.2)]
        ]
        chord_dur = 3.75 # 4 accords * 3.75 = 15s
    
    elif style == "synth":
        # Progression Synth Pop Amin -> Fmaj -> Cmaj -> Gmaj avec arpégiateur rapide (1/8 de note)
        arp_notes = [
            # Amin
            ['A2', 'E3', 'A3', 'C4', 'E4', 'C4', 'A3', 'E3'],
            # Fmaj
            ['F2', 'C3', 'F3', 'A3', 'C4', 'A3', 'F3', 'C3'],
            # Cmaj
            ['C2', 'G2', 'C3', 'E3', 'G3', 'E3', 'C3', 'G2'],
            # Gmaj
            ['G2', 'D3', 'G3', 'B3', 'D4', 'B3', 'G3', 'D3']
        ]
        chord_dur = 3.75
        chords = []
        for c_idx, notes_list in enumerate(arp_notes):
            chord_chords = []
            for note_idx in range(12): # 12 notes par accord (chacune dure 0.3s)
                note_name = notes_list[note_idx % len(notes_list)]
                chord_chords.append((note_name, note_idx * 0.3, 0.25))
            chords.append(chord_chords)
            
    elif style == "jazz":
        # Rhodes Jazz Lounge Am9 -> Dm9 -> G13 -> Cmaj9
        chords = [
            # Am9 (A2, C3, E3, G3, B3)
            [('A2', 0.0, 0.4), ('C3', 0.3, 0.3), ('E3', 0.6, 0.3), ('G3', 0.9, 0.3), ('B3', 1.2, 0.25)],
            # Dm9 (D3, F3, A3, C4, E4)
            [('D3', 0.0, 0.4), ('F3', 0.3, 0.3), ('A3', 0.6, 0.3), ('C4', 0.9, 0.3), ('E4', 1.2, 0.25)],
            # G13 (G2, B2, F3, A3, E4)
            [('G2', 0.0, 0.4), ('B2', 0.3, 0.3), ('F3', 0.6, 0.3), ('A3', 0.9, 0.3), ('E4', 1.2, 0.25)],
            # Cmaj9 (C3, E3, G3, B3, D4)
            [('C3', 0.0, 0.4), ('E3', 0.3, 0.3), ('G3', 0.6, 0.3), ('B3', 0.9, 0.3), ('D4', 1.2, 0.25)]
        ]
        chord_dur = 3.75
        
    else:
        # Piano plucks par défaut (Cmaj7 -> Amin7 -> Fmaj7 -> G7)
        chords = [
            [('C3', 0.0, 0.4), ('E3', 0.25, 0.3), ('G3', 0.5, 0.3), ('B3', 0.75, 0.3), ('C4', 1.0, 0.2), ('E4', 1.25, 0.2)],
            [('A2', 0.0, 0.4), ('C3', 0.25, 0.3), ('E3', 0.5, 0.3), ('G3', 0.75, 0.3), ('A3', 1.0, 0.2), ('E3', 1.25, 0.2)],
            [('F2', 0.0, 0.4), ('A3', 0.25, 0.3), ('C4', 0.5, 0.3), ('E4', 0.75, 0.3), ('F3', 1.0, 0.2), ('A3', 1.25, 0.2)],
            [('G2', 0.0, 0.4), ('B4_high', 0.25, 0.3), ('D4', 0.5, 0.3), ('G4', 0.75, 0.3), ('B4_high', 1.0, 0.2), ('D3', 1.25, 0.2)],
        ]
        chord_dur = 3.75

    # Calcul du nombre de répétitions nécessaires pour remplir toute la durée de la vidéo
    loop_duration = len(chords) * chord_dur
    num_loops = math.ceil(duration / loop_duration)
    
    for loop_idx in range(num_loops):
        loop_start_time = loop_idx * loop_duration
        for chord_idx, plucks in enumerate(chords):
            chord_start_time = loop_start_time + (chord_idx * chord_dur)
            for note_name, delay, base_vol in plucks:
                freq = notes.get(note_name, 440.0)
                pluck_time = chord_start_time + delay
                start_sample = int(pluck_time * sample_rate)
                
                # Si la note commence après la fin de la vidéo, on l'ignore
                if start_sample >= num_samples:
                    continue
                
                note_duration = 0.8 if style == "synth" else 2.2
                note_samples = int(note_duration * sample_rate)
                
                for i in range(note_samples):
                    idx = start_sample + i
                    if idx >= num_samples:
                        break
                    t = i / sample_rate
                    
                    # Enveloppes
                    if style == "synth":
                        if t < 0.005:
                            envelope = (t / 0.005) * base_vol
                        else:
                            envelope = math.exp(-(t - 0.005) * 5.0) * base_vol
                    else:
                        if t < 0.012:
                            envelope = (t / 0.012) * base_vol
                        else:
                            decay_rate = 1.2 if style == "jazz" else 1.8
                            envelope = math.exp(-(t - 0.012) * decay_rate) * base_vol
                    
                    # Synthèse instrumentale
                    if style == "synth":
                        val = math.sin(2 * math.pi * freq * t) + 0.3 * math.copysign(0.2, math.sin(2 * math.pi * 2 * freq * t))
                        vol_factor = 0.12
                    elif style == "jazz":
                        tremolo = 1.0 + 0.35 * math.sin(2 * math.pi * 4.5 * t)
                        val = (math.sin(2 * math.pi * freq * t) + 0.25 * math.sin(2 * math.pi * 2 * freq * t)) * tremolo
                        vol_factor = 0.16
                    elif style == "acoustic":
                        val = math.sin(2 * math.pi * freq * t) + 0.4 * math.sin(2 * math.pi * 2 * freq * t) + 0.2 * math.sin(2 * math.pi * 3 * freq * t)
                        vol_factor = 0.14
                    else:
                        val = math.sin(2 * math.pi * freq * t) + 0.3 * math.sin(2 * math.pi * 2 * freq * t)
                        vol_factor = 0.15
                        
                    samples[idx] += val * envelope * vol_factor
                
    # Ecrire le fichier WAV
    with wave.open(output_filepath, 'wb') as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        
        frames = bytearray()
        for s in samples:
            s = max(-1.0, min(1.0, s))
            int_val = int(s * 32767)
            frames.extend(struct.pack('<h', int_val))
        wav.writeframes(bytes(frames))


def get_premium_font() -> str:
    """
    Télécharge ou localise la police premium Outfit-Bold.ttf
    depuis Google Fonts et la stocke dans media/fonts/
    """
    import os
    import urllib.request
    from django.conf import settings

    system_fonts = [
        os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "arialbd.ttf"),
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/ubuntu/Ubuntu-B.ttf",
    ]
    for system_font in system_fonts:
        if os.path.exists(system_font):
            return system_font
    
    font_dir = os.path.join(settings.MEDIA_ROOT, "fonts")
    os.makedirs(font_dir, exist_ok=True)
    font_path = os.path.join(font_dir, "Outfit-Bold.ttf")
    
    if not os.path.exists(font_path):
        try:
            url = "https://raw.githubusercontent.com/google/fonts/main/ofl/outfit/Outfit%5Bwght%5D.ttf"
            logger.info(f"[AdGen] Téléchargement de la police premium depuis {url}...")
            urllib.request.urlretrieve(url, font_path)
            logger.info(f"[AdGen] Police premium téléchargée : {font_path}")
        except Exception as e:
            logger.warning(f"[AdGen] Échec du téléchargement de la police: {e}")
            return ""
            
    return font_path


def is_bg_light(bg_config: dict) -> bool:
    """
    Détermine si l'arrière-plan configuré est clair ou sombre.
    """
    if not bg_config:
        return False # Par défaut sombre
    
    bg_type = bg_config.get("bg_type", "color")
    
    # Résolution de la couleur principale de référence
    ref_color = "#050910"
    if bg_type == "color":
        ref_color = bg_config.get("bg_color", "#050910")
    elif bg_type == "gradient":
        colors = bg_config.get("bg_gradient", [])
        if colors:
            ref_color = colors[0]
    elif bg_type == "template":
        template = bg_config.get("bg_template", "dark")
        light_templates = ["minimal", "fashion", "medical"]
        if template in light_templates:
            return True
        return False
        
    try:
        hex_val = ref_color.lstrip('#')
        if len(hex_val) == 3:
            hex_val = ''.join(c*2 for c in hex_val)
        r, g, b = int(hex_val[0:2], 16), int(hex_val[2:4], 16), int(hex_val[4:6], 16)
        luminance = 0.299 * r + 0.587 * g + 0.114 * b
        return luminance > 140
    except Exception:
        return False


def prepare_image_for_veo(image_field, bg_config: dict = None) -> bytes:
    """
    Crée une image de 1280x720 (16:9) avec l'image du produit ajustée au centre
    dans un espace de 405x720 (9:16), sur le fond configuré (couleur, gradient ou template).
    Gère de façon robuste toutes les orientations (EXIF) et formats d'images mobiles.
    """
    from PIL import Image, ImageDraw, ImageOps
    import io
    
    # 1. Lecture robuste du fichier image
    if hasattr(image_field, 'open'):
        try:
            image_field.open("rb")
        except Exception:
            pass
    if hasattr(image_field, 'seek'):
        try:
            image_field.seek(0)
        except Exception:
            pass
            
    if hasattr(image_field, 'read'):
        img_data = image_field.read()
    else:
        img_data = image_field
        
    img = Image.open(io.BytesIO(img_data))
    
    # 2. Correction robuste de la rotation EXIF pour les photos prises sur mobile
    img = ImageOps.exif_transpose(img)
    img = img.convert("RGBA")
    
    # Dimensions cibles
    canvas_w = 1280
    canvas_h = 720
    center_w = 405  # 720 * 9 / 16
    center_h = 720
    
    w, h = img.size
    img_ratio = w / h
    box_ratio = center_w / center_h
    
    # Redimensionnement de l'image pour loger dans la box centrale
    if img_ratio > box_ratio:
        new_w = center_w
        new_h = int(center_w / img_ratio)
    else:
        new_h = center_h
        new_w = int(center_h * img_ratio)
        
    img_resized = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
    
    # Créer le canvas 1280x720 sur le fond personnalisé
    bg = Image.new("RGBA", (canvas_w, canvas_h))
    draw = ImageDraw.Draw(bg)
    
    bg_type = "color"
    if bg_config:
        bg_type = bg_config.get("bg_type", "color")
        
    if bg_type == "color":
        color_hex = bg_config.get("bg_color", "#050910")
        hex_val = color_hex.lstrip('#')
        r, g, b = int(hex_val[0:2], 16), int(hex_val[2:4], 16), int(hex_val[4:6], 16)
        draw.rectangle([(0, 0), (canvas_w, canvas_h)], fill=(r, g, b, 255))
        
    elif bg_type == "gradient":
        colors_hex = bg_config.get("bg_gradient", ["#050910", "#1e293b"])
        if len(colors_hex) < 2:
            colors_hex.append("#1e293b")
        hex1 = colors_hex[0].lstrip('#')
        hex2 = colors_hex[1].lstrip('#')
        r1, g1, b1 = int(hex1[0:2], 16), int(hex1[2:4], 16), int(hex1[4:6], 16)
        r2, g2, b2 = int(hex2[0:2], 16), int(hex2[2:4], 16), int(hex2[4:6], 16)
        
        direction = bg_config.get("bg_grad_dir", "horizontal")
        if direction == "vertical":
            grad = Image.new("RGB", (1, 2))
            grad.putpixel((0, 0), (r1, g1, b1))
            grad.putpixel((0, 1), (r2, g2, b2))
            grad_resized = grad.resize((canvas_w, canvas_h), Image.Resampling.BILINEAR).convert("RGBA")
            bg.paste(grad_resized, (0, 0))
        elif direction == "diagonal":
            grad = Image.new("RGB", (2, 2))
            grad.putpixel((0, 0), (r1, g1, b1))
            grad.putpixel((1, 0), (int((r1+r2)/2), int((g1+g2)/2), int((b1+b2)/2)))
            grad.putpixel((0, 1), (int((r1+r2)/2), int((g1+g2)/2), int((b1+b2)/2)))
            grad.putpixel((1, 1), (r2, g2, b2))
            grad_resized = grad.resize((canvas_w, canvas_h), Image.Resampling.BILINEAR).convert("RGBA")
            bg.paste(grad_resized, (0, 0))
        else: # horizontal
            grad = Image.new("RGB", (2, 1))
            grad.putpixel((0, 0), (r1, g1, b1))
            grad.putpixel((1, 0), (r2, g2, b2))
            grad_resized = grad.resize((canvas_w, canvas_h), Image.Resampling.BILINEAR).convert("RGBA")
            bg.paste(grad_resized, (0, 0))
            
    elif bg_type == "template":
        template = bg_config.get("bg_template", "dark")
        if template == "minimal":
            draw.rectangle([(0, 0), (canvas_w, canvas_h)], fill=(245, 245, 247, 255))
        elif template == "luxury":
            draw.rectangle([(0, 0), (canvas_w, canvas_h)], fill=(10, 10, 12, 255))
            draw.line([(0, 10), (canvas_w, 10)], fill=(212, 175, 55, 255), width=3)
            draw.line([(0, canvas_h-10), (canvas_w, canvas_h-10)], fill=(212, 175, 55, 255), width=3)
        elif template == "tech":
            draw.rectangle([(0, 0), (canvas_w, canvas_h)], fill=(11, 19, 43, 255))
            draw.ellipse([(-50, -50), (250, 250)], outline=(0, 180, 216, 50), width=1)
            draw.ellipse([(canvas_w-250, canvas_h-250), (canvas_w+50, canvas_h+50)], outline=(0, 180, 216, 50), width=1)
        elif template == "modern":
            grad = Image.new("RGB", (2, 1))
            grad.putpixel((0, 0), (108, 63, 232))
            grad.putpixel((1, 0), (20, 120, 240))
            grad_resized = grad.resize((canvas_w, canvas_h), Image.Resampling.BILINEAR).convert("RGBA")
            bg.paste(grad_resized, (0, 0))
        elif template == "fashion":
            grad = Image.new("RGB", (2, 1))
            grad.putpixel((0, 0), (245, 220, 215))
            grad.putpixel((1, 0), (230, 200, 190))
            grad_resized = grad.resize((canvas_w, canvas_h), Image.Resampling.BILINEAR).convert("RGBA")
            bg.paste(grad_resized, (0, 0))
        elif template == "food":
            grad = Image.new("RGB", (2, 1))
            grad.putpixel((0, 0), (251, 146, 60))
            grad.putpixel((1, 0), (245, 85, 30))
            grad_resized = grad.resize((canvas_w, canvas_h), Image.Resampling.BILINEAR).convert("RGBA")
            bg.paste(grad_resized, (0, 0))
        elif template == "automotive":
            draw.rectangle([(0, 0), (canvas_w, canvas_h)], fill=(20, 24, 30, 255))
            for y in range(0, canvas_h, 40):
                draw.line([(0, y), (canvas_w, y+120)], fill=(255, 255, 255, 6), width=2)
        else:
            draw.rectangle([(0, 0), (canvas_w, canvas_h)], fill=(5, 9, 16, 255))
    else:
        draw.rectangle([(0, 0), (canvas_w, canvas_h)], fill=(5, 9, 16, 255))
        
    # Calcul des coordonnées de centrage pour la zone 9:16
    offset_x = (canvas_w - new_w) // 2
    offset_y = (canvas_h - new_h) // 2
    
    bg.paste(img_resized, (offset_x, offset_y), img_resized)
    
    final_img = bg.convert("RGB")
    out_buf = io.BytesIO()
    final_img.save(out_buf, format="JPEG", quality=90)
    return out_buf.getvalue()


def add_voiceover_to_video(video_url: str, text: str, campaign_id: int, music_style: str = "piano", duration: float = 30.0) -> str:
    """
    Délègue l'assemblage et la composition vidéo verticale (9:16)
    au VideoComposer.
    """
    from .models import AdCampaign
    from .services.video_composer import VideoComposer
    
    campaign = AdCampaign.objects.get(pk=campaign_id)
    
    bg_config = {}
    try:
        content = campaign.content
        if isinstance(content.raw_json, dict):
            bg_config = content.raw_json.get("bg_config", {})
    except Exception:
        pass
        
    composer = VideoComposer(campaign, duration=duration, music_style=music_style, bg_config=bg_config)
    if video_url == "__photos__":
        return composer.compose_from_photos()
    return composer.compose(video_url)



def clean_video_prompt(prompt: str, campaign) -> str:
    """
    S'assure que le prompt de vidéo ne contient pas de marqueurs temporels ou de texte
    qui gâcheraient le rendu de l'IA (comme 0-3s, Texte:, etc.).
    Si c'est un script brut, génère un prompt d'animation professionnel à la place.
    """
    p = prompt.strip()
    # Si le prompt contient des marqueurs de temps ou des mots-clés de script
    if any(marker in p for marker in ["0-3", "4-12", "13-17", "18-20", "s:", "Texte:", "CTA:", "Voice-over:"]):
        desc_clean = campaign.description.replace("\n", " ").strip()
        p = (
            f"A professional product commercial video showcasing '{campaign.nom_produit}'. "
            f"Animate the product from the image with realistic motion, smooth camera pan, "
            f"cinematic lighting, and studio background. Highlights: {desc_clean[:200]}. "
            f"High-end advertising aesthetic, 4k, crisp, no text on screen, no logo, no watermark, no writing."
        )
    # Éviter que l'IA tente d'écrire du texte/logo à l'écran (qui ressort déformé)
    for forbidden in ["text", "logo", "watermark", "branding", "title", "writing"]:
        if forbidden not in p.lower():
            p += f", no {forbidden}"
    return p


def _video_provider():
    if getattr(settings, "ADGEN_VIDEO_FAST_MODE", True):
        return "local"
    provider = getattr(settings, "VIDEO_PROVIDER", "google").lower()
    return provider if provider in {"google", "openai", "local"} else "google"


def _start_ad_video(prompt: str, image_b64: str | None, duration: int) -> dict:
    provider = _video_provider()
    if provider == "local":
        return {"operation_name": f"local:{timezone.now().timestamp()}", "provider": "local", "error": None}
    if provider == "openai":
        result = start_openai_video(prompt, size="1280x720", image_b64=image_b64, seconds=duration)
    else:
        result = start_google_video(prompt, aspect_ratio="16:9", image_b64=image_b64, duration=8)
    if result.get("operation_name") and ":" not in result["operation_name"]:
        result["operation_name"] = f"{provider}:{result['operation_name']}"
    result["provider"] = provider
    return result


def _sora_balances(wallet: SoraCreditWallet) -> dict:
    return {
        "4s": wallet.credits_4s,
        "8s": wallet.credits_8s,
        "12s": wallet.credits_12s,
    }


def _reserve_sora_credit(user, seconds: int) -> tuple[bool, int, dict]:
    with transaction.atomic():
        wallet, _ = SoraCreditWallet.objects.select_for_update().get_or_create(user=user)
        ok, normalized_seconds = wallet.reserve(seconds)
        return ok, normalized_seconds, _sora_balances(wallet)


def _refund_sora_credit(user, seconds: int) -> dict:
    with transaction.atomic():
        wallet, _ = SoraCreditWallet.objects.select_for_update().get_or_create(user=user)
        wallet.refund(seconds)
        return _sora_balances(wallet)


def _check_ad_video_status(operation_name: str) -> dict:
    if operation_name.startswith("local:"):
        return {"done": False, "provider": "local"}
    if operation_name.startswith("openai:"):
        return check_openai_video_status(operation_name)
    if operation_name.startswith("google:"):
        return check_google_video_status(operation_name.removeprefix("google:"))
    return check_google_video_status(operation_name)


def _run_local_video_render(campaign_id: int, user_id: int, operation_name: str) -> None:
    """Compose la vidéo locale dans un thread unique pour éviter les rendus concurrents."""
    lock_path = os.path.join(settings.MEDIA_ROOT, "adgen", "temp", f"campaign_{campaign_id}_video.lock")
    os.makedirs(os.path.dirname(lock_path), exist_ok=True)
    lock_fd = None
    try:
        lock_fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(lock_fd, str(timezone.now().isoformat()).encode("utf-8"))
    except FileExistsError:
        return
    except Exception as exc:
        logger.warning("[AdGen Local Video] Impossible de créer le verrou vidéo #%s: %s", campaign_id, exc)

    try:
        connection.close()
        content = AdContent.objects.select_related("campaign", "campaign__user").get(campaign_id=campaign_id)
        raw_json = content.raw_json if isinstance(content.raw_json, dict) else {}
        if raw_json.get("video_operation_name") != operation_name and raw_json.get("video_operation_name"):
            return

        raw_json["video_local_status"] = "rendering"
        raw_json.pop("video_local_error", None)
        content.raw_json = raw_json
        content.save(update_fields=["raw_json"])

        music_style = raw_json.get("music_style", "piano")
        video_url = add_voiceover_to_video("__photos__", "bg_music", campaign_id, music_style=music_style, duration=15.0)

        raw_json = content.raw_json if isinstance(content.raw_json, dict) else {}
        raw_json.pop("video_operation_name", None)
        raw_json["video_local_status"] = "done"
        raw_json["video_completed_at"] = timezone.now().isoformat()
        content.ad_video_url = video_url
        content.raw_json = raw_json
        content.save(update_fields=["ad_video_url", "raw_json"])

        quota_service = QuotaService()
        quota_service.increment_usage(content.campaign.user, "image")
    except Exception as exc:
        logger.exception("[AdGen Local Video] Échec du rendu local #%s", campaign_id)
        try:
            content = AdContent.objects.get(campaign_id=campaign_id)
            raw_json = content.raw_json if isinstance(content.raw_json, dict) else {}
            raw_json["video_local_status"] = "failed"
            raw_json["video_local_error"] = str(exc)
            content.raw_json = raw_json
            content.save(update_fields=["raw_json"])
        except Exception:
            pass
    finally:
        try:
            if lock_fd is not None:
                os.close(lock_fd)
        except Exception:
            pass
        try:
            if os.path.exists(lock_path):
                os.remove(lock_path)
        except Exception:
            pass
        connection.close()


def _start_local_video_render(campaign_id: int, user_id: int, operation_name: str) -> None:
    thread = threading.Thread(target=_run_local_video_render, args=(campaign_id, user_id, operation_name))
    thread.daemon = True
    thread.start()

class StartAdVideoView(PaidAdGenRequiredMixin, View):
    """
    POST /pub/api/campaign/<pk>/generate-video/start/
    Démarre la génération de vidéo publicitaire avec le fournisseur configuré.
    """
    def post(self, request, pk):
        campaign = get_object_or_404(AdCampaign, pk=pk, user=request.user)
        try:
            content = campaign.content
        except AdContent.DoesNotExist:
            return JsonResponse({"error": "Veuillez d'abord générer le contenu textuel de la campagne."}, status=400)

        # Vérifier le quota d'image/vidéo
        quota_service = QuotaService()
        if not quota_service.check_image_quota(request.user):
            upgrade_msg = "Votre quota vidéo AdGen du mois est atteint. Contactez E-Shelle pour augmenter votre forfait."
            return JsonResponse({"error": upgrade_msg, "quota_exceeded": True}, status=402)

        # Lire le prompt personnalisé, la voix-off, la musique, la durée et l'arrière-plan s'ils sont fournis
        custom_prompt = None
        voiceover_text = None
        music_style = "piano"
        duration = 15
        bg_config = {}
        style_preset = "modern"
        
        if request.content_type == "application/json" or request.body.startswith(b"{"):
            try:
                data = json.loads(request.body)
                custom_prompt = data.get("prompt")
                voiceover_text = data.get("voiceover_text")
                music_style = data.get("music_style", "piano")
                duration = 15
                bg_config = data.get("bg_config", {})
                style_preset = data.get("style_preset", "modern")
            except Exception:
                pass
        else:
            custom_prompt = request.POST.get("prompt")
            voiceover_text = request.POST.get("voiceover_text")
            music_style = request.POST.get("music_style", "piano")
            duration = 15
            style_preset = request.POST.get("style_preset", "modern")
            # Reconstruire bg_config
            bg_config = {
                "bg_type": request.POST.get("bg_type", "color"),
                "bg_color": request.POST.get("bg_color", "#050910"),
                "bg_gradient": request.POST.getlist("bg_gradient") or [request.POST.get("bg_color_1", "#050910"), request.POST.get("bg_color_2", "#1e293b")],
                "bg_grad_dir": request.POST.get("bg_grad_dir", "horizontal"),
                "bg_template": request.POST.get("bg_template", "dark")
            }

        # Enregistrer le texte de la voix-off et le style de musique en base
        if voiceover_text is not None:
            content.voice_over = voiceover_text.strip()
        
        if not isinstance(content.raw_json, dict):
            content.raw_json = {}
        content.raw_json["music_style"] = music_style
        content.raw_json["duration"] = duration
        content.raw_json["bg_config"] = bg_config
        content.raw_json["style_preset"] = style_preset
        content.save(update_fields=["voice_over", "raw_json"])

        if custom_prompt:
            prompt = custom_prompt.strip()
        else:
            desc_clean = campaign.description.replace("\n", " ").strip()
            prompt = (
                f"A professional, high-quality commercial video showcasing '{campaign.nom_produit}'. "
                f"Based on the product image, naturally animate the scene with realistic motion, "
                f"smooth camera panning, and elegant studio lighting. The video highlights: {desc_clean[:250]}. "
                f"High-end advertising aesthetic, 4k, crisp details."
            )
        
        prompt = clean_video_prompt(prompt, campaign)
        prompt = prompt[:1200]
        
        provider = _video_provider()
        source_duration = getattr(settings, "OPENAI_VIDEO_SECONDS", 4) if provider == "openai" else 8

        # Encodage de l'image du produit si présente avec l'arrière-plan personnalisé
        image_b64 = None
        if campaign.photo_produit:
            import base64
            try:
                padded_image_bytes = prepare_image_for_veo(campaign.photo_produit, bg_config=bg_config)
                image_b64 = base64.b64encode(padded_image_bytes).decode("utf-8")
                logger.info(f"[AdGen Video Generation] Image du produit ajustée en 16:9 avec fond personnalisé.")
            except Exception as e:
                logger.warning(f"Failed to pad campaign product image, using fallback: {e}")
                try:
                    with campaign.photo_produit.open("rb") as img_file:
                        image_b64 = base64.b64encode(img_file.read()).decode("utf-8")
                except Exception:
                    pass

        # Lancer la génération au format paysage 16:9
        result = _start_ad_video(prompt, image_b64=image_b64, duration=source_duration)

        if result.get("error"):
            return JsonResponse({"error": f"Impossible de démarrer la génération vidéo : {result['error']}"}, status=500)

        if not isinstance(content.raw_json, dict):
            content.raw_json = {}
        if (
            provider == "local"
            and str(content.raw_json.get("video_operation_name", "")).startswith("local:")
            and content.raw_json.get("video_local_status") in {"queued", "rendering"}
        ):
            return JsonResponse({
                "operation_name": content.raw_json["video_operation_name"],
                "prompt": content.raw_json.get("video_prompt", prompt),
                "provider": "local",
            })

        content.raw_json["video_operation_name"] = result["operation_name"]
        content.raw_json["video_provider"] = result.get("provider", provider)
        content.raw_json["video_mode"] = "fast_local" if provider == "local" else "configured_provider"
        content.raw_json["video_prompt"] = prompt
        content.raw_json["video_started_at"] = timezone.now().isoformat()
        content.raw_json["video_local_status"] = "queued" if provider == "local" else ""
        content.raw_json.pop("video_local_error", None)
        content.raw_json.pop("sora_reserved_seconds", None)
        content.raw_json.pop("sora_credit_refunded", None)
        content.raw_json.pop("sora_refunded_at", None)
        content.ad_video_url = ""
        content.save(update_fields=["ad_video_url", "raw_json"])

        if provider == "local":
            _start_local_video_render(campaign.pk, request.user.pk, result["operation_name"])

        return JsonResponse({
            "operation_name": result["operation_name"],
            "prompt": prompt,
            "provider": result.get("provider", provider),
        })


class StartSoraAdVideoView(PaidAdGenRequiredMixin, View):
    """
    POST /pub/api/campaign/<pk>/generate-video/sora/start/
    Lance une vraie vidéo OpenAI Sora uniquement avec crédit prépayé.
    """
    def post(self, request, pk):
        campaign = get_object_or_404(AdCampaign, pk=pk, user=request.user)
        try:
            content = campaign.content
        except AdContent.DoesNotExist:
            return JsonResponse({"error": "Veuillez d'abord générer le contenu textuel de la campagne."}, status=400)

        data = {}
        if request.content_type == "application/json" or request.body.startswith(b"{"):
            try:
                data = json.loads(request.body)
            except Exception:
                data = {}

        requested_seconds = data.get("sora_seconds") or data.get("duration") or 4
        credit_ok, source_duration, balances = _reserve_sora_credit(request.user, requested_seconds)
        if not credit_ok:
            return JsonResponse({
                "error": (
                    f"Aucun crédit Sora {source_duration}s disponible. "
                    "Achetez un crédit Sora Premium avant de lancer cette génération."
                ),
                "sora_credit_required": True,
                "balances": balances,
            }, status=402)

        custom_prompt = (data.get("prompt") or "").strip()
        music_style = data.get("music_style", "piano")
        bg_config = data.get("bg_config", {})
        style_preset = data.get("style_preset", "premium")

        if custom_prompt:
            prompt = custom_prompt
        else:
            desc_clean = campaign.description.replace("\n", " ").strip()
            prompt = (
                f"A premium cinematic product advertisement for '{campaign.nom_produit}'. "
                f"Create elegant realistic product motion, clean lighting, smooth camera movement, "
                f"high-end commercial look, natural depth, no text on screen. Product context: {desc_clean[:250]}."
            )

        prompt = clean_video_prompt(prompt, campaign)[:1200]

        image_b64 = None
        if campaign.photo_produit:
            try:
                padded_image_bytes = prepare_image_for_veo(campaign.photo_produit, bg_config=bg_config)
                image_b64 = base64.b64encode(padded_image_bytes).decode("utf-8")
            except Exception as exc:
                logger.warning("Failed to prepare Sora reference image: %s", exc)
                try:
                    with campaign.photo_produit.open("rb") as img_file:
                        image_b64 = base64.b64encode(img_file.read()).decode("utf-8")
                except Exception:
                    pass

        result = start_openai_video(prompt, size="1280x720", image_b64=image_b64, seconds=source_duration)
        if result.get("error"):
            balances = _refund_sora_credit(request.user, source_duration)
            return JsonResponse({
                "error": f"Impossible de démarrer Sora : {result['error']}",
                "sora_refunded": True,
                "balances": balances,
            }, status=500)

        if not isinstance(content.raw_json, dict):
            content.raw_json = {}
        content.raw_json["music_style"] = music_style
        content.raw_json["duration"] = 15
        content.raw_json["bg_config"] = bg_config
        content.raw_json["style_preset"] = style_preset
        content.raw_json["video_operation_name"] = result["operation_name"]
        content.raw_json["video_provider"] = "openai"
        content.raw_json["video_model"] = getattr(settings, "OPENAI_VIDEO_MODEL", "sora-2")
        content.raw_json["video_mode"] = "sora_premium"
        content.raw_json["video_prompt"] = prompt
        content.raw_json["video_started_at"] = timezone.now().isoformat()
        content.raw_json["sora_reserved_seconds"] = source_duration
        content.raw_json["sora_credit_refunded"] = False
        content.raw_json.pop("video_local_status", None)
        content.raw_json.pop("video_local_error", None)
        content.ad_video_url = ""
        content.save(update_fields=["ad_video_url", "raw_json"])

        return JsonResponse({
            "operation_name": result["operation_name"],
            "prompt": prompt,
            "provider": "openai",
            "mode": "sora_premium",
            "sora_seconds": source_duration,
            "balances": balances,
        })


class PollAdVideoView(PaidAdGenRequiredMixin, View):
    allow_after_trial = True
    """
    GET /pub/api/campaign/<pk>/generate-video/poll/
    Vérifie le statut et sauvegarde le résultat final de la vidéo.
    """
    def get(self, request, pk):
        campaign = get_object_or_404(AdCampaign, pk=pk, user=request.user)
        try:
            content = campaign.content
        except AdContent.DoesNotExist:
            return JsonResponse({"error": "Contenu de campagne manquant."}, status=400)

        operation_name = request.GET.get("operation_name")
        if not operation_name:
            return JsonResponse({"error": "Nom de l'opération manquant."}, status=400)

        if operation_name.startswith("studio:"):
            from .models import StudioUsage
            job_id = operation_name.removeprefix("studio:")
            if not job_id.isdigit():
                return JsonResponse({"error": "Opération invalide."}, status=400)
            job = get_object_or_404(StudioUsage, pk=int(job_id), user=request.user, campaign=campaign, resource="video")
            if job.status == "consumed":
                return JsonResponse({"done": True, "video_url": job.payload.get("video_url", "")})
            if job.status in {"released", "failed"}:
                return JsonResponse({"error": job.payload.get("error", "Le montage a échoué.")}, status=500)
            return JsonResponse({"done": False, "status": job.status})

        stored_operation = (content.raw_json or {}).get("video_operation_name")
        if stored_operation != operation_name:
            return JsonResponse({"error": "Cette opération ne correspond pas à la campagne."}, status=404)

        if operation_name.startswith("local:"):
            raw_json = content.raw_json if isinstance(content.raw_json, dict) else {}
            if content.ad_video_url:
                return JsonResponse({"done": True, "video_url": content.ad_video_url})
            if raw_json.get("video_local_status") == "failed":
                return JsonResponse({"error": raw_json.get("video_local_error", "La composition vidéo a échoué.")}, status=500)
            if raw_json.get("video_local_status") not in {"queued", "rendering"}:
                raw_json["video_operation_name"] = operation_name
                raw_json["video_local_status"] = "queued"
                raw_json.pop("video_local_error", None)
                content.raw_json = raw_json
                content.save(update_fields=["raw_json"])
                _start_local_video_render(campaign.pk, request.user.pk, operation_name)
            return JsonResponse({"done": False, "status": raw_json.get("video_local_status", "queued")})

        raw_json = content.raw_json if isinstance(content.raw_json, dict) else {}
        is_sora_premium = raw_json.get("video_mode") == "sora_premium"

        result = _check_ad_video_status(operation_name)

        if result.get("error"):
            # Echec definitif : on nettoie l'operation morte pour eviter qu'un
            # rechargement de page ne relance indefiniment le meme job en panne.
            raw_json.pop("video_operation_name", None)
            raw_json["video_mode"] = None
            error_message = result["error"]
            if is_sora_premium and raw_json.get("sora_credit_refunded") is not True:
                seconds = raw_json.get("sora_reserved_seconds", 4)
                balances = _refund_sora_credit(request.user, seconds)
                raw_json["sora_credit_refunded"] = True
                raw_json["sora_refunded_at"] = timezone.now().isoformat()
                content.raw_json = raw_json
                content.save(update_fields=["raw_json"])
                return JsonResponse({
                    "error": f"{error_message} Crédit Sora remboursé automatiquement.",
                    "sora_refunded": True,
                    "balances": balances,
                }, status=500)
            content.raw_json = raw_json
            content.save(update_fields=["raw_json"])
            return JsonResponse({"error": error_message}, status=500)

        if not result.get("done"):
            return JsonResponse({"done": False})

        # Vidéo terminée avec succès !
        video_url = result["video_url"]
        
        # Récupérer la durée, le style de musique et autres configurations
        music_style = "piano"
        duration = 15.0
        if isinstance(content.raw_json, dict):
            music_style = content.raw_json.get("music_style", "piano")
            duration = 15.0
        video_url = add_voiceover_to_video(video_url, "bg_music", campaign.pk, music_style=music_style, duration=duration)
            
        content.ad_video_url = video_url
        if isinstance(content.raw_json, dict):
            content.raw_json.pop("video_operation_name", None)
            content.raw_json["video_completed_at"] = timezone.now().isoformat()
            if is_sora_premium:
                content.raw_json["video_provider"] = "openai"
                content.raw_json["video_model"] = getattr(settings, "OPENAI_VIDEO_MODEL", "sora-2")
        content.save(update_fields=["ad_video_url", "raw_json"])

        quota_service = QuotaService()
        if not is_sora_premium:
            quota_service.increment_usage(request.user, "image")

        return JsonResponse({
            "done": True,
            "video_url": video_url,
            "quota": quota_service.get_remaining(request.user)
        })


class DownloadVideoView(PaidAdGenRequiredMixin, View):
    allow_after_trial = True
    """
    Télécharge le fichier de la vidéo finale générée pour la campagne.
    Redirige directement vers l'URL statique du fichier média pour libérer
    les workers Django et laisser Nginx/le serveur web externe servir le fichier.
    """
    def get(self, request, pk):
        campaign = get_object_or_404(AdCampaign, pk=pk, user=request.user)
        try:
            content = campaign.content
            if not content.ad_video_url:
                return HttpResponse("Aucune vidéo publicitaire disponible pour cette campagne.", status=404)
            return redirect(content.ad_video_url)
        except Exception as e:
            logger.error(f"[DownloadVideoView] Erreur : {e}")
            return HttpResponse("Erreur lors de la tentative de téléchargement.", status=500)
