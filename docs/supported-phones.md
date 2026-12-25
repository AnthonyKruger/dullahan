# Supported phones

Dullahan has been tested on **one Ulefone Armor 8 Pro RH3**. Support is
experimental. The Head installer runs on a Linux PC. No phone installer is included.

| Phone | Board | Stock firmware tested | Status |
| --- | --- | --- | --- |
| Ulefone Armor 8 Pro | Gotron-GQ3090RH3 | Android 11, V3.05 (2024-10-31) | Tested on one device |

## Does my phone match?

Check the board revision and original firmware build as well as the model
name. The test phone has 6 GB of RAM, 128 GB of UFS storage and a MediaTek
MT6771 processor. Its full stock build identifier is
`X70HEWS86C.GQU.Ulefone.HB.FHJ.TEVMVNYHY3.20241031.V3.05`.

Other Armor 8 Pro revisions, V3.01 firmware and other phones are unverified.
A matching processor or an unlocked bootloader alone does not establish
compatibility. **Do not flash the RH3 images on another device.**

## What has been tested?

The RH3 ran Debian 13 on the v0.22 boot image. The Body manager was
updated over Wi-Fi to 0.28-1. Paired SSH access, the LAN dashboard and
an Nginx workload passed checks after the update.

Full factory restoration and recovery after complete battery depletion
remain unverified. Installation erases phone data. Keep your daily phone
intact and [try the desktop demo](../README.md#try-the-desktop-demo)
without a handset.
