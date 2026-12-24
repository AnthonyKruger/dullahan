# Verify a stock backup on the Head

These checks apply to the [tested RH3 hardware and firmware](supported-phones.md).
They read an existing extracted firmware backup. They do not capture the
phone, verify ownership of the original files, restore Android or back up
personal data.

1. Preserve the original backup and the checksums from capture on private
   storage. Check them independently before registration. If the source is
   uncertain, stop. First use cannot detect a previously substituted image.
2. Select the paired Body in the Head. Open **Updates & backup → Stock
   images**, choose the extracted directory, and select **Register original**.
   Confirm the displayed profile and source. The phone can be offline.
3. Use **Verify files** to check that backup or a copy. A missing record,
   changed image or different pairing stops verification. Registration never
   overwrites an existing record.

The Head checks 34 firmware images against the V3.05 references. It checks
the size of each UFS boot area and the size, CRCs, consistency and partition
layout of the two GPT copies. The four files under `boot-regions/` are
`gpt-primary.img`, `gpt-secondary.img`, `ufs-boot-lu0.img` and
`ufs-boot-lu1.img`. Their hashes come from your original backup.

The Head writes `stock-rh3-v1.json` with owner-only permissions under the
paired server profile. It binds all 38 hashes to the profile ID and pinned
Body identity. Keep the record private and back it up separately from the
images. A lost profile or a new pairing requires a trusted original and
new registration. A compromised Head can change its own records.

## Command line

Use the paired server profile directory on the Head. Replace PROFILE_ID
with the full ID from `host/dullahan server profiles`.

```sh
host/workload-backup --profile ~/.config/dullahan/servers/PROFILE_ID stock-register --trust-original /path/to/stock
host/workload-backup --profile ~/.config/dullahan/servers/PROFILE_ID stock-check /path/to/stock
```

Use your configured XDG configuration directory if it differs. The
`--trust-original` option confirms your own check of the initial backup.
Keep any unrelated files private. Verification covers only the named images.
