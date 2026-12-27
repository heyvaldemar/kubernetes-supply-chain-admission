#!/usr/bin/env bash
# verify-published.sh - check the published images the way anyone can,
# without a cluster: cosign against the registry and Sigstore's public
# instance, with the one identity the policy accepts.
#
#   app        signed, with provenance, an SBOM and a scan attached, and the
#              scan lists the operating system's packages
#   unreadable, stripped
#              signed and attested like app, and the scan lists none
#   no-provenance, no-sbom, no-scan
#              signed, with every attestation but the one in the name
#   unsigned   no signature from that identity
#   every signed image  one bundle of each kind, no more
#
# Needs cosign and python3. Run by the e2e workflow next to the cluster checks.
set -uo pipefail

REPO=ghcr.io/heyvaldemar/kubernetes-supply-chain-admission
IDENTITY=https://github.com/heyvaldemar/kubernetes-supply-chain-admission/.github/workflows/publish.yml@refs/heads/main
ISSUER=https://token.actions.githubusercontent.com
failed=0

ok()   { printf '  ok    %s\n' "$1"; }
bad()  { printf '  FAIL  %s\n' "$1"; failed=1; }

# os_packages <name>: what the image's signed scan says about the operating
# system's packages. "no result" when no result has class os-pkgs, otherwise
# how many packages the results of that class list. Empty when there is no
# signed scan to read.
os_packages() {
  cosign verify-attestation --type vuln "$REPO/$1:latest" \
    --certificate-identity "$IDENTITY" --certificate-oidc-issuer "$ISSUER" 2>/dev/null | python3 -c '
import base64, json, sys
for line in sys.stdin:
    statement = json.loads(base64.b64decode(json.loads(line)["payload"]))
    results = statement["predicate"]["scanner"]["result"].get("Results") or []
    found = [r for r in results if r.get("Class") == "os-pkgs"]
    print(sum(len(r.get("Packages") or []) for r in found) if found else "no result")'
}

for name in app unreadable stripped; do
  if cosign verify "$REPO/$name:latest" --certificate-identity "$IDENTITY" --certificate-oidc-issuer "$ISSUER" >/dev/null 2>&1; then
    ok "$name: signed by the publish workflow on main"
  else
    bad "$name: no signature from the publish workflow on main"
  fi
  for type in slsaprovenance1 cyclonedx vuln; do
    if cosign verify-attestation --type "$type" "$REPO/$name:latest" \
         --certificate-identity "$IDENTITY" --certificate-oidc-issuer "$ISSUER" >/dev/null 2>&1; then
      ok "$name: signed $type attestation"
    else
      bad "$name: no signed $type attestation"
    fi
  done
  # What each scan says, so a refusal in the e2e is for that and nothing else.
  listed="$(os_packages "$name")"
  case "$name:$listed" in
    app:[1-9]*) ok "app: its scan lists $listed operating system packages" ;;
    "unreadable:no result") ok "unreadable: its scan has no result for operating system packages" ;;
    stripped:0) ok "stripped: its scan has a result for operating system packages, and none in it" ;;
    *) bad "$name: its scan says '$listed' about operating system packages, which is not what this image is for" ;;
  esac
done
# Each partial image: signed like app, and missing exactly the attestation
# its name says, so a refusal in the e2e is for that one and nothing else.
for name in no-provenance no-sbom no-scan; do
  if cosign verify "$REPO/$name:latest" --certificate-identity "$IDENTITY" --certificate-oidc-issuer "$ISSUER" >/dev/null 2>&1; then
    ok "$name: signed by the publish workflow on main"
  else
    bad "$name: no signature from the publish workflow on main"
  fi
  case "$name" in no-provenance) lacks=slsaprovenance1 ;; no-sbom) lacks=cyclonedx ;; no-scan) lacks=vuln ;; esac
  for type in slsaprovenance1 cyclonedx vuln; do
    if cosign verify-attestation --type "$type" "$REPO/$name:latest" \
         --certificate-identity "$IDENTITY" --certificate-oidc-issuer "$ISSUER" >/dev/null 2>&1; then has=yes; else has=no; fi
    case "$type:$has" in
      "$lacks:no") ok "$name: no $type attestation, as its name says" ;;
      "$lacks:yes") bad "$name: has a signed $type attestation, and must not" ;;
      *:yes) ok "$name: signed $type attestation" ;;
      *) bad "$name: no signed $type attestation" ;;
    esac
  done
done
# One bundle of each kind: the publish run prunes the rest, and Kyverno
# verifies every bundle on an image at every admission (referrers.py).
python3 "$(dirname "$0")/referrers.py" check "$REPO/app:latest" "$REPO/vulnerable:latest" \
  "$REPO/no-provenance:latest" "$REPO/no-sbom:latest" "$REPO/no-scan:latest" \
  "$REPO/unreadable:latest" "$REPO/stripped:latest" || failed=1
if cosign verify "$REPO/unsigned:latest" --certificate-identity "$IDENTITY" --certificate-oidc-issuer "$ISSUER" >/dev/null 2>&1; then
  bad "unsigned: verified, and it must not be"
else
  ok "unsigned: no signature from the publish workflow"
fi
exit "$failed"
