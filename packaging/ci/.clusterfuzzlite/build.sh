#!/bin/bash -eu
# ClusterFuzzLite Build Script for ThaiCode v2.1.0 Rust Fuzz Targets (DR-V21-07)

cd "$SRC/thaicode/rust/fuzz"

cargo fuzz build --release --all

TARGET_BIN_DIR="target/x86_64-unknown-linux-gnu/release"
DICT_SRC="$SRC/thaicode/rust/fuzz/dictionaries/thaicode.dict"

for target in fuzz_lexer fuzz_parser fuzz_decimal fuzz_vm; do
  cp "${TARGET_BIN_DIR}/${target}" "$OUT/${target}"
  cp "${DICT_SRC}" "$OUT/${target}.dict"
done
