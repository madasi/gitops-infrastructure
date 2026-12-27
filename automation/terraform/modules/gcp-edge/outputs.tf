output "instance_name" {
  description = "Name of the provisioned Compute Engine edge VM."
  value       = google_compute_instance.edge.name
}

output "zone" {
  description = "GCP zone hosting the edge VM."
  value       = google_compute_instance.edge.zone
}

output "ipv4_address" {
  description = "Static external IPv4 address bound to the edge VM."
  value       = google_compute_address.edge_ipv4.address
}

output "ipv6_address" {
  description = "External IPv6 address assigned to the edge VM (null when enable_ipv6 is false)."
  value       = var.enable_ipv6 ? cidrhost("${google_compute_instance.edge.network_interface[0].ipv6_access_config[0].external_ipv6}/128", 0) : null
}

output "vpc_network_id" {
  description = "Resource ID of the dedicated edge VPC network."
  value       = google_compute_network.edge.id
}

output "subnetwork_id" {
  description = "Resource ID of the regional dual-stack subnetwork."
  value       = google_compute_subnetwork.edge.id
}

output "dns_a_fqdns" {
  description = "FQDNs created as Gandi LiveDNS A records."
  value       = sort([for name in keys(gandi_livedns_record.edge_a) : "${name}.${var.dns_zone}"])
}

output "dns_aaaa_fqdns" {
  description = "FQDNs created as Gandi LiveDNS AAAA records."
  value       = sort([for name in keys(gandi_livedns_record.edge_aaaa) : "${name}.${var.dns_zone}"])
}
