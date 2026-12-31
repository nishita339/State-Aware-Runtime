#!/usr/bin/env bash
sed -n 's/^PRETTY_NAME=//p' /etc/os-release
uname -m
if grep -qi microsoft /proc/sys/kernel/osrelease; then echo "WSL detected"; fi
python3 --version
python3 -c 'import sqlite3, venv, ensurepip; print("SQLite", sqlite3.sqlite_version, "| venv OK")'
git --version
free -h | awk '/^Mem:/ {print "RAM:", $2}'
df -h "$HOME" | awk 'END {print "Disk free:", $4}'
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader 2>/dev/null || echo "NVIDIA not visible. CPU path available."
