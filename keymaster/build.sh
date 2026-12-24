#!/bin/bash
# Run from build/km with local, verified inputs.
set -eu
umask 077
src=$(realpath "$(dirname "$0")")
: "${ZIG:?Set ZIG to the Zig executable}"
sha256sum -c <<'HASH'
3d7761b4f5fd1f47bf6dfd0878114da923fd1d155e2b1ad9b66f18641a242624  system.img
88216471d8894a1ff3821f091301f5b4532b676e7721238b623c9440d3daae7f  ../storage/vendor.img
93332227d2f4d97c80eb6d86bc47eef54b6026c27a51d90f31e9258cd1b17264  inc.tgz
4e0edf6dc523e5659f78da3b9c900e343b8e6a6b879aff679eba268382911abc  bionic.tgz
HASH
mkdir root inc bionic
tar xzf inc.tgz -C inc
tar xzf bionic.tgz -C bionic
debugfs -R 'cat /system/apex/com.android.runtime.apex' system.img >runtime.zip
unzip -p runtime.zip apex_payload.img >com.android.runtime.img
mkdir -p root/{system/bin,system/lib64,apex/com.android.runtime/{bin,lib64/bionic},dev,proc}
ln -s /apex/com.android.runtime/bin/linker64 root/system/bin/linker64
python3 "$src/deps.py"
clang -target aarch64-linux-android30 -fPIE -nostdlibinc -isystem bionic/include -isystem bionic/kernel/uapi/asm-arm64 -isystem bionic/kernel/uapi -isystem bionic/kernel/android/uapi -c bionic/arch-common/bionic/crtbegin.c -o crt.o
clang -target aarch64-linux-android30 -c bionic/arch-common/bionic/crtend.S -o end.o
bash "$src/compile" "$src/log.cpp"
bash "$src/link"
mv root/system/bin/{body-km,logreader}
bash "$src/compile" "$src/probe.cpp"
bash "$src/link"
tar --format=ustar --owner=0 --group=0 -czf lab.tgz root
