"""Bounded PDF export of an already authorized report. No fetching remote resources."""
import io
import json
from xml.sax.saxutils import escape


def flatten(value, path=""):
    if isinstance(value, dict) and value:
        for key, item in value.items():
            yield from flatten(item, f"{path}.{key}" if path else str(key))
    elif isinstance(value, list) and value:
        for i, item in enumerate(value):
            yield from flatten(item, f"{path}[{i}]")
    else:
        yield path, value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def report_pdf(report: dict) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, LongTable, TableStyle
    # Bound processing and rendering. Reject oversize instead of silently dropping rows.
    encoded = json.dumps(report, ensure_ascii=False)
    if len(encoded) > 200_000:
        raise ValueError("Report too large for PDF; shorten the date range.")
    rows = list(flatten(report))
    if len(rows) > 1200 or any(len(k) > 500 or len(str(v)) > 1500 for k, v in rows):
        raise ValueError("Report too large for PDF; shorten the date range.")
    # Built-in Helvetica cannot represent every script. Escape unsupported characters
    # explicitly, never silently substitute a different employee name or identifier.
    def safe(value):
        value = str(value).encode('cp1252', errors='backslashreplace').decode('cp1252')
        value = ''.join(c if c.isprintable() else ' ' for c in value)
        return escape(value)
    styles = getSampleStyleSheet()
    cell = ParagraphStyle('WFOSCell', parent=styles['BodyText'], fontSize=8, leading=11, splitLongWords=True)
    out = io.BytesIO()
    doc = SimpleDocTemplate(out, pagesize=A4, leftMargin=36, rightMargin=36, topMargin=40, bottomMargin=40, title='Workforce OS | Employee Intelligence')
    content = [Paragraph('Employee Intelligence', styles['Title']), Paragraph('Workforce OS | Authorized report snapshot', styles['Heading3']), Spacer(1, 12)]
    data = [[Paragraph('Field', cell), Paragraph('Reported value', cell)]]
    data += [[Paragraph(safe(k), cell), Paragraph(safe(v), cell)] for k,v in rows]
    table = LongTable(data, colWidths=[doc.width * .48, doc.width * .52], repeatRows=1)
    table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#e2e8f0')),('VALIGN',(0,0),(-1,-1),'TOP'),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,colors.HexColor('#f8fafc')]),('BOTTOMPADDING',(0,0),(-1,-1),5),('TOPPADDING',(0,0),(-1,-1),5)]))
    content.append(table)
    def footer(canvas, document):
        canvas.setFont('Helvetica', 8)
        canvas.drawString(36, 22, 'Workforce OS | Confidential — authorized recipients only')
        canvas.drawRightString(A4[0]-36, 22, f'Page {document.page}')
    doc.build(content, onFirstPage=footer, onLaterPages=footer)
    return out.getvalue()
