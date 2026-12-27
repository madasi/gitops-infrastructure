output "instance_name" {
  description = "Name of the provisioned Compute Engine edge VM."
  value       = module.gcp_edge.instance_name
}

output "ipv4_address" {
  description = "Static external IPv4 address bound to the edge VM."
  value       = module.gcp_edge.ipv4_address
}

output "ipv6_address" {
  description = "External IPv6 address assigned to the edge VM."
  value       = module.gcp_edge.ipv6_address
}

output "dns_a_fqdns" {
  description = "FQDNs created as Gandi LiveDNS A records."
  value       = module.gcp_edge.dns_a_fqdns
}

output "dns_aaaa_fqdns" {
  description = "FQDNs created as Gandi LiveDNS AAAA records."
  value       = module.gcp_edge.dns_aaaa_fqdns
}
