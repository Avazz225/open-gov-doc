#!/bin/sh
# Seed data of the test directory (P105-S8, ADR 0284): an OU with users and
# groups, a disabled user, and a read-only bind account for Keycloak's LDAP
# federation. Idempotent: existing entries are left as they are. Runs against
# the Samba AD DC of the compose profile `directory`; test data only.
set -u
H="${DC_URL:-ldap://samba-dc}"
AUTH="-U Administrator%${DOMAINPASS} -H $H"
PW="${SEED_PASSWORD:-Probe-1234!}"
BASE="DC=ogdoc,DC=test"
OU="OU=OGDoc,$BASE"

for i in $(seq 1 60); do
  samba-tool user list $AUTH >/dev/null 2>&1 && break
  echo "waiting for the domain controller ($i)"; sleep 5
done

samba-tool ou create "$OU" $AUTH 2>/dev/null || true
samba-tool ou create "OU=Users,$OU" $AUTH 2>/dev/null || true
samba-tool ou create "OU=Groups,$OU" $AUTH 2>/dev/null || true

user() { # name given surname mail [ou]
  samba-tool user create "$1" "$PW" --given-name="$2" --surname="$3" --mail-address="$4" \
    --userou="${5:-OU=Users,OU=OGDoc}" $AUTH 2>/dev/null && echo "user $1" || true
  samba-tool user setexpiry "$1" --noexpiry $AUTH >/dev/null 2>&1 || true
}
group() { # name members...
  name="$1"; shift
  samba-tool group add "$name" --groupou="OU=Groups,OU=OGDoc" $AUTH 2>/dev/null && echo "group $name" || true
  for member in "$@"; do samba-tool group addmembers "$name" "$member" $AUTH >/dev/null 2>&1 || true; done
}

user anna.amt Anna Amt anna.amt@ogdoc.test
user bernd.bau Bernd Bau bernd.bau@ogdoc.test
user carla.chef Carla Chef carla.chef@ogdoc.test
user dora.dienst Dora Dienst dora.dienst@ogdoc.test
user emil.ehemalig Emil Ehemalig emil.ehemalig@ogdoc.test
# The bind account sits outside OU=Users, so it isn't imported as a person.
user svc-ogdoc Dienst OGDoc svc-ogdoc@ogdoc.test "OU=OGDoc"

group Bauamt anna.amt bernd.bau emil.ehemalig
group Amtsleitung carla.chef
group Kaemmerei dora.dienst
# Back to the seeded state when rerun after a test (a re-enabled user).
samba-tool user enable dora.dienst $AUTH >/dev/null 2>&1 || true
# A former employee: disabled in AD.
samba-tool user disable emil.ehemalig $AUTH >/dev/null 2>&1 || true
echo "seed done"
