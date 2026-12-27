# Signed, with provenance, an SBOM and a scan, and built on a base whose
# operating system Trivy does not detect. The scan exits 0 and its report has
# no results, so it holds nothing critical and nothing else either. It must be
# refused for the scan that read nothing (ADR 3). busybox was the app image's
# first base, until 592bf38.
FROM docker.io/library/busybox:1.37@sha256:5b0da975d434fb4475a57a353c505122dffbe8b066b7414a3a4391e20bc41028
LABEL org.opencontainers.image.source="https://github.com/heyvaldemar/kubernetes-supply-chain-admission"
USER 65534:65534
CMD ["sleep", "3600"]
