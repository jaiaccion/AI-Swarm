# AI Interview Copilot: Azure Hosting Request

Required services, estimated monthly cost and requirements from IT.

## 1. Overview

The AI Interview Copilot is an internal web application used inside Microsoft Teams (a personal tab and a meeting side panel). It records the live interview, transcribes it, and gives the interviewer adaptive questions and suggested answers. Teams loads the app from an HTTPS address, so it needs a hosted web application, a backend for live audio, transcription and AI, and a database.

**Initial users:** 2 to 3 interviewers, with sign-in through Microsoft Entra ID (company account with multi-factor authentication).

## 2. Azure services and sizing (Central India)

| Service | Purpose | Size |
|---|---|---|
| Azure Container Apps: frontend | Serves the web application and routes API and WebSocket traffic | 0.25 vCPU / 0.5 GiB, always on |
| Azure Container Apps: backend | API, live audio WebSocket, speech-to-text, AI orchestration | 2 vCPU / 4 GiB per instance, always on, scales out to 3 instances for concurrent interviews |
| Azure Database for PostgreSQL Flexible Server v16 | Interviews, transcripts, evaluations and audit log | Burstable B1ms (1 vCore, 2 GiB), 32 GB storage |
| Azure Container Registry | Container images for deployment | Basic |
| Azure OpenAI / Foundry models | Language models and embeddings (see section 3) | Pay per token |
| HTTPS hostname | Teams loads only HTTPS addresses | One hostname with managed certificate |

*Sizing note:* speech-to-text runs inside the backend, together with audio processing and document search. A 4 GiB instance gives reliable headroom for live use; 2 GiB would be at risk of running out of memory during a session. Each live interview uses one instance, so additional instances start automatically when interviews overlap.

## 3. Estimated monthly cost (USD)

*Basis: Central India, Azure pay-as-you-go retail prices (Microsoft public price list), 3 users, about 50 one-hour interviews per month, excluding tax.*

**Infrastructure**

| Item | Monthly cost |
|---|---:|
| Backend container (2 vCPU / 4 GiB, with scale-out allowance) | $60 |
| Frontend container (0.25 vCPU / 0.5 GiB) | $6 |
| PostgreSQL B1ms compute | $18 |
| PostgreSQL storage (32 GB) | $4 |
| Container Registry (Basic) | $5 |
| **Infrastructure total** | **$93** |

**AI models on Azure** (usage-based; the application uses one active model at a time)

| Model on Azure | Price per 1M tokens (input / output) | Per interview | Per month |
|---|---|---:|---:|
| GPT-5 mini (Azure OpenAI) | $0.25 / $2.00 | $0.14 | $7 |
| GPT-OSS 120B (Azure Foundry) | $0.15 / $0.60 | $0.06 | $3 |
| Llama 3.3 70B (Azure Foundry) | $0.71 / $0.71 | $0.21 | $10 |
| Embeddings (text-embedding-3-small) | $0.02 (input) | < $0.01 | < $1 |

Token volume per interview: about 250,000 input and 40,000 output.

| Summary | Monthly cost |
|---|---:|
| Infrastructure | $93 |
| AI models (highest case) | $10 |
| **Estimated total** | **about $100 to $105 (about Rs 8,500 to 9,000)** |

## 4. Requirements from IT

**A. Teams permissions (Teams admin center)**
1. Teams app setup policy with **Upload custom apps = On**, assigned to my account.
2. **Allow interaction with custom apps = On** (organization-wide).
3. Meeting policy that **allows apps in meetings** for my account.

**B. Azure resources**
1. Subscription or resource group in Central India with Contributor access for me (or IT creates the resources below).
2. Container Apps environment (Consumption) with two apps, frontend and API, external HTTPS ingress and WebSockets enabled.
3. Azure Database for PostgreSQL Flexible Server v16, Burstable B1ms, 32 GB, with a database and user for the application.
4. Azure Container Registry (Basic) with push access.
5. DNS hostname (for example `copilot.<company domain>`) with a trusted HTTPS certificate.
6. Azure OpenAI / Foundry access for the models in section 3, with deployments in or reachable from Central India.

**C. Microsoft Entra ID sign-in (single sign-on)**
1. App registration (single tenant) named AI Interview Copilot, platform Single-page application, redirect URIs `https://<hostname>/` and `https://<hostname>/capture`.
2. Delegated permission **User.Read**, with admin consent granted.
3. **Assignment required = Yes** on the enterprise application, with access given only to the pilot Entra group. Multi-factor authentication with Microsoft Authenticator then applies through the company policy.

**D. Details to send back to me**
1. Web app URL and API URL (if different).
2. PostgreSQL server name, database name, username and password (stored securely, outside source control).
3. Container registry name and login server, and the resource group name.
4. Application (client) ID and Directory (tenant) ID of the app registration.
5. Entra group name or object ID for the users allowed to sign in.
