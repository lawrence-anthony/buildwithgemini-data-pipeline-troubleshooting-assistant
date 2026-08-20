# Data Pipeline Troubleshooting Assistant (DataOps Agent)

An autonomous AI agent built with the **Google Agent Development Kit (ADK)** and deployed on **Agent Platform / Agent Runtime** to assist Data Platform Engineers and SREs in inspecting, diagnosing, and resolving data pipeline incidents.

![DataOps Agent Demo](demo.gif)

---

## 🚀 Key Capabilities & Architecture

The DataOps Agent integrates a complete suite of Google Cloud and Agent Engine capabilities:

- **Agent Engine & A2A Protocol**: Built with `google-adk` and deployed to Agent Runtime (`us-east1`), serving structured events over the **Agent-to-Agent (A2A)** protocol.
- **Cross-Session Memory Bank**: Powered by **Vertex AI Memory Bank** to persist engineer preferences and past incident findings across chat sessions.
- **Firestore Operational Store**: Live lookups of pipeline topology, state history, and failed stage logs in **Google Cloud Firestore**.
- **Vertex AI RAG Engine**: Grounded retrieval over operational runbooks (`dataops_troubleshooting_runbook.txt`) for column rename procedures, SLA definitions, and escalation policies.
- **Cloud Storage & Gemini Image Generation**: Autonomous creation of visual pipeline incident topology diagrams using `gemini-3.1-flash-lite-image` in the `global` region, hosted publicly on **Google Cloud Storage**.
- **Agent Engine Code Sandbox**: Safe Python computation and data analysis executed in an isolated **`AgentEngineSandboxCodeExecutor`**.
- **A2UI v0.8 Declarative Cards**: Interactive UI rendering (status cards, diff tables, topology views) using A2UI schema version 0.8 with `A2uiSchemaManager`.
- **FastAPI Proxy & Cloud Run Frontend**: Polished DataOps web frontend (`dataops-agent-frontend`) deployed to **Google Cloud Run**, proxying browser traffic securely to Agent Platform via Application Default Credentials (ADC).

---

## 🛠️ Architecture Overview

```
┌───────────────────────────────┐
│     User Browser / Chat UI    │
└───────────────┬───────────────┘
                │ HTTP POST /chat (Same-Origin)
┌───────────────▼───────────────┐
│    Cloud Run FastAPI Proxy    │
│   (dataops-agent-frontend)    │
└───────────────┬───────────────┘
                │ A2A Protocol (ADC Auth)
┌───────────────▼───────────────┐
│  Agent Platform / Agent Engine│
│       (dataops-agent)         │
├───────────────┬───────────────┤
│ Memory Bank   │ Code Sandbox  │
│ (Vertex AI)   │ (Python Exec) │
└───────┬───────┴───────┬───────┘
        │               │
  ┌─────▼─────┐   ┌─────▼─────┐   ┌───────────┐   ┌───────────────┐
  │ Firestore │   │  RAG Engine│   │ GCS Bucket│   │ Gemini Image  │
  │ Data Store│   │  (Runbooks│   │ (Assets)  │   │  Generation   │
  └───────────┘   └───────────┘   └───────────┘   └───────────────┘
```

---

## 🔍 Example Troubleshooting Scenario: `etl-user-events-v2`

When investigating an incident on pipeline `etl-user-events-v2`, the agent performs an end-to-end diagnosis:

1. **Status Inspection (`get_pipeline_status`)**: Queries Firestore to identify the current state (`FAILED`) and the failing stage (`ingest_user_events.py` at line 42).
2. **Schema Diff Analysis (`compare_with_last_successful_run`)**: Compares the failed payload against the last successful run, uncovering a `KeyError: 'user_id'` caused by an upstream column rename from `user_id` to `account_id`.
3. **Runbook Grounding (`search_troubleshooting_runbook`)**: Retrieves operational procedures from the Vertex AI RAG corpus for column rename handling, recommending data semantic verification and transformation mapping updates.
4. **Visual Incident Diagramming (`generate_pipeline_incident_image`)**: Generates a visual DAG topology diagram highlighting the ingestion failure, uploads it to Cloud Storage, and renders a rich A2UI card in the chat UI.

---

## 💻 Local Development & Commands

### Prerequisites
- Python 3.10+ & `uv`
- `google-agents-cli` (`uv tool install google-agents-cli`)
- `gcloud` authenticated to GCP

### Running Locally

```bash
# 1. Install dependencies
agents-cli install

# 2. Launch ADK dev UI / Playground
agents-cli playground

# 3. Start local FastAPI frontend
cd frontend
export AGENT_ENGINE_RESOURCE_NAME="projects/574579030983/locations/us-east1/reasoningEngines/2956560378810597376"
export AGENT_DIRECTORY="app"
uv run python main.py
```

Open `http://localhost:8080` in your browser.

---

## ☁️ Deployment

### Deploying the Agent
```bash
agents-cli deploy --project qwiklabs-gcp-03-0814662de665 --no-confirm-project
```

### Deploying the Frontend to Cloud Run
```bash
cd frontend
gcloud run deploy dataops-agent-frontend \
  --source . \
  --region us-east1 \
  --project qwiklabs-gcp-03-0814662de665 \
  --allow-unauthenticated \
  --set-env-vars AGENT_ENGINE_RESOURCE_NAME="projects/574579030983/locations/us-east1/reasoningEngines/2956560378810597376",AGENT_DIRECTORY="app"
```

Cloud Run Service URL: `https://dataops-agent-frontend-574579030983.us-east1.run.app`
