from django.db import models
from django.contrib.auth import get_user_model
from django.utils import timezone

User = get_user_model()

GERMAN_LEVEL_CHOICES = [
    ("A1", "A1"),
    ("A2", "A2"),
    ("B1", "B1"),
    ("B2", "B2"),
    ("C1", "C1"),
    ("C2", "C2"),
]


class GermanExam(models.Model):
    """
    Parcours / examen d'allemand :
    - Goethe, telc, TestDaF, DSH, général / visa...
    - associé à un niveau CECR (A1–C2).
    """
    EXAM_TYPES = [
        ("GOETHE", "Goethe-Zertifikat"),
        ("OSD", "ÖSD"),
        ("TELC", "telc Deutsch"),
        ("TESTDAF", "TestDaF"),
        ("DSH", "DSH"),
        ("DSD", "DSD"),
        ("STUDIENKOLLEG", "Studienkolleg"),
        ("UNICERT", "UNIcert®"),
        ("DTZ", "DTZ"),
        ("DTB", "DTB"),
        ("OIF", "ÖIF"),
        ("FIDE", "fide"),
        ("SDS", "SDS suisse"),
        ("KDE", "KDE Zürich"),
        ("FSP", "Fachsprachprüfung"),
        ("ECL", "ECL"),
        ("ONSET", "onSET"),
        ("GENERAL", "Général / Visa"),
        ("INTEGRATION", "Test d'intégration"),
    ]
    AUDIENCES = [
        ("general", "Allemand général"),
        ("school", "Enfants et adolescents"),
        ("study", "Études supérieures"),
        ("work", "Travail et formation"),
        ("health", "Santé et soins"),
        ("integration", "Vie quotidienne et intégration"),
        ("placement", "Test de placement"),
    ]

    title = models.CharField(max_length=255)
    slug = models.SlugField(unique=True)
    short_description = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    exam_type = models.CharField(max_length=20, choices=EXAM_TYPES, default="GENERAL")
    level = models.CharField(max_length=2, choices=GERMAN_LEVEL_CHOICES)
    level_floor = models.CharField(max_length=2, choices=GERMAN_LEVEL_CHOICES, blank=True)
    audience = models.CharField(max_length=16, choices=AUDIENCES, default="general")
    official_url = models.URLField(max_length=400, blank=True)
    guided_practice = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    @property
    def level_label(self):
        if self.level_floor and self.level_floor != self.level:
            return f"{self.level_floor}–{self.level}"
        return self.level

    def __str__(self):
        return f"{self.title} ({self.level})"


class GermanLesson(models.Model):
    """
    Leçon de cours pour un examen donné.
    """
    SKILL_CHOICES = [
        ("HOREN", "Hören (Compréhension orale)"),
        ("LESEN", "Lesen (Compréhension écrite)"),
        ("SPRECHEN", "Sprechen (Expression orale)"),
        ("SCHREIBEN", "Schreiben (Expression écrite)"),
        ("GRAMMATIK", "Grammatik"),
        ("WORTSCHATZ", "Wortschatz (Vocabulaire)"),
    ]

    exam = models.ForeignKey(
        GermanExam,
        on_delete=models.CASCADE,
        related_name="lessons",
    )
    title = models.CharField(max_length=255)
    skill = models.CharField(max_length=20, choices=SKILL_CHOICES, default="GRAMMATIK")
    order = models.PositiveIntegerField(default=1)
    intro = models.TextField(blank=True)
    content = models.TextField(
        help_text="Contenu de la leçon (texte, explications, exemples). "
                  "Tu peux mettre du HTML simple ou du Markdown."
    )
    audio_url = models.CharField(
        max_length=500,
        blank=True,
        default="",
        help_text="Chemin relatif MEDIA vers le fichier audio (généré par TTS pour HÖREN).",
    )
    listening_script = models.TextField(blank=True)
    practice_prompt = models.TextField(blank=True)

    class Meta:
        ordering = ["exam", "order"]

    def __str__(self):
        return f"{self.exam.title} – {self.title}"


class GermanCompetencyTag(models.Model):
    """
    Tag de compétence granulaire pour le Goethe-Zertifikat.
    ex: 'Trennbare Verben', 'Konjunktiv II', 'Präpositionen mit Dativ',
        'Satzstellung im Nebensatz', 'Wortbildung'
    """
    SKILL_CHOICES = [
        ("HOREN",     "Hören (Compréhension orale)"),
        ("LESEN",     "Lesen (Compréhension écrite)"),
        ("SCHREIBEN", "Schreiben (Expression écrite)"),
        ("SPRECHEN",  "Sprechen (Expression orale)"),
        ("GRAMMATIK", "Grammatik"),
        ("WORTSCHATZ","Wortschatz"),
    ]
    skill       = models.CharField(max_length=20, choices=SKILL_CHOICES)
    label       = models.CharField(max_length=200, unique=True,
                                   help_text='ex: « Trennbare Verben », « Konjunktiv II »')
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["skill", "label"]
        verbose_name = "Tag de compétence (Allemand)"

    def __str__(self):
        return f"[{self.skill}] {self.label}"


class GermanExercise(models.Model):
    """
    Exercice type QCM lié à une leçon.
    """
    lesson = models.ForeignKey(
        GermanLesson,
        on_delete=models.CASCADE,
        related_name="exercises",
    )
    question_text = models.TextField()

    option_a = models.CharField(max_length=255)
    option_b = models.CharField(max_length=255)
    option_c = models.CharField(max_length=255, blank=True)
    option_d = models.CharField(max_length=255, blank=True)

    CORRECT_CHOICES = [
        ("A", "Option A"),
        ("B", "Option B"),
        ("C", "Option C"),
        ("D", "Option D"),
    ]
    correct_option = models.CharField(max_length=1, choices=CORRECT_CHOICES)

    explanation = models.TextField(blank=True)

    # 🎯 Tags de compétence granulaires
    competency_tags = models.ManyToManyField(
        GermanCompetencyTag,
        blank=True,
        related_name="exercises",
        help_text="Tags de compétences testées (ex: Trennbare Verben, Konjunktiv II)",
    )

    def __str__(self):
        return f"Exercice {self.id} – {self.lesson.title}"


class GermanResource(models.Model):
    """
    Ressource associée à un examen ou une leçon :
    - PDF (cours / exercices corrigés)
    - vidéo YouTube
    - article externe...
    """
    RESOURCE_TYPES = [
        ("PDF", "PDF (cours / exercices)"),
        ("VIDEO", "Vidéo"),
        ("LINK", "Lien / article"),
        ("AUDIO", "Audio / podcast"),
        ("OTHER", "Autre"),
    ]

    exam = models.ForeignKey(
        GermanExam,
        on_delete=models.CASCADE,
        related_name="resources",
        null=True,
        blank=True,
        help_text="Laisse vide si la ressource ne dépend que de la leçon.",
    )
    lesson = models.ForeignKey(
        GermanLesson,
        on_delete=models.CASCADE,
        related_name="resources",
        null=True,
        blank=True,
        help_text="Optionnel. Pour lier une ressource à une leçon précise.",
    )
    resource_type = models.CharField(max_length=10, choices=RESOURCE_TYPES, default="PDF")
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    file = models.FileField(
        upload_to="german_resources/",
        blank=True,
        null=True,
        help_text="Optionnel. Uploadez un fichier (PDF, MP3, etc.) ou laissez vide si vous utilisez un lien externe.",
    )
    url = models.URLField(
        blank=True,
        null=True,
        help_text="Optionnel. Lien vers le PDF / vidéo / ressource (Drive, YouTube, site externe...).",
    )

    def __str__(self):
        return f"{self.title} ({self.resource_type})"


class GermanPastExam(models.Model):
    """
    Sujets officiels ou annales d'examens d'allemand (Goethe-Zertifikat A1-C2, telc, etc.).
    """
    exam = models.ForeignKey(
        GermanExam,
        on_delete=models.CASCADE,
        related_name="past_exams",
        help_text="L'examen associé (ex: Goethe-Zertifikat A1).",
    )
    title = models.CharField(
        max_length=255,
        help_text="ex: 'Modellsatz 1' ou 'Sujet Officiel 2025'",
    )
    file = models.FileField(
        upload_to="german_past_exams/",
        blank=True,
        null=True,
        help_text="Fichier PDF ou archive du sujet d'examen.",
    )
    audio_file = models.FileField(
        upload_to="german_past_exams/audio/",
        blank=True,
        null=True,
        help_text="Optionnel. Fichier audio MP3 pour la CO.",
    )
    url = models.URLField(
        blank=True,
        null=True,
        help_text="Optionnel. Lien externe vers le sujet (ex: site officiel du Goethe-Institut).",
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Annales / Sujet d'Examen"
        verbose_name_plural = "Annales / Sujets d'Examens"
        ordering = ["exam", "-created_at"]

    def __str__(self):
        return f"{self.exam.title} – {self.title}"


class GermanPlacementQuestion(models.Model):
    """
    Questions du test de niveau d’entrée (placement test).
    """
    question_text = models.TextField()
    option_a = models.CharField(max_length=255)
    option_b = models.CharField(max_length=255)
    option_c = models.CharField(max_length=255, blank=True)
    option_d = models.CharField(max_length=255, blank=True)

    CORRECT_CHOICES = [
        ("A", "Option A"),
        ("B", "Option B"),
        ("C", "Option C"),
        ("D", "Option D"),
    ]
    correct_option = models.CharField(max_length=1, choices=CORRECT_CHOICES)

    order = models.PositiveIntegerField(default=1)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        return f"Placement Q{self.order} – {self.question_text[:40]}..."


class GermanTestSession(models.Model):
    """
    Une simulation d'examen allemand pour un utilisateur.
    """
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="german_test_sessions",
    )
    exam = models.ForeignKey(
        GermanExam,
        on_delete=models.CASCADE,
        related_name="sessions",
    )
    started_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    score = models.FloatField(null=True, blank=True)  # en %
    total_questions = models.PositiveIntegerField(default=0)
    correct_answers = models.PositiveIntegerField(default=0)

    def __str__(self):
        return f"DE Session {self.id} – {self.user} – {self.exam} ({self.score}%)"
    duration_seconds = models.PositiveIntegerField(
        default=0,
        help_text="Temps total passé sur le test (en secondes).",
    )


class GermanUserAnswer(models.Model):
    """
    Réponse d'un utilisateur dans une session d'examen.
    """
    session = models.ForeignKey(
        GermanTestSession,
        on_delete=models.CASCADE,
        related_name="answers",
    )
    exercise = models.ForeignKey(GermanExercise, on_delete=models.CASCADE)
    selected_option = models.CharField(
        max_length=1,
        choices=GermanExercise.CORRECT_CHOICES,
    )
    is_correct = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.session.user} – Ex {self.exercise.id}"


class GermanUserProfile(models.Model):
    """
    Profil global allemand : XP, niveau, badges, stats + niveau conseillé.
    """
    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name="german_profile",
    )
    xp = models.PositiveIntegerField(default=0)
    level = models.PositiveIntegerField(default=1)
    total_tests = models.PositiveIntegerField(default=0)
    best_score = models.FloatField(default=0)
    badges = models.JSONField(default=list)

    # Niveau conseillé par le test de placement (A1–C2)
    placement_level = models.CharField(
        max_length=2,
        choices=GERMAN_LEVEL_CHOICES,
        blank=True,
        null=True,
    )
    placement_score = models.FloatField(
        blank=True,
        null=True,
        help_text="Score (%) obtenu au dernier test de placement.",
    )

    def __str__(self):
        return f"Profil allemand de {self.user}"

    def add_result(self, score: float, questions_count: int):
        if questions_count < 1:
            questions_count = 1

        gained_xp = int(score * questions_count / 10)
        self.xp += max(gained_xp, 0)
        self.total_tests += 1

        if score > self.best_score:
            self.best_score = score

        self.level = self.compute_level()
        self.badges = self.compute_badges()
        self.save()
        return gained_xp

    def compute_level(self) -> int:
        xp = self.xp
        if xp < 100:
            return 1
        elif xp < 250:
            return 2
        elif xp < 500:
            return 3
        elif xp < 900:
            return 4
        elif xp < 1400:
            return 5
        else:
            extra = xp - 1400
            return 6 + extra // 400

    def compute_badges(self) -> list:
        badges = []
        if self.xp >= 100:
            badges.append("Starter A1-A2")
        if self.xp >= 500:
            badges.append("Mittelstufe B1-B2")
        if self.xp >= 1000:
            badges.append("Fortgeschritten C1-C2")
        if self.best_score >= 90:
            badges.append("Perfektionist")
        if self.total_tests >= 20:
            badges.append("Prüfungsprofi")
        return badges


# ────────────────────────────────────────────
# EO / EE SUBMISSIONS (allemand)
# ────────────────────────────────────────────

class GermanEOSubmission(models.Model):
    """Enregistrement vocal EO allemand — transcrit par Whisper, évalué par GPT."""
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="german_eo_submissions")
    lesson = models.ForeignKey(GermanLesson, on_delete=models.CASCADE, related_name="eo_submissions")
    transcript = models.TextField(blank=True)
    score = models.FloatField(null=True, blank=True)
    feedback_json = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"EO {self.user} – {self.lesson} ({self.score}%)"


class GermanEESubmission(models.Model):
    """Production écrite EE allemand — évaluée par GPT."""
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="german_ee_submissions")
    lesson = models.ForeignKey(GermanLesson, on_delete=models.CASCADE, related_name="ee_submissions")
    text = models.TextField()
    word_count = models.PositiveIntegerField(default=0)
    score = models.FloatField(null=True, blank=True)
    feedback_json = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"EE {self.user} – {self.lesson} ({self.score}%)"


class GermanExamGoal(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    exam = models.ForeignKey(GermanExam, on_delete=models.CASCADE)
    exam_date = models.DateField()


class GermanLessonProgress(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    lesson = models.ForeignKey(GermanLesson, on_delete=models.CASCADE)
    visited_at = models.DateTimeField(default=timezone.now)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "lesson"], name="german_user_lesson_progress_unique"),
        ]


class GermanMockAttempt(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    exam = models.ForeignKey(GermanExam, on_delete=models.CASCADE)
    skill = models.CharField(max_length=20, choices=GermanLesson.SKILL_CHOICES)
    edition = models.PositiveSmallIntegerField(default=1)
    started_at = models.DateTimeField(default=timezone.now)
    finished_at = models.DateTimeField(null=True, blank=True)
    answers = models.JSONField(default=dict, blank=True)
    assessment = models.JSONField(default=dict, blank=True)
    points = models.PositiveSmallIntegerField(null=True, blank=True)
    question_count = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["-started_at", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "exam", "skill", "edition"],
                condition=models.Q(finished_at__isnull=True),
                name="german_one_open_mock_per_section",
            ),
        ]
