# 0. Record Architecture Decisions

Date: 2026-11-07
Updated: 2026-12-09 (Added ADR Lifecycle & Superseding Policy)

## Status
Accepted

## Context
We need a structured, auditable method to record architectural choices, trade-offs, and technical rationale across the homelab infrastructure lifecycle. As the environment evolves, early architectural decisions will inevitably be refined or replaced, requiring a consistent rule for updating records without erasing historical rationale.

## Decision
We will use Architecture Decision Records (ADRs) stored directly within the repository in Markdown format (`docs/adr/NNNN-title.md`).

### ADR Lifecycle & Superseding Policy
1. **Immutability of Accepted Decisions:** Once an ADR reaches `Accepted` status, its original `Context`, `Decision`, and `Consequences` sections are preserved as a historical record and are not rewritten in place.
2. **Superseding via Bidirectional Links:** When a later architectural decision replaces all or part of an earlier ADR:
   - Create a new sequential ADR (`NNNN+1`) with a `**Supersedes:** [ADR XXXX](...)` line in its header explaining the updated decision and why the change occurred.
   - Update **only** the `**Status:**` header line of the older ADR to indicate its superseded state and link forward to the replacing ADR (e.g., `Accepted (Partially superseded by [ADR 0013](...))`).
3. **Minor Clarifications:** Typo fixes, broken links, or procedural additions to foundational meta-ADRs (such as ADR 0000) may be appended with an `Updated:` date note in the header.

## Consequences
- Every non-trivial architectural change (DNS strategy, hypervisor choices, storage topology, ingress) will require a dedicated ADR.
- Rationale, historical context, and superseding chains remain transparent and auditable over time.
