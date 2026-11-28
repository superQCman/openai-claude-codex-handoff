#!/bin/sh
set -eu
resources=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
exec "$resources/python/bin/python3" -I -B "$resources/start.py" "$@"
