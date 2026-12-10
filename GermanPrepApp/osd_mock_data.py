"""Original texts and exercises for the first DeutschSpace ÖSD practice papers."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Block:
    title: str
    text: str
    questions: tuple


@dataclass(frozen=True)
class Task:
    title: str
    instructions: str
    model: str
    image: str = ""


B1_READING = (
    Block("1 · Blogbeitrag", """
Als ich letzten Herbst nach Graz zog, kannte ich dort niemanden. Meine Nachbarin Selma erzählte mir von
der offenen Fahrradwerkstatt. Ich dachte zuerst, dort könnte man ein Rad nur abgeben und später wieder
abholen. Tatsächlich repariert man es dort selbst. Freiwillige zeigen, wie man das Werkzeug benutzt.

Mein erster Besuch war an einem Mittwoch. Ich wollte eigentlich nur meine Lampe befestigen, doch am Ende
wechselte ich mit Selmas Hilfe auch einen Schlauch. Das Material bezahlte ich, die Benutzung der Werkstatt
war kostenlos. Wer kein Geld für Ersatzteile hat, kann manchmal gebrauchte Teile bekommen.

Seit März bin ich jeden zweiten Mittwoch selbst als Helferin dabei. Ich repariere keine Fahrräder für
andere. Lieber lasse ich die Leute jeden Schritt ausprobieren. Im Sommer will die Werkstatt einen Kurs
für Kinder anbieten. Dafür werden noch zwei Erwachsene gesucht, die bei der Organisation helfen.
""", (
        ("Woher kannte die Autorin die Werkstatt?", "Von ihrer Nachbarin.", "Aus der Zeitung.", "Von der Universität."),
        ("Wer repariert die Fahrräder normalerweise?", "Die Besucherinnen und Besucher selbst.", "Ein bezahlter Mechaniker.", "Nur freiwillige Helfer."),
        ("Was hat die Autorin bei ihrem ersten Besuch zusätzlich gemacht?", "Sie hat einen Schlauch gewechselt.", "Sie hat einen Kinderkurs besucht.", "Sie hat ein gebrauchtes Rad gekauft."),
        ("Wofür musste die Autorin bezahlen?", "Für das Material.", "Für die Beratung.", "Für die Nutzung der Werkstatt."),
        ("Wie hilft sie heute?", "Sie begleitet andere beim eigenen Reparieren.", "Sie kauft Fahrräder für Kinder.", "Sie übernimmt alle schwierigen Reparaturen selbst."),
        ("Was braucht die Werkstatt für den Sommer?", "Hilfe bei der Organisation des Kurses.", "Eine neue Halle.", "Einen Kurs für Erwachsene."),
    )),
    Block("2 · Zwei Meldungen", """
A. Markt in der Bahnhofstraße
Wegen Bauarbeiten findet der Wochenmarkt im Mai auf dem Platz hinter dem Rathaus statt. Die Marktzeiten
bleiben samstags von 8 bis 13 Uhr. Fahrräder können während des Markts kostenlos im Rathausinnenhof
abgestellt werden. Dort gibt es keine Stellplätze für Autos. Ab Juni soll der Markt wieder an seinen
alten Ort zurückkehren, wenn die Arbeiten wie geplant abgeschlossen sind.

B. Filmabend im Jugendzentrum
Das Jugendzentrum zeigt am Freitag einen Film im Garten. Bei starkem Regen wird die Vorführung in den
Saal verlegt. Weil es dort weniger Plätze gibt, haben Personen mit einer kostenlosen Reservierung Vorrang.
Wer reservieren möchte, kann am Donnerstag zwischen 14 und 18 Uhr anrufen. Essen darf mitgebracht werden,
Getränke bietet das Jugendzentrum am Eingang an.
""", (
        ("Welche Änderung betrifft den Markt im Mai?", "Er findet an einem anderen Ort statt.", "Er beginnt später.", "Er findet sonntags statt."),
        ("Was ist im Rathausinnenhof möglich?", "Ein Fahrrad abstellen.", "Ein Auto parken.", "Bis Sonntag einkaufen."),
        ("Wann kehrt der Markt voraussichtlich zurück?", "Ab Juni, wenn die Bauarbeiten fertig sind.", "Am nächsten Samstag.", "Erst im Herbst."),
        ("Was passiert bei starkem Regen?", "Der Film läuft im Saal.", "Die Veranstaltung wird abgesagt.", "Der Film wird am Samstag gezeigt."),
        ("Wer darf bei wenigen Plätzen zuerst in den Saal?", "Wer vorher reserviert hat.", "Wer Getränke kauft.", "Wer später kommt."),
        ("Wann kann man reservieren?", "Am Donnerstagnachmittag.", "Am Freitagabend.", "Jeden Vormittag."),
    )),
    Block("3 · Passende Anzeigen", """
A. Treffpunkt Berg: Sonntagswanderung für geübte Personen. Eigene Ausrüstung erforderlich.
B. Sprache am Samstag: Deutscher Gesprächskreis von 10 bis 11 Uhr, ohne Anmeldung.
C. Werkzeugregal: Bohrmaschinen und Leitern gegen Pfand ausleihen. Geöffnet werktags.
D. Küche ohne Reste: Kochkurs am Dienstagabend. Alle Lebensmittel werden gestellt.
E. Computerhilfe im Quartier: Einzelberatung am Mittwoch. Eigenes Gerät mitbringen.
F. Tauschzeit: Kinderbücher und Spiele am ersten Samstag des Monats tauschen. Kostenlos.
""", (
        ("Nora möchte am Wochenende Deutsch sprechen, ohne sich anzumelden.", "B", "D", "F"),
        ("Ein Vater möchte Kinderbücher gegen andere Bücher tauschen.", "F", "B", "E"),
        ("Amir braucht am Montag für eine Stunde eine Leiter.", "C", "A", "E"),
        ("Jana sucht persönliche Hilfe mit ihrem eigenen Laptop.", "E", "D", "B"),
        ("Mira möchte unter der Woche gemeinsam kochen, aber nichts einkaufen.", "D", "C", "F"),
        ("Zwei erfahrene Freunde wollen sonntags mit ihrer Ausrüstung in die Berge.", "A", "C", "D"),
    )),
    Block("4 · Stellungnahmen", """
Lina: Ich lerne besser im Kursraum. Dort kann ich nachfragen und mich nach dem Kurs noch mit den
anderen unterhalten. Für die Fahrt verliere ich zwar Zeit, aber ich bleibe konzentrierter.

Nils: Seit ich im Schichtdienst arbeite, ist ein Kurs mit festen Zeiten kaum möglich. Aufzeichnungen
sind für mich praktisch, weil ich sie abends oder morgens ansehen kann. Übungen mit Rückmeldung fehlen mir trotzdem.

Sofia: Warum muss ein Kurs ganz online oder ganz vor Ort sein? Ich würde einmal im Monat in die Schule
kommen und dazwischen digital üben. Wichtig wäre, dass alle die nötigen Geräte ausleihen können.
""", (
        ("Für wen sind persönliche Gespräche nach dem Kurs wichtig?", "Lina.", "Nils.", "Sofia."),
        ("Wer arbeitet zu wechselnden Zeiten?", "Nils.", "Sofia.", "Lina."),
        ("Wer schlägt eine Kombination vor?", "Sofia.", "Lina.", "Nils."),
        ("Wer wünscht sich Rückmeldung zu Übungen?", "Nils.", "Lina.", "Sofia."),
        ("Wer spricht über Geräte zum Ausleihen?", "Sofia.", "Nils.", "Lina."),
        ("Wer nimmt eine längere Anfahrt in Kauf?", "Lina.", "Sofia.", "Nils."),
    )),
    Block("5 · Anleitung", """
Teilnahme an der Stadtteilbibliothek. Für den Ausweis bringen Sie einen Identitätsnachweis und einen
Nachweis Ihrer Adresse mit. Die Anmeldung ist für Personen unter 18 Jahren kostenlos. Erwachsene können
zwischen einem Jahresbeitrag und einem günstigeren Beitrag für drei Monate wählen.

Bücher werden vier Wochen ausgeliehen. Medien, die bereits reserviert sind, können nicht verlängert werden.
Die Rückgabebox neben dem Eingang ist jederzeit geöffnet. Spiele müssen jedoch am Schalter abgegeben
werden, damit alle Teile vor der Rückgabe geprüft werden können. Melden Sie einen verlorenen Ausweis
telefonisch, damit wir ihn sofort sperren. Ein Ersatzausweis kann beim nächsten Besuch ausgestellt werden.
""", (
        ("Was wird zusätzlich zum Identitätsnachweis verlangt?", "Ein Adressnachweis.", "Ein Foto.", "Ein Buch."),
        ("Für wen ist die Anmeldung kostenlos?", "Für Personen unter 18 Jahren.", "Für alle Erwachsenen.", "Nur für neue Mitglieder."),
        ("Wie lange kann man Bücher zunächst behalten?", "Vier Wochen.", "Drei Monate.", "Ein Jahr."),
        ("Was gilt, wenn jemand das Medium schon reserviert hat?", "Die Frist kann nicht verlängert werden.", "Das Medium muss sofort zurück.", "Eine Verlängerung ist kostenlos."),
        ("Wo gibt man Spiele zurück?", "Am Schalter.", "In der Rückgabebox.", "Beim Rathaus."),
        ("Was soll man tun, wenn der Ausweis verloren geht?", "Die Bibliothek anrufen.", "Bis zum nächsten Besuch warten.", "Einen neuen Antrag per Post schicken."),
    )),
)


B1_LISTENING = (
    Block("1 · Kurze Durchsagen", """
Erste Durchsage. Der Regionalzug nach Lenzburg fährt heute von Gleis sechs. Die Abfahrt bleibt um vierzehn
Uhr acht. Bitte beachten Sie nur den Wechsel des Gleises.

Zweite Durchsage. Das Schwimmbad öffnet morgen wegen einer Kontrolle erst um elf. Wer einen Platz für den
Kurs um zehn reserviert hat, kann am Samstag teilnehmen.

Dritte Durchsage. Hier spricht die Praxis Leitner. Frau Sommer, Ihr Termin am Mittwoch bleibt bestehen.
Bitte kommen Sie fünfzehn Minuten früher und bringen Sie Ihre Unterlagen mit.

Vierte Durchsage. Der Schlüssel im roten Etui wurde gestern im Lesesaal gefunden. Er kann bis Freitag
an der Information abgeholt werden.

Fünfte Durchsage. Wegen des Windes beginnt das Konzert heute im Saal. Einlass ist ab achtzehn Uhr. Die
Tickets behalten ihre Gültigkeit.
""", (
        ("Welches Gleis wird genannt?", "Gleis sechs.", "Gleis acht.", "Gleis vier."),
        ("Was bleibt beim Zug gleich?", "Die Abfahrtszeit.", "Das Gleis.", "Der Zielbahnhof wird geändert."),
        ("Wann öffnet das Schwimmbad morgen?", "Um elf.", "Um zehn.", "Am Samstag."),
        ("Was können die Teilnehmenden des Zehn-Uhr-Kurses tun?", "Am Samstag teilnehmen.", "Morgen um acht kommen.", "Nur eine Erstattung beantragen."),
        ("Soll Frau Sommer früher oder später kommen?", "Fünfzehn Minuten früher.", "Eine Stunde später.", "Zur bisherigen Uhrzeit."),
        ("Was soll sie mitbringen?", "Ihre Unterlagen.", "Einen neuen Schlüssel.", "Ihre Schwimmsachen."),
        ("Wo wurde der Schlüssel gefunden?", "Im Lesesaal.", "Im Hof.", "In der Praxis."),
        ("Wo bekommt man ihn zurück?", "An der Information.", "Im Lesesaal.", "Am Bahnhof."),
        ("Wo findet das Konzert statt?", "Im Saal.", "Auf dem Dach.", "Auf der Wiese."),
        ("Braucht man ein neues Ticket?", "Nein, das alte Ticket gilt.", "Ja, am Eingang.", "Nur bei später Ankunft."),
    )),
    Block("2 · Führung durch ein Gebäude", """
Willkommen im Stadtmuseum. Unser Rundgang beginnt im Erdgeschoss bei den alten Stadtplänen. Bitte
bleiben Sie dort nach meiner Einführung noch einen Augenblick, denn der Film neben dem Eingang dauert
nur sieben Minuten und erklärt, wie sich der Flusslauf verändert hat. Danach gehen wir gemeinsam nach oben.
Der Aufzug am Ende des Flurs ist heute außer Betrieb. Wer keine Treppe benutzen kann, erhält an der Kasse
ein Tablet mit Bildern aus der oberen Ausstellung. Den Ton stellen Sie bitte leise, damit andere Besucher
nicht gestört werden. Nach der Führung können Sie den Innenhof besuchen. Die kleine Ausstellung mit
Fotografien bleibt bis Samstag geöffnet. Das Café schließt heute schon um vier, der Hof bleibt bis sechs
zugänglich. Wenn Sie ein Gruppenfoto machen möchten, ist der Hof der beste Ort. In den Ausstellungsräumen
dürfen die Displays zum Schutz der Leihgaben nicht fotografiert werden.
""", (
        ("Womit beginnt der Rundgang?", "Mit alten Stadtplänen.", "Mit der Fotoausstellung.", "Mit einer Pause im Café."),
        ("Was zeigt der Film?", "Wie sich der Flusslauf verändert hat.", "Wann das Café öffnet.", "Wie man den Aufzug benutzt."),
        ("Was können Besucher ohne Treppenzugang bekommen?", "Ein Tablet.", "Eine Fahrkarte.", "Ein neues Ticket."),
        ("Was schließt heute um vier?", "Das Café.", "Der Innenhof.", "Die Kasse."),
        ("Wo dürfen Besucher ein Gruppenfoto machen?", "Im Innenhof.", "Vor den Displays.", "Im Aufzug."),
    )),
    Block("3 · Gespräch unter Freunden", """
Hallo Paula, wir wollten uns morgen zum Flohmarkt treffen. Ich kann doch erst ab elf, weil ich am
Vormittag noch meiner Schwester beim Umzug helfe. Hör mal, ich habe beim Veranstalter angerufen: Der
Eingang am Park ist geschlossen. Wir sollten uns vor der Bäckerei in der Gartenstraße treffen. Sie liegt
direkt neben dem offenen Eingang. Ich möchte vor allem nach einer kleinen Schreibtischlampe suchen. Meine
alte Lampe funktioniert noch, ist aber viel zu groß für den neuen Tisch. Falls du die Bücher loswerden
möchtest, bring sie lieber nicht mit: Ohne eigenen Stand darf man auf dem Markt nichts verkaufen. Die
Bibliothek organisiert am Dienstag einen Büchertausch. Dort können wir die Bücher kostenlos abgeben. Wenn
du nach dem Markt noch Zeit hast, gehen wir einen Kaffee trinken. Mittags muss ich allerdings kurz weg,
um die Wohnungsschlüssel abzugeben. Danach komme ich wieder und wir können zusammen mit dem Bus nach
Hause fahren.
""", (
        ("Warum kann der Sprecher erst ab elf?", "Er hilft beim Umzug.", "Er muss arbeiten.", "Er repariert eine Lampe."),
        ("Wo sollen sie sich treffen?", "Vor der Bäckerei.", "Am Parkeingang.", "In der Bibliothek."),
        ("Warum sucht er eine andere Lampe?", "Seine Lampe ist für den neuen Tisch zu groß.", "Seine Lampe ist kaputt.", "Er will einer Freundin eine Lampe schenken."),
        ("Warum soll Paula die Bücher nicht mitbringen?", "Ohne Stand darf man nichts verkaufen.", "Die Bücher sind zu schwer.", "Bücher sind auf dem Markt immer verboten."),
        ("Wann können sie die Bücher kostenlos abgeben?", "Beim Büchertausch am Dienstag.", "Morgen vormittags in der Bäckerei.", "Beim Flohmarkt nach zwölf."),
        ("Was muss der Sprecher mittags erledigen?", "Wohnungsschlüssel abgeben.", "Den Bus reservieren.", "Kaffee kaufen."),
        ("Wie möchten die beiden nach Hause fahren?", "Mit dem Bus.", "Mit dem Rad.", "Mit dem Auto."),
    )),
    Block("4 · Radiogespräch", """
Moderatorin: In unserer Sendung geht es heute um Gemeinschaftsgärten. Marie, warum haben Sie mitgemacht?
Marie: Ich wollte Menschen in meiner Nachbarschaft kennenlernen. Gemüse hätte ich auch auf meinem
Balkon anbauen können. Im Garten habe ich nach wenigen Wochen Leute getroffen, mit denen ich heute
regelmäßig koche.
Moderatorin: Und Sie, David?
David: Ich habe vor allem wissen wollen, wie man auf kleinem Raum Gemüse anbaut. Die Treffen am Abend
passen allerdings nicht gut zu meiner Arbeit. Deshalb übernehme ich meistens die Pflege am Sonntagmorgen.
Marie: Am Anfang wurden die Aufgaben einfach auf einen Zettel geschrieben. Das hat gut funktioniert,
solange es wenige waren. Heute benutzen wir einen Kalender. Wer keinen Internetzugang hat, kann sich
weiterhin am Gartentor eintragen.
David: Nicht alles läuft perfekt. Manchmal glauben Neue, sie könnten jederzeit alles ernten. Wir haben
deshalb Schilder an den Beeten angebracht. Auf den grünen Schildern steht, was alle mitnehmen dürfen.
Marie: Nächsten Monat bieten wir einen offenen Nachmittag für Familien an. Man muss sich nicht
anmelden. Wir möchten zeigen, wie man mit wenig Wasser gießt. Wer will, kann eine eigene Flasche
mitbringen und ein kleines Bewässerungssystem ausprobieren.
""", (
        ("Warum begann Marie im Garten?", "Sie wollte Nachbarn kennenlernen.", "Sie hatte keinen Balkon.", "Sie wollte Geld verdienen."),
        ("Was wollte David hauptsächlich lernen?", "Gemüse auf kleinem Raum anbauen.", "Einen Verein gründen.", "Neue Rezepte kochen."),
        ("Wann arbeitet David meist im Garten?", "Am Sonntagmorgen.", "Abends unter der Woche.", "Samstagnachmittag."),
        ("Was können Personen ohne Internet tun?", "Sich am Gartentor eintragen.", "Nur Marie anrufen.", "Keine Aufgaben übernehmen."),
        ("Warum gibt es Schilder?", "Damit klar ist, was geerntet werden darf.", "Damit niemand den Garten betritt.", "Damit alle den Kalender lesen."),
        ("Wer muss sich für den offenen Nachmittag anmelden?", "Niemand.", "Nur Familien.", "Alle Teilnehmenden."),
        ("Was soll dabei gezeigt werden?", "Wie man mit wenig Wasser gießt.", "Wie man einen Balkon baut.", "Wie man Gemüse verkauft."),
        ("Was kann man mitbringen?", "Eine eigene Flasche.", "Nur eigenes Gemüse.", "Ein gelbes Schild."),
    )),
)

B2_READING = (
    Block("1 · Zeitungsartikel", """
In Hohenbrunn soll das örtliche Busnetz neu organisiert werden. Früher fuhren drei Linien fast
parallel bis zum Bahnhof; die Randgebiete wurden dafür nur unregelmäßig bedient. Künftig soll eine
häufig verkehrende Hauptlinie durch kleinere Zubringer ergänzt werden. Die Gemeinde verspricht sich
davon keine direkte Einsparung. Vielmehr sollen die vorhandenen Fahrzeuge dort eingesetzt werden,
wo Fahrgäste bisher lange warten mussten.

Der Seniorenbeirat unterstützt das Ziel, bemängelt aber, dass Umstiege in der Planung vor allem anhand
der Fahrplanminuten beurteilt werden. Entscheidend sei auch, ob der Weg zwischen den Haltestellen bei
schlechtem Wetter gut zu bewältigen sei. Eltern kritisieren, dass ein Teil der Zubringer erst nach
Schulbeginn regelmäßig fährt. Der Verkehrsverbund will deshalb zwei Frühfahrten probeweise ergänzen.

Die Umstellung soll zunächst vier Monate dauern. In dieser Zeit werden neben den Fahrgastzahlen
auch verpasste Anschlüsse erfasst. Ein Anstieg der Nutzung allein wäre laut Projektleitung noch kein
Erfolg, wenn er auf Kosten der Verlässlichkeit geht. Erst nach der Auswertung hört der Gemeinderat
die beteiligten Gruppen erneut an.
""", (
        ("Was ist das Hauptziel der Umstellung?", "Die vorhandenen Fahrzeuge bedarfsgerechter einsetzen.", "Den Fahrzeugbestand sofort halbieren.", "Möglichst viele Linien zum Bahnhof führen."),
        ("Welchen Punkt ergänzt der Seniorenbeirat?", "Die tatsächlichen Wege beim Umsteigen.", "Das Alter der Fahrzeuge.", "Den Preis von Monatskarten."),
        ("Worauf reagiert die geplante Ergänzung von Frühfahrten?", "Auf die Kritik am Angebot vor Schulbeginn.", "Auf Beschwerden über Wochenendfahrten.", "Auf zu lange Wartezeiten nachmittags am Bahnhof."),
        ("Wann gilt eine höhere Nutzung als unzureichend?", "Wenn gleichzeitig die Anschlussverlässlichkeit sinkt.", "Wenn mehr Menschen aus Randgebieten fahren.", "Wenn dabei keine neuen Fahrzeuge eingesetzt werden."),
        ("Welche Funktion hat die erneute Anhörung?", "Die Gruppen können nach der Pilotphase zur Auswertung Stellung nehmen.", "Sie ersetzt die Erfassung der Anschlüsse.", "Sie legt noch vor dem Test den endgültigen Fahrplan fest."),
    )),
    Block("2 · Überschriften und Abschnitte", """
I. Eine Genossenschaft stellt günstige Arbeitsräume zur Verfügung. Die niedrige Miete ist daran
gebunden, dass Mitglieder an zwei öffentlichen Beratungsterminen pro Quartal mitwirken.
II. Das Kulturhaus möchte seinen Saal abends regelmäßig vermieten. Herkömmliche Fenster reichen
angesichts der Beschwerden der Nachbarschaft nicht aus. Geprüft werden Schalldämmung und kürzere Öffnungszeiten.
III. Der Verlag digitalisiert ältere Ausgaben. Der Zugang bleibt kostenlos, doch die gescannten Seiten
sind anfangs nur als Bilder verfügbar. Eine Texterkennung soll später die Suche erleichtern.
IV. Eine Gemeinde testet dunklere Nachtbeleuchtung. Bei den ersten Messungen wurden Stromverbrauch
und Sicherheitsgefühl erfasst. Beide entwickeln sich unterschiedlich; verbindliche Schlüsse sollen
erst nach einem Vergleich mit anderen Straßen gezogen werden.
V. Das Fortbildungsprogramm nimmt künftig auch Personen ohne Hochschulabschluss auf. Stattdessen
müssen sie zwei Projekte vorlegen, die ihre praktische Erfahrung dokumentieren.
""", (
        ("Mietvorteil gegen einen Beitrag zur Gemeinschaft", "Abschnitt I", "Abschnitt III", "Abschnitt V"),
        ("Zwischen Abendbetrieb und Ruhebedarf", "Abschnitt II", "Abschnitt I", "Abschnitt IV"),
        ("Recherchierbarkeit als nachgelagerter Schritt", "Abschnitt III", "Abschnitt IV", "Abschnitt V"),
        ("Ergebnisse mit begrenzter Aussagekraft", "Abschnitt IV", "Abschnitt II", "Abschnitt I"),
        ("Erfahrung kann einen formalen Nachweis ersetzen", "Abschnitt V", "Abschnitt I", "Abschnitt III"),
    )),
    Block("3 · Zusammenhängende Textbausteine", """
Die Bibliothek hat ein neues Vormerkportal eingerichtet, ___ (1) bisher viele Nutzerinnen mehrmals
anrufen mussten. Die Öffnungszeiten ändern sich ___ (2) nicht. Wer das Portal nicht nutzen kann,
___ (3) die Möglichkeit, einen Titel am Schalter vorzumerken. Das Angebot gilt für alle Medien,
___ (4) für Zeitschriften aus dem Lesesaal. Die Verwaltung will das Portal nach drei Monaten
überprüfen, ___ (5) sich Schwierigkeiten früh erkennen lassen.
""", (
        ("Lücke 1", "weil", "obwohl", "sodass"),
        ("Lücke 2", "dadurch", "während", "wegen"),
        ("Lücke 3", "behält", "verhält", "erhält sich"),
        ("Lücke 4", "außer", "statt", "trotz"),
        ("Lücke 5", "damit", "trotzdem", "dafür"),
    )),
    Block("4 · Formelle Mitteilung", """
Sehr geehrte Projektpartnerinnen und Projektpartner,
die erste Abrechnung muss bis zum 15. September vorliegen. Reisekosten, die zwar bereits entstanden
sind, für die jedoch noch keine Belege vorliegen, sind in einem gesonderten Feld vorläufig anzugeben.
Nachgereichte Nachweise können bis zum Monatsende berücksichtigt werden.

Soweit die tatsächlich entstandenen Kosten unter der zugesagten Fördersumme liegen, dürfen die
Restmittel nur nach schriftlicher Bewilligung für andere Maßnahmen des Projekts verwendet werden.
Eine mündliche Absprache mit dem Organisationsteam reicht dafür nicht aus.

Sollte eine Organisation aufgrund einer längeren Schließung nicht fristgerecht abrechnen können,
beantragt sie die Fristverlängerung vor dem 15. September. Erst die schriftliche Bestätigung ändert
die ursprüngliche Frist. Fragen zur Höhe einzelner Erstattungen beantwortet die Buchhaltung.
""", (
        ("Wie werden unbelegte Reisekosten zunächst erfasst?", "Als vorläufige Angabe in einem eigenen Feld.", "Gar nicht.", "Direkt als endgültig anerkannt."),
        ("Bis wann können Nachweise nachgereicht werden?", "Bis zum Monatsende.", "Nur bis zum 15. September.", "Innerhalb eines Quartals."),
        ("Wer darf Restmittel für andere Maßnahmen einsetzen?", "Wer dafür eine schriftliche Bewilligung erhält.", "Wer telefonisch zustimmt.", "Jede Organisation mit geringeren Kosten."),
        ("Wann ist eine Fristverlängerung beantragt?", "Vor Ablauf der ursprünglichen Frist.", "Erst nach der Schließung.", "Erst am Monatsende."),
        ("Was ändert die Abrechnungsfrist tatsächlich?", "Die schriftliche Bestätigung der Verlängerung.", "Der Antrag allein.", "Eine Rückfrage bei der Buchhaltung."),
    )),
)


B2_LISTENING = (
    Block("1 · Radiobeitrag mit Perspektiven", """
Moderatorin: Die Stadt Wiesenburg prüft eine neue Regel für ihre Geschäftsstraße. Wer Waren anliefert,
kann momentan zu jeder Tageszeit kurz am Straßenrand halten. Das soll sich ändern. Vorgeschlagen werden
zwei Zeitfenster: zwischen sechs und neun Uhr sowie zwischen dreizehn und fünfzehn Uhr. Das Projekt
betrifft zunächst nur den Abschnitt zwischen dem Rathaus und der Brücke. Unser Reporter hat mit drei
Beteiligten gesprochen.

Sprecherin eins: Ich betreibe eine Bäckerei. Für uns wäre das erste Zeitfenster kein Problem, weil
die meisten Zutaten schon um sieben geliefert werden. Schwieriger ist der Kühlwagen am Nachmittag.
Er fährt mehrere Städte an, und seine Ankunft lässt sich selten genau vorhersagen. Ein gemeinsamer
Umschlagplatz am Stadtrand wäre denkbar. Dann müsste allerdings jemand die Verantwortung für die
Kühlung übernehmen. Bei dieser Frage hat uns bisher niemand eine verbindliche Antwort gegeben.

Sprecher zwei: Ich wohne über einem Laden. Mich stören weniger die Lieferwagen als der Verkehr, der
sich dahinter staut. Wenn man die Lieferungen zeitlich begrenzt, könnte sich der Stau einfach auf
zwei kürzere Zeiträume verteilen. Ich hätte lieber markierte Ladezonen, damit andere Fahrer weiterhin
vorbeikommen. Ich bin durchaus für eine Veränderung, aber die Wirkung sollte daran gemessen werden,
was auf der Straße tatsächlich geschieht. Die Zahl der Verstöße allein reicht mir als Maßstab nicht.

Sprecherin drei: Wir haben vor einem Jahr Lieferungen für vier Geschäfte gebündelt. Anfangs mussten
wir dafür mehr bezahlen. Nach einigen Monaten wurden die Touren besser geplant, und die Kosten sind
wieder auf das alte Niveau gesunken. Die Zahl der Einzelfahrten ist seither deutlich kleiner. Allerdings
eignet sich unser Modell nicht für jede Ware. Vor allem sehr schwere Sendungen müssen weiterhin
direkt zum Geschäft gebracht werden. Ich würde das Bündeln deshalb als Ergänzung verstehen.

Moderatorin: Der Stadtrat entscheidet nächsten Monat über einen dreimonatigen Versuch. In dieser
Zeit sollen sowohl die Zahl der Einzelfahrten als auch die Dauer von Verkehrsbehinderungen erfasst
werden. Über die Regeln außerhalb des Versuchsgebiets ist noch nicht entschieden worden.
""", (
        ("Welchen Teil der Stadt betrifft der Vorschlag zuerst?", "Den Abschnitt zwischen Rathaus und Brücke.", "Alle Straßen im Stadtzentrum.", "Nur den Stadtrand."),
        ("Wie beurteilt die Bäckerin das Zeitfenster am Morgen?", "Es passt zu den meisten Lieferungen ihres Betriebs.", "Es beginnt für ihre Zutaten zu spät.", "Sie hält es aus Kühlungsgründen für unbrauchbar."),
        ("Welche Unsicherheit nennt die Bäckerin beim Umschlagplatz?", "Wer die Verantwortung für die Kühlung übernimmt.", "Ob dort Parkplätze für Kunden fehlen.", "Ob Brot am Morgen verkauft werden darf."),
        ("Was befürchtet der Anwohner bei festen Zeitfenstern?", "Dass die Staus sich zeitlich konzentrieren.", "Dass die Lieferungen nachts stattfinden.", "Dass weniger Geschäfte geöffnet bleiben."),
        ("Was schlägt er als Alternative vor?", "Markierte Ladezonen.", "Ein allgemeines Lieferverbot.", "Ein neues Umschlaglager."),
        ("Wie entwickelten sich die Lieferkosten im Beispiel der dritten Person?", "Sie stiegen zunächst und sanken später wieder auf das frühere Niveau.", "Sie blieben dauerhaft höher.", "Sie fielen sofort unter das alte Niveau."),
        ("Welche Einschränkung nennt sie?", "Sehr schwere Sendungen müssen direkt geliefert werden.", "Nur Lieferungen mit Kühlwagen lassen sich bündeln.", "Gebündelte Fahrten sind grundsätzlich teurer."),
        ("Welche Daten will die Stadt im Versuch erheben?", "Einzelfahrten und Dauer der Verkehrsbehinderungen.", "Nur die Anzahl der Strafzettel.", "Nur die Preise der Lieferdienste."),
        ("Wie lang soll der Versuch laufen?", "Drei Monate.", "Vier Wochen.", "Ein Jahr."),
        ("Welche Frage bleibt offen?", "Welche Regeln außerhalb des Versuchsgebiets gelten werden.", "Ob Kühlwagen überhaupt zugelassen sind.", "Wann das zweite Zeitfenster im Vorschlag beginnt."),
    )),
    Block("2 · Interview über eine Studie", """
Moderator: Frau Keller, Sie haben untersucht, wie öffentliche Bibliotheken ihre Angebote mit
Sprachcafés erweitern können. Bevor wir über die Ergebnisse sprechen: Wer nahm an Ihrer Untersuchung teil?

Keller: Zwölf Bibliotheken meldeten sich freiwillig. Sie hatten entweder schon ein Sprachcafé oder
planten eines. Das war praktisch, weil wir schnell vergleichbare Gespräche führen konnten. Es ist
aber auch eine Grenze der Studie. Bibliotheken ohne Interesse an einem solchen Angebot sind in unseren
Daten nicht vertreten. Aus den Zahlen lässt sich daher nicht ableiten, dass das Modell überall Erfolg hat.

Moderator: Ist denn die Zahl der neuen Bibliotheksausweise gestiegen?

Keller: In neun Häusern ja. Man darf die Anmeldungen aber nicht vollständig dem Sprachcafé zuschreiben.
Einige Standorte eröffneten im gleichen Zeitraum eine Kinderabteilung oder verlängerten die
Öffnungszeiten. Was wir klar beobachten konnten, war ein anderes Verhalten der Gäste: Wer zunächst
nur zum Gespräch gekommen war, blieb im Laufe der Wochen oft für weitere Aktivitäten im Gebäude.
Das war besonders sichtbar, wenn eine Mitarbeiterin regelmäßig auf andere Angebote hinwies.

Moderator: Wie wichtig war dabei die Anzahl der Termine?

Keller: Überraschenderweise machte es wenig Unterschied, ob die Treffen einmal pro Woche oder
alle zwei Wochen stattfanden. Größere Unterschiede gab es bei der Verlässlichkeit. Gruppen, die
häufig kurzfristig abgesagt wurden, verloren Teilnehmende. Ein fester Rhythmus war also wichtiger
als eine möglichst hohe Zahl von Terminen. Die Bibliotheken, die Patenschaften für Ausfälle
einrichteten, berichteten von weniger abgesagten Treffen.

Moderator: Was empfehlen Sie Einrichtungen, die damit anfangen wollen?

Keller: Starten Sie mit einer kleinen Gruppe und legen Sie vorab fest, woran Sie den Erfolg messen.
Die Zahl der Gäste allein sagt wenig darüber aus, ob Menschen tatsächlich miteinander ins Gespräch
kommen. Außerdem sollten neue Teilnehmende erkennen können, dass unterschiedliche Sprachniveaus
willkommen sind. Ein Vorschlag aus einer der Bibliotheken war, Gesprächsimpulse in zwei
Schwierigkeitsgraden anzubieten. So hat jede Person etwas, woran sie anknüpfen kann.

Moderator: Was möchten Sie in einer nächsten Untersuchung anders machen?

Keller: Wir möchten auch Bibliotheken ohne Sprachcafé einbeziehen. Außerdem würden wir dieselben
Teilnehmenden nach sechs Monaten erneut befragen, um besser zu verstehen, welche Kontakte über
das Angebot hinaus Bestand haben.
""", (
        ("Warum darf man die Ergebnisse nicht auf alle Bibliotheken übertragen?", "Die teilnehmenden Einrichtungen hatten ein besonderes Interesse.", "Die Untersuchung erfasste ausschließlich Kinderabteilungen.", "In der Studie gab es keine Interviews."),
        ("Warum erklären die Sprachcafés nicht automatisch alle neuen Ausweise?", "Parallel wurden andere Angebote verändert.", "Die meisten Ausweise wurden abgelehnt.", "Ausweise wurden während der Studie nicht gezählt."),
        ("Welches Verhalten beobachtete das Team?", "Einige Gesprächsgäste nutzten später weitere Angebote.", "Die Gäste kamen nur einmal und blieben kürzer.", "Mehr Gäste gingen danach in eine andere Stadt."),
        ("Was begünstigte diese Entwicklung besonders?", "Persönliche Hinweise auf weitere Angebote.", "Weniger Öffnungstage.", "Eine verpflichtende Mitgliedschaft."),
        ("Was war wichtiger als die Zahl der Treffen?", "Ein verlässlicher Rhythmus.", "Die Dauer jedes Gesprächs.", "Das Alter der Teilnehmenden."),
        ("Welche Maßnahme half gegen Ausfälle?", "Patenschaften für Vertretungen.", "Eine Gebühr bei jeder Anmeldung.", "Ein Wechsel des Veranstaltungsorts."),
        ("Was sollen neue Einrichtungen früh festlegen?", "Woran sie den Erfolg messen möchten.", "Welche Bücher gekauft werden.", "Wann sie die Kinderabteilung schließen."),
        ("Wie können verschiedene Sprachniveaus berücksichtigt werden?", "Mit Gesprächsimpulsen in zwei Schwierigkeitsgraden.", "Nur mit getrennten Häusern.", "Durch den Ausschluss von Anfängern."),
        ("Was soll in die nächste Untersuchung aufgenommen werden?", "Auch Bibliotheken ohne Sprachcafé.", "Nur Häuser aus einer einzigen Stadt.", "Ergebnisse aus früheren Schulen."),
        ("Was möchte das Forschungsteam nach sechs Monaten wissen?", "Welche Kontakte fortbestehen.", "Welche Ausweise neu gedruckt wurden.", "Wie viele Termine abgesagt wurden."),
    )),
)


B1_WRITING = (
    Task("Informelles E-Mail", "Du hast am Samstag an einem Nachbarschaftsfest mitgeholfen. Schreib deinem Freund Jan. Beschreibe deine Aufgabe, erkläre, warum dir ein Moment besonders gefallen hat, und schlage eine gemeinsame Aktivität für das nächste Treffen vor. Richtwert: 80 Wörter.",
         "Hallo Jan, am Samstag habe ich beim Nachbarschaftsfest Getränke verteilt. Am besten fand ich, dass ich beim Aufräumen mit einer neuen Nachbarin ins Gespräch gekommen bin. Sie wohnt erst seit zwei Wochen hier und sucht Leute für einen Kochabend. Hättest du am Freitag Zeit, mit uns zu kochen? Wir könnten uns um sieben bei mir treffen. Schreib mir bitte, ob du lieber etwas Süßes oder etwas Salziges mitbringst. Viele Grüße, Alex"),
    Task("Meinung im Forum", "Im Forum steht: « In jeder Stadt sollte es sonntags mehr kostenlose Sportangebote geben. » Schreib deine Meinung. Nenne einen Grund und ein Beispiel. Richtwert: 80 Wörter.",
         "Ich finde kostenlose Sportangebote am Sonntag sinnvoll. Viele Menschen können sich keinen Verein leisten, möchten sich aber trotzdem bewegen. Bei uns organisiert eine Schule einmal im Monat einen offenen Lauftreff. Dort kann man ohne Anmeldung teilnehmen. Allerdings sollten auch ruhigere Aktivitäten angeboten werden, damit Familien und ältere Menschen mitmachen können. Wichtig ist für mich, dass Uhrzeit und Treffpunkt gut bekannt gemacht werden."),
    Task("Formelle Entschuldigung", "Du kannst an einem Beratungstermin bei Frau Roth nicht teilnehmen. Entschuldige dich, nenne den Grund und bitte höflich um einen neuen Termin. Richtwert: 40 Wörter.",
         "Sehr geehrte Frau Roth, leider kann ich morgen wegen einer kurzfristigen Änderung meiner Arbeitszeit nicht zu unserem Termin kommen. Dafür möchte ich mich entschuldigen. Wäre ein neuer Termin am Donnerstagvormittag möglich? Vielen Dank für Ihr Verständnis. Mit freundlichen Grüßen, Alex Müller"),
)
B1_SPEAKING = (
    Task("Gemeinsam planen", "Plant zusammen einen Besuch bei einer ehemaligen Kurskollegin. Sprecht über Zeitpunkt, Anreise, Geschenk und Aufgabenverteilung. Reagiert mindestens einmal auf einen Vorschlag und einigt euch.",
         "Samstag wäre für mich gut. Wie wäre es mit dem Zug um elf? Wenn du erst später kannst, nehmen wir den nächsten. Ich könnte das Geschenk besorgen. Könntest du ihr sagen, wann wir ankommen?"),
    Task("Ein Thema vorstellen", "Halte einen kurzen Vortrag zum Thema « Fahrräder in der Stadt ». Berichte von einer Erfahrung, beschreibe die Situation an deinem Wohnort, nenne einen Vorteil und einen Nachteil und ziehe ein Fazit.",
         "Bei mir gibt es viele kurze Wege, deshalb fahre ich oft mit dem Rad. Das spart Geld und ich bin unabhängig vom Fahrplan. Ein Nachteil ist, dass es einige gefährliche Kreuzungen gibt. Insgesamt würde ich gern mehr geschützte Radwege sehen."),
    Task("Rückmeldung und Frage", "Dein Gegenüber hat einen Vortrag über einen offenen Kochkurs gehalten. Gib eine konkrete Rückmeldung, stelle eine passende Rückfrage und reagiere auf die Antwort.",
         "Ich fand interessant, dass man keine Lebensmittel mitbringen muss. Kann man dort auch vegetarische Gerichte lernen? Das klingt gut. Dann würde ich den Kurs gern einmal ausprobieren."),
)
B2_WRITING = (
    Task("Formelles E-Mail", "Du hast einen vierteiligen Onlinekurs gebucht. Zwei Termine wurden kurzfristig verschoben, und zu einem Termin hast du keinen Link erhalten. Verfasse eine formelle E-Mail an den Anbieter. Stelle die Abweichungen sachlich dar, erläutere die Auswirkungen, schlage eine Lösung vor und bitte um eine Antwort. Richtwert: 120 Wörter.",
         "Sehr geehrte Damen und Herren, ich habe an Ihrem Onlinekurs zur Projektplanung teilgenommen. Laut Buchungsbestätigung sollten alle vier Einheiten montags stattfinden. Zwei Sitzungen wurden jedoch kurzfristig auf Dienstag verlegt. Für die dritte Einheit habe ich außerdem keinen Zugangslink erhalten. Da ich dienstags arbeite, konnte ich nur an einem der verschobenen Termine teilnehmen. Ich bitte Sie deshalb, mir eine Nachholmöglichkeit anzubieten oder die entsprechenden Aufzeichnungen zur Verfügung zu stellen. Können Sie mir bis Freitag mitteilen, welche Lösung möglich ist? Vielen Dank für Ihre Unterstützung. Mit freundlichen Grüßen, Alex Berg"),
    Task("Argumentation", "Wähle eines der Themen: kostenlose öffentliche Verkehrsmittel in Innenstädten oder ein Recht auf Homeoffice. Nimm differenziert Stellung. Begründe deine Position, würdige einen Einwand und schlage eine umsetzbare Lösung vor. Richtwert: 120 Wörter.",
         "Kostenlose Busse können den Umstieg erleichtern, besonders für Menschen mit geringem Einkommen. Der Preis ist jedoch nicht das einzige Hindernis: Wer abends lange warten muss, nutzt häufig weiterhin das Auto. Gegen den Vorschlag spricht zudem, dass entfallende Einnahmen ersetzt werden müssten. Ich würde deshalb zunächst auf stark nachgefragten Strecken einen kostenlosen Versuch mit häufigeren Fahrten einführen. Anschließend sollten sowohl Fahrgastzahlen als auch Kosten und Erreichbarkeit verglichen werden. Erst dann ließe sich beurteilen, ob das Angebot auf weitere Stadtteile ausgeweitet werden sollte."),
)
B2_SPEAKING = (
    Task("Informationsgespräch", "Du interessierst dich für einen Kurs in einem Bildungszentrum. Erkundige dich nach Inhalt, Zeiten und Unterstützung. Erzähle, warum du den Kurs brauchst, kläre einen widersprüchlichen Termin und fasse das Ergebnis zusammen.",
         "Ich interessiere mich für Kurszeiten am Abend, da ich ganztags arbeite. In der Broschüre steht Dienstag, online dagegen Donnerstag. Welcher Termin gilt? Wenn ich es richtig verstanden habe, beginnt der Kurs donnerstags und eine versäumte Einheit kann ich nachholen."),
    Task("Bildbesprechung", "Beschreibe das Foto zunächst sachlich. Deute dann, was ein gemeinsames Essen für den Austausch bedeuten kann. Begründe deine Deutung und nenne eine andere Möglichkeit, Menschen zusammenzubringen.",
         "Im Vordergrund sieht man einen Teller mit verschiedenen Zutaten. Das kann an ein gemeinsames Essen erinnern. Beim Kochen oder Probieren kommen Menschen oft leichter ins Gespräch. Allerdings braucht es dafür nicht unbedingt ein Festessen. Auch ein offener Spaziergang kann Austausch ermöglichen.",
         "img/restaurant-demo.jpeg"),
    Task("Diskussion", "Sollten Fortbildungen in der Arbeitszeit stattfinden? Begründe deine Position, greife den Einwand auf, dass kleine Betriebe weniger Personal haben, und schlage einen Kompromiss vor.",
         "Wenn ein Betrieb von der Weiterbildung profitiert, sollte er meiner Meinung nach zumindest einen Teil der Zeit übernehmen. Der Einwand zu kleinen Betrieben ist berechtigt. Ein Kompromiss wäre, verpflichtende Inhalte im Dienstplan zu berücksichtigen und freiwillige Vertiefung zeitlich flexibel anzubieten."),
)


WRITING_CRITERIA = (
    ("task", "Consigne et registre", "Revérifie le destinataire, le type de texte et chaque point demandé."),
    ("structure", "Cohérence", "Réorganise tes arguments en paragraphes et explicite les liens."),
    ("words", "Vocabulaire", "Remplace les répétitions par des formulations précises et adaptées au registre."),
    ("language", "Correction linguistique", "Relis les verbes, l’ordre des mots et les accords."),
)
SPEAKING_CRITERIA = (
    ("task", "Respect des tâches et interaction", "Réponds aux points de la consigne et réagis à un propos précis de ton partenaire."),
    ("fluency", "Développement et fluidité", "Annonce le plan, relie tes idées et illustre un argument par un exemple."),
    ("words", "Vocabulaire et structures", "Prépare des expressions pour nuancer, relancer ou reformuler."),
    ("pronunciation", "Intelligibilité", "Réécoute-toi et retravaille les passages où l’accentuation ou le débit gêne la compréhension."),
)
