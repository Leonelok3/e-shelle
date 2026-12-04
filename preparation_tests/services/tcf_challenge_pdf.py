"""Portable summary of the TCF challenge and the learner's next exercises."""
from io import BytesIO
from xml.sax.saxutils import escape

from django.utils.text import Truncator
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def build_challenge_pdf(challenge, comparison_rows, revision_plan):
    buffer = BytesIO()
    styles = getSampleStyleSheet()
    styles["Heading1"].textColor = colors.HexColor("#182b40")
    styles["Heading2"].textColor = colors.HexColor("#962c26")
    doc = SimpleDocTemplate(
        buffer, pagesize=A4, title="E-Shelle Canada — Bilan Objectif Jour J",
        author="E-Shelle Canada", leftMargin=42, rightMargin=42, topMargin=42, bottomMargin=42,
    )
    story = [
        Paragraph("E-Shelle Canada · TCF Canada", styles["Normal"]),
        Paragraph("Mon bilan Objectif Jour J", styles["Heading1"]),
        Paragraph(f"Défi de 14 jours terminé · Niveau visé pour les corrections : {escape(challenge.target_level)}", styles["Normal"]),
    ]
    if challenge.exam_date:
        story.append(Paragraph(f"Date d’examen renseignée : {challenge.exam_date:%d/%m/%Y}", styles["Normal"]))
    story.extend([Spacer(1, 12), Paragraph("Mes résultats d’entraînement", styles["Heading2"])])

    score_rows = [("Compétence", "Diagnostic", "Jour 14", "Écart")]
    for row in comparison_rows:
        before = "/".join(map(str, row["before"])) if row["before"] else "—"
        after = "/".join(map(str, row["after"])) if row["after"] else "—"
        difference = f'{row["difference"]:+d}' if row["difference"] is not None else "—"
        score_rows.append((row["label"], before, after, difference))
    table = Table(score_rows, colWidths=[230, 90, 90, 75], hAlign="LEFT")
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#182b40")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("ALIGN", (1, 0), (-1, -1), "CENTER"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.HexColor("#f4f6f9"), colors.white]),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), 9),
    ]))
    story.extend([table, Spacer(1, 10)])
    if any(row["overtime"] for row in comparison_rows):
        story.append(Paragraph("Certaines réponses ont été rendues hors temps. Leur écart reste vide.", styles["Normal"]))
    story.append(Paragraph("Mes prochaines révisions", styles["Heading2"]))
    for number, step in enumerate(revision_plan, 1):
        label = escape(step["label"])
        action = escape(Truncator(step["action"]).chars(330))
        story.append(Paragraph(f"<b>{number}. {label}</b><br/>{action}", styles["BodyText"]))
        if step.get("check"):
            story.append(Paragraph(escape(Truncator(step["check"]).chars(190)), styles["BodyText"]))
        story.append(Spacer(1, 5))
    if not revision_plan:
        story.append(Paragraph("Pour entretenir tes acquis, prévois une dernière séance sur un sujet inédit.", styles["BodyText"]))
    story.append(Spacer(1, 10))
    story.append(Paragraph("E-Shelle Canada · Bilan pédagogique de préparation au TCF Canada", styles["Normal"]))
    doc.build(story)
    buffer.seek(0)
    return buffer
