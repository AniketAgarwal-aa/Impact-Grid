"""Real CSV, Excel (.xlsx), and PDF report & analysis export generators."""

import csv
import io
import json
from datetime import datetime
from typing import Any


def _csv_safe(val: Any) -> Any:
    """Prevent spreadsheet formula injection in CSV/XLSX string cells."""
    if not isinstance(val, str) or not val:
        return val
    if val[0] in ("=", "+", "@", "\t", "\r"):
        return f"'{val}"
    if val[0] == "-":
        try:
            float(val)
            return val
        except ValueError:
            return f"'{val}"
    return val


def _safe_text(val: Any) -> str:
    """Sanitize text for Latin-1 FPDF built-in fonts while keeping ASCII clean."""
    s = str(val if val is not None else "")
    replacements = {
        "\u20b9": "INR ",
        "\u20ac": "EUR ",
        "\u00a3": "GBP ",
        "\u2192": "->",
        "\u2014": "-",
        "\u2013": "-",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
    }
    for k, v in replacements.items():
        s = s.replace(k, v)
    return s.encode("latin-1", "replace").decode("latin-1")


def export_analysis_csv(analysis_data: dict) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Section", "Metric", "Value", "Unit / Notes"])
    writer.writerow(["Metadata", "Analysis ID", analysis_data.get("id"), ""])
    writer.writerow(["Metadata", "Project", _csv_safe(analysis_data.get("project_name") or ""), ""])
    writer.writerow(["Metadata", "Calculation Version", analysis_data.get("calculation_version"), ""])
    writer.writerow(["Metadata", "Currency", analysis_data.get("currency"), ""])
    writer.writerow(["Metadata", "Generated At (UTC)", datetime.utcnow().isoformat(), "ISO-8601"])
    writer.writerow(["Summary", "Change Size", analysis_data.get("change_size"), ""])
    writer.writerow(["Summary", "Risk Level", analysis_data.get("risk_level"), ""])
    writer.writerow(["Summary", "Risk Score", analysis_data.get("risk_score"), "0-100"])

    cost = analysis_data.get("cost_impact") or {}
    writer.writerow(["Cost", "Original Budget", cost.get("original"), analysis_data.get("currency")])
    writer.writerow(["Cost", "Estimated Increase", cost.get("increase"), analysis_data.get("currency")])
    writer.writerow(["Cost", "New Total", cost.get("new"), analysis_data.get("currency")])
    for k, v in (cost.get("breakdown") or {}).items():
        writer.writerow(["Cost Breakdown", k, v, analysis_data.get("currency")])

    time_i = analysis_data.get("time_impact") or {}
    writer.writerow(["Time", "Original Duration", time_i.get("original"), "calendar_days"])
    writer.writerow(["Time", "Estimated Increase", time_i.get("increase"), "calendar_days"])
    writer.writerow(["Time", "New Total", time_i.get("new"), "calendar_days"])
    for k, v in (time_i.get("breakdown") or {}).items():
        writer.writerow(["Time Breakdown", k, v, "calendar_days"])

    eff = analysis_data.get("effort_impact") or {}
    writer.writerow(["Effort", "Estimated Increase", eff.get("increase"), analysis_data.get("effort_unit", "person_days")])
    for k, v in (eff.get("breakdown") or {}).items():
        writer.writerow(["Effort Breakdown", k, v, analysis_data.get("effort_unit", "person_days")])

    for k, v in (analysis_data.get("risk_breakdown") or {}).items():
        writer.writerow(["Risk Breakdown", k, v, "0-100"])

    meta = analysis_data.get("engine_metadata") or {}
    if isinstance(meta, dict):
        for k, v in (meta.get("assumptions") or {}).items():
            writer.writerow(["Assumption", k, json.dumps(v) if isinstance(v, (dict, list)) else v, ""])

    return buf.getvalue().encode("utf-8")


def export_analysis_xlsx(analysis_data: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = "Impact Analysis"

    bold = Font(bold=True)
    ws.append(["Impact Grid - Change Impact Analysis Report"])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append(["Generated UTC", datetime.utcnow().isoformat()])
    ws.append(["Project", analysis_data.get("project_name") or ""])
    ws.append(["Calculation Version", str(analysis_data.get("calculation_version") or "6.0")])
    ws.append(["Currency", str(analysis_data.get("currency") or "INR")])
    ws.append([])

    ws.append(["Category", "Metric", "Value", "Unit"])
    for cell in ws[ws.max_row]:
        cell.font = bold

    cost = analysis_data.get("cost_impact") or {}
    time_i = analysis_data.get("time_impact") or {}
    eff = analysis_data.get("effort_impact") or {}
    cur = str(analysis_data.get("currency") or "INR")

    rows = [
        ("Summary", "Change Size", analysis_data.get("change_size"), ""),
        ("Summary", "Risk Level", analysis_data.get("risk_level"), ""),
        ("Summary", "Risk Score", analysis_data.get("risk_score"), "0-100"),
        ("Cost", "Original", cost.get("original"), cur),
        ("Cost", "Increase", cost.get("increase"), cur),
        ("Cost", "New Total", cost.get("new"), cur),
        ("Time", "Original", time_i.get("original"), "calendar_days"),
        ("Time", "Increase", time_i.get("increase"), "calendar_days"),
        ("Time", "New Total", time_i.get("new"), "calendar_days"),
        ("Effort", "Increase", eff.get("increase"), analysis_data.get("effort_unit", "person_days")),
    ]
    for r in rows:
        ws.append(list(r))

    for k, v in (cost.get("breakdown") or {}).items():
        ws.append(["Cost Breakdown", k, v, cur])
    for k, v in (time_i.get("breakdown") or {}).items():
        ws.append(["Time Breakdown", k, v, "calendar_days"])
    for k, v in (eff.get("breakdown") or {}).items():
        ws.append(["Effort Breakdown", k, v, analysis_data.get("effort_unit", "person_days")])

    ws_comp = wb.create_sheet("Affected Components")
    ws_comp.append(["Name", "Type", "Impact Level", "Estimated Hours", "Description"])
    for cell in ws_comp[1]:
        cell.font = bold
    for c in analysis_data.get("affected_components") or []:
        ws_comp.append([
            c.get("name", ""),
            c.get("type", ""),
            c.get("impact_level", ""),
            c.get("estimated_hours", 0),
            c.get("impact_description", c.get("description", "")),
        ])

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def export_analysis_pdf(analysis_data: dict) -> bytes:
    from fpdf import FPDF

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, _safe_text("Impact Grid - Change Impact Report"), new_x="LMARGIN", new_y="NEXT")

    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 6, _safe_text(f"Generated UTC: {datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')} | Engine: v{analysis_data.get('calculation_version', '6.0')}"), new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 6, _safe_text(f"Project: {analysis_data.get('project_name') or 'N/A'} | Currency: {analysis_data.get('currency', 'INR')}"), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)

    cost = analysis_data.get("cost_impact") or {}
    time_i = analysis_data.get("time_impact") or {}
    eff = analysis_data.get("effort_impact") or {}

    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, _safe_text("Executive Summary"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    summary_lines = [
        f"Change Size: {analysis_data.get('change_size')} | Risk: {str(analysis_data.get('risk_level')).upper()} ({analysis_data.get('risk_score')}/100)",
        f"Cost Increase: {cost.get('increase')} {analysis_data.get('currency')} (New Total: {cost.get('new')})",
        f"Time Increase: {time_i.get('increase')} days (New Duration: {time_i.get('new')} days)",
        f"Effort Increase: {eff.get('increase')} {analysis_data.get('effort_unit', 'person_days')}",
        f"Dependency Chain: {analysis_data.get('dependency_chain') or 'None'}",
    ]
    for line in summary_lines:
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(pdf.epw, 6, _safe_text(line), new_x="LMARGIN", new_y="NEXT")

    pdf.ln(3)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, _safe_text("Recommendations"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    for rec in analysis_data.get("recommendations") or []:
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(pdf.epw, 6, _safe_text(f"- {rec}"), new_x="LMARGIN", new_y="NEXT")

    raw = pdf.output()
    return bytes(raw)


def export_project_report_csv(report: dict) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    proj = report.get("project") or {}
    summary = report.get("summary") or {}
    writer.writerow(["Section", "Field", "Value"])
    writer.writerow(["Metadata", "Generated UTC", datetime.utcnow().isoformat()])
    for k, v in proj.items():
        writer.writerow(["Project", k, v])
    for k, v in summary.items():
        writer.writerow(["Summary", k, json.dumps(v) if isinstance(v, dict) else v])
    return buf.getvalue().encode("utf-8")


def export_project_report_xlsx(report: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = "Project Report"
    proj = report.get("project") or {}
    summary = report.get("summary") or {}
    ws.append(["Impact Grid - Project Report"])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append(["Generated UTC", datetime.utcnow().isoformat()])
    ws.append([])
    ws.append(["Project Field", "Value"])
    for k, v in proj.items():
        ws.append([k, str(v)])
    ws.append([])
    ws.append(["Summary Metric", "Value"])
    for k, v in summary.items():
        ws.append([k, json.dumps(v) if isinstance(v, dict) else v])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def export_project_report_pdf(report: dict) -> bytes:
    from fpdf import FPDF

    proj = report.get("project") or {}
    summary = report.get("summary") or {}
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, _safe_text(f"Impact Grid Project Report: {proj.get('name', 'Project')}"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 6, _safe_text(f"Generated UTC: {datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')}"), new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 6, _safe_text(f"Status: {proj.get('status')} | Stage: {proj.get('stage')} | Currency: {proj.get('currency')}"), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, _safe_text("Summary Metrics"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    for k, v in summary.items():
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(pdf.epw, 6, _safe_text(f"{k}: {v}"), new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())
