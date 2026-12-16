#!/bin/sh
# deploy/bin/watchdog-<arch> を作り直す（CI は同じ手順で作って、コミットされたものと 1 バイトも違わないか確かめる）。
# 名前の <arch> は systemd の %a（x86-64 / arm64）: sites-watchdog.service がそのマシンの版を選ぶ。
set -eu
cd "$(dirname "$0")"
for pair in amd64:x86-64 arm64:arm64; do
  CGO_ENABLED=0 GOOS=linux GOARCH="${pair%%:*}" go build -trimpath -buildvcs=false -ldflags="-s -w -buildid=" \
    -o "../bin/watchdog-${pair#*:}" .
done
ls -l ../bin/
