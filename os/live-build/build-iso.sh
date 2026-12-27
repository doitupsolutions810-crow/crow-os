#!/bin/sh
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO_ROOT=$(CDPATH= cd -- "$SCRIPT_DIR/../.." && pwd)
LOCK="$SCRIPT_DIR/sources.lock"
BUILD_DIR=${BUILD_DIR:-"$REPO_ROOT/.build/avroneos-live"}
ARTIFACT_DIR=${ARTIFACT_DIR:-"$REPO_ROOT/dist"}
CROW_REF=$(git -C "$REPO_ROOT" rev-parse HEAD)
CROW_BRANCH=$(git -C "$REPO_ROOT" branch --show-current 2>/dev/null || true)

if [ "$(id -u)" -ne 0 ]; then
  command -v sudo >/dev/null 2>&1 || { echo "run as root or install sudo" >&2; exit 2; }
  exec sudo env BUILD_DIR="$BUILD_DIR" ARTIFACT_DIR="$ARTIFACT_DIR" "$0" "$@"
fi
[ -f "$LOCK" ] || { echo "missing source lock: $LOCK" >&2; exit 2; }
. "$LOCK"

command -v lb >/dev/null 2>&1 || { echo "live-build is required (apt-get install live-build)" >&2; exit 2; }
command -v debootstrap >/dev/null 2>&1 || { echo "debootstrap is required" >&2; exit 2; }
command -v xorriso >/dev/null 2>&1 || { echo "xorriso is required" >&2; exit 2; }

# Ubuntu's packaged live-build 3.0~a57 requests Contents-amd64.gz at the
# suite root. Debian publishes the file inside each archive component.
# Correct the helper's stale lookup without disabling firmware discovery.
LIVE_KERNEL_HELPER=/usr/lib/live/build/lb_chroot_linux-image
if [ -f "$LIVE_KERNEL_HELPER" ]; then
  if grep -Fq '${LB_PARENT_MIRROR_CHROOT}/dists/${LB_PARENT_DISTRIBUTION}/Contents-${LB_ARCHITECTURES}.gz' "$LIVE_KERNEL_HELPER"; then
    sed -i \
      -e 's|${LB_PARENT_MIRROR_CHROOT}/dists/${LB_PARENT_DISTRIBUTION}/Contents-|${LB_PARENT_MIRROR_CHROOT}/dists/${LB_PARENT_DISTRIBUTION}/main/Contents-|g' \
      -e 's|${LB_MIRROR_CHROOT}/dists/${LB_DISTRIBUTION}/Contents-|${LB_MIRROR_CHROOT}/dists/${LB_DISTRIBUTION}/main/Contents-|g' \
      "$LIVE_KERNEL_HELPER"
    if grep -Fq '${LB_PARENT_MIRROR_CHROOT}/dists/${LB_PARENT_DISTRIBUTION}/Contents-${LB_ARCHITECTURES}.gz' "$LIVE_KERNEL_HELPER"; then
      echo "live-build firmware Contents index compatibility patch did not apply" >&2
      exit 3
    fi
  fi
fi

mkdir -p "$BUILD_DIR" "$ARTIFACT_DIR"
BUILD_DIR=$(realpath "$BUILD_DIR")
ARTIFACT_DIR=$(realpath "$ARTIFACT_DIR")
SOURCE_DIR="$BUILD_DIR/source"
CONFIG_DIR="$BUILD_DIR/config"
rm -rf -- "$SOURCE_DIR" "$CONFIG_DIR"
mkdir -p "$SOURCE_DIR"

git clone --no-checkout "$REPO_ROOT" "$SOURCE_DIR/crow-os"
git -C "$SOURCE_DIR/crow-os" checkout --detach "$CROW_REF"
git -C "$SOURCE_DIR/crow-os" remote set-url origin https://github.com/doitupsolutions810-crow/crow-os.git

rm -rf -- "$BUILD_DIR/daemon-fetch"
git clone --filter=blob:none --no-checkout "$AVRONE_DAEMON_REPOSITORY" "$BUILD_DIR/daemon-fetch"
git -C "$BUILD_DIR/daemon-fetch" fetch --depth=1 origin "$AVRONE_DAEMON_REF"
git -C "$BUILD_DIR/daemon-fetch" checkout --detach FETCH_HEAD
DAEMON_ACTUAL=$(git -C "$BUILD_DIR/daemon-fetch" rev-parse HEAD)
[ "$DAEMON_ACTUAL" = "$AVRONE_DAEMON_REF" ] || {
  echo "daemon source pin mismatch: expected $AVRONE_DAEMON_REF got $DAEMON_ACTUAL" >&2
  exit 3
}
mkdir -p "$SOURCE_DIR/avrone-daemon"
git -C "$BUILD_DIR/daemon-fetch" archive "$DAEMON_ACTUAL" | tar -x -C "$SOURCE_DIR/avrone-daemon"

cat > "$BUILD_DIR/BUILD-MANIFEST.txt" <<EOF
AvroneOS Live USB build manifest
Build UTC: $(date -u +%Y-%m-%dT%H:%M:%SZ)
Debian suite: $DEBIAN_SUITE
Architecture: $ARCHITECTURE
Crow-OS commit: $CROW_REF
Crow-OS branch at build: $CROW_BRANCH
AVRONE daemon repository: $AVRONE_DAEMON_REPOSITORY
AVRONE daemon commit: $DAEMON_ACTUAL
Default Ollama model: $DEFAULT_OLLAMA_MODEL
Image type: ISO hybrid (BIOS and UEFI boot entries are validated after build)
Runtime model files: downloaded on first networked boot; not embedded in the ISO
EOF

mkdir -p "$CONFIG_DIR"
cp -a "$SCRIPT_DIR/config/." "$CONFIG_DIR/"
mkdir -p "$CONFIG_DIR/includes.chroot/opt/avroneos/source"
cp -a "$SOURCE_DIR/crow-os" "$CONFIG_DIR/includes.chroot/opt/avroneos/source/crow-os"
cp -a "$SOURCE_DIR/avrone-daemon" "$CONFIG_DIR/includes.chroot/opt/avroneos/source/avrone-daemon"
install -m 0644 "$BUILD_DIR/BUILD-MANIFEST.txt" "$CONFIG_DIR/includes.chroot/opt/avroneos/BUILD-MANIFEST.txt"
install -m 0644 "$BUILD_DIR/BUILD-MANIFEST.txt" "$CONFIG_DIR/includes.chroot/BUILD-MANIFEST.txt"

cd "$BUILD_DIR"
lb config \
  --mode debian \
  --distribution "$DEBIAN_SUITE" \
  --architectures "$ARCHITECTURE" \
  --initsystem systemd \
  --mirror-bootstrap "http://deb.debian.org/debian" \
  --mirror-chroot "http://deb.debian.org/debian" \
  --mirror-binary "http://deb.debian.org/debian" \
  --binary-images iso-hybrid \
  --archive-areas "main contrib non-free non-free-firmware" \
  --security false \
  --bootappend-live "boot=live components persistence persistence-label=AVRONE_PERSIST" \
  --debian-installer false \
  --iso-application "AvroneOS" \
  --iso-publisher "DoItUp Solutions" \
  --iso-volume "AVRONEOS" \
  --firmware-chroot true \
  --firmware-binary true \
  --apt-recommends true \
  --memtest none

# Run build phases explicitly so the host-side compatibility payload
# exists immediately before the Ubuntu/Debian live-build syslinux helper reads it.
lb bootstrap
lb chroot

install -d /root/isolinux
HOST_ISOLINUX_BIN=$(find /usr/lib /usr/share -name isolinux.bin -print -quit)
HOST_VESAMENU=$(find /usr/lib /usr/share -name vesamenu.c32 -print -quit)
[ -n "$HOST_ISOLINUX_BIN" ] && [ -s "$HOST_ISOLINUX_BIN" ] || {
  echo "host Syslinux isolinux.bin package payload is missing" >&2
  exit 9
}
[ -n "$HOST_VESAMENU" ] && [ -s "$HOST_VESAMENU" ] || {
  echo "host Syslinux vesamenu.c32 package payload is missing" >&2
  exit 10
}
cp -L -- "$HOST_ISOLINUX_BIN" /root/isolinux/isolinux.bin
cp -L -- "$HOST_VESAMENU" /root/isolinux/vesamenu.c32

for module in ldlinux.c32 libcom32.c32 libutil.c32 menu.c32 libmenu.c32; do
  module_path=""
  for module_root in /usr/lib/syslinux/modules/bios /usr/lib/syslinux /usr/lib/isolinux /usr/share/syslinux; do
    if [ -d "$module_root" ]; then
      module_path=$(find "$module_root" -name "$module" -type f -print -quit 2>/dev/null || true)
      [ -z "$module_path" ] || break
    fi
  done
  if [ -n "$module_path" ]; then
    cp -L -- "$module_path" "/root/isolinux/$module"
  fi
done

# Debian mode omits the Ubuntu bootlogo payload, while this helper still probes
# for it. Supply a valid empty newc archive; cpio is installed on the build host.
(cd /tmp && printf '' | cpio -o -H newc --quiet > /root/isolinux/bootlogo)
test -s /root/isolinux/isolinux.bin
test -s /root/isolinux/vesamenu.c32
test -s /root/isolinux/bootlogo

lb binary

ISO=$(find "$BUILD_DIR" -maxdepth 1 -type f -name "*.hybrid.iso" -print -quit)
[ -n "$ISO" ] || ISO=$(find "$BUILD_DIR" -maxdepth 1 -type f -name "*.iso" -print -quit)
[ -n "$ISO" ] && [ -s "$ISO" ] || { echo "live-build completed without an ISO artifact" >&2; exit 4; }

BOOT_REPORT="$BUILD_DIR/eltorito-report.txt"
xorriso -indev "$ISO" -report_el_torito plain > "$BOOT_REPORT" 2>&1
grep -Eiq "BIOS|platform.*0x00|System area.*MBR" "$BOOT_REPORT" || {
  echo "legacy BIOS boot entry not found in El Torito report" >&2; cat "$BOOT_REPORT"; exit 5;
}
grep -Eiq "UEFI|platform.*0xef" "$BOOT_REPORT" || {
  echo "UEFI boot entry not found in El Torito report" >&2; cat "$BOOT_REPORT"; exit 6;
}

mkdir -p "$ARTIFACT_DIR"
OUT="$ARTIFACT_DIR/avroneos-debian-$DEBIAN_SUITE-$ARCHITECTURE.iso"
cp -- "$ISO" "$OUT"
cp -- "$BUILD_DIR/BUILD-MANIFEST.txt" "$OUT.manifest.txt"
sha256sum "$OUT" > "$OUT.sha256"
cp -- "$BOOT_REPORT" "$OUT.eltorito.txt"
printf 'Built: %s\n' "$OUT"
printf 'SHA256: '
awk '{print $1}' "$OUT.sha256"
