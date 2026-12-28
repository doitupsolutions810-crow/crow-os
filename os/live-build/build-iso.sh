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

# Ubuntu's live-build 3.0~a57 still invokes the removed `rsvg` binary and
# positional output syntax. Debian Trixie supplies `rsvg-convert`, whose output
# file must be passed with -o. Patch only the installed Syslinux helper, not
# unrelated host tools or package files.
SYSlinux_HELPER=""
for helper in /usr/lib/live/build/lb_binary_syslinux /usr/lib/live/build/binary_syslinux; do
  if [ -f "$helper" ] && grep -Eq '(^|[^[:alnum:]_-])rsvg([^[:alnum:]_-]|$)' "$helper"; then
    SYSlinux_HELPER="$helper"
    break
  fi
done
if [ -z "$SYSlinux_HELPER" ]; then
  SYSlinux_HELPER=$(grep -rlE '(^|[^[:alnum:]_-])rsvg([^[:alnum:]_-]|$)' /usr/lib/live/build 2>/dev/null \
    | grep -E 'syslinux' | head -n 1 || true)
fi
if [ -n "$SYSlinux_HELPER" ]; then
  sed -i -E \
    -e 's/(^|[^[:alnum:]_-])rsvg([^[:alnum:]_-]|$)/\1rsvg-convert\2/g' \
    -e 's/splash\.svg splash\.png/splash.svg -o splash.png/g' \
    "$SYSlinux_HELPER"
  if grep -Eq '(^|[^[:alnum:]_-])rsvg([^[:alnum:]_-]|$)' "$SYSlinux_HELPER"; then
    echo "live-build Syslinux SVG compatibility patch did not apply" >&2
    exit 3
  fi
else
  echo "live-build Syslinux helper requiring the legacy rsvg interface was not found" >&2
  exit 3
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

# Use live-build's supported local bootloader-template override. The previous
# host-only /root/isolinux staging was not visible inside the chroot where the
# Ubuntu live-build syslinux helper looks for its compatibility payload.
BOOTLOADER_ROOT=/usr/share/live/build/bootloaders
ISOLINUX_SOURCE="$BOOTLOADER_ROOT/isolinux"
SYS_COMMON_SOURCE="$BOOTLOADER_ROOT/syslinux_common"
SYS_MENU_SOURCE="$BOOTLOADER_ROOT/syslinux"
BIOS_MODULES=/usr/lib/syslinux/modules/bios
LOCAL_ISOLINUX="$CONFIG_DIR/bootloaders/isolinux"
mkdir -p "$LOCAL_ISOLINUX"

# Use the complete live-build ISOLINUX template when present. Some Ubuntu
# package revisions expose only the common Syslinux template plus the separate
# ISOLINUX and BIOS-module packages, so fall back to those templates.
if [ -d "$ISOLINUX_SOURCE" ]; then
  cp -a "$ISOLINUX_SOURCE/." "$LOCAL_ISOLINUX/"
elif [ -d "$SYS_MENU_SOURCE" ]; then
  cp -a "$SYS_MENU_SOURCE/." "$LOCAL_ISOLINUX/"
else
  echo "live-build Syslinux/ISOLINUX templates are missing" >&2
  exit 8
fi

find_bootloader_asset() {
  asset="$1"
  for candidate in \
    "$ISOLINUX_SOURCE/$asset" \
    "$SYS_COMMON_SOURCE/$asset" \
    "$SYS_MENU_SOURCE/$asset" \
    "$BIOS_MODULES/$asset" \
    "/usr/lib/ISOLINUX/$asset" \
    "/usr/lib/isolinux/$asset" \
    "/usr/share/syslinux/$asset"; do
    if [ -s "$candidate" ]; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done
  for root in "$BOOTLOADER_ROOT" /usr/lib/ISOLINUX /usr/lib/isolinux "$BIOS_MODULES" /usr/share/syslinux; do
    if [ -d "$root" ]; then
      candidate=$(find -L "$root" -name "$asset" -type f -print -quit 2>/dev/null || true)
      if [ -n "$candidate" ] && [ -s "$candidate" ]; then
        printf '%s\n' "$candidate"
        return 0
      fi
    fi
  done
  return 1
}

# Resolve package symlinks to self-contained regular files in config/bootloaders.
for asset in isolinux.bin ldlinux.c32 vesamenu.c32 libcom32.c32 libgpl.c32 libmenu.c32 libutil.c32; do
  source=$(find_bootloader_asset "$asset") || {
    echo "missing installed Syslinux asset: $asset" >&2
    exit 8
  }
  # The copied live-build template may contain a dangling symlink at the
  # destination; unlink it before writing the resolved regular-file payload.
  rm -f -- "$LOCAL_ISOLINUX/$asset"
  cp -L -- "$source" "$LOCAL_ISOLINUX/$asset"
done
for asset in hdt.c32; do
  source=$(find_bootloader_asset "$asset") || source=""
  if [ -n "$source" ]; then
    rm -f -- "$LOCAL_ISOLINUX/$asset"
    cp -L -- "$source" "$LOCAL_ISOLINUX/$asset"
  fi
done

# Some Ubuntu live-build revisions package syslinux.cfg rather than
# isolinux.cfg. ISOLINUX reads isolinux.cfg; keep the boot menu directives
# equivalent and use the shared menu template.
if [ ! -s "$LOCAL_ISOLINUX/isolinux.cfg" ]; then
  if [ -s "$LOCAL_ISOLINUX/syslinux.cfg" ]; then
    cp "$LOCAL_ISOLINUX/syslinux.cfg" "$LOCAL_ISOLINUX/isolinux.cfg"
  else
    cat > "$LOCAL_ISOLINUX/isolinux.cfg" <<'EOF'
include menu.cfg
default vesamenu.c32
prompt 0
timeout 50
EOF
  fi
fi
# Resolve every usable template symlink to a regular file so the local copy is
# self-contained and cannot retain absolute links into the build host.
find "$LOCAL_ISOLINUX" -type l -print | while IFS= read -r link; do
  target=$(readlink -f "$link" 2>/dev/null || true)
  if [ -n "$target" ] && [ -s "$target" ]; then
    tmp="$link.avroneos-tmp"
    cp -L -- "$link" "$tmp"
    mv -- "$tmp" "$link"
  fi
done

for asset in isolinux.bin vesamenu.c32 ldlinux.c32 libcom32.c32 libutil.c32 libmenu.c32; do
  [ -s "$LOCAL_ISOLINUX/$asset" ] || { echo "local isolinux template is missing $asset" >&2; exit 8; }
done

# The Ubuntu-hosted helper also probes /root/isolinux from its chroot context.
# Install the compatibility files through includes.chroot so they exist inside
# the target rootfs, not just on the GitHub Actions host.
CHROOT_ISOLINUX="$CONFIG_DIR/includes.chroot/root/isolinux"
mkdir -p "$CHROOT_ISOLINUX"
for asset in isolinux.bin vesamenu.c32 ldlinux.c32 libcom32.c32 libutil.c32 libmenu.c32 libgpl.c32; do
  [ -s "$LOCAL_ISOLINUX/$asset" ] && install -m 0644 "$LOCAL_ISOLINUX/$asset" "$CHROOT_ISOLINUX/$asset"
done
(cd /tmp && printf '' | cpio -o -H newc --quiet > "$CHROOT_ISOLINUX/bootlogo")
test -s "$CHROOT_ISOLINUX/bootlogo"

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

# Explicitly verify and repair the generated chroot path after live-build has
# applied includes.chroot. Some Ubuntu live-build helper scripts execute their
# Syslinux preparation in that target root and address /root/isolinux there.
CHROOT_ROOT_ISOLINUX="$BUILD_DIR/chroot/root/isolinux"
install -d "$CHROOT_ROOT_ISOLINUX"
for asset in isolinux.bin vesamenu.c32 ldlinux.c32 libcom32.c32 libutil.c32 libmenu.c32 libgpl.c32; do
  [ -s "$LOCAL_ISOLINUX/$asset" ] && install -m 0644 "$LOCAL_ISOLINUX/$asset" "$CHROOT_ROOT_ISOLINUX/$asset"
done
(cd /tmp && printf '' | cpio -o -H newc --quiet > "$CHROOT_ROOT_ISOLINUX/bootlogo")
for asset in isolinux.bin vesamenu.c32 bootlogo; do
  [ -s "$CHROOT_ROOT_ISOLINUX/$asset" ] || { echo "missing chroot Syslinux asset: $asset" >&2; exit 11; }
done

install -d /root/isolinux
for asset in isolinux.bin vesamenu.c32 ldlinux.c32 libcom32.c32 libutil.c32 libmenu.c32 libgpl.c32; do
  [ -s "$LOCAL_ISOLINUX/$asset" ] && install -m 0644 "$LOCAL_ISOLINUX/$asset" "/root/isolinux/$asset"
done
# Debian mode omits the Ubuntu bootlogo payload, while this helper still probes
# for it. Supply a valid empty newc archive in both host and chroot contexts.
(cd /tmp && printf '' | cpio -o -H newc --quiet > /root/isolinux/bootlogo)
test -s /root/isolinux/isolinux.bin
test -s /root/isolinux/vesamenu.c32
test -s /root/isolinux/bootlogo

lb binary

ISO=$(find "$BUILD_DIR" -maxdepth 1 -type f -name "*.hybrid.iso" -print -quit)
[ -n "$ISO" ] || ISO=$(find "$BUILD_DIR" -maxdepth 1 -type f -name "*.iso" -print -quit)
[ -n "$ISO" ] && [ -s "$ISO" ] || { echo "live-build completed without an ISO artifact" >&2; exit 4; }

# Ubuntu 24.04 ships an older live-build that does not support the newer
# --bootloaders option. Keep its proven Syslinux BIOS path, then add a standalone
# GRUB EFI system image as a second El Torito entry using xorriso.
command -v grub-mkstandalone >/dev/null 2>&1 || { echo "grub-mkstandalone is required for UEFI boot" >&2; exit 12; }
command -v mkfs.vfat >/dev/null 2>&1 || { echo "mkfs.vfat is required for UEFI boot" >&2; exit 12; }
command -v mmd >/dev/null 2>&1 || { echo "mtools mmd is required for UEFI boot" >&2; exit 12; }
command -v mcopy >/dev/null 2>&1 || { echo "mtools mcopy is required for UEFI boot" >&2; exit 12; }

EFI_WORK="$BUILD_DIR/efi-work"
EFI_IMAGE="$BUILD_DIR/efi.img"
mkdir -p "$EFI_WORK/EFI/BOOT"
cat > "$EFI_WORK/grub.cfg" <<'EOF'
search --no-floppy --file --set=root /live/filesystem.squashfs
set default=0
set timeout=5
menuentry "AvroneOS Live" {
  linux /live/vmlinuz boot=live components persistence persistence-label=AVRONE_PERSIST quiet
  initrd /live/initrd.img
}
EOF
grub-mkstandalone \
  --format=x86_64-efi \
  --output="$EFI_WORK/EFI/BOOT/BOOTX64.EFI" \
  --locales="" \
  --fonts="" \
  --themes="" \
  --modules="part_gpt part_msdos fat iso9660 search search_fs_file linux normal configfile gzio all_video efi_gop" \
  "boot/grub/grub.cfg=$EFI_WORK/grub.cfg"
dd if=/dev/zero of="$EFI_IMAGE" bs=1M count=16 status=none
mkfs.vfat -F 16 -n AVROEFI "$EFI_IMAGE" >/dev/null
mmd -i "$EFI_IMAGE" ::/EFI
mmd -i "$EFI_IMAGE" ::/EFI/BOOT
mcopy -i "$EFI_IMAGE" "$EFI_WORK/EFI/BOOT/BOOTX64.EFI" ::/EFI/BOOT/BOOTX64.EFI
# Replay the ISO's original El Torito and system-area boot setup after all
# file mappings. Then close the replayed BIOS entry with "next" before adding
# UEFI; without this boundary, xorriso applies efi_path= to the current BIOS
# entry and writes a UEFI-only catalog (observed with xorriso 1.5.6).
xorriso -dev "$ISO" \
  -map "$EFI_IMAGE" /boot/grub/efi.img \
  -map "$EFI_WORK/EFI" /EFI \
  -boot_image any replay \
  -boot_image any next \
  -boot_image any efi_path=/boot/grub/efi.img \
  -boot_image any next \
  -commit

BOOT_REPORT="$BUILD_DIR/eltorito-report.txt"
xorriso -indev "$ISO" -report_el_torito plain > "$BOOT_REPORT" 2>&1
grep -Eiq "El Torito boot img.*BIOS|platform.*0x00" "$BOOT_REPORT" || {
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
