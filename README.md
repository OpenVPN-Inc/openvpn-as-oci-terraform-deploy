
# OpenVPN Access Server Deployment on Oracle Cloud Infrastructure Using Terraform

This Terraform project automates the deployment of an **OpenVPN Access Server** on Oracle Cloud Infrastructure (OCI). The OpenVPN Access Server is installed on a generic Linux instance (Ubuntu 26.04 Minimal) using a custom script sent as OCI **user data** and executed via **cloud-init** during the provisioning process. You can also deploy the OpenVPN Access Server image from the OCI Marketplace. See "Deployment Modes". The module also works as an OCI Resource Manager stack.

## Prerequisites

- An OCI tenancy with permissions to manage compartments, virtual cloud networks, and compute instances.
- **Terraform** 1.5 or later. OCI Resource Manager runs Terraform 1.5.x, so do not use language features that are newer than 1.5.
- An SSH key. You can use your own public key, or let Terraform generate one.
- The tenancy OCID, the region, and the compartment OCID, set in `tenancy_ocid`, `region`, and `compartment_ocid`.

## Authentication

The `oci` provider supports several ways to sign in to OCI. This project does not set any credentials in the code. The provider block only sets the region. Choose the method with the standard provider settings.

| Method | When to use | Settings |
|--------|-------------|----------|
| API key from the OCI config file | Local work (default) | Run `oci setup config`. The provider reads `~/.oci/config`. |
| Environment variables | CI/CD, or when you do not want a config file | `TF_VAR_tenancy_ocid`, `TF_VAR_user_ocid`, `TF_VAR_fingerprint`, `TF_VAR_private_key_path` |
| Instance principal | Terraform runs on an OCI instance that has a dynamic group and a policy | `TF_VAR_auth=InstancePrincipal` |
| Security token | Short-lived local session | Run `oci session authenticate`. Set `TF_VAR_auth=SecurityToken` and `TF_VAR_config_file_profile=<profile>`. |
| Resource Manager | You deploy the zip as a stack | Nothing to set. Resource Manager adds the credentials, `tenancy_ocid`, `region`, and `compartment_ocid`. |

Example with environment variables:

```bash
export TF_VAR_tenancy_ocid="<tenancy-ocid>"
export TF_VAR_user_ocid="<user-ocid>"
export TF_VAR_fingerprint="<api-key-fingerprint>"
export TF_VAR_private_key_path="<path-to-private-key.pem>"
terraform plan
```

Notes:

- Resource Manager injects its own provider settings, so no `provider.tf` is committed. For local use, copy `provider.tf.cli` to `provider.tf`. The copy is gitignored and is never added to a zip.
- Use environment variables or the OCI config file for secrets. Never put them in `.tf` or `terraform.tfvars` files, and never commit them to git.
- Prefer instance principal or a security token to a long-lived API key. They use short-lived tokens, so there is no key to store.
- The identity needs enough rights to manage the resources in the compartment.

## Quick Start

```bash
cp provider.tf.cli provider.tf        # local use only
cp terraform.tfvars.example terraform.tfvars   # then set tenancy_ocid, region, compartment_ocid
terraform init
terraform plan
terraform apply
terraform output -raw admin_password  # show the admin password
```

A small `terraform.tfvars` example. Use your own values:

```hcl
tenancy_ocid     = "<tenancy-ocid>"
region           = "<region>"          # for example us-ashburn-1
compartment_ocid = "<compartment-ocid>"
create_vcn       = false
existing_vcn_id    = "<vcn-ocid>"
existing_subnet_id = "<subnet-ocid>"
```

To remove all resources, run `terraform destroy`.

## Input Variables

The key variables include:

- `tenancy_ocid`: OCID of the tenancy. Resource Manager sets it (required, no default).
- `region`: The region where resources will be deployed. Resource Manager sets it (required, no default).
- `compartment_ocid`: OCID of the compartment for all resources. Resource Manager sets it (required, no default).
- `deployment_mode`: `ubuntu` or `marketplace`. See "Deployment Modes" (`ubuntu`).
- `availability_domain`: Name of the availability domain. If empty, the first one in the region is used (`""`).
- `prefix`: Base name for all resources. 1 to 32 characters. It starts with a letter and uses letters, digits, and hyphens (`openvpn-as`).
- `shape`: Compute shape (`VM.Standard.E5.Flex`).
- `flex_ocpus`: Number of OCPUs. Only for flexible shapes (`2`).
- `flex_memory_in_gbs`: Memory in GB. Only for flexible shapes (`16`).
- `boot_volume_size_in_gbs`: Size of the boot volume in GB (`50`).
- `ssh_authorized_key`: The content of your own SSH public key. If empty, Terraform generates a key pair (`""`).
- `create_vcn`: Create a new VCN, internet gateway, route table, and public subnet, or use an existing one (`true`).
- `existing_vcn_id`: OCID of your existing VCN. Only used if `create_vcn` is `false` (`""`).
- `existing_subnet_id`: OCID of your existing public subnet. Only used if `create_vcn` is `false` (`""`).
- `vcn_cidr`: IPv4 CIDR block of the new VCN (`10.0.0.0/16`).
- `subnet_cidr`: IPv4 CIDR block of the new public subnet. It must be inside the VCN CIDR block (`10.0.0.0/24`).
- `use_static_public_ip`: Create a reserved public IP (`true`).
- `enable_tcp_943`, `enable_tcp_443`, `enable_udp_1194`, `enable_tcp_22`: Allow the port in the network security group (`true`).
- `tcp_943_source_cidr`, `tcp_443_source_cidr`, `udp_1194_source_cidr`, `tcp_22_source_cidr`: CIDR block allowed to reach the port (`0.0.0.0/0`).
- `admin_password`: The OpenVPN Access Server admin password. If empty, a random password is generated (`""`).
- `activation_key`: The OpenVPN Access Server activation key. If empty, the built-in default license is used (`""`).
- `enable_letsencrypt`: Automatically request a Let's Encrypt TLS certificate for the public IP address on boot (no domain name needed). Needs TCP 443 to be open (`true`).
- `as_version`: OpenVPN Access Server version. In `ubuntu` mode it is the version to install. In `marketplace` mode it must match the version of the pinned image in `oci_images.tf`.

## Deployment Modes

Set `deployment_mode` to choose the image:

- **ubuntu** (default): Ubuntu 26.04 Minimal from Canonical, found with an image lookup. The user data script installs Access Server (`as_version`) from `packages.openvpn.net`. Set `activation_key`. You can change the key later in the Admin Web UI.
- **marketplace**: The Access Server image from the OCI Marketplace, pinned by OCID. Access Server is already installed, so the user data script only runs `ovpn-init` and configures it. It downloads nothing. Terraform also accepts the Marketplace terms for you.

Everything else is the same in both modes: networking, security rules, public IP, admin credentials, Let's Encrypt, and outputs.

## Building the Stack Zips

`packaging/build-orm.sh` creates the zip that Resource Manager needs. The `.tf` files and `schema.yaml` are at the zip root, and the script is in `scripts/`.

```bash
bash packaging/build-orm.sh ubuntu        # creates dist/orm-ubuntu.zip
bash packaging/build-orm.sh marketplace   # creates dist/orm-marketplace.zip
```

## SSH Key

- **Generate:** if `ssh_authorized_key` is empty, Terraform creates an RSA key pair. The private key is a sensitive output and is stored in the Terraform state. Save it with `terraform output -raw ssh_private_key > key.pem`.
- **Your own key:** set `ssh_authorized_key` to the content of your public key, for example `~/.ssh/id_rsa.pub`.

## Network Access

| Port | Protocol | Purpose | Source |
|------|----------|---------|--------|
| 22 | TCP | SSH | `tcp_22_source_cidr` (default: any) |
| 943 | TCP | Admin and Client Web UI | `tcp_943_source_cidr` (default: any) |
| 443 | TCP | HTTPS and OpenVPN over TCP | `tcp_443_source_cidr` (default: any) |
| 1194 | UDP | OpenVPN tunnel | `udp_1194_source_cidr` (default: any) |

We recommend you set `tcp_22_source_cidr` to your own IP address. Set `tcp_943_source_cidr` to trusted IP addresses if your users do not need the Web UI from the internet. If you restrict `tcp_443_source_cidr`, Let's Encrypt validation may fail.

## Project Structure

```bash
├── README.md                   # Project documentation
├── compute.tf                  # Instance, SSH key, admin password, and public IP
├── data_sources.tf             # Availability domain, image, and existing network lookups
├── deployment_mode.tf          # The deployment_mode variable (build-time switch)
├── image_subscription.tf       # Accepts the Marketplace terms (marketplace mode only)
├── locals.tf                   # Derived values
├── network.tf                  # VCN, subnet, and network security group
├── oci_images.tf               # Image list for the Marketplace listing
├── outputs.tf                  # Admin credentials, Admin UI and Client UI URLs, public IP
├── provider.tf.cli             # Provider block for local use
├── schema.yaml                 # Resource Manager form definition
├── terraform.tfvars.example    # Example input values for local use (not in the zip)
├── variables.tf                # Input variables
├── versions.tf                 # Terraform and provider versions
├── packaging/                  # Script that builds the Resource Manager zips
├── scripts/                    # Cloud-init scripts, one for each deployment mode
└── tools/                      # Schema drift check
```

## Contact support

You can contact the support team for OpenVPN Access Server here:

https://support.openvpn.com/hc/en-us/categories/360006075631-Access-Server
