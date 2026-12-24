# Pinned OS templates managed directly by OpenTofu so template download and
# consumption share a single source of truth.
#
# Checksum verified against Proxmox VE 9 signed appliance metadata
# (aplinfo-pve-9.dat / download.proxmox.com/images/system/).
resource "proxmox_download_file" "debian_13_lxc_template" {
  content_type       = "vztmpl"
  datastore_id       = "local"
  node_name          = "pve-dell01"
  url                = "https://download.proxmox.com/images/system/debian-13-standard_13.6-1_amd64.tar.zst"
  checksum           = "4c0c27ca6ceab5ef0b84db57825a00f26157ef1854bafe97297813e1cbe8ecb8cc9c453cab6b3b0efe1ba193a50c47ece1e41d950e411b8730b835b71e9e754b"
  checksum_algorithm = "sha512"

  # Immutable version-pinned filename: skip upstream HEAD checks during steady-state plans
  # so existing hosts keep planning cleanly even if Proxmox retires older point releases.
  overwrite           = false
  overwrite_unmanaged = false
}
