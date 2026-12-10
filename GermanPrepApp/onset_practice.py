import re
from unicodedata import normalize

from django.http import Http404
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_http_methods

from .models import GermanExam


TEXTS = {
    "A2": (
        "Die Bibliothek zieht um",
        "Die Bibliothek in unserem Viertel zieht im September in ein anderes Gebäude.",
        "Das neue Haus liegt neben dem Bahnhof und ist auch mit dem Bus gut erreichbar. Im Erdgeschoss gibt es Bücher für Kinder und einen Raum zum Lesen. Im ersten Stock können Besucher am Computer arbeiten oder sich mit einer Lerngruppe treffen. Am Samstag gibt es eine kleine Führung für alle Familien.",
        "Die neuen Öffnungszeiten stehen am Eingang und auf der Internetseite.",
    ),
    "B1": (
        "Ein Werkzeug für alle",
        "In unserem Wohnhaus teilen sich einige Nachbarn Geräte, die sie selten benutzen.",
        "Am Anfang haben die Beteiligten nur einen Schlüssel für den Keller getauscht. Inzwischen notieren sie in einem Kalender, wer ein Gerät mitgenommen hat und wann es zurückgegeben wird. Falls etwas kaputtgeht, soll die Person zunächst Bescheid sagen. Danach überlegen alle gemeinsam, ob eine Reparatur möglich ist oder ob sie Ersatz brauchen.",
        "Der Kalender hängt neben der Tür.",
    ),
    "B2": (
        "Eine andere Anreise",
        "Ein Tagungszentrum möchte den Verkehr rund um sein Gebäude verringern.",
        "Bei der Anmeldung sollen die Gäste angeben, mit welchem Verkehrsmittel sie voraussichtlich kommen. Diese Angaben werden jedoch ausschließlich für die Planung verwendet. Auf ihrer Grundlage entscheidet die Leitung, ob ein Shuttle zwischen Bahnhof und Zentrum nötig ist. Wer spontan seine Pläne ändert, kann weiterhin den öffentlichen Bus nehmen und erhält eine aktualisierte Wegbeschreibung.",
        "Nach der Veranstaltung wird das Angebot anhand der Rückmeldungen überprüft.",
    ),
    "C1": (
        "Was sagt die Statistik?",
        "Die Stadtverwaltung hat einen Bericht über die Nutzung öffentlicher Räume vorgestellt.",
        "Obwohl die Zahl der Besuche gestiegen ist, lässt sich aus den Daten zunächst keine eindeutige Erklärung ableiten. Erfasst wurden vor allem Wochentage mit günstigen Wetterbedingungen. Unklar bleibt daher, ob die Veränderung auf neue Angebote oder auf die Auswahl der Beobachtungstage zurückzuführen ist. Vor einer Entscheidung fordert der Ausschuss eine vergleichbare Erhebung.",
        "Die zuständige Arbeitsgruppe wird die Untersuchung im kommenden Frühjahr wiederholen.",
    ),
}
WORD = re.compile(r"([^\W\d_]+)")


def _excerpt(body, posted):
    fragments = []
    word_count = 0
    gap_count = 0
    correct_count = 0
    for index, token in enumerate(WORD.split(body)):
        if index % 2 == 0:
            fragments.append({"text": token})
            continue
        word_count += 1
        if word_count % 2 or len(token) < 2 or gap_count >= 20:
            fragments.append({"text": token})
            continue
        gap_count += 1
        split_at = (len(token) + 1) // 2
        field = f"gap{gap_count}"
        gap = {"prefix": token[:split_at], "field": field, "number": gap_count}
        if posted is not None:
            value = normalize("NFC", posted.get(field, "").strip())[:40]
            gap.update({"value": value, "answer": token[split_at:], "correct": value == token[split_at:]})
            correct_count += gap["correct"]
        fragments.append(gap)
    return fragments, gap_count, correct_count


@require_http_methods(["GET", "HEAD", "POST"])
def onset_practice(request, level="A2"):
    exam = get_object_or_404(GermanExam, slug="onset-deutsch", exam_type="ONSET", is_active=True)
    level = level.upper()
    if level not in TEXTS:
        raise Http404
    title, start, body, end = TEXTS[level]
    posted = request.POST if request.method == "POST" else None
    fragments, total, correct = _excerpt(body, posted)
    return render(request, "german/onset_practice.html", {
        "exam": exam, "levels": TEXTS, "level": level, "title": title, "start": start, "end": end,
        "fragments": fragments, "total": total, "correct": correct, "submitted": posted is not None,
    })
