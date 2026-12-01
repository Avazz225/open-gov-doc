from keycloak import KeycloakAdmin
from keycloak.exceptions import (
    KeycloakDeleteError,
    KeycloakGetError,
    KeycloakPostError,
    KeycloakPutError,
)

from auth_service.settings import Settings


class UserAlreadyExistsError(Exception):
    pass


class UserNotFoundError(Exception):
    pass


def build_admin_client(settings: Settings) -> KeycloakAdmin:
    """A dedicated admin client fixed to the application realm (not
    `master`) for user management (4.4/8, Admin UI since P4-S3) - separate
    from the bootstrap usage in `bootstrap.py`, which operates across
    realms."""
    admin = KeycloakAdmin(
        server_url=settings.keycloak_base_url,
        username=settings.keycloak_admin_username,
        password=settings.keycloak_admin_password,
        realm_name="master",
        user_realm_name="master",
    )
    admin.change_current_realm(settings.keycloak_realm)
    return admin


def _to_user_dict(raw: dict) -> dict:
    return {
        "id": raw["id"],
        "username": raw["username"],
        "email": raw.get("email"),
        "enabled": raw.get("enabled", True),
        "first_name": raw.get("firstName"),
        "last_name": raw.get("lastName"),
    }


def list_users(admin: KeycloakAdmin) -> list[dict]:
    return [_to_user_dict(u) for u in admin.get_users()]


def search_users(admin: KeycloakAdmin, query: str) -> list[dict]:
    """Directory search (2.5/4.4, P15-S4) - unlike `list_users()`,
    deliberately WITHOUT the `admin.user_management` gate (see
    `find_user_by_username` for the same pattern); since P19-S3, however,
    gated via the "everyone" group from permission-service instead of being
    completely open (`main.py.search_directory`). Uses Keycloak's built-in
    `search` query parameter instead of a custom filter mechanism -
    identical behavior to the user search in Keycloak's own admin console
    UI. Confirmed via live verification (P15-S4): not true
    substring/infix matching, but a prefix match per field
    (username/first name/last name/email) - e.g. "config" or "conf" matches
    the username "config-admin", whereas "admin" (in the middle of the
    string) does not. Case-insensitive, implemented server-side in Keycloak
    itself."""
    return [_to_user_dict(u) for u in admin.get_users(query={"search": query})]


def find_user_by_username(admin: KeycloakAdmin, username: str) -> dict | None:
    """Exact name search for `GET /users/lookup` (2.5, P14-S6) - unlike
    `list_users()`, deliberately WITHOUT the `admin.user_management` gate;
    since P19-S3, however, gated via the "everyone" group from
    permission-service instead of being completely open
    (`main.py.lookup_user`): a single, exactly named account may be
    resolved (needed e.g. to invite someone into a teamspace by username -
    `X-DMS-Principal` is the Keycloak `sub` UUID, and no user knows another
    person's UUID by heart). Deliberately returns only `id`/`username`
    accordingly, no email/name/enabled status like `list_users()` - not a
    general directory function, see `docs/services/auth-service.md`."""
    matches = admin.get_users(query={"username": username, "exact": True})
    if not matches:
        return None
    return _to_user_dict(matches[0])


def find_group_members_by_name(admin: KeycloakAdmin, name: str) -> list[dict] | None:
    """Group-member listing for `GET /groups/{name}/members` (2.5,
    Post-Roadmap Phase 74 Session 3, ADR 0160/ADR 0217) - the specific
    missing piece ADR 0043/0093 never built: a queryable member list for a
    Keycloak group. Thin wrapper around `get_group_by_path`/
    `get_group_members` (already-vendored `python-keycloak` capability,
    unused anywhere else in this codebase until now, exactly as ADR 0160
    anticipated). Returns `None` if no group with this exact name exists -
    top-level only (`path=f"/{name}"`), this project has no nested-group
    concept anywhere else either. Reuses `_to_user_dict`'s shape (same as
    `find_user_by_username`/`find_user_by_id`) - the endpoint's own
    response model trims it down to `id`/`username`, matching ADR 0160's
    "deliberately minimal, not a general directory function" framing.

    Since P105-S9 (ADR 0284 Decision 2) disabled accounts are left out: an
    AD account locked in the directory is disabled in Keycloak but stays in
    its groups, and must not keep a teamspace membership through them."""
    try:
        group = admin.get_group_by_path(f"/{name}")
    except KeycloakGetError as exc:
        if exc.response_code == 404:
            return None
        raise
    return [
        _to_user_dict(member)
        for member in admin.get_group_members(group["id"])
        if member.get("enabled", True)
    ]


def find_realm_role(admin: KeycloakAdmin, role_name: str) -> dict | None:
    """Realm-role lookup for the assignment endpoints (Phase 78 Session 3) -
    the counterpart to `find_group_members_by_name` for realm roles instead
    of groups, same try/except-404 idiom. Returns the full role
    representation, not just the name - both `assign_realm_role_to_user`/
    `unassign_realm_role_from_user` below require it (`python-keycloak`'s
    `assign_realm_roles`/`delete_realm_roles_of_user` take role dicts, not
    bare names)."""
    try:
        return admin.get_realm_role(role_name)
    except KeycloakGetError as exc:
        if exc.response_code == 404:
            return None
        raise


def assign_realm_role_to_user(admin: KeycloakAdmin, *, role: dict, user_id: str) -> None:
    """Phase 78 Session 3 - the missing counterpart to `POST /realm-roles`
    (create-only, see its own docstring in `main.py`): assigning an
    already-existing role to a user previously had no path but the
    Keycloak Admin Console."""
    admin.assign_realm_roles(user_id, [role])


def unassign_realm_role_from_user(admin: KeycloakAdmin, *, role: dict, user_id: str) -> None:
    admin.delete_realm_roles_of_user(user_id, [role])


def list_realm_role_members(admin: KeycloakAdmin, role_name: str) -> list[dict]:
    """Assumes the role's existence has already been checked by the caller
    (see `find_realm_role`) - `get_realm_role_members` itself returns an
    empty list rather than raising for an unknown role name, which would
    silently hide a typo'd role name as "nobody assigned" instead of 404."""
    return [_to_user_dict(member) for member in admin.get_realm_role_members(role_name)]


def find_user_by_id(admin: KeycloakAdmin, user_id: str) -> dict | None:
    """Reverse identity resolution for `GET /users/{user_id}` (Post-Roadmap
    Phase 19 Session 4, ADR 0069) - the counterpart to `find_user_by_username`
    above: `X-DMS-Principal`/`delegator_principal_id`/`principal_id` etc.
    are the Keycloak `sub` UUID everywhere in the system, and no user knows
    it by heart - frontends previously displayed these UUIDs raw
    (delegations, teamspace member lists), for lack of a reverse
    resolution. Deliberately returns only `id`/`username`, the same pattern
    as `find_user_by_username` - not a general directory function."""
    try:
        raw = admin.get_user(user_id)
    except KeycloakGetError as exc:
        if exc.response_code == 404:
            return None
        raise
    return _to_user_dict(raw)


def create_user(
    admin: KeycloakAdmin,
    *,
    username: str,
    email: str,
    password: str,
    first_name: str,
    last_name: str,
) -> dict:
    """`emailVerified`+`firstName`/`lastName` are mandatory - without them,
    Keycloak 25's default user profile triggers "Account is not fully set
    up" on first login (the same trap as in `bootstrap.py`/the Auth Service
    tests)."""
    try:
        user_id = admin.create_user(
            payload={
                "username": username,
                "email": email,
                "enabled": True,
                "emailVerified": True,
                "firstName": first_name,
                "lastName": last_name,
                "credentials": [{"type": "password", "value": password, "temporary": False}],
            },
            exist_ok=False,
        )
    except KeycloakPostError as exc:
        if exc.response_code == 409:
            raise UserAlreadyExistsError(f"Benutzername {username!r} existiert bereits") from exc
        raise
    return _to_user_dict(admin.get_user(user_id))


def reset_password(
    admin: KeycloakAdmin, user_id: str, password: str, *, temporary: bool = True
) -> None:
    """Sets a new password (P98-S3). `temporary=True` (the default) makes
    Keycloak ask the user for a new one at the next login, so the admin who
    set it doesn't keep knowing the account's password."""
    try:
        admin.set_user_password(user_id, password, temporary=temporary)
    except KeycloakPutError as exc:
        if exc.response_code == 404:
            raise UserNotFoundError(f"user_id {user_id!r} unbekannt") from exc
        raise


def delete_user(admin: KeycloakAdmin, user_id: str) -> None:
    try:
        admin.delete_user(user_id)
    except KeycloakDeleteError as exc:
        if exc.response_code == 404:
            raise UserNotFoundError(f"user_id {user_id!r} unbekannt") from exc
        raise


_THEME_ATTRIBUTE = "dms_theme"
_LOCALE_ATTRIBUTE = "dms_locale"


def get_theme_preference(admin: KeycloakAdmin, user_id: str) -> str:
    """Theme preference from a Keycloak user attribute (P4-S6, concept 8) -
    no new persistence component needed, since user accounts already live
    entirely in Keycloak (see `list_users`). Keycloak returns attributes as
    lists regardless of whether they are single- or multi-valued.
    """
    raw = admin.get_user(user_id)
    values = raw.get("attributes", {}).get(_THEME_ATTRIBUTE)
    return values[0] if values else "auto"


def set_theme_preference(admin: KeycloakAdmin, user_id: str, theme: str) -> None:
    """Merge attributes individually instead of overwriting - an update
    without existing attributes in the payload would otherwise delete them
    in Keycloak. **Bug found and fixed in Phase 47 Session 1**: sending
    only `{"attributes": ...}` to `update_user()` isn't itself a merge at
    the Keycloak protocol level either - `PUT /admin/realms/{realm}/
    users/{id}` treats the body as the full representation, so any other
    top-level field not included (`firstName`/`lastName`/`email`, ...)
    gets silently wiped. Spreading `raw` first (the just-read full
    representation) before overriding `attributes` keeps everything else
    unchanged - found live during Phase 47 Session 1's own end-to-end
    verification of the new locale preference (`set_locale_preference`
    below shares this exact pattern, so the same fix applies to both)."""
    raw = admin.get_user(user_id)
    attributes = dict(raw.get("attributes", {}))
    attributes[_THEME_ATTRIBUTE] = [theme]
    admin.update_user(user_id, {**raw, "attributes": attributes})


def get_locale_preference(admin: KeycloakAdmin, user_id: str) -> str:
    """UI display language (8, Phase 47 Session 1) - same Keycloak-attribute
    mechanism as `get_theme_preference` above, kept as its own attribute
    (not merged into the theme one) so either preference can be read/
    written independently."""
    raw = admin.get_user(user_id)
    values = raw.get("attributes", {}).get(_LOCALE_ATTRIBUTE)
    return values[0] if values else "de"


def set_locale_preference(admin: KeycloakAdmin, user_id: str, locale: str) -> None:
    """Same merge-not-overwrite reasoning, and the same full-representation
    fix, as `set_theme_preference` above."""
    raw = admin.get_user(user_id)
    attributes = dict(raw.get("attributes", {}))
    attributes[_LOCALE_ATTRIBUTE] = [locale]
    admin.update_user(user_id, {**raw, "attributes": attributes})
