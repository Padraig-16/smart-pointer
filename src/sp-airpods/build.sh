#!/bin/sh
set -e
cd "$(dirname "$0")"
mkdir -p airmotion.app/Contents/MacOS
cp Info.plist airmotion.app/Contents/
swiftc -O airmotion.swift -o airmotion.app/Contents/MacOS/airmotion
codesign --force --sign - airmotion.app
