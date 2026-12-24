set -eu
umask 077
export PATH=/bin
test "$(busybox readlink /proc/self/ns/mnt)" != "$(busybox readlink /proc/1/ns/mnt)"
case "$PWD" in /run/km.??????) ;; *) exit 9;; esac
test "$(cat /sys/class/isee_tee/isee_tee0/dev)" = 246:0
cd root
test -c dev/isee_tee0 || mknod -m 600 dev/isee_tee0 c 246 0
busybox mount -t proc -o ro,nosuid,nodev,noexec proc proc
for n in null zero random urandom; do
  case "$n" in null) m=3;;zero) m=5;; random) m=8;;urandom) m=9;;esac
  test -c dev/$n || mknod -m 600 dev/$n c 1 "$m"
done
ulimit -c 0
export LD_LIBRARY_PATH=/system/lib64:/apex/com.android.runtime/lib64/bionic
mkdir -p dev/binderfs
busybox mount -t binder -o nosuid,noexec binder dev/binderfs

test -c dev/binderfs/hwbinder || exit 10
test -L dev/hwbinder || ln -s binderfs/hwbinder dev/hwbinder
mkdir -p dev/socket
busybox rm -f dev/socket/logdw
busybox chroot . /system/bin/logreader </dev/null &
r=$!
sleep 1
test -L dev/binder || ln -s binderfs/binder dev/binder
test -L dev/vndbinder || ln -s binderfs/vndbinder dev/vndbinder
busybox chroot . /system/bin/hwservicemanager </dev/null &
p=$!
trap 'kill "$r" "$p" 2>/dev/null || :; wait "$p" || :' EXIT
sleep 1
if ! kill -0 "$p" 2>/dev/null; then wait "$p" || echo "manager_status=$?"; exit 11; fi
echo MANAGER_ALIVE
export LD_LIBRARY_PATH=/vendor/lib64:$LD_LIBRARY_PATH
busybox chroot . /vendor/bin/hw/android.hardware.keymaster@4.0-service.beanpod </dev/null &
k=$!
trap 'kill "$r" "$k" "$p" 2>/dev/null || :; wait "$k" || :; wait "$p" || :' EXIT
for delay in 1 2 4; do
  sleep "$delay"
  kill -0 "$k" 2>/dev/null || break
  cat /proc/$k/wchan; echo
done
if kill -0 "$k" 2>/dev/null; then echo BEANPOD_ALIVE; cat /proc/$k/wchan; echo; else wait "$k" || echo "Beanpod status=$?"; fi
export LD_LIBRARY_PATH=/system/lib64:/apex/com.android.runtime/lib64/bionic
busybox timeout -k 1 3 busybox chroot . /system/bin/body-km "$1"
