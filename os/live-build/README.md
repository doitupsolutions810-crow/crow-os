# AvroneOS live USB image

This directory builds a Debian Live hybrid ISO for ordinary x86-64 PCs. The image combines:

- **AVRONE daemon** for agent chat, orchestration, local command execution and durable data.
- **Crow-OS kernel** with its signed ledger and CLI.
- **Crow-OS Workspace** for browser-based repository/agent workflows.
- **Local Ollama** in Docker, with a default small model downloaded on first networked boot.
- **XFCE + LightDM + Firefox ESR**, NetworkManager, USB/storage tools and Docker.

The first image target is **amd64 (x86-64), BIOS + UEFI**. ARM devices are not included in this build.

## Build

Use a Debian-derived Linux build host with root/sudo, internet access, and enough free disk space (allow at least 30 GB for packages, source and intermediate images).

On Debian 13:

```sh
sudo apt-get update
sudo apt-get install -y live-build debootstrap xorriso squashfs-tools dosfstools mtools \
  grub-efi-amd64-bin grub-pc-bin syslinux-common syslinux-utils isolinux git ca-certificates
sudo sh os/live-build/build-iso.sh
```

The sources.lock file pins the Debian suite, architecture and exact AVRONE daemon commit. Crow-OS is built from the exact checked-out Git commit, including its Git metadata because the Workspace creates detached worktrees from that repository. The output includes a build manifest, SHA-256 checksum and El Torito report.

The GitHub Actions workflow builds the ISO on pull requests and manual dispatch, verifies BIOS and UEFI boot catalog entries, and uploads the ISO plus provenance files as an artifact. An artifact build is not a physical-device boot test.

## Boot and write to USB

After downloading the ISO artifact, identify the USB device carefully:

```sh
lsblk -o NAME,SIZE,MODEL,TRAN,TYPE,MOUNTPOINTS
```

Write the ISO to the **whole USB device**, not a partition. Replace /dev/sdX only after verifying the device name:

```sh
sudo dd if=avroneos-debian-trixie-amd64.iso of=/dev/sdX bs=4M status=progress conv=fsync
sync
```

This destroys all existing data on the selected device. Double-check the target before running dd.

## Persistent USB data

The live system boots without a writable persistence partition, but its overlay and runtime state are then temporary. To retain agent memory, chat logs, Crow-OS ledger data, downloaded Ollama models and settings across reboots:

1. After flashing, use GParted or another partition editor to create an **ext4** partition in the remaining free space on the USB device.
2. Set the partition label to **AVRONE_PERSIST**.
3. Create a file at the root of that partition named persistence.conf with exactly this line:

   ```text
   / union
   ```

4. Reboot from the USB with persistence enabled (already included in this image's boot parameters).

The persistence partition stores the writable live root, including /var/lib/avroneos. Keep the USB encrypted at the block-device level if it will contain private conversations, repository contents or credentials; this image does not silently create disk encryption or an unlock key.

## First boot and services

At first boot, the console setup requests a password for the local avrone account and generates a separate high-entropy password for Crow Workspace HTTP Basic authentication. The console displays the workspace username (crow) and generated password once. Store it securely. To retrieve or rotate the credential later, inspect `/etc/avroneos/crow-workspace.env` with sudo; never commit or share that file. Sign in to XFCE with the avrone account. It belongs to the Docker group because the local agent runtime uses Docker for isolated execution; membership in the Docker group is effectively root-equivalent on this machine. Treat the operator account as an administrator.

The desktop session opens these local services:

| Service | Address | Purpose |
|---|---|---|
| AVRONE Chat | http://127.0.0.1:8710 | Agent chat and orchestration |
| Crow Workspace | http://127.0.0.1:8765 | Repository workspace and agent UI |

Crow Workspace requires HTTP Basic authentication. The first-boot setup creates a random password and stores it in `/etc/avroneos/crow-workspace.env` (root-owned, readable only by the avrone group). The browser prompts for username `crow` and that password.
| Crow-OS kernel | http://127.0.0.1:8787 | Kernel home and signed ledger |

Ollama is started in a local Docker container, bound only to 127.0.0.1:11434. On first networked boot the model service downloads qwen2.5:3b. This model and the Ollama container image are **not embedded** in the ISO, so initial inference requires an internet connection and additional disk space. On a machine without network access, the services can start but LLM inference remains unavailable until a model is imported.

### Voice mode

Avrone Chat includes microphone input and spoken replies. With the bundled Firefox ESR, microphone transcription uses Firefox's Web Speech API implementation, which runs on-device. On first use, Firefox asks permission to use the microphone and may prompt to download its speech model; the English model is approximately 140 MB. After it is installed, speech recognition can run locally without sending audio to an external transcription service. The microphone permission and the speech-recognition model setting are separate controls in Firefox. Spoken replies use browser speech synthesis by default; ElevenLabs TTS is optional and requires an API key plus a configured voice ID in `/etc/avroneos/avrone.env`.

The default AVRONE sandbox setting is AVRONE_ALLOW_NETWORK=false. Persistent agent homes are enabled: each agent gets its own Docker container, its own agent-directory mount, dropped Linux capabilities, no-new-privileges, and bounded memory/CPU/process resources. Agent shell access is available inside those isolated Docker workers so users can build applications and run tests in their own writable workspaces. Local inference concurrency is capped at two calls, with the resource governor allowed to reduce it to one; individual agents have a 300-second execution limit. Autonomous self-evolution and self-modification of AVRONE are explicitly disabled (`AVRONE_SELF_EVOLVE=deny`, `AVRONE_SELF_CHANGES=deny`), and platform writes are disabled (`AVRONE_PLATFORM_WRITE_ENABLED=false`). Agent containers have no network route by default. The browser, desktop and local Ollama model-download service still use the machine's normal NetworkManager connection. Filtered agent web egress is intentionally not enabled in this image until its proxy protocol and deployment lifecycle have passed separate security validation.

## Verify after boot

```sh
systemctl --no-pager --full status avrone.service crow-os.service crow-os-workspace.service
systemctl --no-pager --full status avroneos-ollama.service avroneos-model-pull.service
curl -fsS http://127.0.0.1:8710/api/status
curl -fsS http://127.0.0.1:8765/api/status
curl -fsS http://127.0.0.1:8787/api/status
sudo /opt/avroneos/venv/bin/crow --home /var/lib/avroneos/crow-kernel verify
```

If the first automatic model pull could not reach the network, reconnect and run:

```sh
sudo /usr/local/sbin/avroneos-pull-model qwen2.5:3b
```

## Image limitations

The image is a live USB environment, not yet a signed installer or a pre-flashed physical USB drive. This target is CPU-capable by default; NVIDIA GPU acceleration is not preconfigured. The image pins the upstream Ollama container to the multi-platform manifest digest `sha256:668c3d617fb5909328accbb74eb435e2fde5573a6b8227636c6d90fa0abf52b5` (Ollama release tag `0.40.26`); changing it requires an explicit reviewed digest update. The container image and model weights are downloaded at first boot and are not embedded in the ISO. The manifest records the source revisions used for each build. A physical BIOS/UEFI boot, Wi-Fi chipset check, suspend/resume check, persistent-write test and Ollama inference test must still be performed on the intended hardware before calling the image release-ready.
