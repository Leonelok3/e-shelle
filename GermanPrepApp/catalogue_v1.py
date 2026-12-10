"""Reviewed exam catalogue for the initial data migration."""

from dataclasses import dataclass


GOETHE = "https://www.goethe.de/de/spr/prf.html"
OSD = "https://osd.at/portfolio-item/"
TELC = "https://www.telc.net/sprachpruefungen/zertifikatspruefung/deutsch/"
DTB = TELC + "deutsch-test-fuer-den-beruf/"
TESTDAF = "https://www.testdaf.de/de/teilnehmende/"
DSH = "https://www.hrk.de/themen/internationales/internationale-studierende-und-forschende/hochschulzugang-fuer-internationale-studierende/sprachnachweis-deutsch/"
DSD = "https://www.kmk.org/service/auslandsschulen-und-dsd.html"
OIF = "https://www.integrationsfonds.at/angebote/integrationsmassnahmen/deutschkurse/pruefungen/pruefungsformate/"
LEVELS = ("A1", "A2", "B1", "B2", "C1", "C2")


@dataclass(frozen=True)
class Exam:
    slug: str
    title: str
    family: str
    levels: str
    audience: str
    url: str
    note: str
    skills: str = "all"
    workshop: str = ""


def osd(level, slug, suffix="", audience="general", note="", official_slug=""):
    title = f"ÖSD Zertifikat {level}{suffix}"
    if audience == "general" and not note:
        note = "Entraîne-toi aux situations de communication et consulte le Modellsatz du niveau. Le format écrit et oral dépend du certificat."
    return Exam(f"osd-{level.lower()}{slug}", title, "OSD", level, audience, OSD + official_slug + "/", note,
                workshop="dach" if audience == "general" else "")


def telc(levels, slug, title, audience, location, note, *, skills="all", workshop=""):
    url = location if location.startswith("https://") else TELC + location + "/"
    return Exam(f"telc-{slug}", title, "TELC", levels, audience, url, note, skills, workshop)


EXAMS = (
    *(
        Exam(f"goethe-{level.lower()}", f"Goethe-Zertifikat {level}", "GOETHE", level, "general", GOETHE,
             "Prépare le certificat pour adultes. Consulte l’entraînement Goethe du niveau pour connaître les tâches et les conditions de l’épreuve.")
        for level in LEVELS
    ),
    *(
        Exam(f"goethe-{level.lower()}-jeunes", f"Goethe-Zertifikat {level} Jugend{suffix}", "GOETHE", level, "school", GOETHE,
             "Variante jeunesse du certificat Goethe. Travaille à partir de situations scolaires et consulte l’exemple correspondant à cette variante.")
        for level, suffix in (("A1", " · Fit in Deutsch 1"), ("A2", " · Fit in Deutsch"), ("B1", ""), ("B2", ""))
    ),
    Exam("goethe-test-pro", "Goethe-Test PRO · Deutsch für den Beruf", "GOETHE", "A1-C2", "work",
         "https://www.goethe.de/ins/de/de/prf/bulats.cfm",
         "Test adaptatif de compréhension écrite et orale en allemand professionnel. Le niveau est déterminé par le résultat.", "reception"),
    Exam("goethe-test-pro-pflege", "Goethe-Test PRO Pflege", "GOETHE", "B2", "health",
         "https://www.goethe.de/de/spr/prf/ueb/ppf.html",
         "Allemand des soins. Prépare les deux épreuves de compréhension et les productions écrites et orales en contexte infirmier."),
    osd("A1", "", official_slug="osd-zertifikat-a1-za1"),
    osd("A2", "", official_slug="osd-zertifikat-a2-za2"),
    osd("B1", "", note="Entraîne-toi séparément en Lesen, Hören, Schreiben et Sprechen. Le modèle officiel présente les quatre modules.",
        official_slug="osd-zertifikat-b1-zb1"),
    osd("B2", "", official_slug="osd-zertifikat-b2-zb2"),
    osd("C1", "", official_slug="osd-zertifikat-c1-zc1"),
    osd("C2", "", official_slug="osd-zertifikat-c2-zc2"),
    *(
        Exam(f"osd-kid-{level.lower()}", f"ÖSD KID {level}", "OSD", level, "school", OSD + f"osd-kid-{level.lower()}/",
             "Variante pour les jeunes apprenants. Révise les situations de l’école, des loisirs et de la vie quotidienne.")
        for level in ("A1", "A2")
    ),
    Exam("osd-autriche-b1", "ÖSD Zertifikat Deutsch Österreich B1", "OSD", "B1", "integration",
         OSD + "osd-zertifikat-deutsch-osterreich-b1-zdo-b1/",
         "Prépare l’allemand de la vie en Autriche. Le modèle ZDÖ B1 correspond à cette variante du certificat."),
    Exam("osd-autriche-b1-jeunes", "ÖSD Zertifikat Deutsch Österreich B1 / Jugendliche", "OSD", "B1", "school",
         OSD + "osd-zertifikat-deutsch-osterreich-b1-jugendliche-zdo-b1-j/",
         "Variante jeunesse du Deutsch Österreich B1, avec un entraînement axé sur la vie scolaire et sociale."),
    *(
        osd(level, "-jeunes", " / Jugendliche", "school",
            "Prépare la variante jeunesse avec des activités en contexte scolaire et le modèle officiel correspondant.",
            f"osd-zertifikat-{level.lower()}-jugendliche-z{level.lower()}-j")
        for level in ("B1", "B2", "C1")
    ),
    *(
        osd(level, "-pflege", " / Pflege und medizinische Berufe", "health",
            "Travaille la communication en milieu de soins et utilise le modèle de cette variante professionnelle.",
            f"osd-zertifikat-{level.lower()}-pflege-und-medizinische-berufe-z{level.lower()}-pmb")
        for level in ("B2", "C1")
    ),
    osd("C2", "-wirtschaft", " / Wirtschaftssprache Deutsch", "work",
        "Travaille les textes économiques, la synthèse d’informations et les échanges professionnels argumentés.",
        "osd-zertifikat-c2-wirtschaftssprache-deutsch-zc2-wd"),
    telc("A1", "a1", "Start Deutsch 1 / telc Deutsch A1", "general", "start-deutsch-1-/-telc-deutsch-a1", "Situations courantes, messages brefs et réponses simples."),
    telc("A2", "a2", "Start Deutsch 2 / telc Deutsch A2", "general", "https://www.telc.net/sprachpruefungen/deutsch/start-deutsch-2-telc-deutsch-a2/", "Comprendre des messages et communiquer dans des situations courantes."),
    telc("B1", "b1", "Zertifikat Deutsch / telc Deutsch B1", "general", "https://www.telc.net/sprachpruefungen/deutsch/zertifikat-deutsch-telc-deutsch-b1/", "Prépare les tâches écrites et l’échange oral de l’examen telc B1."),
    *(
        telc(level, level.lower(), f"telc Deutsch {level}", "general", f"telc-deutsch-{level.lower()}",
             "Allemand général pour adultes. Travaille la rédaction, la compréhension et l’argumentation au niveau ciblé.")
        for level in ("B2", "C1", "C2")
    ),
    telc("A2", "a2-sprechen", "Deutsch-Test A2 Sprechen", "general", "deutsch-test-a2-sprechen", "Épreuve centrée sur l’expression orale.", skills="speaking"),
    telc("A1", "a1-zuwanderer", "telc Deutsch A1 für Zuwanderer", "integration", "telc-deutsch-a1-fuer-zuwanderer", "Premières interactions de la vie quotidienne pour les nouveaux arrivants."),
    telc("A1", "a1-junior", "telc Deutsch A1 Junior", "school", "telc-deutsch-a1-junior", "Situations et vocabulaire du quotidien des enfants."),
    telc("A2", "a2-schule", "telc Deutsch A2 Schule", "school", "telc-deutsch-a2-schule", "Messages scolaires et échanges simples entre élèves."),
    telc("B1", "b1-schule", "telc Deutsch B1 Schule", "school", "telc-deutsch-b1-schule", "Échanges scolaires, opinion et organisation d’une activité."),
    telc("A2-B1", "a2-b1", "telc Deutsch A2·B1", "general", "telc-deutsch-a2b1", "Examen à deux niveaux. Consulte les critères qui distinguent un résultat A2 d’un résultat B1."),
    *(
        telc(level, f"{level.lower()}-beruf", f"telc Deutsch {level}{plus} Beruf", "work", f"telc-deutsch-{level.lower()}-beruf",
             "Allemand professionnel. Entraîne-toi aux consignes de travail, à la transmission d’informations et aux échanges en équipe.")
        for level, plus in (("A2", "+"), ("B1", "+"), ("B2", "+"), ("C1", ""))
    ),
    telc("B1-B2", "b1-b2-beruf", "telc Deutsch B1·B2 Beruf", "work", "telc-deutsch-b1b2-beruf", "Examen professionnel à deux niveaux. Révise les échanges de service et les écrits professionnels."),
    telc("B2-C1", "b2-c1-beruf", "telc Deutsch B2·C1 Beruf", "work", "telc-deutsch-b2c1-beruf", "Examen professionnel à deux niveaux. Travaille la négociation, la précision et la synthèse."),
    telc("B1-B2", "b1-b2-pflege", "telc Deutsch B1·B2 Pflege", "health", "telc-deutsch-b1b2-pflege", "Préparation à la communication infirmière, notamment les transmissions et les échanges avec les patients."),
    telc("B2", "b2-medizin-zugang", "telc Deutsch B2 Medizin Zugangsprüfung", "health", "telc-deutsch-b2-medizin-zugangspruefung", "Prépare cette épreuve d’accès de niveau B2 en contexte médical."),
    telc("B2-C1", "b2-c1-medizin", "telc Deutsch B2·C1 Medizin", "health", "telc-deutsch-b2c1-medizin", "Prépare les tâches langagières destinées aux médecins. Consulte les modalités de cette variante."),
    telc("B2-C1", "b2-c1-medizin-fachsprachpruefung", "telc Deutsch B2·C1 Medizin Fachsprachprüfung", "health", "telc-deutsch-b2c1-medizin-fachsprachpruefung",
         "Entraîne-toi à l’entretien patient, à la documentation et à la transmission à un collègue.", skills="production"),
    telc("C1", "c1-hochschule", "telc Deutsch C1 Hochschule", "study", "telc-deutsch-c1-hochschule", "Prépare la compréhension académique, l’argumentation écrite et les échanges universitaires."),
    Exam("testdaf-digital", "TestDaF numérique", "TESTDAF", "B2-C1", "study",
         TESTDAF + "der-digitale-testdaf/vorbereitung-auf-den-digitalen-testdaf/",
         "Travaille sur ordinateur avec les exemples officiels. Prépare la synthèse, la prise de notes et la réponse orale au micro. Les résultats sont exprimés par épreuve de TDN 3 à TDN 5.",
         workshop="digital"),
    Exam("testdaf-papier", "TestDaF sur papier", "TESTDAF", "B2-C1", "study",
         TESTDAF + "der-papierbasierte-testdaf/vorbereitung-auf-den-papierbasierten-testdaf/modelltests/",
         "Prépare notamment la description de graphique, l’argumentation et les réponses à consigner sur papier. Vérifie les dates et les formats proposés dans ton centre.",
         workshop="paper"),
    Exam("dsh-c1", "DSH · accès à l’université", "DSH", "B2-C1", "study", DSH,
         "Prépare la lecture avec structures scientifiques, la compréhension d’un exposé, la production écrite et l’oral. DSH‑1, DSH‑2 et DSH‑3 sont des résultats. Consulte le modèle de l’université choisie.",
         workshop="dsh"),
    Exam("feststellungspruefung-deutsch", "Feststellungsprüfung · épreuve d’allemand", "STUDIENKOLLEG", "B2-C1", "study",
         "https://www.isz.uni-heidelberg.de/de/fsp",
         "Prépare le volet allemand du Studienkolleg. Les autres matières et le déroulement se vérifient auprès de ton établissement."),
    Exam("dsd-i", "Deutsches Sprachdiplom · DSD I", "DSD", "A2-B1", "school", DSD, "Préparation scolaire. Travaille les quatre compétences et consulte les grilles de la KMK."),
    Exam("dsd-i-pro", "Deutsches Sprachdiplom · DSD I PRO", "DSD", "A2-B1", "work", DSD, "Variante pour les établissements professionnels. Consulte les tâches et les grilles propres au DSD I PRO."),
    Exam("dsd-ii", "Deutsches Sprachdiplom · DSD II", "DSD", "B2-C1", "study", DSD, "Préparation scolaire avancée. Travaille la synthèse de documents et la présentation argumentée."),
    Exam("dtz-a2-b1", "Deutsch-Test für Zuwanderer · DTZ", "DTZ", "A2-B1", "integration",
         "https://www.gast.de/de/forschung-entwicklung/entwicklung/auftraege/deutsch-test-fuer-zuwanderer-dtz/faq",
         "Épreuve de langue du cours d’intégration allemand. Prépare l’oral et les tâches de vie quotidienne, puis compare ton entraînement au modèle DTZ."),
    *(
        Exam(f"dtb-{level.lower()}", f"Deutsch-Test für den Beruf {level} · DTB", "DTB", level, "work", DTB,
             "Épreuve de fin de cours d’allemand professionnel. Utilise le modèle du niveau visé pour les tâches intégrées de communication au travail.")
        for level in ("A2", "B1", "B2", "C1")
    ),
    *(
        Exam(f"oif-{slug}", title, "OIF", level, "integration", OIF, note)
        for slug, title, level, note in (
            ("a1", "ÖIF A1 · Fit für Österreich", "A1", "Comprends des indications simples et prépare les échanges du quotidien en Autriche."),
            ("a2", "ÖIF-Test A2", "A2", "Révise les tâches linguistiques A2 de l’ÖIF."),
            ("integration-a2", "ÖIF Integrationsprüfung A2", "A2", "Révise la langue A2 et consulte aussi les modèles officiels de valeurs et de connaissance de la société autrichienne."),
            ("dto-a2-b1", "ÖIF Deutschtest Österreich · DTÖ", "A2-B1", "Travaille les quatre compétences et prépare l’oral en binôme. Utilise le modèle du Deutschtest Österreich."),
            ("integration-b1", "ÖIF Integrationsprüfung B1", "B1", "Prépare la langue B1 et le volet officiel de valeurs et de connaissance de la société."),
            ("b2", "ÖIF-Test B2", "B2", "Prépare les tâches de compréhension, de rédaction et de discussion du modèle ÖIF B2."),
            ("c1", "ÖIF-Test C1", "C1", "Vérifie auprès de l’ÖIF l’accès à cette épreuve et entraîne-toi avec les supports du niveau C1."),
        )
    ),
    Exam("fide-allemand", "Test fide · allemand (Suisse)", "FIDE", "A1-B1", "integration",
         "https://fide-service.ch/de/sprachnachweise/fide-test",
         "Prépare les tâches du quotidien en Suisse. Le test distingue l’oral « Parler et comprendre » et l’écrit « Lire et écrire »."),
    *(
        Exam(f"ecl-{level.lower()}", f"ECL Deutsch {level}", "ECL", level, "general",
             "https://eclexam.eu/deutsch/mustertests/",
             "Prépare les quatre compétences avec les exemples ECL d’allemand, notamment l’échange oral et la discussion à partir d’images.")
        for level in ("A2", "B1", "B2", "C1")
    ),
)
