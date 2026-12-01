#!/bin/sh
# Called under unshare -Urnmpf on Linux x86-64.
set -eu
root=$1
archive=$2
engine=$3
mkdir -p "$root/lib/x86_64-linux-gnu" "$root/lib64" "$root/dev" "$root/proc" "$root/tmp" "$root/cache"
mount --bind /lib/x86_64-linux-gnu "$root/lib/x86_64-linux-gnu"
mount -o remount,bind,ro "$root/lib/x86_64-linux-gnu"
for external in "$root"/lib/x86_64-linux-gnu/libpython*.so* "$root"/lib/x86_64-linux-gnu/libnode.so*; do
    if test -f "$external"; then
        mount --bind /dev/null "$external"
    fi
done
# Some distributions install this loader symlink via an absolute /usr path.
cp -L /lib64/ld-linux-x86-64.so.2 "$root/lib64/ld-linux-x86-64.so.2"
mount -t proc -o nosuid,nodev,noexec,hidepid=2 proc "$root/proc"
touch "$root/dev/null" "$root/dev/urandom"
mount --bind /dev/null "$root/dev/null"
mount --bind /dev/urandom "$root/dev/urandom"
cp "$engine" "$root/bvm"
cp "$archive" "$root/app.bpack"
env -i HOME=/tmp LANG=C.UTF-8 BPACK_CACHE=/cache OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PATH=/missing "$(command -v chroot)" "$root" /bvm run /app.bpack
