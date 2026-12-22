#!/bin/bash
set -euo pipefail; cd "$(dirname "$0")"; mkdir -p build/mc
swiftc -Osize -wmo -swift-version 5 -module-cache-path build/mc \
  -target "$(uname -m)-apple-macos14.0" Sources/*.swift \
  -Xlinker -sectcreate -Xlinker __TEXT -Xlinker __info_plist -Xlinker Info.plist \
  -Xlinker -dead_strip -o build/wisp
strip -x build/wisp
codesign -f -s - -i local.wisp.browser build/wisp
