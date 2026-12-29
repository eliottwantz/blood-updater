#!/usr/bin/env bash
# Builds updater/lib/libblood_updater_checker.a, which is kept in the repository so that apps don't need Rust.
# `--check` builds it again and says whether the one in the repository is the same, byte for byte.
set -euo pipefail
cd "$(dirname "$0")"
OUT=../updater/lib/libblood_updater_checker.a
CHECK=false
case "${1:-}" in
  "") ;;
  --check) CHECK=true ;;
  *) echo "usage: checker/build.sh [--check]" >&2; exit 2 ;;
esac

TMP=$(mktemp -d)
trap 'rm -r "$TMP"' EXIT
export MACOSX_DEPLOYMENT_TARGET=15.0 ZERO_AR_DATE=1
# Paths of this Mac would end up in the library.
export RUSTFLAGS="--remap-path-prefix=$PWD=/checker --remap-path-prefix=${CARGO_HOME:-$HOME/.cargo}=/cargo"
# Its own folder, so that nothing built before with other settings is used.
cargo build --release --locked --quiet --target aarch64-apple-darwin --target-dir "$TMP/target"

# Rust's own library is compiled to unwind, which this never does: it aborts.
echo 'void abort(void); void rust_eh_personality(void) { abort(); }' > "$TMP/personality.c"
xcrun clang -arch arm64 -Os -c "$TMP/personality.c" -o "$TMP/personality.o"

# One object with one visible name, so that it can't clash with other Rust code in an app.
xcrun ld -r -arch arm64 -platform_version macos 15.0 15.0 -exported_symbol _blood_updater_open -u _blood_updater_open \
  -o "$TMP/checker.o" "$TMP/personality.o" "$TMP/target/aarch64-apple-darwin/release/libblood_updater_checker.a"
strip -x "$TMP/checker.o"
libtool -static -D -o "$TMP/checker.a" "$TMP/checker.o" 2>/dev/null || xcrun ar -rcs "$TMP/checker.a" "$TMP/checker.o"
[[ $(nm -gUj "$TMP/checker.o") == _blood_updater_open ]] || { echo "build: it shows other names too" >&2; exit 1; }

if $CHECK; then
  cmp "$TMP/checker.a" "$OUT" && echo "Same as $OUT"
else
  mkdir -p "$(dirname "$OUT")"
  cp "$TMP/checker.a" "$OUT"
  echo "Built $OUT ($(stat -f %z "$OUT") bytes)"
fi
