# Signed, with provenance, an SBOM and a scan, and built on the app's base with
# its package database deleted. Trivy detects Alpine, exits 0 and reports a
# result of class os-pkgs with no packages in it: the packages are still in the
# image, and nothing read them. It must be refused for that.
FROM docker.io/library/alpine:3.22@sha256:49340b346798875b5592e5d420241f2f9cfba5f47e62ebb1446a1b34734e898f
RUN rm -r /lib/apk/db
LABEL org.opencontainers.image.source="https://github.com/heyvaldemar/kubernetes-supply-chain-admission"
USER 65534:65534
CMD ["sleep", "3600"]
