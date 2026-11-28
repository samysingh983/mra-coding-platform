# Architecture

## System overview

```mermaid
flowchart LR
    subgraph Browser
        SPA["React SPA<br/>(Vite + TypeScript + react-query)"]
    end

    subgraph Docker Compose
        NGINX["nginx :8080<br/>static files + /api proxy"]
        subgraph API["FastAPI backend :8000"]
            R["Routers<br/>auth · uploads · queue · dispositions · admin"]
            D["deps.py<br/>JWT auth · role guards · provider scope"]
            S["Services<br/>ingestion · rollover · queue · dispositions · users · audit"]
            M["SQLAlchemy models"]
        end
        PG[("PostgreSQL 16")]
    end

    SPA -- "HTTPS (prod) / HTTP (local)<br/>Bearer JWT" --> NGINX
    NGINX -- "/api/*" --> R
    R --> D
    R --> S
    S --> M --> PG
```

**Layers inside the backend**

| Layer | Responsibility | Never does |
|---|---|---|
| Routers (`app/routers`) | HTTP: parse request, call service, map domain errors to status codes | business rules, SQL |
| Dependencies (`app/deps.py`) | who is calling, role checks, provider scope filter | data access beyond the user/mapping |
| Services (`app/services`) | business rules: ingestion, rollover, queue queries, disposition CAS, user admin, access log | HTTP concerns |
| Models (`app/models.py`) | tables, constraints, indexes | logic |

Startup (`backend/start.sh`): `alembic upgrade head` → idempotent seed (demo users, providers) → `uvicorn`.

## Request lifecycle (every PHI request)

```mermaid
sequenceDiagram
    participant UI as React UI
    participant API as FastAPI router
    participant Dep as deps.py
    participant Svc as Service
    participant DB as PostgreSQL

    UI->>API: GET /api/queue/members (Bearer JWT)
    API->>Dep: get_current_user
    Dep->>DB: load user, check is_active
    Dep-->>API: user (401 if invalid / inactive)
    API->>Svc: query(filters, user)
    Svc->>Dep: provider_scope_filter(user)
    Dep->>DB: user's provider ids (admin = unrestricted)
    Svc->>DB: scoped SQL (keyset, indexed)
    Svc->>DB: INSERT access_log
    Svc-->>API: result
    API-->>UI: JSON
```

## Data flow 1: ingestion (C1, admin)

```mermaid
flowchart TD
    A[Admin uploads CSV] --> B{"Header has all<br/>15 columns?"}
    B -- no --> X["400 + failed batch<br/>recorded in history"]
    B -- yes --> C[For each row: trim, normalise ICD, parse dates]
    C --> D{Row valid?}
    D -- no --> E[upload_row_errors<br/>reason + raw row]
    D -- yes --> F{row_hash seen before?}
    F -- yes --> G[count as duplicate, skip]
    F -- no --> H["Resolve identity:<br/>member_id → members<br/>payer+policy → member_coverages"]
    H --> I["Opportunity key:<br/>member + ICD-10 + payment year"]
    I -- new --> J[create opportunity]
    I -- exists --> K["merge: add initiative/payer,<br/>flag HCC conflict,<br/>flag new evidence if dispositioned"]
    J --> L[add opportunity_source<br/>evidence + lineage]
    K --> L
    L --> M["After all rows: recompute rollover<br/>current / recaptured / dropped"]
    M --> N[Commit once, return summary + warnings]
```

## Data flow 2: coder working the queue (C2 + C3)

```mermaid
flowchart LR
    Q["Member list<br/>scoped + filtered<br/>keyset pages"] --> MD["Member detail<br/>coverages + opportunities<br/>+ evidence (logged access)"]
    MD --> P["Disposition panel<br/>status (1-4) + note"]
    P --> CAS{"UPDATE … WHERE version = expected"}
    CAS -- 1 row --> EV["INSERT disposition_event<br/>previous → new, note, user, time"]
    EV --> NX[UI jumps to next open item]
    CAS -- 0 rows --> CF["409: changed by someone else<br/>reload, keep typed note"]
```

## Data flow 3: access control (C4)

```mermaid
flowchart LR
    AD[Admin] -->|create user, set role,<br/>activate/deactivate| U[(users)]
    AD -->|map coder ↔ providers| UP[(user_providers)]
    UP -->|read on every request| SC[provider_scope_filter]
    SC -->|WHERE provider_id IN …| OPP[(opportunities)]
    ALL[Every PHI read/write] --> AL[(access_log)]
```
