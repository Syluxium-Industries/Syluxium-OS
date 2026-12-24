# Syluxium

**A Linux-based operating system with its own desktop, apps and tools**, built on Debian and the
Linux kernel, booted by [Limine](https://github.com/limine-bootloader/limine).

> **Syluxium 3.1.1 "Lorry".** This is the new Linux-based Syluxium.
>
> Looking for the original Syluxium with its **own kernel written from scratch**? It lives on as Syluxium 1.0.0 "SpaceTrucker", the
> [`experimental`](https://github.com/Syluxium-Industries/Syluxium-OS/tree/experimental) branch, for
> people interested in operating system development.

Syluxium runs **Linux applications out of the box**: Wine, CUPS, apt and the whole Debian
package archive. **Android apps** open as desktop windows (Waydroid), and **Windows programs** run
through Wine.

Highlights:
- **A complete desktop** in Syluxium's own *Dusk* look, built on Xfce: a see-through glass taskbar, a
  start menu with search, rounded windows with real transparency and shadows, adjustable live from
  Personalize, plus a polished login screen, a graphical boot picker and splash.
- **Wayland programs too**: Wayland programs open as ordinary windows in the Xfce desktop (Dusk frames,
  taskbar, clipboard).
- **Hardware support of the Linux kernel**: GPU drivers for AMD, Intel and NVIDIA (NVIDIA's own driver for
  GeForce GTX 750 / 900 series up to RTX 40, picked automatically; nouveau for other cards) with OpenGL
  and Vulkan, Wi-Fi and Bluetooth, laptop audio, touchpads, USB plug and play, with Debian's firmware
  packages included.
- **Android apps**: an Android system (LineageOS through Waydroid) runs in a container and comes with
  Syluxium, so it works on first use without a download (it unpacks onto the disk, about 2.4 GB). Apps
  get their own desktop windows, Start-menu entries and icons; Android Apps opens F-Droid (the free
  Android app store, included), and an `.apk` installs by double-click.
- **Security tools**: Kali Linux's tools (nmap, Metasploit, Burp Suite, Wireshark, aircrack-ng, ...)
  install from Synaptic; Kali's repository only adds what Debian doesn't have and never replaces a
  Debian package.
- **Ready to use**: a step-by-step installer (alongside Windows too, BIOS and UEFI), Synaptic Package
  Manager (every Debian package, updates, software sources), Task Manager, Device Manager, Disk Management, recovery mode, and
  [LiquidFrames](https://liquidframes.syluxium.com) (frame generation for games) preinstalled.
- **Mimir** as the web browser: [Mimir](https://mimir.syluxium.com), Syluxium Industries' open-source
  browser, opens web links and PDFs by default; Firefox is included as a second browser.
- **Hardened**: a firewall that refuses unrequested incoming connections, hardened kernel settings and
  boot options, rarely used kernel modules blocked, the printing services confined by AppArmor, and an
  audit log of administrator commands. Kernel security updates install through Synaptic and start at
  the next boot (the previous kernel stays in the boot menu).
- **Updates for Syluxium too**: Syluxium's own parts (system tools, installer, start-up scripts, the Dusk
  look) update through Syluxium Update from Syluxium's signed apt repository
  (https://os.syluxium.com/apt), like Debian's updates.
- **Runs from a USB stick**: straight from the stick, collecting boot logs from every machine it's tried on;
  on first boot the system grows to fill the stick.

## Screenshots

| | |
|---|---|
| **1. Boot picker** (UEFI): pick a system with the mouse or keyboard | **2. Login screen** |
| ![Boot picker](docs/screenshots/1-boot-picker.png) | ![Login screen](docs/screenshots/4-login.png) |
| **3. Desktop** (Dusk theme on Xfce) | **4. Start menu**: favourites, categories, search |
| ![Desktop](docs/screenshots/5-desktop.png) | ![Start menu](docs/screenshots/7-start-menu.png) |
| **5. Terminal** in Dusk colours | **6. Synaptic Package Manager**: Kali's tool groups next to every Debian package |
| ![Terminal](docs/screenshots/8-terminal.png) | ![Synaptic](docs/screenshots/9-synaptic.png) |
| **7. Software sources** in Synaptic: on and off, add a repository | |
| ![Synaptic repositories](docs/screenshots/10-synaptic-repositories.png) | |

## Made On Linux (Arch / CachyOS)

```sh
sudo pacman -S clang lld make git python mtools util-linux cpio gcc qemu-full kmod dosfstools
sudo pacman -S edk2-ovmf   # optional, for UEFI boots in QEMU
sudo pacman -S docker      # optional, builds NVIDIA's kernel modules (without it: nouveau only)
```

## Build & run

```sh
make image      # the bootable disk image build/syluxium.img
make release    # the same image compressed for download: build/syluxium.img.xz
tools/smoke-test.sh [bios|uefi] [seconds] [label]   # boot it headless in QEMU: serial log + screenshot
```

The system is assembled from official Debian trixie packages (`DEBIAN_PKGS` in the Makefile,
downloaded and SHA256-checked by `tools/debian-fetch.py`), including Debian's Linux kernel and
firmware, plus Syluxium's own desktop, apps and tools from `rootfs/`. `tools/mkinitrd.py` makes the
small initrd that finds the system partition; busybox init runs Syluxium's start-up
(`rootfs/etc/inittab`, `rootfs/usr/lib/syluxium/rc.sysinit`).

With a label, the smoke test archives the screenshot and log to `smoke/` (kept locally, not in the
repository). `DESKTOP=1` boots the desktop, `KCMD="..."` boots with other kernel options.

To boot real hardware, write the image to a USB stick
(`sudo dd if=build/syluxium.img of=/dev/sdX bs=4M`). This erases the stick. The stick holds three
partitions: the EFI partition (picker, Limine, the Linux kernel and initrd), SYLUXLOGS (one boot-log
folder per boot and computer: send `syluxium-log.txt` when reporting a problem) and SYLUXLIVE (the
system itself, ext4).

Turn Secure Boot off in the computer's firmware settings before booting the stick: Syluxium's boot
loader isn't signed.

Boot menu (the picker on UEFI machines; **Esc** lists every entry as text):
- **Syluxium**: the desktop
- **Safe mode: no GPU drivers** (`nomodeset`): for display problems (boot option `nonvidia`: nouveau
  instead of NVIDIA's driver)
- **Text console**, **Recovery** (repair disks and packages, reset settings or passwords; an
  installed system asks for an administrator's password first)
- **In memory**: the whole system loaded into RAM (for sticks whose ext4 partition is damaged)

## Layout

```
rootfs/               Syluxium's own files: desktop (Dusk theme), apps, tools, start-up, installer
boot/picker/          graphical UEFI boot picker (runs before Limine)
tools/debian-fetch.py downloads official Debian packages (+ dependencies, SHA256-checked)
tools/mkinitrd.py     Syluxium's initrd: finds the system partition (USB, SATA, NVMe, SD, VMs)
tools/nvidia-modules.sh  NVIDIA's kernel modules for Syluxium's kernel (Debian's DKMS build, in Docker)
tools/smoke-test.sh   headless QEMU boot: serial log + screenshot (tools/vfio-run.sh: with a real GPU)
userspace/            test programs and helpers (syluxium-wayland-host: Wayland programs as X windows)
userspace/windows/    Windows test programs (clang + lld-link) for Wine
kernel/               Syluxium's own kernel: the experimental version (not part of this build;
                      see the experimental branch)
```

## Status

Legend: ✅ done · 🟡 partly done · ⬜ to do

- ✅ Boots on the Linux kernel: live USB stick, installed disks (BIOS and UEFI), safe mode
- ✅ Dusk desktop on Xfce, login screen, boot picker, loading and shutdown screens
- ✅ Installer: step-by-step, alongside Windows, real progress and "Show details"
- ✅ Network (DHCP, Network Connections, Wi-Fi), sound, USB and input hot-plug
- ✅ Android apps (Waydroid): included (no download), desktop windows, F-Droid, .apk install
- ✅ Windows programs (Wine), Synaptic Package Manager, Kali's security tools, Recovery
- ✅ GPU drivers: AMD (amdgpu, video decoding), Intel, NVIDIA's own driver (550) or nouveau, chosen per card
- ⬜ Steam with Proton out of the box (NVIDIA's 32-bit libraries)
- ✅ Diagnostics (hardware and GPU reports, Device Manager) on the Linux kernel

## License

Syluxium is free software, licensed under the **GNU General Public License, version 2 only**
(GPL-2.0-only), the same licence as the Linux kernel. See [LICENSE](LICENSE).

Third-party code keeps its own licence: the Linux kernel and the Debian packages that make up the
system (each under its own licence, listed in `/usr/share/doc/*/copyright` on the system),
[Limine](https://github.com/limine-bootloader/limine) (BSD-2-Clause),
[Mimir](https://github.com/Syluxium-Industries/Mimir-Browser) (MPL-2.0; its Chromium runtime's licences
are in `/opt/mimir/CHROMIUM-CREDITS.html`), and in the experimental kernel
`kernel/` the vendored Linux drivers (`kernel/linuxkpi/`: GPL-2.0, some dual-licensed GPL/BSD or ISC)
and uACPI (MIT).
