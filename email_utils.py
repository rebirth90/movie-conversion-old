
import smtplib
import logging
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.application import MIMEApplication
from pathlib import Path
from typing import List, Optional
import config

logger = logging.getLogger(__name__)

def send_failure_email(subject: str, body: str, attachment_paths: Optional[List[Path]] = None) -> bool:
    """
    Send an email notification via SMTP with optional file attachments.
    
    Args:
        subject (str): The email subject line.
        body (str): The email body text.
        attachment_paths (Optional[List[Path]]): List of file paths to attach (e.g. logs).
        
    Returns:
        bool: True if sent successfully, False otherwise.
        
    Behavior:
        - Skips sending if SMTP config is missing/empty.
        - Tries to attach files; logs error but continues if an attachment fails.
        - Supports both STARTTLS (port 587) and standard SSL (usually 465, but configurable).
    """
    if not config.EMAIL_SMTP_HOST:
        logger.warning("Email configuration missing, skipping notification.")
        return False

    try:
        msg = MIMEMultipart()
        msg['From'] = config.EMAIL_SMTP_USERNAME
        msg['To'] = config.EMAIL_RECIPIENT
        msg['Subject'] = f"[MovieConversion] FAILURE: {subject}"

        msg.attach(MIMEText(body, 'plain'))

        if attachment_paths:
            for path in attachment_paths:
                if path and path.exists():
                    try:
                        with open(path, "rb") as f:
                            part = MIMEApplication(f.read(), Name=path.name)
                        part['Content-Disposition'] = f'attachment; filename="{path.name}"'
                        msg.attach(part)
                    except Exception as e:
                        logger.error(f"Failed to attach file {path}: {e}")

        # Connect to SMTP Server
        if config.EMAIL_SMTP_SSL:
            server = smtplib.SMTP_SSL(config.EMAIL_SMTP_HOST, config.EMAIL_SMTP_PORT)
        else:
            server = smtplib.SMTP(config.EMAIL_SMTP_HOST, config.EMAIL_SMTP_PORT)
            server.starttls() # Upgrade connection to secure

        server.login(config.EMAIL_SMTP_USERNAME, config.EMAIL_SMTP_PASSWORD)
        server.send_message(msg)
        server.quit()
        
        logger.info(f"Failure notification sent to {config.EMAIL_RECIPIENT}")
        return True

    except Exception as e:
        logger.error(f"Failed to send email: {e}")
        return False
