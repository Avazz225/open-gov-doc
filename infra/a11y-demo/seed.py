"""Accessibility test environment (P105-S26, ADR 0286 Decision 6): demo
accounts and realistic content for buyers and the independent BITV /
EN 301 549 test. Run once against a running stack:

    docker compose --profile a11y-demo run --rm a11y-demo-seed

Idempotent: what exists is reused, nothing is changed twice. Test data only;
see docs/accessibility/pruefanleitung.md for what to test with it.

Creates, through the gateway like any client:
- roles „Demo: Lesen", „Demo: Bearbeiten" (with annotate) and
  „Demo: Vorgänge" (cases), each granted on the demo folder only;
- accounts (password A11Y_DEMO_PASSWORD):
  - demo.sachbearbeitung: edits documents and cases (user-ui);
  - demo.lesen: reads only (user-ui, what a reader may not do);
  - demo.pruefung: edits and takes the review tasks (reviewer-ui);
  - demo.verwaltung: every domain-admin role (admin-ui, migration console,
    process designer);
- the folder „Barrierefreiheit-Demo" with subfolders, documents (a PDF with
  two versions, text files), an annotation, a review process and a case
  that waits at its first task;
- the accessibility statement's contact, only where none is set.

Standard library only, so it runs in a plain python image."""

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

GATEWAY = os.environ.get("GATEWAY_URL", "http://gateway-service:8000").rstrip("/")
ADMIN = os.environ.get("A11Y_DEMO_ADMIN_USER", "users-admin")
ADMIN_PASSWORD = os.environ.get("A11Y_DEMO_ADMIN_PASSWORD", "users-admin")
PASSWORD = os.environ.get("A11Y_DEMO_PASSWORD", "Demo-1234!")
DOMAIN = os.environ.get("A11Y_DEMO_MAIL_DOMAIN", "demo.example")
CONTACT = os.environ.get("A11Y_DEMO_CONTACT", f"barrieren@{DOMAIN}")

FOLDER = "Barrierefreiheit-Demo"
PROCESS = "Demo: Prüfung und Freigabe"

ROLES = {
    "Demo: Lesen": ["folder.read", "document.read"],
    "Demo: Bearbeiten": [
        "folder.read",
        "folder.write",
        "document.read",
        "document.write",
        "document.annotate",
    ],
    "Demo: Vorgänge": ["case.read", "case.write", "document.read", "folder.read"],
}

ACCOUNTS = {
    "demo.sachbearbeitung": ("Sascha", "Sachbearbeitung", ["Demo: Bearbeiten", "Demo: Vorgänge"]),
    "demo.lesen": ("Lea", "Lesend", ["Demo: Lesen"]),
    "demo.pruefung": ("Paula", "Prüfung", ["Demo: Bearbeiten", "Demo: Vorgänge"]),
    "demo.verwaltung": ("Vera", "Verwaltung", ["Demo: Bearbeiten", "Demo: Vorgänge"]),
}
ADMIN_ACCOUNT = "demo.verwaltung"

BPMN = """<?xml version="1.0" encoding="UTF-8"?>
<bpmn:definitions xmlns:bpmn="http://www.omg.org/spec/BPMN/20100524/MODEL"
  xmlns:bpmndi="http://www.omg.org/spec/BPMN/20100524/DI"
  xmlns:dc="http://www.omg.org/spec/DD/20100524/DC"
  xmlns:di="http://www.omg.org/spec/DD/20100524/DI"
  id="Definitions_demo" targetNamespace="http://bpmn.io/schema/bpmn">
  <bpmn:process id="demo_pruefung" name="Demo: Prüfung und Freigabe" isExecutable="true">
    <bpmn:startEvent id="start" name="Antrag eingegangen" />
    <bpmn:sequenceFlow id="f1" sourceRef="start" targetRef="pruefen" />
    <bpmn:userTask id="pruefen" name="Antrag prüfen" />
    <bpmn:sequenceFlow id="f2" sourceRef="pruefen" targetRef="freigeben" />
    <bpmn:userTask id="freigeben" name="Bescheid freigeben" />
    <bpmn:sequenceFlow id="f3" sourceRef="freigeben" targetRef="ende" />
    <bpmn:endEvent id="ende" name="Bescheid versandt" />
  </bpmn:process>
  <bpmndi:BPMNDiagram id="d">
    <bpmndi:BPMNPlane id="p" bpmnElement="demo_pruefung">
      <bpmndi:BPMNShape id="s_start" bpmnElement="start">
        <dc:Bounds x="100" y="100" width="36" height="36" />
      </bpmndi:BPMNShape>
      <bpmndi:BPMNShape id="s_pruefen" bpmnElement="pruefen">
        <dc:Bounds x="190" y="78" width="100" height="80" />
      </bpmndi:BPMNShape>
      <bpmndi:BPMNShape id="s_freigeben" bpmnElement="freigeben">
        <dc:Bounds x="340" y="78" width="100" height="80" />
      </bpmndi:BPMNShape>
      <bpmndi:BPMNShape id="s_ende" bpmnElement="ende">
        <dc:Bounds x="490" y="100" width="36" height="36" />
      </bpmndi:BPMNShape>
      <bpmndi:BPMNEdge id="e1" bpmnElement="f1">
        <di:waypoint x="136" y="118" />
        <di:waypoint x="190" y="118" />
      </bpmndi:BPMNEdge>
      <bpmndi:BPMNEdge id="e2" bpmnElement="f2">
        <di:waypoint x="290" y="118" />
        <di:waypoint x="340" y="118" />
      </bpmndi:BPMNEdge>
      <bpmndi:BPMNEdge id="e3" bpmnElement="f3">
        <di:waypoint x="440" y="118" />
        <di:waypoint x="490" y="118" />
      </bpmndi:BPMNEdge>
    </bpmndi:BPMNPlane>
  </bpmndi:BPMNDiagram>
</bpmn:definitions>
"""


class SeedError(RuntimeError):
    pass


def log(message: str) -> None:
    print(message, flush=True)


# --- HTTP -------------------------------------------------------------------


def call(method, path, *, token=None, body=None, form=None, files=None, ok=(200, 201, 204)):
    """One request through the gateway. `form`+`files` send multipart."""
    headers = {}
    data = None
    if files is not None or form is not None:
        boundary = uuid.uuid4().hex
        parts = []
        for name, value in (form or {}).items():
            parts.append(
                f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'.encode()
                + str(value).encode()
                + b"\r\n"
            )
        for name, (filename, content, mime) in (files or {}).items():
            parts.append(
                f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; '
                f'filename="{filename}"\r\nContent-Type: {mime}\r\n\r\n'.encode()
                + content
                + b"\r\n"
            )
        data = b"".join(parts) + f"--{boundary}--\r\n".encode()
        headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    elif body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(
        f"{GATEWAY}/api/{path}", data=data, method=method, headers=headers
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            raw = response.read()
            status = response.status
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        status = exc.code
    payload = None
    if raw:
        try:
            payload = json.loads(raw)
        except ValueError:
            payload = raw.decode(errors="replace")
    if ok is not None and status not in ok:
        raise SeedError(f"{method} {path}: {status} {str(payload)[:300]}")
    return status, payload


def login(username: str, password: str) -> str:
    for _attempt in range(60):
        try:
            status, body = call(
                "POST",
                "auth-service/login",
                body={"username": username, "password": password},
                ok=None,
            )
        except urllib.error.URLError:
            status, body = 0, None
        if status == 200:
            return body["access_token"]
        if status in (401, 403):
            raise SeedError(f"Anmeldung als {username} abgelehnt ({status})")
        time.sleep(2)
    raise SeedError("Gateway oder auth-service nicht erreichbar")


# --- Accounts and roles -------------------------------------------------------


def ensure_role(token: str, name: str, permissions: list[str]) -> int:
    _, roles = call("GET", "permission-service/roles", token=token)
    for role in roles:
        if role["name"] == name:
            return role["id"]
    _, result = call(
        "POST",
        "permission-service/roles",
        token=token,
        body={
            "name": name,
            "description": "Testumgebung Barrierefreiheit",
            "permissions": permissions,
        },
    )
    role = result.get("role") if isinstance(result, dict) and "role" in result else result
    if not role or "id" not in role:
        raise SeedError(f"Rolle {name} wartet auf Freigabe (Vier-Augen-Prinzip): {result}")
    log(f"Rolle angelegt: {name}")
    return role["id"]


def ensure_user(token: str, username: str, first: str, last: str) -> str:
    _, users = call("GET", "auth-service/users", token=token)
    for user in users:
        if user.get("username") == username:
            return user["id"]
    _, user = call(
        "POST",
        "auth-service/users",
        token=token,
        body={
            "username": username,
            "email": f"{username}@{DOMAIN}",
            "password": PASSWORD,
            "first_name": first,
            "last_name": last,
        },
    )
    log(f"Konto angelegt: {username}")
    return user["id"]


def ensure_assignment(token: str, principal: str, role_id: int, resource: str) -> None:
    _, existing = call(
        "GET",
        f"permission-service/role-assignments?principal_id={urllib.parse.quote(principal)}",
        token=token,
    )
    for a in existing:
        if a["role_id"] == role_id and a["resource_id"] == resource:
            return
    _, result = call(
        "POST",
        "permission-service/role-assignments",
        token=token,
        body={
            "principal_type": "user",
            "principal_id": principal,
            "role_id": role_id,
            "resource_id": resource,
        },
    )
    if isinstance(result, dict) and result.get("status") not in (None, "created"):
        raise SeedError(f"Rollenzuweisung wartet auf Freigabe (Vier-Augen-Prinzip): {result}")


def remove_assignment(token: str, principal: str, role_id: int, resource: str) -> None:
    _, existing = call(
        "GET",
        f"permission-service/role-assignments?principal_id={urllib.parse.quote(principal)}",
        token=token,
    )
    for a in existing:
        if a["role_id"] == role_id and a["resource_id"] == resource:
            call("DELETE", f"permission-service/role-assignments/{a['id']}", token=token)


# --- Content ----------------------------------------------------------------


def pdf(title: str, lines: list[str]) -> bytes:
    """A small one-page PDF with real text (WinAnsi, so umlauts work)."""

    def esc(text: str) -> bytes:
        raw = text.encode("cp1252")
        return raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")

    stream = b"BT /F1 18 Tf 72 770 Td (" + esc(title) + b") Tj ET\n"
    y = 735
    for line in lines:
        stream += b"BT /F1 11 Tf 72 %d Td (" % y + esc(line) + b") Tj ET\n"
        y -= 18
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R /Lang (de-DE) >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"endstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    out = b"%PDF-1.4\n"
    offsets = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + obj + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref,
    )
    return out


def child_folders(token: str, parent: str) -> dict[str, str]:
    _, children = call(
        "GET", f"folder-service/folders/{urllib.parse.quote(parent)}/children", token=token
    )
    items = children.get("items", children) if isinstance(children, dict) else children
    return {c["name"]: c["id"] for c in items}


def ensure_folder(token: str, name: str, parent: str) -> tuple[str, bool]:
    existing = child_folders(token, parent)
    if name in existing:
        return existing[name], False
    _, folder = call(
        "POST", "folder-service/folders", token=token, body={"name": name, "parent_id": parent}
    )
    log(f"Ordner angelegt: {name}")
    return folder["id"], True


def upload(token: str, folder: str, title: str, filename: str, content: bytes, mime: str) -> dict:
    _, doc = call(
        "POST",
        "document-service/documents",
        token=token,
        form={"title": title, "folder_id": folder},
        files={"file": (filename, content, mime)},
    )
    log(f"Dokument angelegt: {title}")
    return doc


def seed_content(token: str, root_folder: str) -> None:
    bau, _ = ensure_folder(token, "Bauantrag Musterstraße 12", root_folder)
    haushalt, _ = ensure_folder(token, "Haushalt 2027", root_folder)
    ensure_folder(token, "Ablage", root_folder)

    antrag = upload(
        token,
        bau,
        "Bauantrag Musterstraße 12",
        "bauantrag.pdf",
        pdf(
            "Bauantrag Musterstraße 12",
            [
                "Antragstellerin: Erika Beispiel",
                "Vorhaben: Anbau eines Wintergartens, 18 m²",
                "Grundstück: Gemarkung Musterstadt, Flur 3, Flurstück 112",
                "Eingang: 4. November 2026",
            ],
        ),
        "application/pdf",
    )
    call(
        "POST",
        f"document-service/documents/{antrag['id']}/versions",
        token=token,
        form={"expected_base_version_number": 1, "comment": "Grundfläche korrigiert"},
        files={
            "file": (
                "bauantrag.pdf",
                pdf(
                    "Bauantrag Musterstraße 12",
                    [
                        "Antragstellerin: Erika Beispiel",
                        "Vorhaben: Anbau eines Wintergartens, 16 m² (korrigiert)",
                        "Grundstück: Gemarkung Musterstadt, Flur 3, Flurstück 112",
                        "Eingang: 4. November 2026",
                    ],
                ),
                "application/pdf",
            )
        },
    )
    log("Version 2 angelegt: Bauantrag Musterstraße 12")
    call(
        "POST",
        f"document-service/documents/{antrag['id']}/annotations",
        token=token,
        body={
            "version_number": 2,
            "page": 1,
            "kind": "note",
            "rects": [{"x": 0.1, "y": 0.12, "w": 0.6, "h": 0.03}],
            "body": "Grundfläche mit dem Lageplan abgleichen.",
            "color": "yellow",
            "visibility": "all",
        },
    )
    log("Anmerkung angelegt")
    upload(
        token,
        bau,
        "Stellungnahme Tiefbauamt",
        "stellungnahme-tiefbau.txt",
        "Stellungnahme des Tiefbauamts\n\nGegen den Anbau bestehen keine Bedenken. "
        "Die Entwässerung ist an den vorhandenen Kanal anzuschließen.\n".encode(),
        "text/plain",
    )
    upload(
        token,
        haushalt,
        "Haushaltsplan-Entwurf 2027",
        "haushaltsplan-2027.pdf",
        pdf(
            "Haushaltsplan-Entwurf 2027",
            ["Ergebnishaushalt: 12,4 Mio. EUR", "Finanzhaushalt: 3,1 Mio. EUR", "Stand: Entwurf"],
        ),
        "application/pdf",
    )


def ensure_process(token: str) -> int:
    _, definitions = call("GET", "workflow-service/process-definitions", token=token)
    for d in definitions:
        if d.get("name") == PROCESS:
            return d["id"]
    _, created = call(
        "POST",
        "workflow-service/process-definitions",
        token=token,
        form={"name": PROCESS},
        files={"bpmn_xml": ("process.bpmn", BPMN.encode(), "application/xml")},
    )
    definition = created.get("definition", created) if isinstance(created, dict) else created
    log(f"Prozess angelegt: {PROCESS}")
    return definition["id"]


def ensure_case(token: str, definition_id: int) -> None:
    _, cases = call("GET", "case-service/cases", token=token)
    items = cases.get("items", cases) if isinstance(cases, dict) else cases
    if any(c.get("name") == "Bauantrag Musterstraße 12" for c in items):
        return
    call(
        "POST",
        "case-service/cases",
        token=token,
        body={
            "name": "Bauantrag Musterstraße 12",
            "process_definition_id": definition_id,
            "initial_data": {},
        },
    )
    log("Vorgang angelegt: Bauantrag Musterstraße 12 (wartet bei „Antrag prüfen“)")


def ensure_statement_contact(token: str) -> None:
    _, current = call("GET", "registry-service/installation/accessibility")
    if current.get("contact_email") or current.get("contact_url"):
        return
    call(
        "PUT",
        "registry-service/installation/accessibility",
        token=token,
        body={
            **current,
            "publisher": current.get("publisher") or "Musterstadt (Testumgebung)",
            "contact_email": CONTACT,
        },
    )
    log(f"Kontakt der Erklärung gesetzt: {CONTACT}")


# --- Main -------------------------------------------------------------------


def main() -> int:
    admin = login(ADMIN, ADMIN_PASSWORD)
    role_ids = {name: ensure_role(admin, name, perms) for name, perms in ROLES.items()}
    users = {u: ensure_user(admin, u, first, last) for u, (first, last, _) in ACCOUNTS.items()}

    # The admin account: every domain-admin role (admin-ui, migration console,
    # process designer, the statement's settings).
    _, roles = call("GET", "permission-service/roles", token=admin)
    for role in roles:
        if role["name"].startswith("domain-admin-"):
            ensure_assignment(admin, users[ADMIN_ACCOUNT], role["id"], "root")

    # The demo folder: created by demo.verwaltung through a grant on the root
    # that is withdrawn right after, so every demo role ends up on the demo
    # folder only.
    full = role_ids["Demo: Bearbeiten"]
    ensure_assignment(admin, users[ADMIN_ACCOUNT], full, "root")
    try:
        verwaltung = login(ADMIN_ACCOUNT, PASSWORD)
        folder, created = ensure_folder(verwaltung, FOLDER, "root")
    finally:
        remove_assignment(admin, users[ADMIN_ACCOUNT], full, "root")
    for username, (_, _, account_roles) in ACCOUNTS.items():
        for role_name in account_roles:
            ensure_assignment(admin, users[username], role_ids[role_name], folder)

    verwaltung = login(ADMIN_ACCOUNT, PASSWORD)
    if created:
        seed_content(verwaltung, folder)
    else:
        log(f"Ordner „{FOLDER}“ besteht schon - Inhalte bleiben unverändert.")
    definition_id = ensure_process(verwaltung)
    ensure_case(login("demo.sachbearbeitung", PASSWORD), definition_id)
    ensure_statement_contact(verwaltung)

    log("")
    log("Testumgebung Barrierefreiheit bereit. Konten (Passwort aus A11Y_DEMO_PASSWORD):")
    for username, (first, last, account_roles) in ACCOUNTS.items():
        extra = " + alle domain-admin-Rollen" if username == ADMIN_ACCOUNT else ""
        log(f"  {username:22} {first} {last}: {', '.join(account_roles)}{extra}")
    log("Anleitung: docs/accessibility/pruefanleitung.md")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SeedError as exc:
        print(f"Fehler: {exc}", file=sys.stderr)
        sys.exit(1)
