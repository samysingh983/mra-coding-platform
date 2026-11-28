# Security & PHI handling

The data (member names, dates of birth, diagnoses, payer policy numbers) is PHI under HIPAA.
This prototype implements the application-level controls; the infrastructure controls are listed as
what we would do before handling real data.

## What the prototype does today

| Control | How | Where |
|---|---|---|
| Password storage | bcrypt with per-password salt; hashes never returned by any API | `security.py`, `schemas/admin.py` (`AdminUserOut` has no password field) |
| Session length | JWT expires after one coder shift (8 h, `JWT_EXPIRE_MINUTES`) | `config.py`, `security.py` |
| Immediate revocation | The user row is re-checked on **every** request, so deactivating a user kills their existing token at once | `deps.get_current_user` |
| Uniform login errors | Unknown email / wrong password / inactive account all return the same 401 | `routers/auth.py` |
| Role-based access | `require_admin` / `require_coder` dependencies; the whole admin router is admin-only | `deps.py`, `routers/admin.py` |
| Provider scoping (minimum necessary) | Coders only get rows for providers mapped to them, enforced in the SQL `WHERE` clause (`provider_scope_filter`), not in the UI. The mapping is read per request, so re-assignment applies on the next request | `deps.py` |
| No existence leaks | A coder asking for PHI outside their scope gets **404, not 403** | queue / disposition routers |
| Lock-out protection | An admin cannot deactivate or demote themself | `services/users.py` |
| Disposition audit trail | `disposition_events` is append-only (who, when, from → to, mandatory note) | `models.py` |
| PHI access log | `access_log` row for logins (incl. failures), PHI reads, dispositions, uploads, every admin change and viewing the log itself; written in the same transaction as the action. Passwords are never logged (only `password_reset: true`) | `services/audit.py`, Access Log page |
| No PHI in application logs | The app logs no request bodies or PHI; audit data goes only to `access_log` | — |
| Secrets via environment | DB credentials and `JWT_SECRET` come from env vars (12-factor), nothing secret is required in code | `config.py`, `docker-compose.yml` |
| Token storage | `sessionStorage` (cleared when the tab closes), not `localStorage` | `frontend/src/api/client.ts` |

## What we would harden for production

| Area | Production approach |
|---|---|
| Infrastructure / BAA | Run only on BAA-eligible services (e.g. AWS RDS, ECS/EKS, S3, KMS, CloudWatch; or GCP / Azure equivalents) under a signed Business Associate Agreement. Same for any SaaS that touches PHI (logging, email, error tracking). |
| TLS in transit | TLS 1.2+ at the load balancer with HSTS; TLS also between LB → app and app → DB (`sslmode=verify-full`). The demo serves plain HTTP on localhost. |
| Encryption at rest | Encrypted DB storage with KMS-managed, rotated keys (RDS / Cloud SQL encryption); encrypted, access-controlled backups and snapshots; encrypted object storage for uploaded files (today the raw file is not stored, only parsed rows). |
| Authentication | SSO via SAML/OIDC with the customer's IdP and MFA enforced; otherwise a password policy (length, breached-password check), account lockout and rate limiting on `/api/auth/login`. |
| Sessions | Short-lived access token (≈15 min) + refresh token in an `httpOnly`, `Secure`, `SameSite` cookie, server-side revocation list, and an idle timeout (auto sign-out after inactivity on shared workstations). |
| Audit log | Ship `access_log` to append-only / WORM storage (e.g. S3 Object Lock or a SIEM) and retain ≥ 6 years (HIPAA documentation retention). Revoke `UPDATE`/`DELETE` on the table from the app's DB role. Alert on anomalies (bulk member views, off-hours access, repeated failed logins). Record the real client IP (`uvicorn --proxy-headers` with trusted `forwarded_allow_ips`; today behind nginx it records the proxy address). |
| Least privilege | Separate DB roles: migrations (DDL) vs. app (DML only) vs. read-only reporting; no shared superuser. Network: DB in a private subnet, no public endpoint. |
| Secrets | Secrets manager (AWS Secrets Manager / GCP Secret Manager / Vault) with rotation; no defaults like `dev-only-secret-change-me`. |
| Minimum necessary | Mask fields a role does not need (e.g. DOB / policy number in list views, shown only on drill-down); consider field-level encryption for the most sensitive columns. |
| Operations | Dependency and container image vulnerability scanning in CI, regular patching, penetration testing, backups with tested restore (RPO/RTO defined), DR in a second region, incident-response and breach-notification runbook. |
| People / process | Periodic access reviews (admins re-certify each coder's provider mapping), prompt deprovisioning tied to HR offboarding, workforce HIPAA training. |
