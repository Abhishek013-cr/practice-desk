# High-Level Design (HLD)

| Document | Contents |
|---|---|
| [01_architecture.md](01_architecture.md) | Deployed prototype architecture, system diagram, firm/client boundaries, components, upload / extraction / indexing / chat flows, storage decisions |
| [02_scale_capacity_operations.md](02_scale_capacity_operations.md) | Production assumptions (users, inflow, queries), capacity calculation, independently scaled components, backlog and latency signals, OCR fairness and limits, dependency failures, cost trade-offs, recovery |

**Prototype vs production:** the prototype (one image, API + worker, one PostgreSQL with pgvector) is what is deployed and tested. Everything in 02 marked "production" is a proposal sized from the prototype's measured timings.
