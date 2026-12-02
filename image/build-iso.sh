#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
OUT_DIR="${OUT_DIR:-$ROOT/build/crow-os-iso}"
FEDORA_BOOTC_IMAGE="${FEDORA_BOOTC_IMAGE:-quay.io/fedora/fedora-bootc:45}"
IMAGE_REF="${CROW_BOOTC_REF:-localhost/crow-os-bootc:ci}"
IMAGE_BUILDER_IMAGE="${IMAGE_BUILDER_IMAGE:-ghcr.io/osbuild/image-builder-cli:latest}"

command -v podman >/dev/null || { echo "podman is required" >&2; exit 2; }
command -v python3 >/dev/null || { echo "python3 is required to write build metadata" >&2; exit 2; }
mkdir -p "$OUT_DIR"
OUT_DIR="$(cd "$OUT_DIR" && pwd)"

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

ISO_REL="${ISO#"$OUT_DIR"/}"
(
  cd "$OUT_DIR"
  sha256sum "$ISO_REL" > SHA256SUMS
  python3 - "$ROOT" "$FEDORA_BOOTC_IMAGE" "$BASE_IMAGE_ID" \
    "$IMAGE_REF" "$BOOTC_IMAGE_ID" "$IMAGE_BUILDER_IMAGE" \
    "$BUILDER_IMAGE_ID" "$ISO" <<'PY'
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

root, fedora_ref, base_id, bootc_ref, bootc_id, builder_ref, builder_id, iso_arg = sys.argv[1:]
iso = Path(iso_arg)
digest = hashlib.sha256()
with iso.open("rb") as stream:
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(chunk)
try:
    commit = subprocess.check_output(
        ["git", "-C", root, "rev-parse", "HEAD"], text=True,
        stderr=subprocess.DEVNULL,
    ).strip()
except (OSError, subprocess.CalledProcessError):
    commit = "unknown"

metadata = {
    "built_at": datetime.now(timezone.utc).isoformat(),
    "git_commit": commit,
    "fedora_bootc_image": fedora_ref,
    "fedora_base_image_id": base_id,
    "bootc_image_ref": bootc_ref,
    "bootc_image_id": bootc_id,
    "image_builder_image": builder_ref,
    "image_builder_image_id": builder_id,
    "iso": iso.name,
    "iso_sha256": digest.hexdigest(),
}
Path("BUILD-METADATA.json").write_text(
    json.dumps(metadata, indent=2, sort_keys=True) + "\n",
    encoding="utf-8",
)
PY
)

printf 'ISO: %s\n' "$ISO"
printf 'Metadata: %s/BUILD-METADATA.json\n' "$OUT_DIR"
