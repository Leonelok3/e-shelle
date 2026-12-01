import uuid
from pathlib import Path

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.db import models
from django.utils import timezone
from django.core.exceptions import ValidationError


def film_storage():
    return FileSystemStorage(
        location=getattr(settings, "ADGEN_FILM_MEDIA_ROOT", None)
        or Path(settings.MEDIA_ROOT).parent / "private_adgen_films",
    )


def film_asset(instance, filename):
    return f"film/{uuid.uuid4().hex}{Path(filename).suffix.lower()}"


class FilmAccess(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="film_access")
    enabled = models.BooleanField(default=True)
    video_seconds = models.PositiveIntegerField(default=0, verbose_name="Secondes vidéo restantes")
    voice_characters = models.PositiveIntegerField(default=0, verbose_name="Caractères de voix restants")
    script_requests = models.PositiveIntegerField(default=0, verbose_name="Appels de scénario restants")

    def __str__(self):
        return str(self.user)


class FilmAvatar(models.Model):
    name = models.CharField(max_length=70, unique=True)
    look = models.TextField(max_length=750, verbose_name="Apparence et costume")
    pronunciation = models.CharField(max_length=200, blank=True, verbose_name="Prononciation et indications de voix")
    portrait = models.ImageField(storage=film_storage, upload_to=film_asset)
    voice = models.CharField(max_length=20, default="nova")
    consent_confirmed = models.BooleanField(default=False, verbose_name="Droits d’utilisation et d’envoi confirmés")
    published = models.BooleanField(default=False, verbose_name="Disponible dans la bibliothèque")

    class Meta:
        ordering = ("name",)

    def clean(self):
        if self.published and not self.consent_confirmed:
            raise ValidationError({"consent_confirmed": "Confirmez les droits avant de publier cet avatar."})

    def __str__(self):
        return self.name


class FilmProject(models.Model):
    class Kind(models.TextChoices):
        FILM = "film", "Film"
        SERIES = "series", "Série"

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="film_projects")
    title = models.CharField(max_length=140)
    kind = models.CharField(max_length=8, choices=Kind.choices)
    brief = models.TextField(max_length=4000)
    language = models.CharField(max_length=48, default="Français")
    continuity = models.TextField(max_length=3000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.title


class FilmCharacter(models.Model):
    project = models.ForeignKey(FilmProject, on_delete=models.CASCADE, related_name="characters")
    name = models.CharField(max_length=70)
    description = models.TextField(max_length=800)
    reference = models.ImageField(storage=film_storage, upload_to=film_asset, blank=True)
    voice_profile = models.ForeignKey("audio_studio.VoiceProfile", on_delete=models.SET_NULL, null=True, blank=True)
    openai_voice = models.CharField(max_length=20, default="nova")
    avatar = models.ForeignKey(FilmAvatar, on_delete=models.PROTECT, null=True, blank=True)
    pronunciation = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ("pk",)
        constraints = [models.UniqueConstraint(fields=["project", "name"], name="adgen_film_cast_name")]

    def __str__(self):
        return self.name


class FilmEpisode(models.Model):
    class State(models.TextChoices):
        DRAFT = "draft", "Brouillon"
        WRITING = "writing", "Scénario en cours"
        SCRIPT_REVIEW = "script_review", "Scénario à valider"
        PRODUCTION = "production", "Production en cours"
        REVIEW = "review", "Prises à valider"
        ASSEMBLY = "assembly", "Montage en cours"
        PAUSED = "paused", "En pause"
        FAILED = "failed", "À reprendre"
        DONE = "done", "Prêt à télécharger"

    project = models.ForeignKey(FilmProject, on_delete=models.CASCADE, related_name="episodes")
    number = models.PositiveSmallIntegerField(default=1)
    title = models.CharField(max_length=140)
    direction = models.TextField(max_length=2000, blank=True)
    duration = models.PositiveSmallIntegerField(help_text="Durée cible en secondes")
    state = models.CharField(max_length=16, choices=State.choices, default=State.DRAFT)
    scheduled_for = models.DateTimeField(null=True, blank=True)
    next_step_at = models.DateTimeField(default=timezone.now, db_index=True)
    automatic = models.BooleanField(default=False)
    subtitle_language = models.CharField(max_length=48, blank=True)
    max_video_seconds = models.PositiveIntegerField(default=0)
    video_seconds_used = models.PositiveIntegerField(default=0)
    max_voice_characters = models.PositiveIntegerField(default=0)
    voice_characters_used = models.PositiveIntegerField(default=0)
    lease_until = models.DateTimeField(null=True, blank=True)
    lease_token = models.UUIDField(null=True, blank=True)
    inflight = models.CharField(max_length=24, blank=True)
    resume_state = models.CharField(max_length=16, blank=True)
    error = models.CharField(max_length=350, blank=True)
    master = models.FileField(storage=film_storage, upload_to=film_asset, blank=True)
    teaser = models.FileField(storage=film_storage, upload_to=film_asset, blank=True)
    subtitles = models.FileField(storage=film_storage, upload_to=film_asset, blank=True)
    translated_subtitles = models.FileField(storage=film_storage, upload_to=film_asset, blank=True)
    music = models.ForeignKey("audio_studio.MusicTrackJob", on_delete=models.SET_NULL, null=True, blank=True)
    take_job = models.ForeignKey("FilmTake", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ("number",)
        constraints = [models.UniqueConstraint(fields=["project", "number"], name="adgen_film_episode_number")]


class FilmScene(models.Model):
    episode = models.ForeignKey(FilmEpisode, on_delete=models.CASCADE, related_name="scenes")
    number = models.PositiveSmallIntegerField()
    title = models.CharField(max_length=140)
    outline = models.TextField(max_length=1100)
    continuity = models.TextField(max_length=800, blank=True)
    written = models.BooleanField(default=False)
    setting = models.CharField(max_length=500, blank=True, verbose_name="Décor et lumière")
    reference = models.ImageField(storage=film_storage, upload_to=film_asset, blank=True, verbose_name="Image du décor")

    class Meta:
        ordering = ("number",)
        constraints = [models.UniqueConstraint(fields=["episode", "number"], name="adgen_film_scene_number")]


class FilmShot(models.Model):
    class Engine(models.TextChoices):
        SEEDANCE = "seedance", "Higgsfield · Seedance 2.5"
        KLING = "kling", "Higgsfield · Kling 4.0"
        HEYGEN = "heygen", "HeyGen · Avatar 6"

    scene = models.ForeignKey(FilmScene, on_delete=models.CASCADE, related_name="shots")
    number = models.PositiveSmallIntegerField()
    duration = models.PositiveSmallIntegerField()
    trim_to = models.PositiveSmallIntegerField(null=True, blank=True)
    direction = models.TextField(max_length=1800)
    dialogue = models.TextField(max_length=240, blank=True)
    caption = models.TextField(max_length=240, blank=True)
    speaker = models.ForeignKey(FilmCharacter, on_delete=models.SET_NULL, null=True, blank=True)
    references = models.ManyToManyField(FilmCharacter, blank=True, related_name="film_shots")
    engine = models.CharField(max_length=12, choices=Engine.choices, default=Engine.SEEDANCE)
    voice = models.ForeignKey("audio_studio.VoiceOverJob", on_delete=models.SET_NULL, null=True, blank=True)
    segment = models.FileField(storage=film_storage, upload_to=film_asset, blank=True)
    selected_take = models.ForeignKey("FilmTake", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    revision = models.PositiveIntegerField(default=1)
    rerender = models.BooleanField(default=False)

    class Meta:
        ordering = ("scene__number", "number")
        constraints = [models.UniqueConstraint(fields=["scene", "number"], name="adgen_film_shot_number")]

    @property
    def play_duration(self):
        return self.trim_to or self.duration


class FilmTake(models.Model):
    class Kind(models.TextChoices):
        STANDARD = "standard", "Génération directe"
        DRAFT = "draft", "Brouillon 480p"
        FINAL = "final", "Finalisation 1080p"

    class State(models.TextChoices):
        QUEUED = "queued", "Programmée"
        SUBMITTING = "submitting", "Envoi à vérifier"
        PENDING = "pending", "En génération"
        READY = "ready", "Prête"
        FAILED = "failed", "Échec confirmé"

    shot = models.ForeignKey(FilmShot, on_delete=models.CASCADE, related_name="takes")
    engine = models.CharField(max_length=12, choices=FilmShot.Engine.choices)
    revision = models.PositiveIntegerField(default=1)
    state = models.CharField(max_length=12, choices=State.choices, default=State.SUBMITTING)
    request_id = models.CharField(max_length=70, blank=True)
    video = models.FileField(storage=film_storage, upload_to=film_asset, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    kind = models.CharField(max_length=8, choices=Kind.choices, default=Kind.STANDARD)
    source_draft = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="finalizations")
    quote_usd = models.DecimalField(max_digits=9, decimal_places=4, null=True, blank=True)
    charged_seconds = models.PositiveSmallIntegerField(default=0)
    review_notes = models.CharField(max_length=400, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-pk",)
