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
# Kerberos (P105-S11): the account behind Keycloak's HTTP service
# principals - `localhost` for browsers and clients on the host,
# `keycloak.ogdoc.test` inside the compose network - and its keytab, written
# into the volume Keycloak mounts. Exporting reads the DC's own database,
# hence the DC's volumes in this container.
user svc-keycloak Dienst Keycloak svc-keycloak@ogdoc.test "OU=OGDoc"
for spn in HTTP/localhost HTTP/keycloak.ogdoc.test; do
  samba-tool spn add "$spn" svc-keycloak $AUTH >/dev/null 2>&1 && echo "spn $spn" || true
done
if [ -d /keytab ] && [ -f /etc/samba/external/smb.conf ]; then
  cp /etc/samba/external/smb.conf /etc/samba/smb.conf
  # AES only: without msDS-SupportedEncryptionTypes the KDC issues RC4
  # tickets, which current Java (Keycloak) refuses. The password is set
  # again so the account gets AES keys; the keytab follows right after.
  DN=$(ldbsearch -H /var/lib/samba/private/sam.ldb "(sAMAccountName=svc-keycloak)" dn | sed -n "s/^dn: //p")
  printf "dn: %s\nchangetype: modify\nreplace: msDS-SupportedEncryptionTypes\nmsDS-SupportedEncryptionTypes: 24\n" "$DN" \
    | ldbmodify -H /var/lib/samba/private/sam.ldb >/dev/null
  samba-tool user setpassword svc-keycloak --newpassword="$PW" $AUTH >/dev/null
  rm -f /keytab/keycloak.keytab
  for spn in HTTP/localhost HTTP/keycloak.ogdoc.test; do
    samba-tool domain exportkeytab /keytab/keycloak.keytab --principal="$spn@OGDOC.TEST" >/dev/null
  done
  chmod 0644 /keytab/keycloak.keytab
  echo "keytab /keytab/keycloak.keytab"
fi

# Back to the seeded state when rerun after a test (a re-enabled user).
samba-tool user enable dora.dienst $AUTH >/dev/null 2>&1 || true
# A former employee: disabled in AD.
samba-tool user disable emil.ehemalig $AUTH >/dev/null 2>&1 || true
echo "seed done"
