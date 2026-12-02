#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
OUT_DIR="${OUT_DIR:-$ROOT/build/crow-os-iso}"
FEDORA_BOOTC_IMAGE="${FEDORA_BOOTC_IMAGE:-quay.io/fedora/fedora-bootc:45}"
IMAGE_REF="${CROW_BOOTC_REF:-localhost/crow-os-bootc:ci}"
IMAGE_BUILDER_IMAGE="${IMAGE_BUILDER_IMAGE:-ghcr.io/osbuild/image-builder-cli:latest}"

command -v podman >/dev/null || { echo "podman is required" >&2; exit 2; }
mkdir -p "$OUT_DIR"

# Pull build inputs once and record their resolved local image IDs. This makes
# every produced artifact auditable even when callers select mutable tags.
podman pull "$FEDORA_BOOTC_IMAGE"
BASE_IMAGE_ID="$(podman image inspect --format '{{.Id}}' "$FEDORA_BOOTC_IMAGE")"

podman build \
  --pull=never \
  --build-arg "FEDORA_BOOTC_IMAGE=$FEDORA_BOOTC_IMAGE" \
  --file "$ROOT/image/Containerfile" \
  --tag "$IMAGE_REF" \
  "$ROOT"
BOOTC_IMAGE_ID="$(podman image inspect --format '{{.Id}}' "$IMAGE_REF")"

podman pull "$IMAGE_BUILDER_IMAGE"
BUILDER_IMAGE_ID="$(podman image inspect --format '{{.Id}}' "$IMAGE_BUILDER_IMAGE")"
GRAPH_ROOT="$(podman info --format '{{.Store.GraphRoot}}')"

podman run --privileged --rm \
  --volume "$GRAPH_ROOT:/var/lib/containers/storage" \
  --volume "$OUT_DIR:/output" \
  "$IMAGE_BUILDER_IMAGE" \
  build --bootc-ref "$IMAGE_REF" --bootc-default-fs ext4 \
  --with-manifest --with-sbom --with-buildlog \
  --output-dir /output generic-iso

ISO="$(find "$OUT_DIR" -maxdepth 2 -type f -name '*.iso' -print -quit)"
if [ -z "$ISO" ]; then
  echo "image-builder completed without producing an ISO" >&2
  exit 1
fi

(
  cd "$OUT_DIR"
  sha256sum "$(basename "$ISO")" > SHA256SUMS
  BUILT_AT="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  GIT_COMMIT="$(git -C "$ROOT" rev-parse HEAD 2>/dev/null || printf unknown)"
  jq -n \
    --arg built_at "$BUILT_AT" \
    --arg git_commit "$GIT_COMMIT" \
    --arg fedora_bootc_image "$FEDORA_BOOTC_IMAGE" \
    --arg fedora_base_image_id "$BASE_IMAGE_ID" \
    --arg bootc_image_ref "$IMAGE_REF" \
    --arg bootc_image_id "$BOOTC_IMAGE_ID" \
    --arg image_builder_image "$IMAGE_BUILDER_IMAGE" \
    --arg image_builder_image_id "$BUILDER_IMAGE_ID" \
    --arg iso "$(basename "$ISO")" \
    --arg iso_sha256 "$(awk '{print $1}' SHA256SUMS)" \
    '{
      built_at: $built_at,
      git_commit: $git_commit,
      fedora_bootc_image: $fedora_bootc_image,
      fedora_base_image_id: $fedora_base_image_id,
      bootc_image_ref: $bootc_image_ref,
      bootc_image_id: $bootc_image_id,
      image_builder_image: $image_builder_image,
      image_builder_image_id: $image_builder_image_id,
      iso: $iso,
      iso_sha256: $iso_sha256
    }' > BUILD-METADATA.json
)

printf 'ISO: %s\n' "$ISO"
printf 'Metadata: %s/BUILD-METADATA.json\n' "$OUT_DIR"
