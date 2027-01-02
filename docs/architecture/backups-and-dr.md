# Backups & Disaster Recovery Architecture

## Recovery Strategy Overview
Because the homelab runs on unclustered standalone Proxmox VE 9.x nodes with local storage ([ADR 0003](../adr/0003-disaster-recovery-and-persistent-data-backups.md), [ADR 0010](../adr/0010-proxmox-standalone-nodes.md)), disaster recovery is split into three independent layers:

1. **Declarative Infrastructure Rebuild (Git + OpenTofu + Ansible):** Reconstructs hypervisor configs, VMs, LXCs, DNS/DHCP, and Kubernetes cluster topology from version control.
2. **Cross-Node VM/LXC Snapshots (Proxmox VZDump):** Preserves stateful guest disks—including `local-path` Kubernetes PersistentVolumes and Docker volumes—on a separate physical node's storage.
3. **Control-Plane & Key Backups (`etcd` + Offline `age` Key):** Ensures Kubernetes cluster state and SOPS decryption capabilities survive single-node or workstation loss.

## Cross-Node VZDump Backup Topology
Each standalone Proxmox host stores automated `vzdump` archives on a local backup directory mapped to a *different* physical node over the LAN (`192.168.1.0/24`) so a single laptop SSD failure does not destroy both the live VM and its backup:

| Source Host | Workloads Backed Up | Target Backup Host | Retention Policy |
| :--- | :--- | :--- | :--- |
| `pve-dell01` (`192.168.1.40`) | `dns-primary` (LXC), `k8s-cp01` (VM) | `pve-acer` (`192.168.1.41`) | 7 daily, 4 weekly |
| `pve-acer` (`192.168.1.41`) | `k8s-node01` (VM), `docker-01` (VM), `pangolin-client` (LXC) | `pve-dell01` (`192.168.1.40`) | 7 daily, 4 weekly |
| `pve-dell02` (`192.168.1.42`) | `k8s-node02` (VM) | `pve-acer` (`192.168.1.41`) | 3 daily, 2 weekly |

*Note: Cross-node VZDump schedules activate as `pve-acer` and `pve-dell02` complete bare-metal provisioning.*

## Kubernetes `etcd` Backup & Restore (CKA Standard)
Before cluster upgrades or destructive CKA troubleshooting drills on `k8s-cp01` (`192.168.1.50`), capture an `etcd` snapshot:

```bash
ETCDCTL_API=3 etcdctl --endpoints=https://127.0.0.1:2379   --cacert=/etc/kubernetes/pki/etcd/ca.crt   --cert=/etc/kubernetes/pki/etcd/server.crt   --key=/etc/kubernetes/pki/etcd/server.key   snapshot save /var/backups/etcd-snapshot-$(date +%F).db
```

To restore from a verified snapshot:
1. Stop static control-plane pods temporarily by moving manifests out of `/etc/kubernetes/manifests/`.
2. Restore the snapshot to a clean data directory (`etcdctl snapshot restore /var/backups/etcd-snapshot.db --data-dir=/var/lib/etcd-restored`).
3. Point `/etc/kubernetes/manifests/etcd.yaml` `hostPath` volume to `/var/lib/etcd-restored` and restore the static pod manifests.

## Full-Environment Rebuild Sequence (Zero-to-GitOps)
If the entire homelab must be rebuilt from scratch:
1. **Prerequisites (Outside Cluster):** Retrieve the `age` private key (`keys.txt`) and management SSH key (`id_homelab`) from your password manager or offline backup, and clone both `github.com/madasi/gitops-infrastructure` (or fallback mirrors on GitLab / Forgejo) and **Flint Quill** (the private environment companion repository holding live Ansible inventory, SOPS secrets, and thin OpenTofu root stacks).
2. **Hypervisor & Network Layer:** Install Proxmox VE 9.x on standalone hosts, apply `playbooks/harden-proxmox.yaml`, `playbooks/deploy-tailscale.yaml`, and `playbooks/bootstrap-proxmox-tofu.yaml`, and provision `dns-primary` (`192.168.1.53`) via OpenTofu + Ansible to restore `inside.madasi.com` DNS and DHCP.
3. **Compute Layer:** Provision Rocky Linux 10 VMs (`k8s-cp01`, `k8s-node01`, `k8s-node02`, `docker-01`) via OpenTofu and run Ansible OS hardening and Kubernetes prerequisite roles.
4. **Cluster & GitOps Bootstrap:** Initialize `kubeadm` on `k8s-cp01`, install the CNI (`NetworkPolicy`-capable), join worker nodes, install pinned Argo CD, inject the `age` private key secret, and apply the root bootstrap `Application` to reconcile all platform and workload manifests.
5. **Data Restoration:** Restore stateful persistent volumes from the latest cross-node VZDump archives or application-level backups.
