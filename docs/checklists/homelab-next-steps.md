# Homelab Engineering & Infrastructure Roadmap Checklist

*Last updated: 2026-12-22*

## 1. Ansible Role Refactor & Least-Privilege Proxmox Access
- [x] Design and implement the `TerraformProvisioner` least-privilege Proxmox role (`--privsep 1`) in `automation/ansible/` (`proxmox_tofu_user`).
- [x] Add `proxmox_tofu_user_rotate_token=true` opt-in token minting writing Proxmox API credentials to `automation/ansible/inventory/group_vars/all/generated.sops.yaml`.
- [x] Update `automation/terraform/proxmox/providers.tf` to read the rotated Proxmox token from `generated.sops.yaml` and run `tofu plan` to verify.
- [x] Replace flat `install-tailscale.yaml` with the `tailscale` role (`playbooks/deploy-tailscale.yaml`) using signed native OS repos, `--ssh`, day-2 `tailscale set`, and `no_log: true` for `tailscale_authkey` (verify matching `ssh` ACL rules for `tag:server` in tailnet policy when adding new nodes).
- [x] Refactor flat playbooks into modular Ansible roles (`admin_access`, `proxmox_host`, `technitium_dns`, `dns_records`, `tailscale`, `proxmox_tofu_user`) with handlers, `lxc_hosts` inventory grouping, and Molecule CI tests.

## 2. Hypervisor Hardware Bring-Up (`pve-acer` & `pve-dell02`)
- [ ] **pve-acer (`192.168.1.41`):** Complete BIOS hardening (enable VT-x/VT-d, AC Recovery to `Power On`, disable discrete GPU), install Proxmox VE 9.x (`ext4`), configure Tailscale OOB, and run `playbooks/harden-proxmox.yaml`.
- [ ] **pve-dell02 (`192.168.1.42`):** Remove external removable battery pack, set BIOS AC Recovery to `Power On`, install Proxmox VE 9.x (`ext4`), configure Tailscale OOB, and run `playbooks/harden-proxmox.yaml`.

## 3. VM Templates, Kubernetes (`kubeadm`) & Workloads
- [ ] Build standardized **Rocky Linux 9** cloud-init template (`ADR 0011`) across Proxmox nodes (SELinux enforcing, `firewalld`, QEMU guest agent).
- [ ] Provision `k8s-cp01` (`192.168.1.50` on `pve-dell01`), `k8s-node01` (`192.168.1.51` on `pve-acer`), `k8s-node02` (`192.168.1.52` on `pve-dell02`), and `docker-01` (`192.168.1.54` on `pve-acer`) via OpenTofu (`ADR 0012`).
- [ ] Bootstrap 3-node `kubeadm` cluster (keeping `k8s-cp01` tainted), select CNI via ADR (Calico vs. Cilium, NetworkPolicy-capable), install CNI, and bootstrap Argo CD (`ADR 0014`).
- [ ] Inject `helm-secrets-age-key` into `argocd` namespace so Argo CD can decrypt `*.sops.yaml` manifests during GitOps reconciliation.

## 4. Networking, Ingress & Core Services
- [ ] Provision `pangolin-client` LXC (`192.168.1.46` on `pve-acer`) for outbound WireGuard tunnel to GCP Pangolin (`ADR 0013`).
- [ ] Populate `inside.madasi.com` DNS records in Technitium (`192.168.1.53`) via Ansible `dns_records` role and cut over AT&T BGW620-700 DHCP clients to Technitium.
- [ ] Deploy Authentik SSO, Outline wiki, and Uptime Kuma monitoring.
