from datetime import timedelta
from io import BytesIO

from PIL import Image

from django import forms
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F, Max, Sum
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.cache import never_cache
from django.views.generic import TemplateView

from audio_studio.models import MusicTrackJob, VoiceOverJob, VoiceProfile

from .film_models import FilmAvatar, FilmCharacter, FilmEpisode, FilmProject, FilmScene, FilmShot, FilmTake
from .services.film_access import can_use_film
from .services.film_media import take_quote
from .services.film_production import RUNNABLE, review_state, shots_for


def available_avatars():
    return FilmAvatar.objects.filter(published=True, consent_confirmed=True)


def validate_reference(image):
    if image and hasattr(image, "image") and (
        image.size > 10 * 1024 * 1024 or image.image.format not in {"PNG", "JPEG", "WEBP"}
        or image.image.width * image.image.height > 25_000_000
    ):
        raise ValidationError("Choisissez une image JPEG, PNG ou WebP de 10 Mo maximum et de 25 mégapixels maximum.")
    return image


class ProjectForm(forms.ModelForm):
    class Meta:
        model = FilmProject
        fields = ("title", "kind", "brief", "language", "continuity")
        labels = {"title": "Titre", "kind": "Format", "brief": "Synopsis", "language": "Langue originale", "continuity": "Bible de continuité et prononciations"}
        widgets = {"brief": forms.Textarea(attrs={"rows": 4}), "continuity": forms.Textarea(attrs={"rows": 3})}


class CharacterForm(forms.ModelForm):
    consent = forms.BooleanField(required=False, label="Je suis autorisé à utiliser et envoyer ce portrait aux fournisseurs sélectionnés")

    class Meta:
        model = FilmCharacter
        fields = ("name", "description", "reference", "openai_voice", "voice_profile", "pronunciation")
        labels = {"name": "Nom", "description": "Apparence, costume et indications de jeu", "reference": "Image de référence", "voice_profile": "Voix personnelle Audio Studio", "pronunciation": "Nom écrit comme il doit être prononcé"}
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["voice_profile"].queryset = VoiceProfile.objects.filter(owner=user, is_active=True, consent_confirmed=True)
        self.fields["openai_voice"] = forms.ChoiceField(choices=VoiceOverJob.OpenAIVoice.choices, label="Voix standard")

    def clean_reference(self):
        return validate_reference(self.cleaned_data.get("reference"))

    def clean(self):
        values = super().clean()
        if values.get("reference") and not values.get("consent"):
            self.add_error("consent", "Confirmez l’autorisation d’utiliser et d’envoyer le portrait.")
        return values


class EpisodeForm(forms.Form):
    title = forms.CharField(label="Titre de la vidéo ou de l’épisode", max_length=140)
    minutes = forms.IntegerField(label="Durée en minutes", min_value=1, max_value=30, initial=1)
    direction = forms.CharField(label="Consignes propres à cet épisode", required=False, max_length=2000, widget=forms.Textarea(attrs={"rows": 3}))
    subtitle_language = forms.CharField(label="Langue des sous-titres traduits", required=False, max_length=48, widget=forms.TextInput(attrs={"placeholder": "Anglais"}))


class ProductionForm(forms.Form):
    scheduled_for = forms.DateTimeField(
        required=False, label="Date et heure de démarrage",
        widget=forms.DateTimeInput(format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local"}),
        help_text="Laissez vide pour démarrer dès que le worker est disponible.",
    )
    automatic = forms.BooleanField(required=False, label="Produire et assembler automatiquement après l’écriture")
    max_video_seconds = forms.IntegerField(min_value=0, max_value=7200, label="Plafond de secondes à commander aux fournisseurs vidéo")
    max_voice_characters = forms.IntegerField(min_value=0, max_value=100000, label="Plafond de caractères à envoyer aux fournisseurs de voix")
    music = forms.ModelChoiceField(queryset=MusicTrackJob.objects.none(), required=False, label="Ambiance Audio Studio")
    confirm = forms.BooleanField(label="J’autorise les appels facturables par les fournisseurs sélectionnés")

    def __init__(self, *args, episode, **kwargs):
        super().__init__(*args, **kwargs)
        self.episode = episode
        self.fields["music"].queryset = MusicTrackJob.objects.filter(
            user=episode.project.owner, status="done",
        ).exclude(audio_file="")

    def clean(self):
        values = super().clean()
        episode = self.episode
        for field, minimum in (
            ("max_video_seconds", episode.video_seconds_used),
            ("max_voice_characters", episode.voice_characters_used),
        ):
            if field in values and values[field] < minimum:
                self.add_error(field, "Le plafond doit couvrir la consommation déjà enregistrée.")
        if values.get("automatic") and values.get("max_video_seconds", 0) < episode.duration:
            self.add_error("max_video_seconds", "Le mode automatique nécessite au moins la durée prévue.")
        return values


class ShotForm(forms.ModelForm):
    class Meta:
        model = FilmShot
        fields = ("direction", "dialogue", "caption", "speaker", "references", "engine", "trim_to")
        labels = {
            "direction": "Description du plan", "dialogue": "Réplique ou narration", "caption": "Sous-titre traduit",
            "speaker": "Personnage qui parle", "references": "Personnages à l’image", "engine": "Moteur vidéo",
            "trim_to": "Couper à cette seconde dans le montage (facultatif)",
        }
        widgets = {key: forms.Textarea(attrs={"rows": 3}) for key in ("direction", "dialogue", "caption")}

    def __init__(self, *args, episode, **kwargs):
        super().__init__(*args, **kwargs)
        characters = episode.project.characters.all()
        self.fields["speaker"].queryset = characters
        self.fields["speaker"].empty_label = "Narrateur standard"
        self.fields["references"].queryset = characters

    def clean(self):
        values = super().clean()
        dialogue = values.get("dialogue", "")
        actor = values.get("speaker")
        refs = values.get("references")
        trim_to = values.get("trim_to")
        if trim_to is not None and not 1 <= trim_to <= self.instance.duration:
            self.add_error("trim_to", f"Choisissez une durée entre 1 et {self.instance.duration} secondes.")
        if len(dialogue.split()) > self.instance.duration * 3:
            self.add_error("dialogue", "Raccourcissez la réplique pour respecter la durée du plan.")
        if refs is not None and refs.count() > 6:
            self.add_error("references", "Choisissez six personnages au maximum.")
        if values.get("engine") == FilmShot.Engine.HEYGEN and not (actor and actor.reference and dialogue):
            self.add_error("engine", "HeyGen nécessite un personnage avec portrait et une réplique.")
        return values


@method_decorator(never_cache, name="dispatch")
class FilmTeamMixin(LoginRequiredMixin):
    access_denied_template = None

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and not can_use_film(request.user):
            if self.access_denied_template and request.method in {"GET", "HEAD"}:
                return render(request, self.access_denied_template, status=403)
            raise Http404
        return super().dispatch(request, *args, **kwargs)

    def projects(self):
        return FilmProject.objects.filter(owner=self.request.user)

    def episodes(self):
        return FilmEpisode.objects.filter(project__owner=self.request.user)


class FilmHomeView(FilmTeamMixin, TemplateView):
    template_name = "adgen/film/index.html"
    access_denied_template = "adgen/film/access_denied.html"

    def get_context_data(self, **kwargs):
        return {"projects": self.projects().order_by("-pk"), "form": kwargs.get("form") or ProjectForm(),
                "credit": getattr(self.request.user, "film_access", None), "has_avatars": available_avatars().exists()}

    def post(self, request):
        form = ProjectForm(request.POST)
        if not form.is_valid():
            return self.render_to_response(self.get_context_data(form=form), status=400)
        project = form.save(commit=False)
        project.owner = request.user
        project.save()
        return redirect("adgen:film_project", pk=project.pk)


def add_avatar(project, avatar):
    character, _ = project.characters.get_or_create(name=avatar.name, defaults={
        "description": avatar.look, "reference": avatar.portrait.name, "avatar": avatar,
        "pronunciation": avatar.pronunciation, "openai_voice": avatar.voice,
    })
    return character


class QuickClipForm(forms.Form):
    title = forms.CharField(max_length=140, label="Titre")
    avatar = forms.ModelChoiceField(queryset=FilmAvatar.objects.none(), label="Avatar de la bibliothèque")
    direction = forms.CharField(max_length=1500, widget=forms.Textarea(attrs={"rows": 4}), label="Scène, cadrage et mouvement")
    engine = forms.ChoiceField(choices=FilmShot.Engine.choices, label="Moteur")
    duration = forms.TypedChoiceField(coerce=int, choices=[(value, f"{value} secondes") for value in (5, 10, 15)], label="Durée")
    dialogue = forms.CharField(max_length=240, required=False, widget=forms.Textarea(attrs={"rows": 2}), label="Réplique ou voix-off")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["avatar"].queryset = available_avatars()

    def clean(self):
        values = super().clean()
        dialogue, duration = values.get("dialogue", ""), values.get("duration")
        if values.get("engine") == FilmShot.Engine.HEYGEN and not dialogue:
            self.add_error("dialogue", "Saisissez une réplique pour un avatar parlant.")
        if duration and len(dialogue.split()) > duration * 3:
            self.add_error("dialogue", "Raccourcissez la réplique pour tenir dans la durée.")
        return values


class FilmQuickView(FilmTeamMixin, TemplateView):
    template_name = "adgen/film/quick.html"

    def get_context_data(self, **kwargs):
        return {"form": kwargs.get("form") or QuickClipForm()}

    @transaction.atomic
    def post(self, request):
        form = QuickClipForm(request.POST)
        if not form.is_valid():
            return self.render_to_response(self.get_context_data(form=form), status=400)
        data = form.cleaned_data
        project = FilmProject.objects.create(
            owner=request.user, title=data["title"], kind=FilmProject.Kind.FILM, brief=data["direction"][:4000],
        )
        character = add_avatar(project, data["avatar"])
        episode = project.episodes.create(
            title=data["title"], duration=data["duration"], state=FilmEpisode.State.SCRIPT_REVIEW,
        )
        scene = episode.scenes.create(number=1, title=data["title"], outline=data["direction"][:1100], written=True)
        shot = scene.shots.create(
            number=1, duration=episode.duration, direction=data["direction"], dialogue=data["dialogue"],
            speaker=character if data["dialogue"] else None, engine=data["engine"],
        )
        shot.references.add(character)
        return redirect("adgen:film_episode", pk=episode.pk)


class FilmProjectView(FilmTeamMixin, TemplateView):
    template_name = "adgen/film/project.html"

    def get_context_data(self, **kwargs):
        return {
            "project": self.project, "episodes": self.project.episodes.all(), "characters": self.project.characters.all(),
            "episode_form": kwargs.get("episode_form") or EpisodeForm(),
            "character_form": kwargs.get("character_form") or CharacterForm(user=self.request.user),
            "bible_form": kwargs.get("bible_form") or ProjectForm(instance=self.project),
            "avatars": available_avatars(),
        }

    def get(self, request, pk):
        self.project = get_object_or_404(self.projects(), pk=pk)
        return super().get(request, pk=pk)

    @transaction.atomic
    def post(self, request, pk):
        self.project = project = get_object_or_404(self.projects().select_for_update(), pk=pk)
        action = request.POST.get("action")
        if action == "episode":
            form = EpisodeForm(request.POST)
            if not form.is_valid():
                return self.render_to_response(self.get_context_data(episode_form=form), status=400)
            number = project.episodes.aggregate(latest=Max("number"))["latest"] or 0
            if project.kind == FilmProject.Kind.FILM and number:
                messages.error(request, "Créez un projet Série pour programmer plusieurs épisodes.")
                return redirect("adgen:film_project", pk=pk)
            data = form.cleaned_data
            episode = project.episodes.create(number=number + 1, title=data["title"], duration=data["minutes"] * 60,
                                              direction=data["direction"], subtitle_language=data["subtitle_language"])
            return redirect("adgen:film_episode", pk=episode.pk)
        if project.episodes.filter(state__in=RUNNABLE).exists():
            messages.warning(request, "Attendez la fin de l’étape en cours pour modifier la bible du projet.")
        elif action == "avatar":
            avatar_id = request.POST.get("avatar", "")
            if not avatar_id.isascii() or not avatar_id.isdecimal() or len(avatar_id) > 18:
                raise Http404
            avatar = get_object_or_404(available_avatars(), pk=avatar_id)
            add_avatar(project, avatar)
        elif action == "character":
            form = CharacterForm(request.POST, request.FILES, user=request.user)
            if not form.is_valid():
                return self.render_to_response(self.get_context_data(character_form=form), status=400)
            if project.characters.filter(name__iexact=form.cleaned_data["name"]).exists():
                form.add_error("name", "Ce nom existe déjà dans le projet.")
                return self.render_to_response(self.get_context_data(character_form=form), status=400)
            character = form.save(commit=False)
            character.project = project
            character.save()
        elif action == "bible":
            form = ProjectForm(request.POST, instance=project)
            if not form.is_valid():
                return self.render_to_response(self.get_context_data(bible_form=form), status=400)
            if form.cleaned_data["kind"] == FilmProject.Kind.FILM and project.episodes.count() > 1:
                form.add_error("kind", "Ce projet contient plusieurs épisodes.")
                return self.render_to_response(self.get_context_data(bible_form=form), status=400)
            form.save()
        else:
            raise Http404
        return redirect("adgen:film_project", pk=pk)


class FilmEpisodeView(FilmTeamMixin, TemplateView):
    template_name = "adgen/film/episode.html"

    def get_context_data(self, **kwargs):
        episode = self.episode
        shots = list(shots_for(episode))
        priced_takes = FilmTake.objects.filter(shot__scene__episode=episode, charged_seconds__gt=0, quote_usd__isnull=False)
        seedance_cost = priced_takes.aggregate(total=Sum("quote_usd"))["total"]
        reviewed_duration = sum(
            shot.play_duration for shot in shots
            if shot.selected_take_id and shot.selected_take.reviewed_at and shot.selected_take.quote_usd is not None
        )
        scenes = list(episode.scenes.all())
        for scene in scenes:
            scene.display_shots = [shot for shot in shots if shot.scene_id == scene.pk]
        return {
            "episode": episode, "scenes": scenes, "ready_count": sum(bool(shot.selected_take_id) for shot in shots),
            "shot_count": len(shots), "running": episode.state in RUNNABLE, "zone": timezone.get_current_timezone_name(),
            "play_duration": sum(shot.play_duration for shot in shots),
            "seedance_cost": seedance_cost,
            "seedance_per_minute": seedance_cost * 60 / reviewed_duration if seedance_cost is not None and reviewed_duration else None,
            "form": kwargs.get("form") or ProductionForm(episode=episode, initial={
                "scheduled_for": timezone.localtime(episode.scheduled_for) if episode.scheduled_for else None,
                "max_video_seconds": episode.max_video_seconds or episode.duration,
                "max_voice_characters": episode.max_voice_characters or episode.duration * 12,
                "automatic": episode.automatic, "music": episode.music_id,
            }),
        }

    def get(self, request, pk):
        self.episode = get_object_or_404(self.episodes().select_related("project"), pk=pk)
        return super().get(request, pk=pk)

    @transaction.atomic
    def post(self, request, pk):
        self.episode = episode = get_object_or_404(self.episodes().select_for_update(), pk=pk)
        if episode.lease_until and episode.lease_until > timezone.now():
            messages.warning(request, "Une opération est en cours. Réessayez après cette étape.")
            return redirect("adgen:film_episode", pk=pk)
        action = request.POST.get("action")
        if action == "program" and episode.state == FilmEpisode.State.DRAFT:
            return self.save_production(request, FilmEpisode.State.WRITING)
        if action == "configure" and episode.state not in RUNNABLE:
            return self.save_production(request, episode.state)
        next_state = {
            ("produce", FilmEpisode.State.SCRIPT_REVIEW): FilmEpisode.State.PRODUCTION,
            ("assemble", FilmEpisode.State.REVIEW): FilmEpisode.State.ASSEMBLY,
            ("assemble", FilmEpisode.State.DONE): FilmEpisode.State.ASSEMBLY,
        }.get((action, episode.state))
        if action == "pause" and episode.state in RUNNABLE:
            episode.resume_state = episode.state
            episode.state = FilmEpisode.State.PAUSED
            episode.save(update_fields=["state", "resume_state"])
            return redirect("adgen:film_episode", pk=pk)
        if action == "retry" and episode.state in {FilmEpisode.State.FAILED, FilmEpisode.State.PAUSED}:
            if request.POST.get("confirm_retry") != "yes":
                messages.error(request, "Vérifiez l’historique et confirmez la reprise.")
                return redirect("adgen:film_episode", pk=pk)
            next_state = episode.resume_state if episode.resume_state in RUNNABLE else None
        if not next_state:
            raise Http404
        if episode.take_job_id and action in {"produce", "assemble"}:
            messages.error(request, "Terminez ou écartez la prise programmée avant de lancer le reste de l’épisode.")
            return redirect("adgen:film_episode", pk=pk)
        if action == "produce" and episode.max_video_seconds == 0:
            messages.error(request, "Enregistrez d’abord le plafond vidéo et l’autorisation de production.")
            return redirect("adgen:film_episode", pk=pk)
        episode.state = next_state
        episode.next_step_at = max(episode.scheduled_for or timezone.now(), timezone.now())
        episode.error = ""
        episode.save(update_fields=["state", "next_step_at", "error"])
        return redirect("adgen:film_episode", pk=pk)

    def save_production(self, request, state):
        episode = self.episode
        form = ProductionForm(request.POST, episode=episode)
        if not form.is_valid():
            return self.render_to_response(self.get_context_data(form=form), status=400)
        for attr in ("scheduled_for", "max_video_seconds", "max_voice_characters", "automatic", "music"):
            setattr(episode, attr, form.cleaned_data[attr])
        episode.next_step_at = max(episode.scheduled_for or timezone.now(), timezone.now())
        episode.state = state
        episode.save(update_fields=["scheduled_for", "max_video_seconds", "max_voice_characters", "automatic", "music", "next_step_at", "state"])
        return redirect("adgen:film_episode", pk=episode.pk)


class FilmAvatarPortraitView(FilmTeamMixin, View):
    def get(self, request, pk):
        avatar = get_object_or_404(available_avatars(), pk=pk)
        try:
            with avatar.portrait.open("rb") as source, Image.open(source) as image:
                image.thumbnail((400, 400))
                preview = BytesIO()
                image.convert("RGB").save(preview, "JPEG", quality=85)
                preview.seek(0)
            return FileResponse(preview, content_type="image/jpeg")
        except (OSError, ValueError):
            raise Http404 from None


class SceneForm(forms.ModelForm):
    consent = forms.BooleanField(required=False, label="J’autorise l’usage et l’envoi de cette image aux fournisseurs sélectionnés")

    class Meta:
        model = FilmScene
        fields = ("title", "outline", "continuity", "setting", "reference")
        labels = {"title": "Titre de la scène", "outline": "Intention de la scène", "continuity": "Raccords à respecter"}
        widgets = {"outline": forms.Textarea(attrs={"rows": 3}), "continuity": forms.Textarea(attrs={"rows": 3}),
                   "reference": forms.FileInput}

    def clean_reference(self):
        reference = self.cleaned_data.get("reference")
        return validate_reference(reference)

    def clean(self):
        values = super().clean()
        if self.files.get("reference") and not values.get("consent"):
            self.add_error("consent", "Confirmez les droits d’utilisation et d’envoi du décor.")
        return values


class FilmSceneView(FilmTeamMixin, TemplateView):
    template_name = "adgen/film/scene.html"

    def get_context_data(self, **kwargs):
        return {"episode": self.episode, "scene": self.scene, "shots": shots_for(self.episode).filter(scene=self.scene),
                "editable": self.episode.state not in RUNNABLE, "form": kwargs.get("form") or SceneForm(instance=self.scene)}

    def get(self, request, pk, scene_pk):
        self.episode = get_object_or_404(self.episodes(), pk=pk)
        self.scene = get_object_or_404(self.episode.scenes, pk=scene_pk)
        return super().get(request, pk=pk, scene_pk=scene_pk)

    @transaction.atomic
    def post(self, request, pk, scene_pk):
        self.episode = episode = get_object_or_404(self.episodes().select_for_update(), pk=pk)
        self.scene = scene = get_object_or_404(episode.scenes, pk=scene_pk)
        if episode.state in RUNNABLE or (episode.lease_until and episode.lease_until > timezone.now()):
            messages.warning(request, "Mettez la production en pause avant de modifier les raccords.")
            return redirect("adgen:film_scene", pk=pk, scene_pk=scene_pk)
        form = SceneForm(request.POST, request.FILES, instance=scene)
        if not form.is_valid():
            return self.render_to_response(self.get_context_data(form=form), status=400)
        if {"reference", "setting", "continuity"}.intersection(form.changed_data):
            if FilmTake.objects.filter(shot__scene=scene, revision=F("shot__revision"), state__in=(
                FilmTake.State.QUEUED, FilmTake.State.SUBMITTING, FilmTake.State.PENDING,
            )).exists():
                messages.warning(request, "Terminez les prises en cours avant de changer le décor ou les raccords.")
                return redirect("adgen:film_scene", pk=pk, scene_pk=scene_pk)
            scene.shots.update(revision=F("revision") + 1, selected_take=None, segment="", rerender=False)
            if scene.written:
                episode.state = FilmEpisode.State.SCRIPT_REVIEW
                episode.save(update_fields=["state"])
        form.save()
        return redirect("adgen:film_scene", pk=pk, scene_pk=scene_pk)


class FilmShotView(FilmTeamMixin, TemplateView):
    template_name = "adgen/film/shot.html"

    def get_context_data(self, **kwargs):
        return {
            "shot": self.shot, "episode": self.episode, "takes": self.shot.takes.all(),
            "editable": self.episode.state not in RUNNABLE,
            "form": kwargs.get("form") or ShotForm(instance=self.shot, episode=self.episode),
            "draft_quote": take_quote(self.shot.engine, FilmTake.Kind.DRAFT, self.shot.duration),
            "final_quote": take_quote(self.shot.engine, FilmTake.Kind.FINAL, self.shot.duration),
        }

    def get(self, request, pk, shot_pk):
        self.episode = get_object_or_404(self.episodes(), pk=pk)
        self.shot = get_object_or_404(shots_for(self.episode), pk=shot_pk)
        return super().get(request, pk=pk, shot_pk=shot_pk)

    @transaction.atomic
    def post(self, request, pk, shot_pk):
        self.episode = episode = get_object_or_404(self.episodes().select_for_update(), pk=pk)
        self.shot = shot = get_object_or_404(shots_for(episode), pk=shot_pk)
        if episode.state in RUNNABLE or (episode.lease_until and episode.lease_until > timezone.now()):
            messages.warning(request, "Les plans se modifient pendant la relecture ou après une mise en attente.")
            return redirect("adgen:film_shot", pk=pk, shot_pk=shot_pk)
        action = request.POST.get("action")
        if action in {"draft", "finalize"}:
            return self.queue_take(request, episode, shot, action)
        if action == "save":
            form = ShotForm(request.POST, episode=episode, instance=shot)
            if not form.is_valid():
                return self.render_to_response(self.get_context_data(form=form), status=400)
            if form.has_changed():
                media_fields = {"direction", "dialogue", "speaker", "references", "engine"}
                if media_fields.intersection(form.changed_data):
                    if shot.takes.filter(revision=shot.revision, state__in=(FilmTake.State.QUEUED, FilmTake.State.SUBMITTING, FilmTake.State.PENDING)).exists():
                        messages.warning(request, "Une prise utilise encore ce plan. Reprenez le suivi avant de changer ses médias.")
                        return redirect("adgen:film_shot", pk=pk, shot_pk=shot_pk)
                    shot.revision += 1
                    shot.selected_take = None
                    shot.segment = ""
                    shot.rerender = False
                if "trim_to" in form.changed_data:
                    shot.segment = ""
                if {"dialogue", "speaker"}.intersection(form.changed_data):
                    shot.voice = None
                form.save()
        elif action == "select":
            take_pk = request.POST.get("take", "")
            if not take_pk.isascii() or not take_pk.isdecimal() or len(take_pk) > 18:
                raise Http404
            take = get_object_or_404(shot.takes.exclude(video="").exclude(kind=FilmTake.Kind.DRAFT), pk=take_pk, state=FilmTake.State.READY, revision=shot.revision)
            notes = request.POST.get("review_notes", "").strip()
            if len(notes) > 400:
                messages.error(request, "Limitez vos notes de contrôle à 400 caractères.")
                return redirect("adgen:film_shot", pk=pk, shot_pk=shot_pk)
            take.review_notes = notes
            take.reviewed_at = timezone.now()
            take.save(update_fields=["review_notes", "reviewed_at"])
            if shot.selected_take_id == take.pk:
                return redirect("adgen:film_shot", pk=pk, shot_pk=shot_pk)
            shot.selected_take = take
            shot.rerender = False
            shot.segment = ""
            shot.save(update_fields=["selected_take", "segment", "rerender"])
        elif action == "regenerate":
            if request.POST.get("confirm_retake") != "yes" or not shot.takes.exists() or episode.take_job_id:
                raise Http404
            latest = shot.takes.filter(revision=shot.revision).first()
            if latest and latest.state in {FilmTake.State.SUBMITTING, FilmTake.State.PENDING}:
                messages.warning(request, "Vérifiez la prise en cours avant de commander une nouvelle génération.")
                return redirect("adgen:film_shot", pk=pk, shot_pk=shot_pk)
            shot.rerender = True
            shot.selected_take = None
            shot.segment = ""
            shot.save(update_fields=["rerender", "selected_take", "segment"])
            episode.state = FilmEpisode.State.PRODUCTION
            episode.next_step_at = timezone.now()
            episode.error = ""
            episode.save(update_fields=["state", "next_step_at", "error"])
            return redirect("adgen:film_episode", pk=pk)
        elif action == "abandon_uncertain":
            if request.POST.get("confirm_abandon") != "yes":
                raise Http404
            latest = shot.takes.filter(revision=shot.revision).first()
            if not latest or latest.state != FilmTake.State.SUBMITTING:
                raise Http404
            latest.state = FilmTake.State.FAILED
            latest.save(update_fields=["state"])
            if episode.take_job_id == latest.pk:
                episode.take_job = None
                episode.state = review_state(shots_for(episode))
                episode.error = ""
                episode.save(update_fields=["state", "take_job", "error"])
            messages.warning(request, "Prise écartée du projet. Les secondes restent comptées pour couvrir un éventuel débit.")
        elif action == "clear_take":
            take = episode.take_job
            if not take or take.shot_id != shot.pk or take.state not in {FilmTake.State.QUEUED, FilmTake.State.FAILED}:
                raise Http404
            if take.state == FilmTake.State.QUEUED:
                take.state = FilmTake.State.FAILED
                take.save(update_fields=["state"])
            episode.take_job = None
            episode.state = review_state(shots_for(episode))
            episode.error = ""
            episode.save(update_fields=["take_job", "state", "error"])
        elif action in {"up", "down"}:
            adjacent_number = shot.number + (1 if action == "down" else -1)
            adjacent = shot.scene.shots.filter(number=adjacent_number).first()
            if adjacent:
                current = shot.number
                shot.scene.shots.filter(pk=shot.pk).update(number=0)
                shot.scene.shots.filter(pk=adjacent.pk).update(number=current)
                shot.scene.shots.filter(pk=shot.pk).update(number=adjacent_number)
        else:
            raise Http404
        if episode.state == FilmEpisode.State.DONE:
            episode.state = FilmEpisode.State.REVIEW
        if (episode.state == FilmEpisode.State.REVIEW and shots_for(episode).filter(selected_take__isnull=True).exists()):
            episode.state = FilmEpisode.State.SCRIPT_REVIEW
        if episode.state == FilmEpisode.State.PAUSED and episode.resume_state == FilmEpisode.State.ASSEMBLY and not shot.selected_take_id:
            episode.resume_state = FilmEpisode.State.PRODUCTION
        episode.save(update_fields=["state", "resume_state"])
        return redirect("adgen:film_shot", pk=pk, shot_pk=shot_pk)

    def queue_take(self, request, episode, shot, action):
        url = redirect("adgen:film_shot", pk=episode.pk, shot_pk=shot.pk)
        if request.POST.get("confirm_take") != "yes" or shot.engine != FilmShot.Engine.SEEDANCE or not shot.scene.written:
            raise Http404
        if episode.take_job_id or shot.takes.filter(revision=shot.revision, state__in=(
            FilmTake.State.QUEUED, FilmTake.State.PENDING, FilmTake.State.SUBMITTING,
        )).exists():
            messages.warning(request, "Une demande est déjà en cours.")
            return url
        draft = None
        kind = FilmTake.Kind.DRAFT
        if action == "finalize":
            take_pk = request.POST.get("take", "")
            if not take_pk.isascii() or not take_pk.isdecimal() or len(take_pk) > 18:
                raise Http404
            draft = get_object_or_404(
                shot.takes.exclude(request_id=""), pk=take_pk, kind=kind,
                revision=shot.revision, state=FilmTake.State.READY,
            )
            if draft.created_at <= timezone.now() - timedelta(days=7) or draft.finalizations.exclude(state=FilmTake.State.FAILED).exists():
                messages.warning(request, "Ce brouillon est expiré ou une finalisation existe déjà.")
                return url
            kind = FilmTake.Kind.FINAL
        if episode.video_seconds_used + shot.duration > episode.max_video_seconds:
            messages.error(request, "Le plafond vidéo de cet épisode doit couvrir cette demande supplémentaire.")
            return url
        episode.take_job = FilmTake.objects.create(
            shot=shot, revision=shot.revision, engine=shot.engine, state=FilmTake.State.QUEUED,
            kind=kind, source_draft=draft,
        )
        episode.state = FilmEpisode.State.PRODUCTION
        episode.error = ""
        episode.next_step_at = timezone.now()
        episode.save(update_fields=["state", "take_job", "error", "next_step_at"])
        return url


class FilmDownloadView(FilmTeamMixin, View):
    def get(self, request, pk, asset, take_pk=None):
        episode = get_object_or_404(self.episodes(), pk=pk)
        if take_pk is not None:
            take = get_object_or_404(
                FilmTake.objects.exclude(video=""), pk=take_pk, shot__scene__episode=episode, state=FilmTake.State.READY,
            )
            field, name, content_type = take.video, "prise.mp4", "video/mp4"
        else:
            file_types = {
                "master": ("master.mp4", "video/mp4"), "teaser": ("extrait-vertical.mp4", "video/mp4"),
                "subtitles": ("sous-titres.srt", "text/plain; charset=utf-8"),
                "translated_subtitles": ("sous-titres-traduits.srt", "text/plain; charset=utf-8"),
            }
            if asset not in file_types:
                raise Http404
            field = getattr(episode, asset)
            name, content_type = file_types[asset]
        if not field:
            raise Http404
        try:
            return FileResponse(field.open("rb"), filename=name, content_type=content_type, as_attachment=take_pk is None)
        except FileNotFoundError:
            raise Http404 from None
