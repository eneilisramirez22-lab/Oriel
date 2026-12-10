"""Transactional invoice and WhatsApp delivery helpers for ORIEL."""
from __future__ import annotations

import base64
import html
import io
import json
import os
import urllib.error
import urllib.request

import phonenumbers
import qrcode
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def whatsapp_number(value: str) -> str | None:
    """Return an E.164 number without the plus sign, defaulting local numbers to DO."""
    try:
        parsed = phonenumbers.parse(value, "DO")
    except phonenumbers.NumberParseException:
        return None
    if not phonenumbers.is_valid_number(parsed):
        return None
    return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164).lstrip("+")


def qr_png_data(url: str) -> str:
    qr = qrcode.QRCode(box_size=6, border=3, error_correction=qrcode.constants.ERROR_CORRECT_M)
    qr.add_data(url)
    qr.make(fit=True)
    image = qr.make_image(fill_color="#151719", back_color="white")
    output = io.BytesIO()
    image.save(output, format="PNG")
    return "data:image/png;base64," + base64.b64encode(output.getvalue()).decode("ascii")


def invoice_pdf(order: dict, lines: list[dict], qr_url: str, store: dict) -> bytes:
    output = io.BytesIO()
    document = SimpleDocTemplate(
        output, pagesize=letter, rightMargin=20 * mm, leftMargin=20 * mm,
        topMargin=18 * mm, bottomMargin=18 * mm,
        title=f"Comprobante ORIEL {order['numero_pedido']}",
        author="ORIEL",
    )
    styles = getSampleStyleSheet()
    story = [
        Paragraph("ORIEL", styles["Title"]),
        Paragraph("Comprobante de pedido · Pago contra entrega", styles["Heading2"]),
        Paragraph(f"Pedido: {html.escape(str(order['numero_pedido']))}", styles["Normal"]),
        Paragraph(f"Fecha: {html.escape(str(order.get('fecha_creacion', ''))[:16].replace('T', ' '))}", styles["Normal"]),
        Paragraph(f"Estado: {html.escape(str(order.get('estado', 'pendiente')))}", styles["Normal"]),
        Spacer(1, 8 * mm),
    ]
    rows = [["Cant.", "Artículo", "Precio", "Importe"]]
    for line in lines:
        rows.append([
            str(line["cantidad"]),
            Paragraph(html.escape(str(line["nombre_producto"])), styles["Normal"]),
            f"RD$ {float(line['precio_unitario']):,.2f}",
            f"RD$ {float(line['subtotal']):,.2f}",
        ])
    rows.append(["", "", "Total", f"RD$ {float(order['total']):,.2f}"])
    table = Table(rows, colWidths=[18 * mm, 78 * mm, 38 * mm, 38 * mm], repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1b1d1f")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("ALIGN", (0, 0), (0, -1), "CENTER"),
        ("ALIGN", (2, 1), (-1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("GRID", (0, 0), (-1, -2), 0.35, colors.HexColor("#d9d9d9")),
        ("LINEABOVE", (2, -1), (-1, -1), 0.8, colors.HexColor("#1b1d1f")),
        ("FONTNAME", (2, -1), (-1, -1), "Helvetica-Bold"),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    story.extend([table, Spacer(1, 10 * mm)])
    qr = qrcode.make(qr_url)
    qr_buffer = io.BytesIO()
    qr.save(qr_buffer, format="PNG")
    qr_buffer.seek(0)
    story.append(Image(qr_buffer, width=36 * mm, height=36 * mm))
    story.extend([
        Paragraph("Escanea el código QR para consultar este comprobante.", styles["Normal"]),
        Spacer(1, 5 * mm),
        Paragraph(html.escape(str(store.get("address", ""))), styles["Normal"]),
        Paragraph(html.escape(str(store.get("email", ""))), styles["Normal"]),
        Paragraph("Este comprobante corresponde a un pedido pagadero contra entrega.", styles["Italic"]),
    ])
    document.build(story)
    return output.getvalue()


def send_invoice_email(to_email: str, order: dict, pdf_bytes: bytes, invoice_url: str) -> bool:
    api_key = os.getenv("RESEND_API_KEY", "").strip()
    sender = os.getenv("EMAIL_FROM", "").strip()
    if not api_key or not sender:
        return False
    payload = {
        "from": sender,
        "to": [to_email],
        "subject": f"Comprobante de tu pedido {order['numero_pedido']} · ORIEL",
        "html": (
            f"<p>Gracias por tu pedido. Adjuntamos el comprobante "
            f"<b>{html.escape(str(order['numero_pedido']))}</b>.</p>"
            f"<p>También puedes consultarlo aquí: <a href=\"{html.escape(invoice_url, quote=True)}\">"
            "Ver comprobante</a>.</p><p>El pago es contra entrega.</p>"
        ),
        "attachments": [{
            "filename": f"ORIEL-{order['numero_pedido']}.pdf",
            "content": base64.b64encode(pdf_bytes).decode("ascii"),
            "content_type": "application/pdf",
        }],
    }
    request = urllib.request.Request(
        "https://api.resend.com/emails",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return 200 <= response.status < 300
    except (urllib.error.URLError, TimeoutError):
        return False


def send_whatsapp(phone: str, order: dict, invoice_url: str) -> bool:
    token = os.getenv("WHATSAPP_ACCESS_TOKEN", "").strip()
    phone_number_id = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "").strip()
    template = os.getenv("WHATSAPP_TEMPLATE_NAME", "oriel_pedido_confirmado").strip()
    language = os.getenv("WHATSAPP_TEMPLATE_LANGUAGE", "es").strip()
    api_version = os.getenv("WHATSAPP_API_VERSION", "v27.0").strip()
    destination = whatsapp_number(phone)
    if not token or not phone_number_id or not destination:
        return False
    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": destination,
        "type": "template",
        "template": {
            "name": template,
            "language": {"code": language},
            "components": [{
                "type": "body",
                "parameters": [
                    {"type": "text", "text": str(order["numero_pedido"])},
                    {"type": "text", "text": invoice_url},
                ],
            }],
        },
    }
    request = urllib.request.Request(
        f"https://graph.facebook.com/{api_version}/{phone_number_id}/messages",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return 200 <= response.status < 300
    except (urllib.error.URLError, TimeoutError):
        return False
