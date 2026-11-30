"""Header decoding in `_parse_message` (found in P103-S1): RFC 2047 encoded
words, what mail clients send for umlauts, arrive decoded - for every
protocol, not only Graph."""

from email.message import EmailMessage

from mail_connector.main import _parse_message


def test_encoded_subject_sender_and_attachment_name_are_decoded():
    message = EmailMessage()
    message["From"] = "Jürgen Müller <juergen@example.org>"
    message["To"] = "poststelle@example.org"
    message["Subject"] = "Bauantrag Musterstraße 5"
    message.set_content("Hallo")
    message.add_attachment(
        b"%PDF-1.4", maintype="application", subtype="pdf", filename="Lageplan Grünfläche.pdf"
    )
    raw = message.as_bytes()
    assert b"=?utf-8?" in raw  # really encoded on the wire

    from_address, subject, _, body, attachments = _parse_message(raw)
    assert subject == "Bauantrag Musterstraße 5"
    assert from_address == "Jürgen Müller <juergen@example.org>"
    assert body.strip() == "Hallo"
    assert attachments[0][0] == "Lageplan Grünfläche.pdf"


def test_plain_and_missing_headers_stay_as_before():
    raw = b"From: a@b.c\r\nSubject: Ohne Umlaute\r\n\r\nText"
    from_address, subject, *_ = _parse_message(raw)
    assert (from_address, subject) == ("a@b.c", "Ohne Umlaute")
    _, subject, *_ = _parse_message(b"From: a@b.c\r\n\r\nText")
    assert subject == "(kein Betreff)"
