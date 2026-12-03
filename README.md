# PACTELLE

### Evidence-first contract intelligence

PACTELLE is an AI-assisted contract intelligence platform for teams that need to understand, compare, and manage agreements at scale. It connects contract documents to extracted clauses, normalized obligations, evidence-backed findings, and review workflows—so teams can investigate contractual differences without treating automated output as a legal conclusion.

PACTELLE is designed around a core principle:

> **Every important finding should be traceable to contract evidence, and every consequential decision should remain reviewable by a human.**

---

---

## Product screenshots

The screenshots below show the PACTELLE workspace and selected intelligence views. They use a sample workspace and illustrate the interface, not legal conclusions.

| Workspace overview | Portfolio intelligence |
|---|---|
| ![PACTELLE dashboard](docs/screenshots/dashboard.png) | ![PACTELLE portfolio intelligence](docs/screenshots/portfolio-intelligence.png) |

### Agent observability

Inspect workflow execution status, agent-level activity, and execution history.

![PACTELLE agent observability](docs/screenshots/agent-observability.png)

---

## Platform overview

PACTELLE brings contract operations and intelligence into one organization-based workspace.

| Capability | What it does |
|---|---|
| Contract management | Maintain an agreement register and manage contract metadata and documents. |
| Document intelligence | Process uploaded agreements and extract relevant contractual content. |
| Evidence provenance | Link detected terms and findings to source passages and document context. |
| Obligation intelligence | Normalize contractual obligations for structured review and comparison. |
| Portfolio intelligence | Compare agreements and surface recurring terms, variations, and potential conflicts. |
| Risk investigation | Examine supporting clauses, information gaps, comparison attributes, and review status. |
| Human review workflows | Keep findings provisional where appropriate and support review and follow-up. |
| Agent observability | Inspect workflow executions, statuses, checkpoints, failures, and execution history. |
| MCP integration | Expose selected PACTELLE contract-intelligence capabilities to MCP-compatible clients through authenticated tools. |

PACTELLE differentiates **contractual variation**, **potential conflict**, and **established legal conflict**. A detected difference alone does not establish legal conflict or quantify financial exposure.

## Architecture

```text
┌──────────────────────────────────────────────────────────────┐
│                  PACTELLE Workspace                          │
│              React · TypeScript · Vite                       │
└──────────────────────────────┬───────────────────────────────┘
                               │ REST API
                               ▼
┌──────────────────────────────────────────────────────────────┐
│                  FastAPI Application                         │
│       Authentication · Organization access · API v1          │
├──────────────────────────────────────────────────────────────┤
│ Contract & Document Services · Evidence & Clauses            │
│ Obligation Normalization · Portfolio Comparison              │
│ Risk Investigation · Agent Orchestration                     │
│ Review & Action Workflows                                    │
│                                                              │
│  ┌──────────────────────────────────────────────────────┐    │
│  │ MCP Server (/mcp)                                    │    │
│  │ Authenticated, organization-scoped tools             │    │
│  └───────────────────────────┬──────────────────────────┘    │
└──────────────────────────────┼───────────────────────────────┘
                               │ MCP / Streamable HTTP
                               ▼
                     MCP-compatible clients

                  ┌────────────┴────────────┐
                  │                         │
                  ▼                         ▼
┌─────────────────────────┐  ┌──────────────────────────────┐
│       PostgreSQL        │  │       Groq API / LLM         │
│ Contracts, evidence,    │  │ Configurable LLM-assisted    │
│ obligations, findings,  │  │ intelligence workflows       │
│ and workflow records    │  └──────────────────────────────┘
└─────────────────────────┘

Docker supports containerized development and deployment
of the application services.
```

## Technology stack

| Layer | Technologies |
|---|---|
| Frontend | React, TypeScript, Vite |
| UI / styling | Tailwind CSS, component-based React UI |
| Backend | Python, FastAPI |
| API design | REST, OpenAPI, Swagger UI |
| Database | PostgreSQL |
| ORM & migrations | SQLAlchemy, Alembic |
| LLM integration | Groq API, configurable Groq model |
| Agentic workflows | Multi-agent orchestration, persisted execution and verification workflows |
| Model Context Protocol | MCP server, JSON-RPC, Streamable HTTP transport |
| Containerization | Docker |
| Testing | pytest |
| Developer tools | Git, GitHub, VS Code |

## MCP: Model Context Protocol

PACTELLE includes an MCP server that makes selected contract-intelligence operations available to MCP-compatible AI clients.

The server implements MCP protocol operations including initialization, ping, tool discovery, and tool invocation. Its tools are designed for authenticated, organization-scoped access.

### Available MCP tools

- `list_contracts` — list contracts in an authorized organization.
- `get_contract` — retrieve contract and document metadata.
- `get_contract_obligations` — retrieve normalized obligations with source provenance.
- `get_risk_findings` — retrieve findings, review status, and evidence summaries.
- `investigate_risk` — inspect explanations, evidence provenance, uncertainties, and investigation history.
- `compare_contract_obligations` — compare obligations across contracts within the same organization.
- `get_pending_reviews` — retrieve pending human review requests.

MCP access uses bearer-token authentication and organization membership checks. The current MCP tool set is read-oriented; it does not provide unrestricted contract modification or decision-making.

## Document-to-investigation workflow

```text
Create organization / workspace
             │
             ▼
       Add contracts
             │
             ▼
       Upload documents
             │
             ▼
    Start document processing
             │
             ▼
 Extract clauses and evidence
             │
             ▼
 Normalize obligations
             │
             ▼
 Compare portfolio agreements
             │
             ▼
 Generate provisional findings
             │
             ▼
 Investigate source clauses
             │
             ▼
 Human review and follow-up
```

**Processing note:** Adding a contract or uploading a document does not automatically mean its content has been processed. Start document processing and verify its completed status before running portfolio analysis. Portfolio results depend on the evidence and obligations successfully extracted from the processed documents.

## Repository structure

```text
PACTELLE/
├── backend/
│   ├── app/
│   │   ├── api/
│   │   │   └── v1/
│   │   ├── core/
│   │   ├── mcp/
│   │   ├── models/
│   │   ├── orchestration/
│   │   ├── schemas/
│   │   └── services/
│   ├── migrations/
│   ├── tests/
│   ├── uploads/
│   └── .env.example
│
├── frontend/
│   ├── public/
│   ├── src/
│   ├── package.json
│   └── .env.example
│
├── docker-compose.yml
└── README.md
```

## Run locally

### Prerequisites

- Python
- Node.js and npm
- PostgreSQL
- Docker (for containerized setup)
- Groq API key (when LLM features are enabled)

### 1. Clone the repository

```bash
git clone <repository-url>
cd PACTELLE
```

### 2. Configure the backend

```bash
cd backend
python -m venv .venv
```

Activate the environment:

**Windows PowerShell**
```powershell
.venv\Scripts\Activate.ps1
Copy-Item .env.example .env
```

**macOS / Linux**
```bash
source .venv/bin/activate
cp .env.example .env
```

Install backend dependencies using the dependency file in the repository (for example, `requirements.txt`):

```bash
pip install -r requirements.txt
```

Configure `backend/.env` with your database and LLM settings. Example:

```env
DATABASE_URL=postgresql+psycopg://<user>:<password>@localhost:5432/<database>
JWT_SECRET_KEY=<strong-random-secret>
JWT_ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=30

GROQ_API_KEY=<your-groq-api-key>
GROQ_MODEL=<your-configured-groq-model>
LLM_ENABLED=true
```

Use the actual variable names and defaults defined by the backend configuration. Never commit your real `.env` file.

### 3. Prepare the database

Create the PostgreSQL database, then run migrations from the backend directory:

```bash
alembic upgrade head
```

### 4. Start the API

From `backend/`:

```bash
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

API endpoints and documentation:

- API health: `http://127.0.0.1:8000/api/v1/health`
- Database health: `http://127.0.0.1:8000/api/v1/health/db`
- Swagger UI: `http://127.0.0.1:8000/docs`
- OpenAPI schema: `http://127.0.0.1:8000/openapi.json`

### 5. Start the frontend

In a separate terminal:

```bash
cd frontend
npm install
```

Create `frontend/.env` from the frontend environment example and set the API base URL, for example:

```env
VITE_API_BASE_URL=http://127.0.0.1:8000/api/v1
```

Then start the Vite development server:

```bash
npm run dev
```

Open the local URL printed by Vite, usually `http://localhost:5173`.

## Docker

PACTELLE is intended to support containerized development and deployment with Docker. Use the repository's Dockerfile and Compose configuration as the source of truth for service names, ports, environment variables, and startup commands.

Typical Compose commands, when a Compose file is present at the repository root:

```bash
docker compose up --build
docker compose ps
docker compose logs -f
docker compose down
```

Do not place secrets directly in a Dockerfile or commit environment files. Configure persistent storage for PostgreSQL and uploaded contract documents before deploying.

## Testing

Run backend tests from `backend/`:

```bash
pytest
```

The backend test suite covers API and service behavior across document processing, evidence extraction, obligation analysis, portfolio comparison, investigation, review workflows, execution persistence, authorization, and MCP functionality.

Run frontend checks using the scripts defined in `frontend/package.json`.



## Project status

PACTELLE is an actively developed contract intelligence platform. The system combines structured contract data, evidence-linked analysis, LLM-assisted workflows, and human review. Automated results should be treated as decision support and verified against the original agreement.

## Disclaimer

PACTELLE does not provide legal advice and does not replace qualified legal counsel. AI-generated analysis may be incomplete, inaccurate, or dependent on document quality and available context. Verify source clauses and relevant commercial facts before acting on any finding.


