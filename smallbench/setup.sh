#!/bin/bash
# Fetch the pinned compiler and emulator into $SMALLBENCH_CACHE (default ~/.cache/smallbench).
# Every download is checked against a pinned checksum. Nothing is installed system-wide.
#
# The .deb files are Ubuntu's own packages of Arm's release; the checksums below were compared
# with Ubuntu's signed package indexes (stonking for gcc/binutils, resolute for newlib).
set -euo pipefail
CACHE=${SMALLBENCH_CACHE:-$HOME/.cache/smallbench}
UBUNTU=http://archive.ubuntu.com/ubuntu/pool/universe
RENODE_VERSION=1.17.1
mkdir -p "$CACHE/dl"

fetch() { # url sumtool checksum
    local f="$CACHE/dl/${1##*/}"
    [ -f "$f" ] || { curl -sSfL -o "$f.part" "$1" && mv "$f.part" "$f"; }
    echo "$3  $f" | "$2" --check --quiet - || { echo "checksum mismatch: $f" >&2; exit 1; }
}

# Unpack a gcc + binutils + newlib set into one relocatable prefix.
toolchain() { # prefix deb...
    local prefix="$CACHE/$1"; shift
    [ -x "$prefix/bin/arm-none-eabi-gcc" ] && return
    rm -rf "$prefix.tmp"; mkdir -p "$prefix.tmp"
    for d in "$@"; do dpkg-deb -x "$CACHE/dl/$d" "$prefix.tmp"; done
    cp -a "$prefix.tmp"/usr/include/newlib/* "$prefix.tmp"/usr/arm-none-eabi/include/ 2>/dev/null ||
        { mkdir -p "$prefix.tmp"/usr/arm-none-eabi/include; cp -a "$prefix.tmp"/usr/include/newlib/* "$prefix.tmp"/usr/arm-none-eabi/include/; }
    mkdir -p "$prefix.tmp"/usr/arm-none-eabi/lib
    cp -a "$prefix.tmp"/usr/lib/arm-none-eabi/newlib/* "$prefix.tmp"/usr/arm-none-eabi/lib/
    # Ubuntu's 15.3 gcc adds an extra "space" variant (picked by -Os) to every multilib, which
    # Arm's own release does not have. Ubuntu's newlib has no such variant, so an -Os link would
    # silently fall back to the default ARM-mode libc, which a Cortex-M cannot run. Point every
    # "space" variant at its normal sibling, for libgcc as well as newlib, as in Arm's release.
    python3 - "$prefix.tmp/usr" <<'PY'
import pathlib, shutil, sys
usr = pathlib.Path(sys.argv[1])
(gcclib,) = usr.glob("lib/gcc/arm-none-eabi/*")
newlib = usr / "arm-none-eabi/lib"
for d in list(gcclib.rglob("space")):
    if d.is_dir() and not d.is_symlink():
        shutil.rmtree(d)
        d.symlink_to(".")
        n = newlib / d.relative_to(gcclib)
        if n.parent.is_dir() and not n.exists():
            n.symlink_to(".")
PY
    mv "$prefix.tmp/usr" "$prefix"; rm -rf "$prefix.tmp"
}

case "${1:-all}" in all|gcc15.3)
    fetch $UBUNTU/g/gcc-arm-none-eabi/gcc-arm-none-eabi_15.3.rel1-1_amd64.deb sha512sum \
        365628ae62301fd5a8ab6de1d7a7b09853e642c6e58975877d20212785e6eea579210ec2482c5fc745ec14ec4a75881788caf66c8aab59a90d46211506aa5412
    fetch $UBUNTU/b/binutils-embedded/binutils-arm-none-eabi_2.47-6ubuntu1+33_amd64.deb sha512sum \
        35923885604f06b61c4beaa5045c368b50876abc284ba58f855a8db4a8a166f6ea10da09c0e3525776b5bd6fd213d5ce62bba4689443d4879f5aee82c5f8880f
    fetch $UBUNTU/n/newlib/libnewlib-arm-none-eabi_4.6.0.20260123-1_all.deb sha256sum \
        8a58c66a59d5e57515cc3ca093f67599c682cb880992d87acb87145c47e33d8b
    fetch $UBUNTU/n/newlib/libnewlib-dev_4.6.0.20260123-1_all.deb sha256sum \
        5c90e34938803a087deba5f79417076a71193e4d60c451a26211abbf24190ab9
    toolchain gcc15.3 gcc-arm-none-eabi_15.3.rel1-1_amd64.deb binutils-arm-none-eabi_2.47-6ubuntu1+33_amd64.deb \
        libnewlib-arm-none-eabi_4.6.0.20260123-1_all.deb libnewlib-dev_4.6.0.20260123-1_all.deb
esac

case "${1:-all}" in all|renode)
    fetch https://builds.renode.io/renode-$RENODE_VERSION.linux-portable.tar.gz sha256sum \
        ac94177678f0ad8f76f0a95bb1b8ad666b448d9a71545b1a06c80b3a847f8d9c
    if [ ! -x "$CACHE/renode/renode" ]; then
        rm -rf "$CACHE/renode.tmp"; mkdir -p "$CACHE/renode.tmp"
        tar xzf "$CACHE/dl/renode-$RENODE_VERSION.linux-portable.tar.gz" -C "$CACHE/renode.tmp" --strip-components=1
        mv "$CACHE/renode.tmp" "$CACHE/renode"
    fi
esac

[ -x "$CACHE/gcc15.3/bin/arm-none-eabi-gcc" ] && "$CACHE/gcc15.3/bin/arm-none-eabi-gcc" --version | head -1
[ -x "$CACHE/renode/renode" ] && "$CACHE/renode/renode" --version | head -2
exit 0
