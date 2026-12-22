#!/bin/sh
# Run from the project folder so relative paths work.
cd "$(dirname "$0")" || exit 1
python3 app.py
