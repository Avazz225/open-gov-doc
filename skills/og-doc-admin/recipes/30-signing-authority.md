# Signing authority (Schlusszeichnung, Billigung, i.A./i.V.)

**Example:** "Nur die Amtsleitung soll Bescheide schlusszeichnen" / "Warum darf Sven nicht zeichnen?" /
"Das Bauamt darf alles billigen"
**Role:** Zeichnungsbefugnisse verwalten (`admin.signing_authority`); reading and checking are open.

On a circulation route the steps Schlusszeichnung and Billigung are checked against a rule table: per
document type (or every type), by role or org unit. A type no rule names stays open. Whoever a rule
authorises signs **i.A.**; a deputy of an authorised person (an active delegation) signs **i.V.**. A
reserved rule is a **Zeichnungsvorbehalt**: where a type has one, only reserved rules count. A supervisor
of the initiator can also reserve the Schlusszeichnung of one running route in user-ui. See ADR 0293.

1. `dms signing-authority list`; the type ids from `dms object-type list`.
2. **Plan:** the type (or every type), Schlusszeichnung and/or Billigung, the role or org unit, whether
   reserved. Say what changes for others: the first rule for a type restricts it - everyone else then
   needs a rule or a delegation.
3. After a yes: `dms signing-authority add --role Amtsleitung --type 9 --kind schlusszeichnen --reserved`
   (or `--group <org unit>`, without `--type` for every type).
4. **Verify:** `dms signing-authority check <principal> --type 9` (exit code 1 = not authorised).
5. Removing: `dms signing-authority remove <rule-id>` after a yes.

**Diagnosis** ("darf nicht zeichnen"): `dms signing-authority check <principal> --type <id>` names the
types and a Vorbehalt. Remedies are a rule for their role or org unit, or a delegation from an authorised
person (they then sign i.V.) - both the admin's decision, not the skill's.
