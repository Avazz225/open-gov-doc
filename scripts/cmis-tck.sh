#!/usr/bin/env bash
# The Apache Chemistry OpenCMIS TCK against the running cmis-connector
# (P105-S32, ADR 0287 Decision 3): evidence for docs/cmis-conformity.md.
#
#   scripts/cmis-tck.sh [URL] [USER] [PASSWORD] [GROUPS...]
#
# Runs in a throwaway Maven/Java container (--network host); the JVM never
# becomes part of OG Doc (ADR 0236). Defaults: http://localhost:8030/browser
# and the a11y-demo account demo.sachbearbeitung. GROUPS are TCK test group
# class names (default: the basic, CRUD, versioning, filing, query and
# control groups). The TCK creates and deletes its own test folder.
set -euo pipefail
URL="${1:-http://localhost:8030/browser}"
USER_NAME="${2:-demo.sachbearbeitung}"
PASSWORD="${3:-Demo-1234!}"
shift $(( $# > 3 ? 3 : $# )) || true
TCK_GROUPS=("$@")
if [ ${#TCK_GROUPS[@]} -eq 0 ]; then
  TCK_GROUPS=(
    org.apache.chemistry.opencmis.tck.tests.basics.BasicsTestGroup
    org.apache.chemistry.opencmis.tck.tests.types.TypesTestGroup
    org.apache.chemistry.opencmis.tck.tests.crud.CRUDTestGroup
    org.apache.chemistry.opencmis.tck.tests.versioning.VersioningTestGroup
    org.apache.chemistry.opencmis.tck.tests.filing.FilingTestGroup
    org.apache.chemistry.opencmis.tck.tests.control.ControlTestGroup
    org.apache.chemistry.opencmis.tck.tests.query.QueryTestGroup
  )
fi
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
cat >"$WORK/pom.xml" <<'POM'
<project xmlns="http://maven.apache.org/POM/4.0.0">
  <modelVersion>4.0.0</modelVersion>
  <groupId>og-doc</groupId><artifactId>cmis-tck-run</artifactId><version>1</version>
  <properties><maven.compiler.release>17</maven.compiler.release></properties>
  <dependencies>
    <dependency>
      <groupId>org.apache.chemistry.opencmis</groupId>
      <artifactId>chemistry-opencmis-test-tck</artifactId>
      <version>1.1.0</version>
    </dependency>
    <dependency>
      <groupId>org.slf4j</groupId><artifactId>slf4j-simple</artifactId><version>1.7.36</version>
    </dependency>
  </dependencies>
</project>
POM
cat >"$WORK/tck.properties" <<PROPS
org.apache.chemistry.opencmis.binding.spi.type=browser
org.apache.chemistry.opencmis.binding.browser.url=$URL
org.apache.chemistry.opencmis.binding.browser.succinct=true
org.apache.chemistry.opencmis.user=$USER_NAME
org.apache.chemistry.opencmis.password=$PASSWORD
org.apache.chemistry.opencmis.session.repository.id=default
org.apache.chemistry.opencmis.tck.default.documentType=cmis:document
org.apache.chemistry.opencmis.tck.default.folderType=cmis:folder
org.apache.chemistry.opencmis.tck.default.testFolderParent=/
org.apache.chemistry.opencmis.tck.default.versioningState=major
PROPS
printf '%s\n' "${TCK_GROUPS[@]}" >"$WORK/groups.txt"
# As the calling user, so the temporary directory can be removed afterwards.
docker run --rm --network host -u "$(id -u):$(id -g)" -e HOME=/work -e MAVEN_CONFIG=/work/.m2 \
  -v "$WORK:/work" -w /work maven:3.9-eclipse-temurin-17 \
  sh -c 'mvn -q -B -Dmaven.repo.local=/work/.m2 dependency:copy-dependencies -DoutputDirectory=lib \
           >/dev/null 2>&1 && \
         java -cp "lib/*" org.apache.chemistry.opencmis.tck.runner.ConsoleRunner tck.properties groups.txt'
