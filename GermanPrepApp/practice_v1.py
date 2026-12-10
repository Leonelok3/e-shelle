"""Original E-Shelle workshops used by the first exam catalogue."""

from dataclasses import dataclass
from html import escape

from .catalogue_v1 import LEVELS


@dataclass(frozen=True)
class Exercise:
    text: str
    question: str
    options: tuple[str, str, str]
    answer: str
    explanation: str


@dataclass(frozen=True)
class Workshop:
    reading: Exercise
    listening: Exercise
    writing: str
    speaking: str


GENERAL = {
    "A1": Workshop(
        Exercise("Deutsch am Montag: Der Kurs ist um 18 Uhr. Raum 12 ist im ersten Stock. Bitte bringen Sie ein Heft mit.",
                 "Was soll man mitbringen?", ("Einen Stift.", "Ein Heft.", "Ein Buch."), "B", "« Ein Heft » signifie un cahier."),
        Exercise("Hallo Mia, hier ist Ben. Ich komme heute nicht um vier. Der Bus fährt erst um fünf. Treffen wir uns um sechs am Bahnhof?",
                 "Wann möchte Ben Mia treffen?", ("Um sechs.", "Um vier.", "Um fünf."), "A", "Le bus part à cinq heures. Le rendez-vous proposé est à six heures."),
        "Schreib Ben eine SMS. Sag, ob du um sechs Zeit hast, und frag, wo genau ihr euch trefft.",
        "Stell dich kurz vor. Sag, wie du heißt, wo du wohnst und wann du Deutsch lernst. Stell dann eine einfache Frage.",
    ),
    "A2": Workshop(
        Exercise("Am Samstag bleibt die Bibliothek wegen einer Reparatur geschlossen. Bücher, die an diesem Tag fällig sind, können bis Montag ohne Gebühr zurückgegeben werden. Die Rückgabebox ist trotzdem geöffnet.",
                 "Was gilt für Bücher, die am Samstag fällig sind?", ("Sie müssen am Freitag zurück sein.", "Die Gebühr wird verdoppelt.", "Man kann sie kostenlos am Montag zurückgeben."), "C",
                 "« Bis Montag ohne Gebühr » indique une prolongation gratuite jusqu’au lundi."),
        Exercise("Guten Tag, hier ist das Fahrradgeschäft. Ihr Rad ist fertig. Heute schließen wir schon um fünf. Wenn Sie es nicht rechtzeitig schaffen, können Sie es morgen ab neun Uhr abholen.",
                 "Was kann die Kundin morgen tun?", ("Das Rad ab neun Uhr abholen.", "Das Rad um fünf abholen.", "Ein neues Rad bestellen."), "A", "« Morgen ab neun Uhr » indique la reprise possible le lendemain."),
        "Schreib der Bibliothek eine kurze E-Mail. Erkläre, warum du erst am Dienstag kommst, und frag nach einer Lösung.",
        "Plane mit einer anderen Person einen Besuch in der Bibliothek. Schlage eine Uhrzeit vor, reagiere auf einen Gegenvorschlag und bestätigt den Plan.",
    ),
    "B1": Workshop(
        Exercise("Im Stadtteilzentrum können Bewohnerinnen und Bewohner Werkzeug ausleihen. Die Anmeldung ist kostenlos, für manche Maschinen ist jedoch eine kurze Einweisung nötig. Wer früher zurückgibt, muss sich nicht erneut anmelden.",
                 "Was ist bei manchen Maschinen erforderlich?", ("Eine bezahlte Mitgliedschaft.", "Eine kurze Einführung.", "Eine zweite Anmeldung."), "B",
                 "« Jedoch » introduit une condition particulière : la courte initiation."),
        Exercise("Beim Treffen morgen wollten wir zuerst über die Finanzierung sprechen. Frau Weber kann aber erst später kommen. Deshalb fangen wir mit den Terminen an und besprechen das Geld nach der Pause.",
                 "Was wird zuerst besprochen?", ("Die Finanzierung.", "Die Pause.", "Die Termine."), "C", "Le programme a changé. La réunion commence par les dates."),
        "Schreib dem Stadtteilzentrum. Beschreibe ein geplantes Projekt, bitte um eine Einweisung und schlage zwei Termine vor.",
        "Plane mit einem Freund eine Reparaturaktion. Entscheidet, was ihr braucht, wie ihr die Aufgaben verteilt und was ihr bei einer Verspätung macht.",
    ),
    "B2": Workshop(
        Exercise("Die Ausschreibung sieht vor, dass Teams ihre Ergebnisse veröffentlichen. Bei sensiblen Daten kann das Gremium allerdings eine begründete Ausnahme genehmigen. Eine pauschale Befreiung ist ausdrücklich ausgeschlossen.",
                 "Wann kann auf die Veröffentlichung verzichtet werden?", ("Bei einer genehmigten und begründeten Ausnahme.", "Wenn das Team die Veröffentlichung generell ablehnt.", "Sobald die Ausschreibung veröffentlicht wurde."), "A",
                 "Les deux conditions sont la justification et l’autorisation du comité."),
        Exercise("Der Abendtermin war nicht weniger gefragt als der Nachmittagstermin. Er fiel aus, weil das Gebäude ab sieben Uhr geräumt werden musste. Sobald ein Ersatzraum zugesagt ist, informieren wir alle Angemeldeten.",
                 "Warum fiel der Abendtermin aus?", ("Es gab zu wenige Anmeldungen.", "Das Gebäude war nicht lange genug nutzbar.", "Die Leitung bevorzugte den Nachmittag."), "B",
                 "« Nicht weniger gefragt » écarte le manque de demande. Le local devait être libéré."),
        "Schreib eine Stellungnahme zur Veröffentlichung der Projektergebnisse. Formuliere einen Vorteil, eine begründete Ausnahme und deinen Vorschlag.",
        "Stelle eine Lösung für den gestrichenen Termin vor. Begründe deine Wahl, gehe auf einen Einwand ein und nenne eine Alternative.",
    ),
    "C1": Workshop(
        Exercise("Zwar sank die Zahl der Beschwerden nach Einführung des neuen Verfahrens. Da jedoch zugleich die Beschwerdewege geändert wurden, erlaubt der Vergleich nur begrenzte Rückschlüsse. Eine weitere Erhebung soll klären, ob die Abnahme tatsächliche Verbesserungen abbildet.",
                 "Welche Schlussfolgerung ist gerechtfertigt?", ("Das Verfahren ist nachweislich wirksamer.", "Die Beschwerden sind unverändert.", "Die Ursache des Rückgangs bleibt offen."), "C",
                 "La modification de la procédure de signalement empêche d’attribuer la baisse à une amélioration réelle."),
        Exercise("Wir halten an der Auswertung fest. Das heißt aber nicht, dass wir die Ergebnisse bereits als Beleg für die Wirksamkeit heranziehen. Erst wenn die Vergleichsgruppe einbezogen ist, lässt sich der Effekt sinnvoll einordnen.",
                 "Was ist die Position der Sprecherin?", ("Sie wertet weiter aus, bewertet die Wirkung aber noch nicht abschließend.", "Sie bricht die Auswertung ab.", "Sie hält die Wirkung bereits für bewiesen."), "A", "La locutrice poursuit l’analyse tout en suspendant son jugement sur l’efficacité."),
        "Verfasse eine differenzierte Bewertung der Untersuchung. Trenne Beobachtung, mögliche Erklärung und Handlungsempfehlung.",
        "Stelle die Ergebnisse einem Gremium vor. Benenne eine methodische Grenze und beantworte die Frage, was als Nächstes überprüft werden muss.",
    ),
    "C2": Workshop(
        Exercise("Ausgerechnet mit der Entlastung der Beschäftigten begründete man ein Formular, dessen wichtigste Funktion darin bestand, den Aufwand für das Ausfüllen des vorigen Formulars zu dokumentieren. Die Entlastung war jedenfalls sorgfältig erfasst.",
                 "Worauf zielt die Ironie?", ("Auf die fehlende Dokumentation.", "Auf den Widerspruch zwischen Entlastung und zusätzlichem Aufwand.", "Auf die mangelnde Sorgfalt der Beschäftigten."), "B",
                 "La dernière phrase loue ironiquement la documentation d’un allègement que le formulaire compromet."),
        Exercise("Man könnte, wenn man großzügig wäre, sagen, dass die beiden Berichte dieselbe Entwicklung beschreiben. Der eine feiert die gestiegene Reichweite; der andere zeigt, wie selten aus einem Kontakt ein tatsächlicher Austausch wurde. Beides zu verwechseln wäre jedoch ein Kategorienfehler.",
                 "Welchen Unterschied betont der Sprecher?", ("Den Unterschied zwischen zwei Messzeitpunkten.", "Die Bedeutung der Länge eines Berichts.", "Den Unterschied zwischen Reichweite und tatsächlichem Austausch."), "C",
                 "Le locuteur sépare le nombre de contacts de la qualité des interactions."),
        "Schreibe eine pointierte Erwiderung auf die Behauptung, die Umstellung habe die Arbeit vereinfacht. Stelle die Gegenposition fair dar und variiere bewusst das Register.",
        "Entwickle ein kurzes Plädoyer zur Aussagekraft von Reichweitenzahlen. Nimm zwei Perspektiven ein und schließe mit einer präzisen Einschränkung.",
    ),
}


SCENARIOS = {
    "dach": {
        "A1": Workshop(
            Exercise("Gemeindeamt: Wir sind am Montag von 8 bis 12 Uhr da. Am Dienstag ist das Amt geschlossen.", "Wann ist das Amt geschlossen?",
                     ("Am Montag.", "Am Dienstag.", "Am Samstag."), "B", "« Geschlossen » signifie fermé."),
            Exercise("Grüß Gott! Ihr Termin ist am Mittwoch um halb zehn. Bitte kommen Sie fünf Minuten früher.", "Wann ist der Termin?",
                     ("Um 9.30 Uhr.", "Um 10.30 Uhr.", "Um 9 Uhr."), "A", "« Halb zehn » désigne la demi-heure précédant dix heures."),
            "Schreib dem Gemeindeamt. Nenne deinen Namen und bitte um einen Termin am Montag.",
            "Begrüße eine Mitarbeiterin. Sag, weshalb du da bist, und frag nach dem nächsten freien Termin.",
        ),
        "A2": Workshop(
            Exercise("Die Ordination ist diese Woche nur vormittags geöffnet. Für eine neue Anmeldung benötigen Sie Ihre E-Card. Bestehende Termine bleiben unverändert.",
                     "Was braucht man bei einer neuen Anmeldung?", ("Eine Rechnung.", "Ein Foto.", "Die E-Card."), "C", "« Benötigen » signifie avoir besoin de."),
            Exercise("Wegen Bauarbeiten fährt der Zug heute vom Bahnsteig drei. Die Abfahrt ist weiterhin um viertel nach zwei.",
                     "Was hat sich geändert?", ("Der Bahnsteig.", "Die Uhrzeit.", "Das Ziel."), "A", "L’annonce change le quai, tandis que « weiterhin » maintient l’heure."),
            "Schreib einer Freundin, wie sie nach der Änderung den Zug findet. Nenne Uhrzeit und Bahnsteig.",
            "Ruf in der Ordination an. Bitte um einen Vormittagstermin, nenne zwei mögliche Tage und bestätige die Uhrzeit.",
        ),
        "B1": Workshop(
            Exercise("Der Hausverein möchte die Waschküche künftig online reservieren lassen. Wer keinen Internetzugang hat, kann weiterhin beim Hauswart buchen. Die neue Regelung wird zunächst drei Monate erprobt.",
                     "Wie können Personen ohne Internet buchen?", ("Nur am Monatsende.", "Weiterhin beim Hauswart.", "Gar nicht."), "B", "L’option auprès du gardien reste disponible."),
            Exercise("Der geplante Ausflug findet auch bei leichtem Regen statt. Wenn jedoch für den Nachmittag Gewitter angekündigt werden, verschieben wir ihn um eine Woche.",
                     "Wann wird der Ausflug verschoben?", ("Wenn es leicht regnet.", "Wenn es vormittags kühl ist.", "Wenn für den Nachmittag Gewitter erwartet werden."), "C", "Le report est lié à l’annonce d’orages l’après-midi."),
            "Schreib dem Hausverein. Erläutere einen Vorteil der Onlinebuchung und schlage eine Möglichkeit vor, alle zu informieren.",
            "Plane mit einem Freund einen Ausflug. Vergleicht zwei Reiseziele, besprecht das Wetter und einigt euch auf einen Ersatzplan.",
        ),
        "B2": Workshop(
            Exercise("Der Verkehrsverbund plant ein gemeinsames Ticket für mehrere Regionen. Gemeinden begrüßen den Umstieg, sofern die Einnahmen transparent verteilt werden. Eine endgültige Zusage wollen sie erst nach der Pilotphase geben.",
                     "Unter welcher Bedingung begrüßen die Gemeinden das Vorhaben?", ("Wenn die Einnahmen transparent verteilt werden.", "Wenn die Pilotphase entfällt.", "Wenn jede Gemeinde eigene Fahrkarten behält."), "A",
                     "« Sofern » introduit la condition explicite du soutien."),
            Exercise("Die Bürgerversammlung hat die kürzere Taktung grundsätzlich befürwortet. Viele Einwände galten nicht dem Busangebot, sondern der Finanzierung, weil die zusätzlichen Kosten bisher nur geschätzt wurden.",
                     "Wogegen richteten sich viele Einwände?", ("Gegen alle Busverbindungen.", "Gegen eine Finanzierung auf unsicherer Grundlage.", "Gegen den Ort der Versammlung."), "B", "Le service est accepté sur le principe. Les coûts restent estimés."),
            "Verfasse eine Stellungnahme zum gemeinsamen Ticket. Beziehe die möglichen Vorteile ein und schlage Regeln für die Pilotphase vor.",
            "Diskutiere kürzere Busintervalle. Vergleicht Nutzen, Kosten und Alternativen und fasst euren gemeinsamen Vorschlag zusammen.",
        ),
        "C1": Workshop(
            Exercise("Die vorgelegte Bilanz weist sinkende Energiekosten aus. Da die Werte jedoch nicht witterungsbereinigt sind, lässt sich daraus noch nicht ableiten, welchen Anteil die Sanierung am Rückgang hat. Der Gemeinderat verlangt eine ergänzende Untersuchung.",
                     "Warum reicht die bisherige Bilanz nicht aus?", ("Sie enthält keine Energiekosten.", "Der Gemeinderat lehnt jede Sanierung ab.", "Der Einfluss des Wetters wurde nicht herausgerechnet."), "C",
                     "« Nicht witterungsbereinigt » signifie que l’effet de la météo n’a pas été neutralisé."),
            Exercise("Unser Entwurf wurde nicht grundsätzlich abgelehnt. Wohl aber beanstandete der Ausschuss, dass die geplanten Kennzahlen zwar Veränderungen anzeigen, jedoch kaum Rückschlüsse auf deren Ursachen zulassen.",
                     "Was kritisierte der Ausschuss?", ("Die fehlende Aussagekraft zu den Ursachen.", "Die fehlende Messung von Veränderungen.", "Die Anzahl der Sitzungen."), "A", "Les indicateurs relèvent les changements sans en expliquer les causes."),
            "Verfasse einen Sachtext zur Energiebilanz. Unterscheide gesicherte Aussagen von Annahmen und begründe, welche weitere Untersuchung nötig ist.",
            "Erläutere dem Gemeinderat die Grenzen der Kennzahlen. Reagiere auf einen Einwand und unterbreite eine überprüfbare Empfehlung.",
        ),
        "C2": Workshop(
            Exercise("Die Informationskampagne versprach Bürgernähe in einer Sprache, deren konsequente Unverständlichkeit wohl sicherstellen sollte, dass sich niemand in die Verwaltungsgeschäfte einmischte. Man verstand sich, wenn überhaupt, ausgezeichnet auf sich selbst.",
                     "Was kritisiert der Text vor allem?", ("Die fehlende Werbung für die Kampagne.", "Den Widerspruch zwischen Bürgernähe und unzugänglicher Sprache.", "Die Einmischung der Bürger in Verwaltungsfragen."), "B",
                     "La critique oppose la proximité affichée à un langage qui écarte le public."),
            Exercise("Unsere Gäste missverstanden das Konzept keineswegs. Sie verstanden nur zu gut, dass ihre Wortmeldungen als Beleg der Beteiligung dienten, während die entscheidenden Fragen längst andernorts beantwortet worden waren.",
                     "Welches Problem deutet der Sprecher an?", ("Die Wortmeldungen waren nicht verständlich.", "Die Gäste wollten gar nicht mitreden.", "Die Beteiligung war vor allem symbolisch."), "C", "Les interventions légitiment l’apparence de consultation alors que les décisions sont déjà prises."),
            "Schreibe einen kritischen Kommentar zur Beteiligung der Öffentlichkeit. Setze Ironie gezielt ein, ohne die Gegenposition zu verzerren.",
            "Moderiere eine Debatte über Verwaltungssprache. Vermittle zwischen zwei Positionen, fasse den Dissens zusammen und konkretisiere eine umsetzbare Lösung.",
        ),
    },
    "school": {
        "A1": Workshop(
            Exercise("Schulfest am Freitag: Wir treffen uns um zehn Uhr in der Sporthalle. Eltern können ab elf Uhr kommen.",
                     "Wo treffen sich die Kinder?", ("Im Musikraum.", "Im Park.", "In der Sporthalle."), "C", "Le lieu de rendez-vous est la salle de sport."),
            Exercise("Hallo, ich bin Lea. Ich bringe Saft mit. Kannst du bitte einen Kuchen mitbringen?",
                     "Was soll die andere Person mitbringen?", ("Einen Kuchen.", "Saft.", "Brot."), "A", "Lea apporte le jus et demande à l’autre personne d’apporter un gâteau."),
            "Schreib einer Freundin, wann das Schulfest beginnt und was du mitbringst.",
            "Sag, welche Fächer du magst, und stell deinem Gegenüber zwei Fragen über die Schule.",
        ),
        "A2": Workshop(
            Exercise("Morgen macht die Klasse einen Ausflug. Wegen der Kälte sollen alle warme Kleidung tragen. Das Mittagessen bringt jede Person selbst mit.",
                     "Was müssen die Schülerinnen und Schüler selbst mitbringen?", ("Das Mittagessen.", "Ein Zelt.", "Die Fahrkarten."), "A", "« Das Mittagessen bringt jede Person selbst mit » signifie que chacun apporte son déjeuner."),
            Exercise("Hallo Sam, das Training ist heute in der kleinen Halle, nicht auf dem Sportplatz. Wir beginnen zehn Minuten später als sonst.",
                     "Wo ist das Training?", ("Auf dem Sportplatz.", "In der kleinen Halle.", "Im Klassenzimmer."), "B", "Le message oppose le lieu prévu et le nouveau lieu."),
            "Informiere einen abwesenden Mitschüler über den Ausflug. Nenne zwei Dinge, die er vorbereiten soll.",
            "Plane mit einer Mitschülerin eine Klassenaktivität und einigt euch über Treffpunkt und Material.",
        ),
        "B1": Workshop(
            Exercise("Die Schülerzeitung sucht Beiträge zum Schulweg. Die Texte müssen bis Dienstag im Sekretariat sein. Fotos können bis Freitag nachgereicht werden.",
                     "Was darf bis Freitag eingereicht werden?", ("Die Texte.", "Die Fotos.", "Alles zusammen."), "B", "Seules les photos bénéficient du délai supplémentaire."),
            Exercise("Die Klasse hat sich für einen Büchertausch entschieden. Alle können Bücher abgeben. Kaufen müsst ihr nichts, und wer kein Buch mitbringt, darf trotzdem eines mitnehmen.",
                     "Wer darf ein Buch mitnehmen?", ("Nur wer eines abgibt.", "Nur wer dafür bezahlt.", "Auch wer keines mitbringt."), "C", "« Trotzdem » confirme que le don préalable n’est pas exigé."),
            "Schreib einen Beitrag für die Schülerzeitung. Beschreibe eine Schwierigkeit auf deinem Schulweg und schlage eine Verbesserung vor.",
            "Plane mit anderen einen Büchertausch. Begründe deinen Vorschlag und reagiere auf die Frage, wie neue Schüler mitmachen können.",
        ),
        "B2": Workshop(
            Exercise("Die Schule will digitale Geräte im Unterricht grundsätzlich zulassen. Die Lehrkraft kann sie jedoch bei Partnergesprächen und Prüfungen beiseitelegen lassen. Die Schülervertretung fordert einheitliche Kriterien.",
                     "Was fordert die Schülervertretung?", ("Ein allgemeines Verbot.", "Einheitliche Regeln für Ausnahmen.", "Mehr Prüfungen am Computer."), "B",
                     "La représentation étudiante demande des critères communs pour décider quand ranger les appareils."),
            Exercise("Für die Projektwoche hat die Fachschaft keinen anderen Termin vorgeschlagen. Sie warnt aber davor, alle Gruppen nach derselben Präsentationsform zu beurteilen, weil einige Projekte praktisch angelegt sind.",
                     "Worauf bezieht sich der Einwand?", ("Auf die Bewertung unterschiedlicher Projekte.", "Auf die Dauer der Projektwoche.", "Auf die Wahl des Termins."), "A",
                     "La réserve concerne l’évaluation uniforme de projets de natures différentes."),
            "Schreib für die Schülerzeitung eine Stellungnahme zur Gerätenutzung. Stelle eine Gegenposition dar und formuliere einen konkreten Vorschlag.",
            "Vertrete deine Klasse in einer Diskussion zur Projektwoche. Erläutere zwei Bewertungskriterien und reagiere auf einen Einwand.",
        ),
        "C1": Workshop(
            Exercise("Die Befragung zur Projektwoche wurde hauptsächlich in Klassen durchgeführt, die freiwillig zusätzliche Workshops besucht hatten. Die hohe Zufriedenheit ist deshalb ein Hinweis auf die Erfahrungen dieser Gruppen. Eine Verallgemeinerung auf die gesamte Schule wäre voreilig.",
                     "Welche Grenze der Befragung wird genannt?", ("Die Auswahl der befragten Klassen.", "Die Zahl der Workshops.", "Die Dauer jedes Interviews."), "A",
                     "Les classes interrogées ne représentent pas nécessairement toute l’école."),
            Exercise("Das Schülerparlament möchte die Ergebnisse veröffentlichen. Es schlägt vor, sowohl die positiven Rückmeldungen als auch die unsichere Übertragbarkeit zu nennen. So sollen Interessierte die Ergebnisse einordnen können.",
                     "Welche Veröffentlichung schlägt das Parlament vor?", ("Nur die Kritik nennen.", "Die Ergebnisse wegen der Unsicherheit geheim halten.", "Positive Rückmeldungen und methodische Grenzen nennen."), "C",
                     "Le parlement veut présenter à la fois les résultats et les limites de l’enquête."),
            "Verfasse einen Kommentar für das Schülerparlament. Bewerte die Befragung und entwirf eine bessere Methode für die nächste Projektwoche.",
            "Präsentiere die Ergebnisse vor einer Schulkonferenz. Trenne Beobachtung und Interpretation und beantworte eine kritische Rückfrage.",
        ),
    },
    "integration": {
        "A1": Workshop(
            Exercise("Bürgerbüro: Für Ihren Termin brauchen Sie Ihren Ausweis. Bitte warten Sie vor Zimmer vier.",
                     "Was braucht man für den Termin?", ("Einen Ausweis.", "Ein Ticket.", "Ein Handy."), "A", "« Ausweis » signifie pièce d’identité."),
            Exercise("Guten Morgen! Das Schwimmbad öffnet heute um zehn Uhr. Die Kasse öffnet schon um halb zehn.",
                     "Wann öffnet das Schwimmbad?", ("Um halb zehn.", "Um zehn Uhr.", "Um elf Uhr."), "B", "Le message distingue l’ouverture de la caisse et celle de la piscine."),
            "Schreib dem Bürgerbüro eine kurze Nachricht. Nenne deinen Namen und bitte um einen Termin.",
            "Frag am Empfang nach Zimmer vier. Bestätige, dass du deinen Ausweis dabei hast.",
        ),
        "A2": Workshop(
            Exercise("Die Hausverwaltung prüft am Donnerstag die Rauchmelder. Wer nicht zu Hause sein kann, soll bis Dienstag telefonisch einen Ersatztermin vereinbaren.",
                     "Was sollen abwesende Bewohner tun?", ("Am Donnerstag nichts unternehmen.", "Bis Dienstag wegen eines anderen Termins anrufen.", "Den Rauchmelder selbst prüfen."), "B",
                     "La consigne fixe une action et une échéance : téléphoner d’ici mardi."),
            Exercise("Das Beratungsbüro zieht um. Ab Montag finden Termine in der Gartenstraße statt. Ihre vereinbarte Uhrzeit bleibt gleich.",
                     "Was bleibt gleich?", ("Die Straße.", "Das Gebäude.", "Die Uhrzeit des Termins."), "C", "Le lieu change, l’heure reste la même."),
            "Schreib der Hausverwaltung, warum du am Donnerstag nicht zu Hause bist, und nenne zwei mögliche Ersatztermine.",
            "Ruf beim Beratungsbüro an. Erkundige dich nach der neuen Adresse, frage nach dem Bus und wiederhole die wichtigsten Angaben.",
        ),
        "B1": Workshop(
            Exercise("Ab Montag werden die Wertstoffe nur noch in den gekennzeichneten Tonnen gesammelt. Größere Gegenstände nimmt der Recyclinghof kostenlos an, wenn Bewohner ihren Wohnsitz in der Gemeinde nachweisen.",
                     "Wann ist die Abgabe größerer Gegenstände kostenlos?", ("Wenn man den Wohnsitz in der Gemeinde nachweist.", "Wenn man sie in die Tonne wirft.", "Wenn man am Montag keine Zeit hat."), "A", "La gratuité est liée au justificatif de résidence."),
            Exercise("Der Informationsabend ist auf Dienstag verschoben. Eine Anmeldung ist nur für Personen nötig, die eine Übersetzung brauchen. Alle anderen können direkt kommen.",
                     "Wer muss sich anmelden?", ("Alle Teilnehmenden.", "Personen, die eine Übersetzung brauchen.", "Niemand."), "B", "« Nur » limite l’inscription aux personnes qui ont besoin d’une traduction."),
            "Schreib der Gemeinde. Frage, welches Dokument zum Nachweis des Wohnsitzes genügt, und bitte um die Öffnungszeiten.",
            "Besprich mit einem Nachbarn, wie ihr zwei große Gegenstände abgeben könnt. Verabredet euch und erklärt, welche Unterlagen nötig sind.",
        ),
    },
    "study": {
        "B2": Workshop(
            Exercise("Für das Seminar müssen Studierende zwei Beiträge vergleichen. Ein persönliches Urteil ist erwünscht, sofern es mit nachvollziehbaren Belegen begründet wird. Eine reine Zusammenfassung genügt nicht.",
                     "Was wird zusätzlich zur Wiedergabe der Beiträge erwartet?", ("Ein begründetes Urteil.", "Eine Teilnahmebescheinigung.", "Eine dritte Zusammenfassung."), "A",
                     "La consigne demande une prise de position motivée et appuyée sur des preuves."),
            Exercise("Die Sprechstunde fällt nicht aus. Sie findet diesmal online statt, weil der Seminarraum belegt ist. Zugangsdaten erhalten Sie nach der Anmeldung.",
                     "Welche Änderung wird angekündigt?", ("Die Sprechstunde entfällt.", "Sie findet online statt.", "Die Anmeldung entfällt."), "B", "« Fällt nicht aus » écarte l’annulation. La permanence sera en ligne."),
            "Vergleiche zwei Positionen zur digitalen Sprechstunde. Begründe, welche Lösung du Studierenden empfehlen würdest.",
            "Berate eine Studienanfängerin bei der Seminarwahl. Nenne ein Kriterium, eine Unsicherheit und eine Möglichkeit zur Klärung.",
        ),
        "C1": Workshop(
            Exercise("Im ersten Semester nutzten 42 von 80 Studierenden das freiwillige Tutorium, im zweiten 54 von 120. Die absolute Teilnahme stieg, während ihr Anteil zurückging. Ohne Angaben zur Zusammensetzung der Gruppen ist eine Wirkungsaussage nicht möglich.",
                     "Welche Aussage stimmt mit den Daten überein?", ("Zahl und Anteil sind gestiegen.", "Mehr Personen nahmen teil, der Anteil war aber kleiner.", "Die Wirkung des Tutoriums ist nachgewiesen."), "B",
                     "42 sur 80 représentent 52,5 %. 54 sur 120 représentent 45 %. L’effectif augmente, la proportion diminue."),
            Exercise("Die Dozentin unterscheidet Teilnahme und Lerngewinn. Die höhere Zahl könne auf mehr Studienplätze zurückgehen. Um einen Lerneffekt zu prüfen, brauche es vergleichbare Aufgaben vor und nach der Teilnahme sowie eine angemessene Vergleichsgruppe.",
                     "Was wäre für eine Aussage über den Lerneffekt nötig?", ("Ausschließlich mehr Teilnehmende.", "Nur eine Befragung zur Zufriedenheit.", "Vergleichbare Aufgaben und eine geeignete Vergleichsgruppe."), "C",
                     "L’exposé demande des mesures comparables et un groupe de comparaison."),
            "Fasse die Daten in eigenen Worten zusammen, trenne absolute und relative Entwicklung und erörtere eine Grenze des Vergleichs.",
            "Berichte in einem Seminar über die Daten. Gib die Position der Dozentin wieder, wäge einen Einwand ab und formuliere eine Empfehlung.",
        ),
    },
    "work": {
        "A1": Workshop(
            Exercise("Dienstplan: Montag 8 Uhr, Dienstag 10 Uhr. Bitte kommen Sie am ersten Tag zum Empfang.",
                     "Wann beginnt die Arbeit am Dienstag?", ("Um acht Uhr.", "Um zehn Uhr.", "Um zwölf Uhr."), "B", "Le planning indique dix heures le mardi."),
            Exercise("Guten Morgen! Heute arbeiten Sie in Raum zwei. Ihre Kollegin wartet dort.",
                     "In welchem Raum arbeitet die Person heute?", ("In Raum zwei.", "In Raum drei.", "Am Empfang."), "A", "« Raum zwei » désigne la salle deux."),
            "Schreib deiner Kollegin eine kurze Nachricht. Sag, wann du am Dienstag kommst.",
            "Stell dich am Empfang vor. Frag, wo deine Kollegin arbeitet, und wiederhole die Raumnummer.",
        ),
        "A2": Workshop(
            Exercise("Die Schulung am Freitag findet im zweiten Stock statt. Bitte melden Sie sich zuerst am Empfang. Arbeitskleidung wird für die Schulung nicht benötigt.",
                     "Was sollen die Teilnehmenden zuerst tun?", ("Arbeitskleidung anziehen.", "Den Betrieb verlassen.", "Sich am Empfang melden."), "C",
                     "« Zuerst » indique qu’il faut commencer par se signaler à l’accueil."),
            Exercise("Das Paket für Frau Voigt kommt doch erst am Donnerstag. Wenn sie nicht da ist, nehmen Sie es bitte entgegen. Die Ware muss nicht ausgepackt werden.",
                     "Was soll passieren, wenn Frau Voigt nicht da ist?", ("Das Paket zurückschicken.", "Das Paket annehmen.", "Die Ware auspacken."), "B",
                     "La consigne demande de réceptionner le colis, sans le déballer."),
            "Schreib einer Kollegin, wann das Paket kommt und was sie damit machen soll, wenn Frau Voigt nicht da ist.",
            "Frag am Empfang nach der Schulung. Kläre Raum, Uhrzeit und die Frage, was du mitbringen sollst.",
        ),
        "B1": Workshop(
            Exercise("Neue Mitarbeitende erhalten am ersten Tag einen Zugangsausweis. Bis zur Freischaltung dürfen sie den Lieferbereich nur in Begleitung betreten.",
                     "Was gilt vor der Freischaltung?", ("Der Lieferbereich darf nur mit Begleitung betreten werden.", "Der Ausweis ist unnötig.", "Der Zutritt ist immer frei."), "A",
                     "« Nur in Begleitung » indique une obligation d’accompagnement."),
            Exercise("Die Besprechung beginnt wie geplant um acht Uhr. Bitte lesen Sie vorher die kurze Nachricht zur Schichtübergabe. Wer Fragen dazu hat, kann sie gleich am Anfang stellen.",
                     "Was soll man vor der Besprechung tun?", ("Die Uhrzeit ändern.", "Die Nachricht lesen.", "Eine neue Schicht wählen."), "B", "« Vorher » place la lecture avant la réunion."),
            "Schreib einer Kollegin eine Übergabe. Nenne eine erledigte Aufgabe, eine offene Frage und wann du erreichbar bist.",
            "Kläre mit einem Kollegen einen Schichttausch. Erkläre deinen Grund, mache einen Vorschlag und bestätigt die Absprache.",
        ),
        "B2": Workshop(
            Exercise("Der Auftrag kann zum vereinbarten Termin abgeschlossen werden, wenn die Freigabe bis Mittwoch vorliegt. Andernfalls schlägt das Team eine Teillieferung vor, für die zunächst nur die bereits geprüften Produkte infrage kommen.",
                     "Welche Lösung schlägt das Team ohne rechtzeitige Freigabe vor?", ("Alle Produkte ungeprüft liefern.", "Eine vollständige Stornierung.", "Geprüfte Produkte in einer Teillieferung senden."), "C",
                     "« Andernfalls » introduit la solution de repli, limitée aux produits vérifiés."),
            Exercise("Die Änderung gilt ab Juni. Wer bereits einen Termin im Mai hat, ist davon nicht betroffen. Die bisherigen Unterlagen sollen dennoch aufbewahrt werden, falls später Rückfragen entstehen.",
                     "Was sollen Personen mit einem Termin im Mai tun?", ("Ihre Unterlagen behalten.", "Den Termin auf Juni verlegen.", "Alles neu beantragen."), "A",
                     "Le rendez-vous ne change pas, mais « dennoch » introduit la consigne de conserver les documents."),
            "Schreib einer Kundin. Erläutere die Bedingung für den Termin und biete eine konkrete Alternative bei Verzögerung an.",
            "Besprich einen Lieferengpass mit der Teamleitung. Wäge zwei Lösungen ab und schlage einen realistischen Ablauf vor.",
        ),
        "C1": Workshop(
            Exercise("Das Angebot bleibt bis Freitag verbindlich, wenn die Liefermenge unverändert bleibt. Bei einer Erhöhung kann derselbe Preis nur gewährt werden, sofern die Abnahme auf zwei Termine verteilt wird.",
                     "Welche Voraussetzung gilt für denselben Preis bei höherer Menge?", ("Eine sofortige Zahlung.", "Eine Abnahme in zwei Teillieferungen.", "Ein neuer Lieferant."), "B",
                     "« Sofern » introduit la condition de fractionner la livraison."),
            Exercise("Die Geschäftsleitung hat die Pilotphase verlängert, nicht das Budget erhöht. Zusätzliche Ausgaben müssen aus bestehenden Mitteln gedeckt werden, solange kein neuer Beschluss vorliegt.",
                     "Was wurde beschlossen?", ("Eine Verlängerung des Piloten ohne zusätzliches Budget.", "Eine sofortige Aufstockung des Budgets.", "Ein Abbruch der Pilotphase."), "A",
                     "La décision porte uniquement sur la durée, avec des moyens inchangés."),
            "Verfasse eine geschäftliche Antwort. Stelle klar, unter welchen Bedingungen du dem Angebot zustimmen kannst, und gib eine Alternative an.",
            "Verhandle über einen neuen Lieferplan. Erläutere die Budgetgrenze, prüfe einen Gegenvorschlag und fasse ein vorläufiges Ergebnis zusammen.",
        ),
        "C2": Workshop(
            Exercise("Der Bericht bezeichnet die Umstellung als kostendeckend, sofern abgeschriebene Anlagen zum Buchwert bewertet werden. Unter Einbeziehung ihrer Wiederbeschaffung ergibt sich hingegen ein Finanzierungsbedarf, der im veröffentlichten Szenario ausgeklammert wurde.",
                     "Weshalb ist die Aussage zur Kostendeckung eingeschränkt?", ("Die Kosten einer späteren Wiederbeschaffung sind nicht enthalten.", "Es wurde kein Buchwert angesetzt.", "Der Bericht bezieht alle künftigen Kosten ein."), "A",
                     "La couverture des coûts repose sur la valeur comptable et écarte le renouvellement des équipements."),
            Exercise("Der Vorstand hat dem Vorhaben unter Vorbehalt zugestimmt. Das ist weder eine Freigabe der Investition noch eine Absage an die Fachabteilung. Erst mit dem überarbeiteten Finanzierungsplan wird entschieden, ob die Zustimmung wirksam wird.",
                     "Was bedeutet die Zustimmung in diesem Fall?", ("Die Investition ist endgültig genehmigt.", "Die Entscheidung hängt vom überarbeiteten Finanzierungsplan ab.", "Der Plan wurde endgültig verworfen."), "B",
                     "L’accord est conditionnel. Il ne devient effectif qu’après une nouvelle décision sur le financement."),
            "Verfasse eine Entscheidungsvorlage. Stelle die beiden Bewertungsansätze gegenüber, erläutere ihre Folgen und gib eine begründete Empfehlung.",
            "Simuliere ein Gespräch im Vorstand. Erkläre den Finanzierungsvorbehalt präzise und fasse anschließend dieselbe Entscheidung allgemeinverständlich zusammen.",
        ),
    },
    "health": {
        "B2": Workshop(
            Exercise("Übergabe: Frau Sommer hat um 9 Uhr über Schwindel berichtet. Der geplante Besuch wurde verschoben. Die Kollegin soll die Beobachtung dokumentieren und bei der nächsten Übergabe erwähnen.",
                     "Was soll die Kollegin tun?", ("Den geplanten Besuch sofort durchführen.", "Die Beobachtung dokumentieren und weitergeben.", "Die Uhrzeit aus der Akte löschen."), "B",
                     "La note demande de documenter l’observation et de la transmettre à la relève."),
            Exercise("Guten Tag, hier ist Frau Sommer. Den Termin am Dienstag kann ich nicht wahrnehmen. Am Mittwoch bin ich vormittags erreichbar. Bitte rufen Sie mich wegen eines Ersatztermins zurück.",
                     "Warum bittet Frau Sommer um einen Rückruf?", ("Sie braucht einen Ersatztermin.", "Sie möchte einen Termin bestätigen.", "Sie hat ihre Telefonnummer geändert."), "A",
                     "« Ersatztermin » désigne un rendez-vous de remplacement."),
            "Verfasse eine kurze berufliche Übergabenotiz. Trenne die Aussage der Patientin, die Uhrzeit und die Aufgabe für die nächste Schicht.",
            "Führe ein kurzes Gespräch zur Terminänderung. Frage nach der Erreichbarkeit und erkläre den nächsten organisatorischen Schritt in einfacher Sprache.",
        ),
        "C1": Workshop(
            Exercise("Im Protokoll heißt es, Herr Beck habe seit dem Morgen Beschwerden. Sehen konnten die Mitarbeitenden nur, dass er eine Pause einlegte. Für die Übergabe sollen die Selbstauskunft und die beobachteten Umstände ausdrücklich getrennt werden.",
                     "Wie soll die Information dokumentiert werden?", ("Selbstauskunft und Beobachtung getrennt wiedergeben.", "Beide Angaben als bestätigte Befunde darstellen.", "Die Selbstauskunft ganz streichen."), "A",
                     "La consigne distingue ce que dit la personne de ce que l’équipe a observé."),
            Exercise("Frau Kurz sagt, sie sei beim letzten Gespräch von einer anderen Uhrzeit ausgegangen. Der frühere Eintrag wird deshalb nicht als versäumter Termin gewertet. Die Anmeldung bittet um eine schriftliche Bestätigung des neuen Termins.",
                     "Was erwartet die Anmeldung?", ("Die Rücknahme des früheren Termins.", "Eine Diagnose.", "Eine schriftliche Bestätigung des neuen Termins."), "C", "La dernière phrase précise l’action attendue."),
            "Formuliere die Übergabe in sachlicher Fachsprache. Markiere indirekte Angaben und lass offen, was nicht beobachtet wurde.",
            "Erkläre zuerst der betroffenen Person den Ablauf in Alltagssprache. Gib dieselben Informationen anschließend sachlich und strukturiert an das Team weiter.",
        ),
    },
}


FOCUS = {
    "digital": {
        "LESEN": "Note la thèse et une donnée utile. Dans les exemples officiels, entraîne-toi aussi aux classements et aux résumés à corriger.",
        "HOREN": "Après l’écoute, compare tes notes aux données du texte. Entraîne-toi ensuite aux réponses courtes du modèle numérique.",
        "SCHREIBEN": "Rédige au clavier. Enchaîne une synthèse fidèle des données et une prise de position clairement séparée.",
        "SPRECHEN": "Prépare des mots-clés, puis enregistre une réponse au micro en parlant sans lire de texte rédigé.",
    },
    "paper": {
        "LESEN": "Repère les formulations qui expriment les mêmes informations avec d’autres mots.",
        "HOREN": "Prends tes notes sur papier, puis vérifie que la réponse recopiée garde le sens de ce que tu as entendu.",
        "SCHREIBEN": "Rédige à la main. Compare les valeurs et leurs dénominateurs avant d’interpréter l’évolution.",
        "SPRECHEN": "Réponds à la consigne au micro dès la fin de ta préparation. Utilise le sujet officiel pour respecter son minutage.",
    },
    "dsh": {
        "LESEN": "Repère les structures de la langue scientifique. Reformule une proposition avec le même sens et justifie le lien logique.",
        "HOREN": "Prends des notes sous forme de plan. Distingue résultat, interprétation et proposition de la personne qui parle.",
        "SCHREIBEN": "Construis un texte à partir du support chiffré. Vérifie les tâches et le barème de l’université visée.",
        "SPRECHEN": "Présente ton analyse et prépare une réponse à une objection de l’examinateur.",
    },
}


def course_material(spec, level):
    """Return ordered modules and original QCM for a published level."""
    scenario = SCENARIOS.get(spec.workshop or spec.audience, {})
    workshop = scenario.get(level)
    if workshop is None:
        workshop = SCENARIOS.get(spec.audience, {}).get(level, GENERAL[level])
    methods = {
        "LESEN": "Repère qui écrit, dans quel but et quel détail du texte permet de justifier la réponse.",
        "HOREN": "Écoute une première fois pour comprendre le contexte, puis une deuxième fois pour vérifier le détail demandé.",
        "SCHREIBEN": "Vérifie le destinataire, le registre, les points demandés et les connecteurs avant de relire.",
        "SPRECHEN": "Réponds à chaque point, structure tes idées et vérifie que ton message reste compréhensible.",
    }
    modules = (
        ("LESEN", "Lire et justifier une réponse", workshop.reading, ""),
        ("HOREN", "Écouter et relever les informations utiles", workshop.listening, ""),
        ("SCHREIBEN", "Rédiger une réponse structurée", None, workshop.writing),
        ("SPRECHEN", "Préparer une réponse orale", None, workshop.speaking),
    )
    allowed_skills = {
        "all": {"LESEN", "HOREN", "SCHREIBEN", "SPRECHEN"},
        "reception": {"LESEN", "HOREN"},
        "production": {"SCHREIBEN", "SPRECHEN"},
        "speaking": {"SPRECHEN"},
    }[spec.skills]
    for skill, title, exercise, prompt in modules:
        if skill not in allowed_skills:
            continue
        method = FOCUS.get(spec.workshop, {}).get(skill, methods[skill])
        content = f"<p>{escape(method)}</p>"
        if skill == "LESEN":
            content += f'<blockquote lang="de">{escape(exercise.text)}</blockquote>'
        if prompt:
            content += f'<p lang="de"><strong>{escape(prompt)}</strong></p>'
            content += "<p>Après l’exercice, reprends le modèle du centre d’examen et compare le type de tâche, le temps prévu et les critères.</p>"
        question = None
        if exercise:
            question = {
                "question_text": exercise.question,
                **dict(zip(("option_a", "option_b", "option_c"), exercise.options, strict=True)),
                "correct_option": exercise.answer,
                "explanation": exercise.explanation,
            }
        yield {
            "title": f"{level} · {title}",
            "skill": skill,
            "intro": method,
            "content": content,
            "practice_prompt": prompt,
            "listening_script": exercise.text if skill == "HOREN" else "",
        }, question


def preparation_levels(spec):
    boundaries = spec.levels.split("-")
    first, last = boundaries[0], boundaries[-1]
    return LEVELS[LEVELS.index(first): LEVELS.index(last) + 1]
