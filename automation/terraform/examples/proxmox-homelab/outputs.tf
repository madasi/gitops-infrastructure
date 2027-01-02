output "download_file_ids" {
  description = "Map of download file keys to Proxmox datastore file IDs."
  value       = module.proxmox_node.download_file_ids
}

output "container_ids" {
  description = "Map of container keys to Proxmox VMIDs."
  value       = module.proxmox_node.container_ids
}

output "container_hostnames" {
  description = "Map of container keys to configured hostnames."
  value       = module.proxmox_node.container_hostnames
}
