# Architectural decision records (initial proposals)

| ID | Decision | Rationale / trade-off |
|---|---|---|
| ADR-001 | Modular monolith FastAPI first | Lower local complexity; split only with measured need. |
| ADR-002 | HTTP media + WebSocket control | ABR and CDN compatibility; room commands independent of bytes. |
| ADR-003 | PostgreSQL metadata, filesystem/object storage media | Avoid database blobs; lifecycle management across stores required. |
| ADR-004 | Local-first, synthetic fixtures | Low cost, safe rights, reproducible; not production parity. |
| ADR-005 | Same-origin cookie sessions for P1 | Browser-compatible protected media requests; CSRF and session lifecycle needed. |
| ADR-006 | Single HLS rendition first, ABR automation P2 | Separate delivery learning from worker orchestration. |
| ADR-007 | Redis introduced when needed | No unnecessary service in P1; P2 durable jobs and P3 transient pub/sub are different responsibilities. |
| ADR-008 | Private rooms, authoritative playback state | Consistency and privacy; clock drift and recovery must be handled. |
| ADR-009 | Live broadcast HTTP by default, WebRTC optional | Scale/latency trade-off; no SFU until interactive requirement. |
| ADR-010 | Baseline security from first feature | Phase 6 hardens, not first introduction of security. |
| ADR-011 | Incremental implementation and milestone gates | Learn and verify each subsystem; slower initial breadth, less debugging ambiguity. |
| ADR-012 | No paid infrastructure or deployment by default | Avoid unexpected costs and public exposure; user approves changes. |

These are proposed baseline choices from the architecture discussion. For changes, append ADR with date, status, context, alternatives, decision, consequences, testing/migration and approval if consequential. Do not overwrite decision history. Unknowns: final brand, exact runtime versions, production concurrency, region, budget, licensing terms, CDN/DRM vendors, retention and SLOs; resolve only when needed. 
