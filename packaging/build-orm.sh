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

# Allow-list, not exclude-list: the staged copy gets exactly the module's own
# files, so nothing else at the repo root (github-oci/, marketplace-oci/,
# tools/, packaging/, dist/, README.md, LICENSE, tfstate, tfvars) can ever leak
# into an artifact by being forgotten in an exclude list. Note that *.tf also
# naturally excludes provider.tf.cli, terraform.tfstate and terraform.tfvars,
# none of which match the glob.
for f in *.tf; do
    # provider.tf exists only if someone copied provider.tf.cli for local CLI
    # use. Resource Manager injects its own provider configuration and
    # credentials into a stack; shipping a provider block would conflict.
    [ "$f" = "provider.tf" ] && continue
    cp "$f" "$STAGE/"
done
cp schema.yaml "$STAGE/"
mkdir -p "$STAGE/scripts"

# Ship only the cloud-config for this mode (see local.cloud_config_file in
# locals.tf), so the Marketplace artifact never contains the installer script.
cp "scripts/cloud-config-$MODE.yaml" "$STAGE/scripts/"

if [ "$MODE" = "marketplace" ]; then
    # Flip the build-time switch. A temp-file redirect rather than `sed -i`,
    # whose in-place syntax differs between GNU and BSD sed.
    sed 's|^  default     = "ubuntu"$|  default     = "marketplace"|' \
        "$STAGE/deployment_mode.tf" >"$STAGE/deployment_mode.tf.new"
    mv "$STAGE/deployment_mode.tf.new" "$STAGE/deployment_mode.tf"

    # Assert the rewrite actually landed. Without this check a formatting
    # change to deployment_mode.tf would make the sed above a silent no-op and
    # ship a Marketplace artifact that installs Access Server from
    # packages.openvpn.net instead of launching the Marketplace image - a
    # violation that is hard to spot after the fact.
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

# Built with Python's zipfile rather than zip(1): this repo is developed on
# Windows, where Git Bash ships no zip binary, while CI runs on Linux. Python
# is already required by tools/check-schema-drift.py.
# Probe candidates by actually running one: on Windows, `command -v python3`
# happily resolves the Microsoft Store App Execution Alias stub, which then
# fails at runtime.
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
