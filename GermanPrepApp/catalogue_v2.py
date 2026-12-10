"""Additional Swiss tests, university certificates and specialised German."""

from html import escape

from .catalogue_v1 import Exam
from .practice_v1 import course_material


UNICERT = "https://www.uni-muenster.de/Sprachenzentrum/sprachtests/unicert/index.html"

ADDITIONAL_EXAMS = (
    Exam("sds-allemand", "SDS · Schweizerischer Digitaler Sprachtest", "SDS", "A1-B2", "integration",
         "https://www.digitalersprachtest.ch/schweizerischer-digitaler-sprachtest",
         "Test suisse adaptatif. Travaille les quatre compétences du quotidien. Dans le format officiel, la plupart des tâches se font sur tablette, avec un entretien pour l’oral."),
    Exam("kde-zurich", "KDE · Test cantonal d’allemand de Zurich", "KDE", "A2-B1", "integration",
         "https://www.zh.ch/de/migration-integration/einbuergerung/kantonaler-deutschtest.html",
         "Parcours pour le test linguistique cantonal. Travaille la lecture et l’écriture à A2, l’écoute et l’expression orale à B1."),
    *(
        Exam(f"unicert-{level.lower()}", f"UNIcert® {label} · Deutsch", "UNICERT", level, "study", UNICERT, note)
        for level, label, note in (
            ("A2", "Basis", "Prépare les échanges et messages simples sur le campus."),
            ("B1", "I", "Travaille les demandes universitaires et les échanges autour d’un projet."),
            ("B2", "II", "Entraîne-toi sur des textes de vulgarisation et des discussions de séminaire."),
            ("C1", "III", "Travaille la synthèse de sources et la prise de position universitaire."),
        )
    ),
    Exam("fsp-medecins", "Fachsprachprüfung · allemand pour médecins", "FSP", "C1", "health",
         "https://www.aekno.de/aerzte/fachsprachpruefung",
         "Entraîne-toi à l’entretien avec une personne, à la transmission écrite et à l’échange avec un collègue. Vérifie le format auprès de l’ordre régional qui organise ton épreuve.",
         skills="production"),
    Exam("onset-deutsch", "onSET-Deutsch · test de placement", "ONSET", "A2-C1", "placement",
         "https://www.onset.de/de/teilnehmende/mein-onset/beispieltest",
         "Test de placement en allemand au format C-Test. Complète des mots dans de courts textes. Le résultat d’entraînement indique tes réponses justes, sans attribuer un niveau CECR."),
)


UNICERT_TASKS = {
    "A2": {
        "SCHREIBEN": "Schreib dem Sprachenzentrum. Sag, welchen Kurs du suchst, wann du Zeit hast und ob du dich online anmelden kannst.",
        "SPRECHEN": "Frag am Sprachenzentrum nach dem Raum und den Kurszeiten. Wiederhole anschließend beide Informationen.",
    },
    "B1": {
        "SCHREIBEN": "Bitte deine Seminarleitung per E-Mail um einen anderen Präsentationstermin. Erkläre den Grund und biete zwei Alternativen an.",
        "SPRECHEN": "Plane ein Gruppenprojekt für ein Seminar. Verteile die Aufgaben und einigt euch auf einen Termin für die erste Rückmeldung.",
    },
}

FSP_TASKS = {
    "SCHREIBEN": "Die fiktive Patientin meldet seit Montag Kopfschmerzen und nennt zwei frühere Termine. Dokumentiere die Zeitangaben und die Selbstaussage in einem kurzen Übergabetext. Kennzeichne die noch offenen Informationen. Erfinde keine Diagnose und keine Behandlung.",
    "SPRECHEN": "Führe ein sprachliches Rollenspiel in zwei Schritten. Frage die fiktive Patientin nach Beginn, Verlauf und Auswirkungen ihrer Beschwerden. Fasse anschließend für einen ärztlichen Kollegen ihre Angaben strukturiert zusammen und markiere, welche Angaben fehlen.",
}


def additional_material(spec, level):
    if spec.family == "ONSET":
        yield {
            "title": f"{level} · Compléter un texte à trous",
            "skill": "GRAMMATIK",
            "intro": "Lis le texte en entier avant de compléter les fins de mots.",
            "content": (
                "<p>Observe la première moitié du mot et cherche une fin qui convient au contexte. "
                "Vérifie les accords, les terminaisons et les majuscules. Entre seulement les lettres manquantes.</p>"
                "<p>Utilise l’atelier DeutschSpace pour t’entraîner, puis ouvre le modèle officiel pour découvrir le format complet.</p>"
            ),
        }, None
        return

    prompts = {"FSP": FSP_TASKS, "UNICERT": UNICERT_TASKS.get(level, {})}.get(spec.family, {})
    for module, question in course_material(spec, level):
        skill = module["skill"]
        if spec.family == "KDE":
            target = "A2" if skill in {"LESEN", "SCHREIBEN"} else "B1"
            if level != target:
                continue
        prompt = prompts.get(skill)
        if prompt:
            module["practice_prompt"] = prompt
            module["content"] = (
                f'<p lang="de"><strong>{escape(prompt)}</strong></p>'
                "<p>Relis le texte ou réécoute-toi. Vérifie que ton registre convient à la personne à qui tu t’adresses.</p>"
            )
        yield module, question
