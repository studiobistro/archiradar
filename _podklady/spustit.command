#!/bin/bash
# Archiradar - stažení nových zakázek. Spusť dvojklikem.
cd "$(dirname "$0")"
/usr/bin/env python3 archiradar.py "$@"
echo
read -n 1 -s -r -p "Hotovo. Stiskni libovolnou klávesu pro zavření okna."
