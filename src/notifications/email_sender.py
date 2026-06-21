from __future__ import annotations
import logging
import os
import smtplib
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

from ..models.property import PropertyChange

logger = logging.getLogger(__name__)

TEMPLATE_PATH = Path(__file__).parent / "templates" / "daily_digest.html"

SOURCE_LABELS = {
    "99acres":   "99acres",
    "nobroker":  "NoBroker",
    "housing":   "Housing.com",
    "google_ad": "Google Ad",
    "meta_ad":   "Meta Ad",
}

BADGE_COLORS = {
    "new":          "#16a34a",   # green
    "price_drop":   "#dc2626",   # red
    "price_rise":   "#d97706",   # amber
    "status_change": "#2563eb",  # blue
}


def _render_property_card(change: PropertyChange) -> str:
    p = change.property
    badge_color = BADGE_COLORS.get(change.status, "#6b7280")
    source_label = SOURCE_LABELS.get(p.source, p.source)

    img_html = (
        f'<img src="{p.image_url}" alt="Property" '
        f'style="width:100%;height:180px;object-fit:cover;border-radius:8px 8px 0 0;">'
        if p.image_url
        else '<div style="width:100%;height:80px;background:#e5e7eb;border-radius:8px 8px 0 0;'
             'display:flex;align-items:center;justify-content:center;color:#9ca3af;font-size:13px;">'
             'No image</div>'
    )

    details = []
    if p.bhk:
        details.append(f"<b>{p.bhk} BHK</b>")
    if p.area_sqft:
        details.append(p.area_display)
    if p.locality:
        details.append(f"📍 {p.locality}")
    if p.possession:
        details.append(f"🔑 {p.possession}")
    if p.developer:
        details.append(f"🏗 {p.developer}")

    return f"""
    <div style="background:#fff;border:1px solid #e5e7eb;border-radius:10px;
                overflow:hidden;margin-bottom:20px;max-width:380px;
                display:inline-block;vertical-align:top;width:100%;
                box-shadow:0 1px 3px rgba(0,0,0,0.08);">
      {img_html}
      <div style="padding:16px;">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
          <span style="background:{badge_color};color:#fff;font-size:11px;font-weight:700;
                       padding:3px 8px;border-radius:4px;letter-spacing:0.5px;">
            {change.change_label}
          </span>
          <span style="font-size:11px;color:#6b7280;background:#f3f4f6;
                       padding:2px 7px;border-radius:4px;">{source_label}</span>
        </div>
        <div style="font-size:15px;font-weight:600;color:#111827;margin-bottom:6px;
                    line-height:1.4;">{p.title[:80]}</div>
        <div style="font-size:20px;font-weight:700;color:#1d4ed8;margin-bottom:10px;">
          {p.price_display}
        </div>
        <div style="font-size:13px;color:#4b5563;line-height:1.7;">
          {"<br>".join(details)}
        </div>
        <a href="{p.url}" target="_blank"
           style="display:inline-block;margin-top:14px;padding:8px 18px;
                  background:#1d4ed8;color:#fff;text-decoration:none;
                  border-radius:6px;font-size:13px;font-weight:600;">
          View Property →
        </a>
      </div>
    </div>
    """


def build_email_html(changes: list[PropertyChange], prefs: dict) -> str:
    today = datetime.now().strftime("%d %B %Y")
    user_name = prefs.get("user", {}).get("name", "there")
    localities = ", ".join(prefs.get("search", {}).get("localities", []))

    new_count = sum(1 for c in changes if c.status == "new")
    change_count = len(changes) - new_count

    summary_parts = []
    if new_count:
        summary_parts.append(f"<b>{new_count} new listing{'s' if new_count > 1 else ''}</b>")
    if change_count:
        summary_parts.append(f"<b>{change_count} update{'s' if change_count > 1 else ''}</b>")
    summary = " and ".join(summary_parts)

    # Group by source
    by_source: dict[str, list[PropertyChange]] = {}
    for c in changes:
        by_source.setdefault(c.property.source, []).append(c)

    sections_html = ""
    for source, source_changes in by_source.items():
        label = SOURCE_LABELS.get(source, source)
        cards_html = "".join(_render_property_card(c) for c in source_changes)
        sections_html += f"""
        <div style="margin-bottom:32px;">
          <h2 style="font-size:16px;font-weight:700;color:#374151;
                     border-bottom:2px solid #e5e7eb;padding-bottom:8px;margin-bottom:16px;">
            {label} <span style="font-weight:400;color:#6b7280;font-size:13px;">
              ({len(source_changes)} listing{'s' if len(source_changes)>1 else ''})
            </span>
          </h2>
          <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:16px;">
            {cards_html}
          </div>
        </div>
        """

    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    return (
        template
        .replace("{{TODAY}}", today)
        .replace("{{USER_NAME}}", user_name)
        .replace("{{LOCALITIES}}", localities)
        .replace("{{SUMMARY}}", summary)
        .replace("{{SECTIONS}}", sections_html)
        .replace("{{TOTAL}}", str(len(changes)))
    )


class GmailSender:
    def __init__(self, settings: dict):
        email_cfg = settings.get("email", {})
        self.sender = os.environ.get(email_cfg.get("sender_env", "GMAIL_ADDRESS"), "")
        self.password = os.environ.get(email_cfg.get("app_password_env", "GMAIL_APP_PASSWORD"), "")

    def send(self, to: str | list[str], subject: str, html_body: str) -> bool:
        if not self.sender or not self.password:
            logger.error("Gmail credentials not set. Check GMAIL_ADDRESS and GMAIL_APP_PASSWORD env vars.")
            return False
        recipients = [to] if isinstance(to, str) else to
        try:
            msg = MIMEMultipart("alternative")
            msg["Subject"] = subject
            msg["From"] = f"Property Alert <{self.sender}>"
            msg["To"] = ", ".join(recipients)
            msg.attach(MIMEText(html_body, "html", "utf-8"))

            with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
                server.login(self.sender, self.password)
                server.sendmail(self.sender, recipients, msg.as_string())
            logger.info(f"Email sent to {', '.join(recipients)}")
            return True
        except Exception as e:
            logger.error(f"Failed to send email: {e}")
            return False
