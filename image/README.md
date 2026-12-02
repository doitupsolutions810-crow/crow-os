# CROW OS bootable image preview

This is the initial x86_64 UEFI **live ISO** factory for the Crow OS control
kernel. It is a bootable preview, not an installer or a hardware-qualified
production distribution. It boots a Fedora 45 bootc filesystem and starts
Crow OS as a local, non-root system service.

## Build

Requirements: Linux, rootful Podman, and network access to Fedora and the
osbuild image-builder CLI container.

```bash
sudo bash ./image/build-iso.sh
```

The output directory defaults to `build/crow-os-iso/`. The build emits an ISO,
SHA-256 checksum, Image Builder manifest, SPDX SBOM, full build log, and
`BUILD-METADATA.json` containing the source commit and resolved local image IDs.
ISO hashing is streamed so large artifacts do not need to fit in memory. To use
a different Fedora bootc release image, set `FEDORA_BOOTC_IMAGE` to an explicit
supported tag or digest; for controlled release builds, use immutable digests
for both `FEDORA_BOOTC_IMAGE` and `IMAGE_BUILDER_IMAGE`.

## First boot

A first-boot systemd unit generates a 256-bit Crow OS signing key if no valid
operator-provisioned key exists. The provisioner refuses symlinks, special files,
and hard-linked identity files. The key is stored in
`/etc/crow-os/identity.env` with mode 0600. The Crow OS daemon runs as the
unprivileged `crow` user with a private state directory at
`/var/lib/crow-os`. Its local Home Screen listens on 127.0.0.1:8787; it is
not exposed to the network by default. In this live-ISO milestone, writable
state and the generated key may be lost when the machine powers off; this
artifact does not yet provision an encrypted persistent data volume or install
the OS to an internal disk.

The image includes Podman and cryptsetup as platform prerequisites. Grok-Bot
and Avrone Daemon remain separately versioned application services and are
not silently embedded or granted host-root access by this first image. Their
runtime packaging and cross-service enrollment follow the integration
contract in `docs/PLATFORM_INTEGRATION_AND_BOOT_IMAGE.md`.

## ISO toolchain

The image is built from a Fedora bootc container and converted with the current
osbuild `image-builder` CLI `generic-iso` target. The older
`bootc-image-builder` project was merged into `image-builder`; do not use
the archived repository. A GitHub Actions workflow builds the ISO, performs
an OVMF/QEMU boot smoke test, and uploads the image only after the smoke test
passes. A later milestone must add an installable raw/QCOW2 or bootc-installer
path, disk partitioning, encrypted persistent state, key-custody migration,
and upgrade/rollback tests before this is treated as a durable workstation OS.

No claim of TPM-backed key custody, LUKS data-volume provisioning, GPU
qualification, secure-boot signing of the custom image, or physical device
compatibility is made by this preview.
