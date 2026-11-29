# 0276 — Computed attributes: a small expression language, evaluated on save

**Status:** accepted (P102-S4, built in the same session)
**Context:** object types (2.2) define attributes that users fill in. Some values follow from others:
- a deadline is the received date plus 14 days;
- a gross amount is the net amount times 1.19;
- a file reference is composed of department, year and a number.

Until now users computed and typed such values by hand, with typos and stale values after a change. The
building blocks were there:
- attribute definitions are free dicts on the object type;
- `dms_constraint_engine` checks values (shared by object-type-service, document-service and
  folder-service);
- every save of a document or folder goes through object-type-service's `/validate`.

## Decision 1 — An attribute carries `computed: "<expression>"`

- **Definition:** a computed attribute is an ordinary attribute with an expression. Its type (`date`,
  `decimal`, `integer`, `string`, `boolean`) says how the result is stored.
- **Not an input:**
  - it is never required (refused on save);
  - it can't be the target of an embedded-metadata mapping;
  - in forms it is read-only.
- **Its own rules still apply:** a pattern or a min/max is checked against the computed value like an
  entered one.

## Decision 2 — Its own expression language, never `eval`

`dms_constraint_engine.expressions` tokenizes, parses (recursive descent) and evaluates. An expression
can only read the object's own attribute values and call the listed functions; it has no loops, no
assignments and no access to anything else.
- **Syntax:**
  - field names as they are, or in braces for any other name (`{Datum des Eingangs}`);
  - numbers, texts in quotes, `true`/`false`;
  - `+ - * /`, comparisons, `and`/`or`/`not`, brackets, function calls.
- **Values:** numbers, texts, dates, booleans or empty. Attribute values are typed by their attribute,
  so a date attribute's ISO text is a date:
  - `+` adds numbers, adds days to a date (`Eingangsdatum + 14`) and joins texts;
  - `-` subtracts numbers, days from a date, or two dates (days between).
- **Functions:**
  - dates: `add_days`, `add_months`, `add_years`, `days_between`, `year`, `month`, `day`, `format_date`
    (`DD.MM.YYYY`);
  - texts: `upper`, `lower`, `trim`, `left`, `right`, `pad`, `text`, `concat`;
  - numbers: `round` (commercial, half up: `round(10.5 * 1.19, 2)` = 12.50), `abs`, `min`, `max`;
  - logic: `if`, `coalesce`, `empty`.
- **Empty inputs:** arithmetic with an empty input stays empty, so a deadline stays empty until its date
  is there. `coalesce`, `if`, `empty` and `concat` handle empty values on purpose. Division by zero gives
  empty.
- **Limits:** 500 characters, nesting depth 32.
- **No `today()`:** values are computed on save only (Decision 3), so a value based on the current date
  would silently go stale.

## Decision 3 — Computed on the server, on every save

- **When the type is saved:** object-type-service checks every expression:
  - the syntax;
  - that referenced attributes exist;
  - that functions and argument counts are known;
  - that the result type fits the attribute (a text attribute accepts anything);
  - that there are no cycles (computed attributes may read each other and are evaluated in dependency
    order);
  - that the attribute isn't required.

  Errors name the attribute (422).
- **When a document or folder is saved:** `/validate` computes first, then checks, and returns
  `attributes` (the values to store) and `computed`. document-service (upload, metadata change) and
  folder-service (create, update) store these values. What a client sent for a computed attribute never
  reaches the database. An empty result removes the key.
- **Retyping** (P91-S2b bulk retype) computes the new type's attributes with the library directly; the
  type definition is already loaded.
- **Not recomputed retroactively:** stored objects keep their values until they are next saved. A changed
  expression applies from then on.
- **Reference number:** at upload a computed attribute can't read `Kennzeichen` yet, since it is assigned
  after the check. It sees it from the next save.

## Decision 4 — Forms and the type editor

- **user-ui:** in the metadata panel and the upload form a computed attribute is read-only, marked
  „berechnet" with the expression on hover. A date shows like the date inputs. While the user types, a
  debounced call to `POST /object-types/{id}/compute` shows the value saving will store. Bulk edit shows
  „wird je Dokument berechnet".
- **admin-ui:** the attribute row has „Berechnet". It disables „Pflichtfeld" and opens the expression
  with „Prüfen" (`POST /expressions/check`), which:
  - checks against the attributes as edited, not yet saved;
  - evaluates with sample values (date = today, number = 100, text = „Beispiel") and names them;
  - adds a short reference of the language.

## Decision 5 — Config packages

The expression travels inside `attributes`, so export and import carry it. An import of a broken
expression is refused by object-type-service. The import result names the type and the reason, since
config-service now passes on the service's `detail` instead of the bare HTTP status.

## Consequences

- **Not covered:** computing across objects (a folder's sum over its documents), the current date,
  lookups in other services, recomputing stored objects after an expression changes.
- **Cost:** one evaluation per computed attribute on every save. The live preview is one small request
  per typing pause.
