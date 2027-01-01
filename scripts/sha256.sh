#!/bin/bash
# 为发布资产生成 SHA256SUMS.txt
set -e
DIR="${1:-$HOME/Desktop/NiChou-Clients}"
cd "$DIR"
shasum -a 256 NiChou-* > SHA256SUMS.txt 2>/dev/null || true
# 排除旧的校验文件自身
grep -v "SHA256SUMS.txt" SHA256SUMS.txt > SHA256SUMS.tmp && mv SHA256SUMS.tmp SHA256SUMS.txt
cat SHA256SUMS.txt
