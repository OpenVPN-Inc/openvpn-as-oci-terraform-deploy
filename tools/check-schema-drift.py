#!/usr/bin/env python3
"""Check each module's schema.yaml against its Terraform variables and outputs.

Resource Manager rejects a schema that declares a variable the Terraform does not
have, and silently appends any Terraform variable the schema does not mention to an
ungrouped section at the bottom of the form. Both are caught here.

Covers the unified module at the repository root plus the two original modules,
github-oci/ and marketplace-oci/, which are still present and still working.

Also diffs the files that github-oci/ and marketplace-oci/ are meant to keep
identical, since those two are deliberately duplicated rather than sharing a
modules/ directory.

Usage:  python tools/check-schema-drift.py
Exit:   0 = clean, 1 = drift found
"""

import glob
import os
import re
import sys

try:
    import yaml
except ImportError:
    sys.exit("PyYAML is required: pip install pyyaml")

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# The unified module lives at the repo root; the two originals remain alongside.
ROOT_MODULE = "."
LEGACY_MODULES = ["github-oci", "marketplace-oci"]
MODULES = [ROOT_MODULE] + LEGACY_MODULES

# Files that must stay byte-identical between the two legacy modules.
SHARED_FILES = ["network.tf", "outputs.tf"]

# Declared in the Terraform and listed in a hidden schema group, but deliberately
# not declared under schema `variables:` - its Terraform type is map(object(...)),
# which has no faithful schema type. Matches oracle-quickstart's own template.
SCHEMA_DECLARATION_EXEMPT = {"marketplace_source_images"}

failures = []


def tf_names(module, kind):
    names = set()
    for path in glob.glob(os.path.join(REPO, module, "*.tf")):
        with open(path, encoding="utf-8") as fh:
            names |= set(re.findall(r'^%s\s+"([^"]+)"' % kind, fh.read(), re.M))
    return names


def label(module):
    return "root module" if module == ROOT_MODULE else module


def check_module(module):
    module = module  # path, relative to REPO
    name = label(module)
    mod_dir = os.path.join(REPO, module)
    schema_path = os.path.join(mod_dir, "schema.yaml")
    if not os.path.isdir(mod_dir):
        if module in LEGACY_MODULES:
            print("--- %s ---\n  skipped (directory not present)" % name)
            return
        failures.append("%s: directory missing" % name)
        return
    if not os.path.isfile(schema_path):
        failures.append("%s: schema.yaml missing" % name)
        return

    with open(schema_path, encoding="utf-8") as fh:
        schema = yaml.safe_load(fh)

    declared = set(schema.get("variables", {}))
    grouped = set()
    for group in schema.get("variableGroups", []):
        grouped |= set(group.get("variables", []))

    tf_vars = tf_names(module, "variable")
    tf_outs = tf_names(module, "output")
    schema_outs = set(schema.get("outputs", {}))

    print("--- %s ---" % name)
    print("  terraform variables: %d   schema variables: %d" % (len(tf_vars), len(declared)))

    missing_in_tf = sorted((declared | grouped) - tf_vars)
    if missing_in_tf:
        failures.append("%s: schema references variables absent from Terraform: %s"
                        % (name, ", ".join(missing_in_tf)))

    missing_in_schema = sorted(tf_vars - declared - grouped)
    if missing_in_schema:
        failures.append("%s: Terraform variables missing from schema (will render ungrouped): %s"
                        % (name, ", ".join(missing_in_schema)))

    undeclared = sorted(grouped - declared - SCHEMA_DECLARATION_EXEMPT)
    if undeclared:
        failures.append("%s: grouped but not declared under `variables:`: %s"
                        % (name, ", ".join(undeclared)))

    if schema_outs - tf_outs:
        failures.append("%s: schema outputs absent from Terraform: %s"
                        % (name, ", ".join(sorted(schema_outs - tf_outs))))
    if tf_outs - schema_outs:
        failures.append("%s: Terraform outputs missing from schema: %s"
                        % (name, ", ".join(sorted(tf_outs - schema_outs))))

    button = schema.get("primaryOutputButton")
    if button:
        btype = schema.get("outputs", {}).get(button, {}).get("type")
        if btype != "link":
            failures.append("%s: primaryOutputButton '%s' has type '%s'; must be 'link'"
                            % (name, button, btype))


def check_shared_files():
    print("--- shared files ---")
    for name in SHARED_FILES:
        paths = [os.path.join(REPO, m, name) for m in LEGACY_MODULES]
        if not all(os.path.isfile(p) for p in paths):
            print("  %-14s skipped (not present in both legacy modules)" % name)
            continue
        bodies = []
        for p in paths:
            with open(p, encoding="utf-8") as fh:
                bodies.append(fh.read().replace("\r\n", "\n"))
        if bodies[0] == bodies[1]:
            print("  %-14s identical" % name)
        else:
            failures.append("shared file diverged between legacy modules: %s "
                            "(intentional? update SHARED_FILES in this script)" % name)


def tf_variable_default(module, name):
    """Literal string default of a variable block, or None if absent."""
    for path in glob.glob(os.path.join(REPO, module, "*.tf")):
        with open(path, encoding="utf-8") as fh:
            body = fh.read()
        block = re.search(r'variable\s+"%s"\s*\{(.*?)^\}' % re.escape(name),
                          body, re.S | re.M)
        if block:
            found = re.search(r'^\s*default\s*=\s*"([^"]*)"', block.group(1), re.M)
            return found.group(1) if found else None
    return None


def marketplace_manifest_ocid(module):
    """The image OCID literal inside marketplace_source_images, or None."""
    path = os.path.join(REPO, module, "oci_images.tf")
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as fh:
        found = re.search(r'^\s*ocid\s*=\s*"([^"]+)"', fh.read(), re.M)
    return found.group(1) if found else None


def check_version_pins():
    """Cross-check the values that a release bump has to change in lockstep.

    Terraform cannot do this itself: a variable default must be a literal and
    cannot reference another variable, so the Marketplace image OCID is written
    once in variables.tf and again in oci_images.tf, and the Access Server
    version is written once in variables.tf and again in schema.yaml. Nothing
    fails at plan or apply time if these drift - marketplace_source_images is
    read by Oracle's tooling rather than by any resource - so a mismatch would
    surface only during Marketplace validation.
    """
    print("--- root module version pins ---")

    var_ocid = tf_variable_default(ROOT_MODULE, "mp_listing_resource_id")
    manifest_ocid = marketplace_manifest_ocid(ROOT_MODULE)
    if not var_ocid or not manifest_ocid:
        failures.append("root module: could not read the image OCID from both "
                        "variables.tf (mp_listing_resource_id) and oci_images.tf "
                        "(marketplace_source_images); the pin check cannot run")
    elif var_ocid == manifest_ocid:
        print("  image OCID       matches between variables.tf and oci_images.tf")
    else:
        failures.append("root module: image OCID mismatch - mp_listing_resource_id is "
                        "%s but marketplace_source_images.ocid is %s. Both name the "
                        "image for one published version and must be updated together."
                        % (var_ocid, manifest_ocid))

    as_version = tf_variable_default(ROOT_MODULE, "as_version")
    schema_path = os.path.join(REPO, ROOT_MODULE, "schema.yaml")
    schema_version = None
    if os.path.isfile(schema_path):
        with open(schema_path, encoding="utf-8") as fh:
            schema_version = yaml.safe_load(fh).get("version")
    if not as_version or schema_version is None:
        failures.append("root module: could not read both var.as_version and "
                        "schema.yaml `version:`; the pin check cannot run")
    elif str(schema_version) == as_version:
        print("  as_version       matches schema.yaml version: (%s)" % as_version)
    else:
        failures.append("root module: version mismatch - var.as_version is %r but "
                        "schema.yaml `version:` is %r. schema.yaml is plain YAML and "
                        "cannot reference the variable, so bump it by hand."
                        % (as_version, str(schema_version)))


def check_root_cloud_configs():
    """Check the root module's two cloud-init scripts against each other.

    local.cloud_config_file picks one per deployment_mode. They share the
    Access Server configuration that follows the SACLI= line, and nothing at
    plan time notices if only one of them is edited. The Marketplace one must
    also stay free of download/install commands (Oracle rule).
    """
    print("--- root module cloud-config scripts ---")
    texts = {}
    for mode in ("ubuntu", "marketplace"):
        path = os.path.join(REPO, ROOT_MODULE, "scripts", "cloud-config-%s.yaml" % mode)
        if not os.path.isfile(path):
            failures.append("root module: scripts/cloud-config-%s.yaml is missing" % mode)
            return
        with open(path, encoding="utf-8", newline="") as fh:
            texts[mode] = fh.read().replace("\r\n", "\n")

    def tail(text):
        # Compare code only: comment and blank lines may differ between the files.
        if "    SACLI=" not in text:
            return None
        lines = text[text.index("    SACLI="):].splitlines()
        return [l for l in lines if l.strip() and not l.strip().startswith("#")]

    if tail(texts["ubuntu"]) is None or tail(texts["marketplace"]) is None:
        failures.append("root module: could not find the SACLI= line in both cloud-config files")
    elif tail(texts["ubuntu"]) == tail(texts["marketplace"]):
        print("  sacli section    identical in both scripts")
    else:
        failures.append("root module: the sacli section (from SACLI= onward) differs "
                        "between cloud-config-ubuntu.yaml and cloud-config-marketplace.yaml")

    # Only the template variables the two files interpolate; $${...} is escaped shell.
    var_re = re.compile(r'(?<!\$)\$\{([a-z_]+)\}')
    ubuntu_vars = set(var_re.findall(texts["ubuntu"]))
    market_vars = set(var_re.findall(texts["marketplace"]))
    if not market_vars <= ubuntu_vars:
        failures.append("root module: marketplace cloud-config uses template variables "
                        "the ubuntu one does not: %s" % sorted(market_vars - ubuntu_vars))
    else:
        print("  template vars    ok (ubuntu: %s)" % sorted(ubuntu_vars))

    if re.search(r'packages\.openvpn\.net|curl|wget|apt-get', texts["marketplace"]):
        failures.append("root module: cloud-config-marketplace.yaml contains a "
                        "download or install command")
    else:
        print("  marketplace      no download or install commands")


for module in MODULES:
    check_module(module)
check_shared_files()
check_version_pins()
check_root_cloud_configs()

print()
if failures:
    print("DRIFT FOUND:")
    for f in failures:
        print("  - %s" % f)
    sys.exit(1)

print("No drift.")
sys.exit(0)
