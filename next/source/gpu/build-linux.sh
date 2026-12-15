#!/bin/sh
set -eu
cd "$(dirname "$0")"
"${CXX:-c++}" -std=c++17 -O3 -Wall -Wextra -Wpedantic -DNDEBUG deepgpu.cpp -ldl -o deepgpu
