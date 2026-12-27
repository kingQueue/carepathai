import base64
import re
import zlib

from carepath.documents.pdf import render_discharge_pdf
from carepath.workflows.standard_actions import CARE_TEAM_HEADING


def pages(sections: list[dict], omitted: int = 0) -> list[str]:
    """The text of each page of the rendered document."""
    pdf = render_discharge_pdf(
        {
            "patient_id": "synthetic-001",
            "schema_version": "1.0",
            "document": {"title": "Draft", "summary": "A summary.", "sections": sections},
            "answered_items": [],
            "omitted_items": [
                {"label": f"Item {index}", "question": "Unanswered?"} for index in range(omitted)
            ],
        }
    )
    result = []
    for stream in re.findall(rb"stream\r?\n(.*?)endstream", pdf, re.DOTALL):
        content = zlib.decompress(base64.a85decode(b"<~" + stream.strip(), adobe=True))
        result.append("\n".join(re.findall(r"\((.*?)\) Tj", content.decode("latin-1"))))
    return result


def bullets(count: int) -> str:
    return "\n".join(f"- line {index}" for index in range(count))


def test_a_heading_is_never_alone_at_the_bottom_of_a_page():
    # Push the second heading down one line at a time, across the end of the page.
    for size in range(25, 60):
        rendered = pages(
            [
                {"heading": "Before", "body": bullets(size)},
                {"heading": "Diagnoses", "body": "- Anemia\n- Prediabetes\n- Asthma\n- Stroke"},
            ]
        )
        page = next(text for text in rendered if "Diagnoses" in text)
        assert "Anemia" in page and "Asthma" in page, size


def test_a_long_list_keeps_every_line_and_starts_under_its_heading():
    rendered = pages([{"heading": "Discharge Medications", "body": bullets(120)}])
    assert "line 0" in rendered[0] and len(rendered) == 3
    text = "\n".join(rendered).split("\n")
    assert [line for line in text if line.startswith("- line")] == bullets(120).split("\n")


def test_the_care_team_pages_can_be_removed():
    rendered = pages(
        [
            {"heading": "Follow-Up", "body": "- Primary care"},
            {"heading": CARE_TEAM_HEADING, "body": "- Stress"},
            {"heading": "Allergies", "body": "None recorded."},
        ],
        omitted=2,
    )
    patient, staff = rendered
    assert "Primary care" in patient and "None recorded." in patient
    assert "Stress" not in patient and "Item 0" not in patient
    # The open questions follow the care team's list instead of taking another sheet.
    assert "Stress" in staff and "Item 1" in staff
