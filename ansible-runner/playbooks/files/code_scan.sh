#!/bin/sh
# Code scan of git repos, on the code-quality host (playbooks/code_scan.yml). Per repo, each tool in a container:
#   Gitleaks   secrets in the whole git history (redacted; honours the repo's .gitleaks.toml) -> gitleaks__<repo>.json
#   Semgrep    SAST, registry ruleset p/default, no metrics                                  -> semgrep__<repo>.json
#   sonar-scanner -> SonarQube on this host (keeps its own results; nothing to import)
#   MegaLinter cupcake: ansible-lint, yamllint, shellcheck, bandit/ruff, eslint, hadolint ... as SARIF
#              (its secret/SCA scanners off - Gitleaks, Semgrep and Trivy already do that)  -> megalinter__<repo>.sarif
# Env: CODE_REPOS (space-separated clone URLs), optional GITHUB_TOKEN (private repos), image variables below.
# Writes /tmp/code-scan-results.tar.gz (result files + index.tsv: tool, repo, file, status).
set -u
GITLEAKS_IMAGE=${GITLEAKS_IMAGE:-docker.io/zricethezav/gitleaks:v8.30.1}
SEMGREP_IMAGE=${SEMGREP_IMAGE:-docker.io/semgrep/semgrep:1.184.0}
MEGALINTER_IMAGE=${MEGALINTER_IMAGE:-ghcr.io/oxsecurity/megalinter-cupcake:v10.1.0}
SONAR_SCANNER_IMAGE=${SONAR_SCANNER_IMAGE:-docker.io/sonarsource/sonar-scanner-cli:12.3.0.4285_8.1.0}
SONAR_URL=${SONAR_URL:-http://127.0.0.1:9000}
SONAR_TOKEN_FILE=${SONAR_TOKEN_FILE:-/opt/code-quality/scanners/sonar.token}

# Outside /home, /opt, /srv: trivy_host_scan.sh would otherwise scan these clones as checkouts too.
WORK=/var/lib/code-scan
OUT=$(mktemp -d /tmp/code-scan.XXXXXX); chmod 777 "$OUT"
ENVF=$(mktemp); chmod 600 "$ENVF"
trap 'rm -rf "$OUT" "$ENVF" "$WORK/src"' EXIT
mkdir -p "$WORK/src"; : > "$OUT/index.tsv"
[ -s "$SONAR_TOKEN_FILE" ] && echo "SONAR_TOKEN=$(cat "$SONAR_TOKEN_FILE")" >> "$ENVF"

# The token goes to git through the environment (never on a command line that `ps` shows).
if [ -n "${GITHUB_TOKEN:-}" ]; then
  export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=http.https://github.com/.extraheader
  GIT_CONFIG_VALUE_0="AUTHORIZATION: basic $(printf 'x-access-token:%s' "$GITHUB_TOKEN" | base64 -w0)"
  export GIT_CONFIG_VALUE_0
fi
# git inside the scanner containers runs as another user than the clone's owner
SAFE="-e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0=*"

record() {  # tool repo file rc errfile
  if [ "$4" -eq 0 ] && { [ "$3" = "-" ] || [ -s "$OUT/$3" ]; }; then printf '%s\t%s\t%s\tok\n' "$1" "$2" "$3"
  else printf '%s\t%s\t%s\tfailed (rc %s): %s\n' "$1" "$2" "$3" "$4" "$(tail -c 300 "$5" 2>/dev/null | tr '\t\n' '  ')"; [ "$3" = "-" ] || rm -f "$OUT/$3"; fi >> "$OUT/index.tsv"
  rm -f "$5"
}
safe() { echo "$1" | sed 's#[^A-Za-z0-9._-]#_#g' | cut -c1-150; }
# --cpus 2: leave room for DefectDojo/SonarQube on the same VM
drun() { timeout "${T:-1800}" docker run --rm --cpus 2 "$@"; }

for url in ${CODE_REPOS:-}; do
  name=$(basename "$url" .git); n=$(safe "$name"); src="$WORK/src/$n"; err="$OUT/$n.err"
  rm -rf "$src"
  if ! git clone --quiet "$url" "$src" 2> "$err"; then record clone "$name" - 1 "$err"; continue; fi

  # shellcheck disable=SC2086
  drun $SAFE -v "$src:/repo:ro" -v "$OUT:/out" "$GITLEAKS_IMAGE" \
    git /repo --redact --no-banner --log-level warn --exit-code 0 \
    --report-format json --report-path "/out/gitleaks__$n.json" 2> "$err"
  record gitleaks "$name" "gitleaks__$n.json" $? "$err"

  # shellcheck disable=SC2086
  drun $SAFE -v "$src:/src:ro" -v "$OUT:/out" -w /src "$SEMGREP_IMAGE" \
    semgrep scan --config p/default --metrics off --quiet --timeout 60 \
    --json --output "/out/semgrep__$n.json" . > /dev/null 2> "$err"
  record semgrep "$name" "semgrep__$n.json" $? "$err"

  if grep -q '^SONAR_TOKEN=' "$ENVF"; then
    # shellcheck disable=SC2086
    drun --user 0 --network host --env-file "$ENVF" $SAFE -e SONAR_HOST_URL="$SONAR_URL" \
      -v "$src:/usr/src" "$SONAR_SCANNER_IMAGE" \
      -Dsonar.projectKey="$n" -Dsonar.projectName="$name" -Dsonar.qualitygate.wait=false \
      -Dsonar.exclusions='**/node_modules/**,**/vendor/**,**/*.min.js' > /dev/null 2> "$err"
    record sonarqube "$name" - $? "$err"
  fi

  # MegaLinter writes its reports into the workspace - the clone, which is thrown away after.
  T=3600 drun -v "$src:/tmp/lint" -e DEFAULT_WORKSPACE=/tmp/lint -e VALIDATE_ALL_CODEBASE=true \
    -e APPLY_FIXES=none -e DISABLE_ERRORS=true -e SARIF_REPORTER=true -e FILEIO_REPORTER=false \
    -e UPDATED_SOURCES_REPORTER=false -e TEXT_REPORTER=false -e LOG_LEVEL=WARNING \
    -e DISABLE=COPYPASTE,SPELL \
    -e DISABLE_LINTERS=REPOSITORY_CHECKOV,REPOSITORY_DEVSKIM,REPOSITORY_DUSTILOCK,REPOSITORY_GIT_DIFF,REPOSITORY_GITLEAKS,REPOSITORY_GRYPE,REPOSITORY_KICS,REPOSITORY_LS_LINT,REPOSITORY_SECRETLINT,REPOSITORY_SEMGREP,REPOSITORY_SYFT,REPOSITORY_TRIVY,REPOSITORY_TRIVY_SBOM,REPOSITORY_TRUFFLEHOG \
    -e EXCLUDED_DIRECTORIES=node_modules,.git,vendor,dist,build,.next,megalinter-reports \
    "$MEGALINTER_IMAGE" > "$err" 2>&1
  rc=$?
  cp "$src/megalinter-reports/megalinter-report.sarif" "$OUT/megalinter__$n.sarif" 2>/dev/null
  record megalinter "$name" "megalinter__$n.sarif" $rc "$err"

  rm -rf "$src"
done

tar -czf /tmp/code-scan-results.tar.gz -C "$OUT" .
echo "scanned: $(grep -c '	ok$' "$OUT/index.tsv") ok, $(grep -c '	failed' "$OUT/index.tsv") failed"
