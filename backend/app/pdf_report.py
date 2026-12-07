"""Local PDF weekly report generator using ReportLab."""

from __future__ import annotations

import io
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.statistics_engine import WeeklyReport


def render_weekly_report_pdf(report: WeeklyReport) -> bytes:
    """Render a WeeklyReport into a local PDF byte buffer."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter, title=f"Voice Pattern Report {report.week_start}")
    styles = getSampleStyleSheet()
    story = []

    title_suffix = " [DEMO MODE]" if report.is_demo else ""
    story.append(Paragraph(f"Voice Pattern Monitor — 1-Week Report{title_suffix}", styles["Title"]))
    story.append(
        Paragraph(
            f"Window: {report.week_start} to {report.week_end} | Language: {report.language_mix} | Phase: {report.phase}",
            styles["Normal"],
        )
    )
    story.append(Spacer(1, 10))
    story.append(Paragraph(f"<b>Disclaimer:</b> {report.disclaimer}", styles["Normal"]))
    story.append(Spacer(1, 12))

    story.append(Paragraph("Summary", styles["Heading2"]))
    story.append(Paragraph(report.template_narrative, styles["Normal"]))
    story.append(Spacer(1, 10))

    story.append(Paragraph("Data Coverage & Uncertainty", styles["Heading2"]))
    story.append(
        Paragraph(
            f"Usable days: {report.usable_days_in_window} | Usable speech: {report.total_usable_minutes_in_window:.1f} min | "
            f"Logged gaps: {report.gap_count_in_window}. {report.uncertainty_note}",
            styles["Normal"],
        )
    )
    story.append(Spacer(1, 12))

    story.append(Paragraph("Measured Findings", styles["Heading2"]))
    if report.flags:
        rows = [["ID", "Feature", "Difference", "Days", "Week Med", "Baseline", "Max Dev"]]
        for fl in report.flags:
            status_tag = " [Marked Wrong]" if fl.marked_wrong else ""
            rows.append(
                [
                    fl.finding_id,
                    fl.feature_label + status_tag,
                    fl.measured_description,
                    ", ".join(fl.flagged_days),
                    f"{fl.week_median}",
                    f"{fl.baseline_median}",
                    f"{fl.max_robust_deviation}x",
                ]
            )
        table = Table(rows, repeatRows=1)
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2F6B75")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#FAFAFA")),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#BBDDD1")),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                ]
            )
        )
        story.append(table)
    else:
        story.append(Paragraph("No features exceeded the 2-robust-deviation / 3-of-7-day threshold.", styles["Normal"]))

    story.append(Spacer(1, 12))
    story.append(Paragraph("Comparison with Earlier Weeks", styles["Heading2"]))
    story.append(Paragraph(report.comparison_summary, styles["Normal"]))

    if report.user_notes:
        story.append(Spacer(1, 12))
        story.append(Paragraph("User Context Notes", styles["Heading2"]))
        for note in report.user_notes:
            story.append(
                Paragraph(
                    f"- {note.get('day_date', '')} [{note.get('tag', '')}]: {note.get('note_text', '')}",
                    styles["Normal"],
                )
            )

    doc.build(story)
    return buf.getvalue()
