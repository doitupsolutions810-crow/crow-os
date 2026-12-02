"""Static checks for the Fedora bootc image contract; no Podman needed."""
from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class BootImageContractTests(unittest.TestCase):
    def read(self, relative: str) -> str:
        return (ROOT / relative).read_text(encoding="utf-8")

    def test_image_contains_the_generic_iso_toolchain(self):
        container = self.read("image/Containerfile")
        for package_or_tool in (
            "python3", "podman", "cryptsetup", "shim-x64",
            "grub2-efi-x64", "grub2-efi-x64-cdboot", "grub2-tools",
            "grub2-pc-modules", "dracut-live", "isomd5sum",
            "xorriso", "squashfs-tools",
        ):
            self.assertIn(package_or_tool, container)
        for executable in (
            "python", "grub2-mkimage", "mksquashfs",
            "xorrisofs", "implantisomd5",
        ):
            self.assertIn(f"command -v {executable}", container)
        for efi_binary in ("shimx64.efi", "mmx64.efi", "gcdx64.efi"):
            self.assertIn(efi_binary, container)
        self.assertIn("--no-hostonly", container)
        self.assertIn("dmsquash-live", container)
        slash = chr(92)
        self.assertIn("printf '%s" + slash + "n' " + slash, container)
        self.assertNotIn("printf '%s" + slash + slash + "n'", container)

    def test_crow_service_is_non_root_and_loopback_only(self):
        service = self.read("image/systemd/crow-os.service")
        self.assertIn("User=crow", service)
        self.assertIn("Group=crow", service)
        self.assertIn("NoNewPrivileges=yes", service)
        self.assertIn("ProtectSystem=strict", service)
        self.assertIn("ProtectHome=yes", service)
        self.assertIn("ReadWritePaths=/var/lib/crow-os", service)
        server = self.read("src/crow_os/server.py")
        self.assertIn('ThreadingHTTPServer(("127.0.0.1", port)', server)

    def test_first_boot_identity_is_private_and_revalidated(self):
        unit = self.read("image/systemd/crow-os-identity.service")
        provisioner = self.read("image/scripts/provision-identity")
        self.assertIn("Before=crow-os.service", unit)
        self.assertNotIn("ConditionPathExists", unit)
        for required in (
            "refusing unsafe Crow OS identity directory",
            "refusing unsafe Crow OS identity file",
            "refusing hard-linked Crow OS identity file",
            "stat -c %h",
            "openssl rand -hex 32",
            "chown root:root",
            "chmod 0600",
            "mv -fT",
        ):
            self.assertIn(required, provisioner)

    def test_build_records_provenance_and_qemu_gates_artifact(self):
        build = self.read("image/build-iso.sh")
        workflow = self.read(".github/workflows/image-build.yml")
        self.assertIn("generic-iso", build)
        self.assertIn("--with-manifest --with-sbom --with-buildlog", build)
        self.assertIn("BUILD-METADATA.json", build)
        self.assertIn("sha256sum", build)
        self.assertIn("digest.update(chunk)", build)
        self.assertIn("qemu-system-x86_64", workflow)
        self.assertIn("Crow OS Home Screen:", workflow)
        self.assertIn("build/crow-os-iso/**", workflow)


if __name__ == "__main__":
    unittest.main()
