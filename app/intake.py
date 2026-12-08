import email
from email import policy


def pdf_attachments(raw):
    """PDF attachments of an .eml file, in the order they appear, including ones inside a forwarded email."""
    message = email.message_from_bytes(raw, policy=policy.default)
    found = []
    for part in message.walk():
        name = (part.get_filename() or "").lower()
        if part.get_content_type() == "application/pdf" or name.endswith(".pdf"):
            data = part.get_payload(decode=True)
            if data and data[:5] == b"%PDF-":
                found.append(data)
    return found
