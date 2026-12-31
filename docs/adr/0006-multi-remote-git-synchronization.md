# ADR 0006: Multi-Remote Git Synchronization

**Date:** 2026-11-08
**Updated:** 2026-12-30 (Phase 1 dual push URLs retired; GitLab mirroring gated on `Infrastructure Validation` via `workflow_run`; Forgejo pull-mirror clarified)
**Status:** Accepted

## Context
Following the hybrid hosting strategy ([ADR 0004](0004-source-control-hosting-strategy.md)), the repository spans GitHub (Primary/Portfolio), GitLab SaaS (Secondary one-way mirror), and a planned internal Forgejo instance. We need a reliable, strictly one-way synchronization model so secondary remotes stay current without risking split-brain divergence or bidirectional merge conflicts.

## Decision
GitHub (`origin`) is the single canonical source of truth. Bidirectional mirroring is explicitly avoided. Synchronization evolved through two phases:

* **Phase 1 (Bootstrap, Retired):** During initial setup, local Git clones used multiple push URLs under `origin` to push to GitHub and GitLab together. This approach has been retired so local pushes target GitHub `origin` exclusively (with an optional separate `gitlab` remote kept only for explicit manual fallback).
* **Phase 2 (Active for GitLab; Planned for Forgejo):**
  * **GitHub to GitLab (Active):** Automated via [`.github/workflows/mirror-gitlab.yml`](../../.github/workflows/mirror-gitlab.yml), triggered by `workflow_run` only after a `push` event's `Infrastructure Validation` run completes with `success` on `main` from the canonical repository (`github.event.workflow_run.event == 'push'`, `head_branch == 'main'`, and `head_repository.full_name == github.repository`), plus `workflow_dispatch` restricted to `refs/heads/main` for manual runs. Because GitLab's free tier does not include pull mirroring from GitHub, the GitHub Actions workflow checks out the exact validated commit SHA (`github.event.workflow_run.head_sha` on `workflow_run` events, preventing races with newer unvalidated commits) and uses plain `git` (`git push --follow-tags "${GITLAB_URL}" HEAD:refs/heads/main` with a scoped `GITLAB_MIRROR_TOKEN` secret and `concurrency` serialization) to fast-forward GitLab `main` one-way along with any missing annotated tags reachable from `HEAD`. Standalone tag pushes do not trigger mirroring; when a validated `main` commit mirrors, `--follow-tags` pushes reachable annotated tags while ignoring lightweight tags and tags on non-ancestor commits.
  * **GitHub to Internal Forgejo (Planned):** Once internal Forgejo is deployed on the homelab LAN, Forgejo will **pull-mirror from GitHub** on a schedule rather than receiving pushes from GitHub Actions, because GitHub-hosted runners cannot reach the private LAN and residential inbound ports remain closed ([ADR 0001](0001-network-topology-ingress-and-external-exposure.md)).

## Consequences
* **Positive:** Every merged PR on GitHub `main` mirrors to GitLab automatically without relying on workstation-specific multi-push URLs or third-party mirroring actions.
* **Positive:** Strictly one-way mirroring prevents accidental divergent writes on secondary mirrors.
* **Positive:** Pull-mirroring from Forgejo preserves the zero-open-residential-ports security boundary once internal hosting comes online.
* **Negative:** Automated GitLab mirroring depends on GitHub Actions availability and maintaining a valid `GITLAB_MIRROR_TOKEN` secret (manual fallback remains possible via an explicit `gitlab` remote if needed).
