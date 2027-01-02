output "download_file_ids" {
  description = "Map of download file keys to Proxmox datastore file IDs."
  value       = { for k, v in proxmox_download_file.files : k => v.id }
}

output "container_ids" {
  description = "Map of container keys to Proxmox VMIDs."
  value       = { for k, v in proxmox_virtual_environment_container.containers : k => v.vm_id }
}

output "container_hostnames" {
  description = "Map of container keys to configured hostnames."
  value       = { for k, v in proxmox_virtual_environment_container.containers : k => v.initialization[0].hostname }
}
