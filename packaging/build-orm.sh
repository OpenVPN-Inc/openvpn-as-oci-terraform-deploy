#!/usr/bin/env bash
#
# Build a flat Resource Manager / Marketplace stack zip from the module at the
# repository root.
#
#   packaging/build-orm.sh ubuntu       ->  dist/orm-ubuntu.zip
#   packaging/build-orm.sh marketplace  ->  dist/orm-marketplace.zip
#
# Resource Manager requires the .tf files and schema.yaml to sit flat at the
# ZIP ROOT, with scripts/ beneath - never nested in a subfolder.
#
# Needs bash and Python 3. On Windows, run it in Git Bash (Git for Windows), not
# in PowerShell or cmd.

set -euo pipefail

MODE="${1:-}"
case "$MODE" in
ubuntu | marketplace) ;;
*)
    echo "usage: $0 <ubuntu|marketplace>" >&2
    exit 2
    ;;
esac

REPO="$(cd "$(dirname "$0")/.." && pwd)"
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

cd "$REPO"

# Allow-list, so nothing else from the repo root can enter the zip. `*.tf` does
# not match provider.tf.cli, tfstate, tfvars or terraform.tfvars.example.
for f in *.tf; do
    # Resource Manager injects its own provider block, so a local provider.tf
    # must not ship.
    [ "$f" = "provider.tf" ] && continue
    cp "$f" "$STAGE/"
done
cp schema.yaml "$STAGE/"
mkdir -p "$STAGE/scripts"

# Ship only the cloud-config for this mode (see local.cloud_config_file in
# locals.tf), so the Marketplace artifact never contains the installer script.
cp "scripts/cloud-config-$MODE.yaml" "$STAGE/scripts/"

if [ "$MODE" = "marketplace" ]; then
    # Flip the build-time switch. `sed -i` differs between GNU and BSD sed, so
    # a temp file is used.
    sed 's|^  default     = "ubuntu"$|  default     = "marketplace"|' \
        "$STAGE/deployment_mode.tf" >"$STAGE/deployment_mode.tf.new"
    mv "$STAGE/deployment_mode.tf.new" "$STAGE/deployment_mode.tf"

    # Fail if the sed did not match. Otherwise the zip would install from
    # packages.openvpn.net instead of using the Marketplace image.
    if ! grep -q '^  default     = "marketplace"$' "$STAGE/deployment_mode.tf"; then
        echo "FATAL: deployment_mode default was not rewritten." >&2
        echo "  Expected to find the line '  default     = \"ubuntu\"' in" >&2
        echo "  deployment_mode.tf; its formatting has probably changed." >&2
        echo "  Refusing to build a Marketplace artifact that would install from" >&2
        echo "  packages.openvpn.net instead of using the Marketplace image." >&2
        exit 1
    fi

    # Oracle forbids downloading or installing anything at deploy time, so the
    # Marketplace cloud-config must not contain any download or install command.
    if grep -Eq 'packages\.openvpn\.net|curl|wget|apt-get' "$STAGE/scripts/cloud-config-marketplace.yaml"; then
        echo "FATAL: cloud-config-marketplace.yaml contains a download or install command." >&2
        echo "  Marketplace stacks may only configure software already on the image." >&2
        exit 1
    fi
fi

mkdir -p "$REPO/dist"
OUT="$REPO/dist/orm-$MODE.zip"
rm -f "$OUT"

# Python's zipfile is used because Git Bash on Windows has no zip(1).
# Each candidate is run, not only looked up: on Windows `python3` can resolve
# to a Microsoft Store stub that fails at runtime.
PY=""
for candidate in python3 python py; do
    if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c "import zipfile" >/dev/null 2>&1; then
        PY="$candidate"
        break
    fi
done
if [ -z "$PY" ]; then
    echo "FATAL: no working Python interpreter found (tried python3, python, py)." >&2
    exit 1
fi

"$PY" - "$STAGE" "$OUT" <<'PYEOF'
import os, sys, zipfile

stage, out = sys.argv[1], sys.argv[2]
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for root, dirs, files in os.walk(stage):
        dirs.sort()
        for name in sorted(files):
            full = os.path.join(root, name)
            rel = os.path.relpath(full, stage).replace(os.sep, "/")
            z.write(full, rel)
PYEOF

echo "built $OUT"
