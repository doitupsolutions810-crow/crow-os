#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
OUT_DIR="${OUT_DIR:-$ROOT/build/crow-os-iso}"
FEDORA_BOOTC_IMAGE="${FEDORA_BOOTC_IMAGE:-quay.io/fedora/fedora-bootc:45}"
IMAGE_REF="${CROW_BOOTC_REF:-localhost/crow-os-bootc:ci}"

command -v podman >/dev/null || { echo "podman is required" >&2; exit 2; }
mkdir -p "$OUT_DIR"

podman build --pull=always \
  --build-arg "FEDORA_BOOTC_IMAGE=$FEDORA_BOOTC_IMAGE" \
  --file "$ROOT/image/Containerfile" \
  --tag "$IMAGE_REF" \
  "$ROOT"

GRAPH_ROOT="$(podman info --format '{{.Store.GraphRoot}}')"
podman run --privileged --rm \
  --volume "$GRAPH_ROOT:/var/lib/containers/storage" \
  --volume "$OUT_DIR:/output" \
  ghcr.io/osbuild/image-builder-cli:latest \
  build --bootc-ref "$IMAGE_REF" --bootc-default-fs ext4 \
  generic-iso --output-dir /output --with-sbom

ISO="$(find "$OUT_DIR" -maxdepth 2 -type f -name '*.iso' -print -quit)"
if [ -z "$ISO" ]; then
  echo "image-builder completed without producing an ISO" >&2
  exit 1
fi
(
  cd "$OUT_DIR"
  sha256sum "$(basename "$ISO")" > SHA256SUMS
)
printf 'ISO: %s\n' "$ISO"
