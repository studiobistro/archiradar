#!/bin/bash
# Archiradar - otevře aplikaci v prohlížeči (tlačítko "Obnovit data" pak funguje).
# Okno Terminálu nech otevřené; jeho zavřením se aplikace vypne.
cd "$(dirname "$0")"
/usr/bin/env python3 archiradar.py --server
