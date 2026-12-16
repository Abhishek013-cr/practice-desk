# LLD 03 — Authentication, authorisation and tenant isolation

Code: `backend/app/security.py`, `backend/app/access.py`; tests: `backend/tests/test_access.py`, e2e `frontend/e2e/workflows.spec.js`.

## Authentication
* Passwords: bcrypt (cost 12). Login errors do not reveal whether the email exists.
* Sessions: `secrets.token_urlsafe(32)` bearer token; only `sha256(token)` is stored; 12 h expiry; logout revokes.
* Frontend keeps the token in `sessionStorage` (one session per tab, so two firms can be demonstrated side by side).

## Role and permission matrix
| Action | owner | admin | accountant | client user |
|---|---|---|---|---|
| Create firm (becomes owner) | any registered user | | | |
| See firm / its workspace list | ✓ all | ✓ all | assigned only | assigned only |
| Create client workspace | ✓ | ✓ | ✗ | ✗ |
| Invite members / change roles / remove | ✓ (incl. admin) | ✓ (not admin) | ✗ | ✗ |
| Assign people to workspaces | ✓ | ✓ | ✗ | ✗ |
| Upload, list, inspect, export, retry in a workspace | ✓ | ✓ | if assigned | if assigned (own client) |
| Delete a document | ✓ | ✓ | if uploader | if uploader |
| Chat / search in a workspace | ✓ | ✓ | if assigned | if assigned |
| Read someone else's chat session | ✗ | ✗ | ✗ | ✗ |
| Firm ops panel | ✓ | ✓ | ✗ | ✗ |

## Check order (every request)
```mermaid
flowchart LR
  A[Bearer token] -->|sha256 lookup, not revoked, not expired| B[user]
  B --> C{workspace exists AND user is firm member?}
  C -->|no| X403[403 no access to this client workspace]
  C -->|yes| D{role owner/admin OR assignment row?}
  D -->|no| X403
  D -->|yes| E{document.workspace_id == ws AND firm_id == firm?}
  E -->|no| X404[404 not in this workspace]
  E -->|yes| F[handler: every SQL also filters firm_id + workspace_id]
```
* `workspace_context` (dependency) runs before any handler logic, including cache lookups.
* Unknown and foreign workspaces return the same 403, so ids cannot be probed.
* Citation links are ordinary document/page URLs and go through the same checks: a document id from another workspace or firm, placed into an authorised workspace URL, returns 404 (tested).
* Search SQL scopes on `c.firm_id = :firm AND c.workspace_id = :ws AND d.status = 'ready' AND c.generation = d.published_generation`.
* Chat sessions: `session.workspace_id == ws AND session.user_id == caller`; switching client loads a different session list — context is never shared.
* Signing up creates no membership; invitation codes are single-use, expire after 7 days and must match the logged-in user's email.

## Secrets and safe handling
Secrets only via environment variables; `.env` is gitignored. SQL is parameterised (SQLAlchemy / bound parameters; the only dynamic SQL fragments are generated placeholders such as `:t0`). Uploaded filenames are sanitised; content type is sniffed from magic bytes; files are served with `nosniff` and `no-store`. Unhandled errors return a generic 500 without internals; logs never contain tokens or file content.
