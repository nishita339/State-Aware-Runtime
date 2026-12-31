#!/usr/bin/env bash
# Run this in the freshly extracted research snapshot.
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ -e .git || -L .git ]]; then
    echo "Existing Git repository preserved. To verify it, run python scripts/check.py."
    exit 1
fi
if [[ $# -ne 2 ]]; then
    echo "Usage: bash scripts/prepare_local.sh ORIGINAL_FOLDER STEP22_RUN_NAME"
    exit 1
fi
python scripts/check.py --local "$1" --run22 "$2"
git init -q -b main
git add -- .
git ls-files --error-unmatch README.md manuscript/main.tex .github/workflows/research.yml scripts/reproduce.py >/dev/null
echo "Local project: $PWD"
echo "Files staged: $(git ls-files | wc -l)"
echo 'No commit, remote or push. Your original project is unchanged.'
echo VERISENSE_LOCAL_REPO_READY
