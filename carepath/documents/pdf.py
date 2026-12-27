from __future__ import annotations

from html import escape
from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from carepath.workflows.standard_actions import CARE_TEAM_HEADING


def _section(section: dict, styles) -> list:
    """A heading and its text, one paragraph per line, so a heading always stays with the first
    three lines of its text and a long list can still continue on the next page."""
    story = [Paragraph(escape(section["heading"]), styles["CarePathHeading"])]
    style = styles["CarePathFirstLine"]
    for line in section["body"].split("\n"):
        if line.strip():
            story.append(Paragraph(escape(line), style))
            style = styles["CarePathLine"]
        else:  # a blank line starts a new block, with space above it
            style = styles["CarePathFirstLine"]
    for line in story[1:3]:
        line.keepWithNext = line is not story[-1]
    return story


def render_discharge_pdf(payload: dict) -> bytes:
    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=letter,
        rightMargin=0.7 * inch,
        leftMargin=0.7 * inch,
        topMargin=0.65 * inch,
        bottomMargin=0.65 * inch,
        title=payload["document"]["title"],
        author="CarePath AI",
    )
    styles = getSampleStyleSheet()
    styles.add(
        ParagraphStyle(
            name="CarePathTitle",
            parent=styles["Title"],
            textColor=colors.HexColor("#174ea6"),
            fontSize=18,
            leading=22,
            alignment=TA_CENTER,
            spaceAfter=14,
        )
    )
    styles.add(
        ParagraphStyle(
            name="CarePathHeading",
            parent=styles["Heading2"],
            textColor=colors.HexColor("#174ea6"),
            fontSize=12,
            leading=15,
            spaceBefore=12,
            spaceAfter=5,
            keepWithNext=1,
        )
    )
    styles.add(ParagraphStyle(name="CarePathFirstLine", parent=styles["BodyText"], spaceAfter=0))
    styles.add(
        ParagraphStyle(name="CarePathLine", parent=styles["CarePathFirstLine"], spaceBefore=0)
    )
    story = [
        Paragraph(escape(payload["document"]["title"]), styles["CarePathTitle"]),
        Paragraph("Synthetic training document — requires clinical review", styles["Italic"]),
        *(
            []
            if payload.get("human_review", {}).get("completed", True)
            else [
                Paragraph(
                    "<b>Made automatically. No person has reviewed this document.</b>",
                    styles["BodyText"],
                )
            ]
        ),
        Spacer(1, 10),
        Table(
            [["Patient ID", escape(payload["patient_id"])], ["Schema", payload["schema_version"]]],
            colWidths=[1.2 * inch, 5.4 * inch],
            style=TableStyle(
                [
                    ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#e8f0fe")),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#dadce0")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 9),
                    ("PADDING", (0, 0), (-1, -1), 6),
                ]
            ),
        ),
        Paragraph("Summary", styles["CarePathHeading"]),
        Paragraph(escape(payload["document"]["summary"]), styles["BodyText"]),
    ]
    sections = payload["document"]["sections"]
    care_team = [item for item in sections if item["heading"] == CARE_TEAM_HEADING]
    for section in sections:
        if section not in care_team:
            story.extend(_section(section, styles))
    if payload["answered_items"]:
        story.append(Paragraph("Human-provided clarifications", styles["CarePathHeading"]))
        for item in payload["answered_items"]:
            story.append(
                Paragraph(
                    f"<b>{escape(item['label'])}:</b> {escape(item['answer'])}",
                    styles["BodyText"],
                )
            )
    # The care team's pages start on a new sheet, so they can be taken out before the patient
    # gets the papers. Everything after this point is for staff too.
    if care_team or payload["omitted_items"]:
        story.append(PageBreak())
    for section in care_team:
        story.extend(_section(section, styles))
    if payload["omitted_items"]:
        story.append(Paragraph("Items omitted from discharge", styles["CarePathHeading"]))
        for item in payload["omitted_items"]:
            story.append(
                Paragraph(
                    f"<b>{escape(item['label'])}:</b> {escape(item['question'])}",
                    styles["BodyText"],
                )
            )
    policy_review = payload.get("policy_conflict_review", {})
    conflicts = policy_review.get("conflicts", [])
    resolutions = {
        item["conflict_id"]: item for item in policy_review.get("resolutions", [])
    }
    if conflicts:
        story.append(Paragraph("Policy conflict review", styles["CarePathHeading"]))
        for conflict in conflicts:
            story.append(Paragraph(escape(conflict["label"]), styles["Heading3"]))
            story.append(Paragraph(escape(conflict["explanation"]), styles["BodyText"]))
            for option in conflict["options"]:
                story.append(
                    Paragraph(
                        f"<b>{escape(option['citation_key'])}</b>: "
                        f"{escape(option['directive'])}",
                        styles["BodyText"],
                    )
                )
            resolution = resolutions.get(conflict["conflict_id"], {})
            selected_best_practice = resolution.get("selected_best_practice") or {}
            chosen = (
                resolution.get("selected_citation")
                or selected_best_practice.get("recommendation")
                or resolution.get("custom_response", "")
            )
            direction = (
                "Used automatically, to be confirmed"
                if resolution.get("automatic")
                else "Human-approved direction"
            )
            if chosen:
                story.append(
                    Paragraph(
                        f"<b>{direction}:</b> {escape(chosen)}",
                        styles["BodyText"],
                    )
                )
    decision_notes = payload["document"].get("decision_support_notes", [])
    if decision_notes:
        story.append(Paragraph("Decision-support notes", styles["CarePathHeading"]))
        for note in decision_notes:
            story.append(Paragraph(escape(note), styles["BodyText"]))
    citations = payload["document"].get("citations", [])
    if citations:
        story.append(Paragraph("Sources", styles["CarePathHeading"]))
        story.append(
            Paragraph("<br/>".join(escape(item) for item in citations), styles["BodyText"])
        )
    story.extend(
        [
            Spacer(1, 18),
            Paragraph(
                "This document is decision support only. A qualified clinician must review it "
                "before it is used for discharge.",
                styles["Italic"],
            ),
        ]
    )
    document.build(story)
    return buffer.getvalue()
