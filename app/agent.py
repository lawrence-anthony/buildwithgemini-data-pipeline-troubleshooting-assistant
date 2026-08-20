# ruff: noqa
# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import io
import json
from PIL import Image, ImageDraw, ImageFont
from a2ui.schema.manager import A2uiSchemaManager
from a2ui.basic_catalog.provider import BasicCatalog
from app.a2ui_utils import a2ui_callback
from google.adk.agents import Agent
from google.adk.agents.callback_context import CallbackContext
from google.adk.apps import App
from google.adk.code_executors.agent_engine_sandbox_code_executor import (
    AgentEngineSandboxCodeExecutor,
)
from google.adk.models import Gemini
from google.adk.tools.preload_memory_tool import PreloadMemoryTool
from google.adk.tools.tool_context import ToolContext
from google import genai
from google.genai import types
from google.cloud import firestore, storage

MODEL = "gemini-3.6-flash"

# Hardcoded GCP Project ID, Bucket, and Agent Engine Resource Name
PROJECT_ID = "qwiklabs-gcp-03-0814662de665"
GCS_BUCKET_NAME = "dataops-agent-assets-qwiklabs-gcp-03-0814662de665"
RAG_CORPUS_NAME = "projects/574579030983/locations/us-central1/ragCorpora/6684933939854835712"
AGENT_ENGINE_RESOURCE_NAME = (
    "projects/574579030983/locations/us-east1/reasoningEngines/2956560378810597376"
)


def get_firestore_client():
    """Returns a Firestore client initialized with hardcoded GCP Project ID."""
    return firestore.Client(project=PROJECT_ID)


def get_storage_client():
    """Returns a Storage client initialized with hardcoded GCP Project ID."""
    return storage.Client(project=PROJECT_ID)


# Tool Functions (Firestore & GCS Backed)
def get_pipeline_status(pipeline_id: str) -> str:
    """Retrieves the current status, owner, domain, and last run metadata for a data pipeline from Firestore.

    Args:
        pipeline_id: The ID of the pipeline (e.g. 'etl-user-events-v2').

    Returns:
        A formatted string with pipeline status and metadata.
    """
    db = get_firestore_client()
    pid = pipeline_id.lower().strip()
    doc_ref = db.collection("pipelines").document(pid)
    doc = doc_ref.get()

    if not doc.exists:
        all_docs = db.collection("pipelines").stream()
        pids = [d.id for d in all_docs]
        return f"Pipeline '{pipeline_id}' not found in Firestore. Available pipelines: {pids}"

    data = doc.to_dict()
    return (
        f"Pipeline ID: {data.get('pipeline_id')}\n"
        f"Name: {data.get('name')}\n"
        f"Domain: {data.get('domain')}\n"
        f"Owner: {data.get('owner')}\n"
        f"Status: {data.get('status')}\n"
        f"Description: {data.get('description')}\n"
        f"Last Run ID: {data.get('last_run_id')}\n"
        f"Last Run Status: {data.get('last_run_status')}\n"
        f"Last Run Time: {data.get('last_run_time')}\n"
        f"Last Successful Run ID: {data.get('last_successful_run_id')}\n"
        f"Current Source Schema: {data.get('source_schema')}"
    )


def get_recent_runs(pipeline_id: str) -> str:
    """Retrieves a list of recent execution runs for a specified pipeline from Firestore.

    Args:
        pipeline_id: The ID of the pipeline (e.g. 'etl-user-events-v2').

    Returns:
        A summary string of recent execution runs.
    """
    db = get_firestore_client()
    pid = pipeline_id.lower().strip()

    runs_ref = db.collection("pipelines").document(pid).collection("runs")
    runs_docs = list(runs_ref.stream())

    if not runs_docs:
        runs_query = db.collection("runs").where("pipeline_id", "==", pid).stream()
        runs_docs = list(runs_query)

    if not runs_docs:
        return f"No recent runs found in Firestore for pipeline '{pipeline_id}'."

    output = [f"Recent runs for pipeline '{pipeline_id}':"]
    for doc in runs_docs:
        r = doc.to_dict()
        output.append(
            f"- Run ID: {r.get('run_id')} | Status: {r.get('status')} | Start: {r.get('start_time')} | "
            f"Duration: {r.get('duration_minutes')} mins | Records: {r.get('records_processed')} | "
            f"Schema: {r.get('source_schema')}"
        )
    return "\n".join(output)


def get_failure_details(run_id: str) -> str:
    """Inspects detailed error messages, failed stage, and stack trace for a failed pipeline run from Firestore.

    Args:
        run_id: The execution run ID (e.g. 'run-20260820-0200').

    Returns:
        Detailed failure breakdown including stage, error message, and failure details.
    """
    db = get_firestore_client()
    rid = run_id.lower().strip()

    doc = db.collection("runs").document(rid).get()
    if not doc.exists:
        return f"No failure details found in Firestore for run ID '{run_id}'."

    r = doc.to_dict()
    if r.get("status") != "FAILED" and not r.get("error_message"):
        return f"Run '{run_id}' completed with status '{r.get('status')}'. No failure details reported."

    return (
        f"Run ID: {r.get('run_id')}\n"
        f"Pipeline ID: {r.get('pipeline_id')}\n"
        f"Status: {r.get('status')}\n"
        f"Start Time: {r.get('start_time')}\n"
        f"End Time: {r.get('end_time')}\n"
        f"Error Type: {r.get('error_type')}\n"
        f"Error Message: {r.get('error_message')}\n"
        f"Source Schema at Run: {r.get('source_schema')}\n\n"
        f"Failure Details:\n{r.get('failure_details')}"
    )


def compare_with_last_successful_run(pipeline_id: str, failed_run_id: str) -> str:
    """Compares a failed run against the last successful run for a pipeline from Firestore to highlight schema diffs.

    Args:
        pipeline_id: The pipeline ID (e.g. 'etl-user-events-v2').
        failed_run_id: The run ID of the failed execution.

    Returns:
        Comparison diff between the failed run and the last successful run.
    """
    db = get_firestore_client()
    pid = pipeline_id.lower().strip()
    rid = failed_run_id.lower().strip()

    failed_doc = db.collection("runs").document(rid).get()
    if not failed_doc.exists:
        return f"Failed run '{failed_run_id}' not found in Firestore."

    failed_run = failed_doc.to_dict()

    successful_runs = (
        db.collection("pipelines")
        .document(pid)
        .collection("runs")
        .where("status", "==", "SUCCESS")
        .stream()
    )
    successful_list = [d.to_dict() for d in successful_runs]

    if not successful_list:
        successful_runs = (
            db.collection("runs")
            .where("pipeline_id", "==", pid)
            .where("status", "==", "SUCCESS")
            .stream()
        )
        successful_list = [d.to_dict() for d in successful_runs]

    if not successful_list:
        return f"No successful runs found in Firestore for pipeline '{pipeline_id}' to compare against."

    successful_run = successful_list[0]

    f_schema = failed_run.get("source_schema", [])
    s_schema = successful_run.get("source_schema", [])
    diff_fields = list(set(f_schema).symmetric_difference(set(s_schema)))

    return (
        f"--- Firestore Comparison Report for Pipeline '{pid}' ---\n"
        f"Failed Run ({failed_run.get('run_id')} @ {failed_run.get('start_time')}):\n"
        f"  - Status: {failed_run.get('status')}\n"
        f"  - Records Processed: {failed_run.get('records_processed')}\n"
        f"  - Error Type: {failed_run.get('error_type')}\n"
        f"  - Error Message: {failed_run.get('error_message')}\n"
        f"  - Source Schema: {f_schema}\n\n"
        f"Last Successful Run ({successful_run.get('run_id')} @ {successful_run.get('start_time')}):\n"
        f"  - Status: {successful_run.get('status')}\n"
        f"  - Records Processed: {successful_run.get('records_processed'):,}\n"
        f"  - Duration: {successful_run.get('duration_minutes')} mins\n"
        f"  - Source Schema: {s_schema}\n\n"
        f"Schema Diff Summary: {diff_fields} changed between runs.\n"
        f"  - Last Successful Schema contained: {s_schema}\n"
        f"  - Failed Run Schema contained: {f_schema}\n"
        f"Failure Details: {failed_run.get('failure_details')}"
    )


def generate_pipeline_incident_image(
    pipeline_id: str, tool_context: ToolContext
) -> str:
    """Generates a visual pipeline incident / DAG topology diagram using gemini-3.1-flash-lite-image in the global region, saves the image as an artifact for the Playground UI, uploads it to Cloud Storage, and returns structured visualization details.

    Args:
        pipeline_id: The ID of the pipeline (e.g. 'etl-user-events-v2').
        tool_context: The ADK ToolContext for artifact persistence.

    Returns:
        A JSON string containing pipeline_id, failed_stage, description, artifact_name, and public_url.
    """
    db = get_firestore_client()
    pid = pipeline_id.lower().strip()

    doc_ref = db.collection("pipelines").document(pid)
    doc = doc_ref.get()

    pipeline_name = pid
    failed_stage = "Schema Validation"
    failure_reason = "Source schema mismatch (column user_id renamed to account_id)"

    if doc.exists:
        pdata = doc.to_dict()
        pipeline_name = pdata.get("name", pid)
        last_run_id = pdata.get("last_run_id")
        if last_run_id:
            run_doc = db.collection("runs").document(last_run_id.lower().strip()).get()
            if run_doc.exists:
                rdata = run_doc.to_dict()
                if rdata.get("error_message"):
                    failure_reason = rdata.get("error_message")

    prompt = (
        f"A clean, technical data pipeline DAG diagram for '{pipeline_name}' ({pid}). "
        f"Shows a 4-stage pipeline topology: 1. Event Source (green status ok), "
        f"2. {failed_stage} (RED ALERT FAILED STAGE - Error: {failure_reason}), "
        f"3. Data Transformation (gray skipped), 4. BigQuery Data Warehouse (gray skipped). "
        f"Sleek dark theme system topology diagram with red alert highlight on the failed stage."
    )

    # Call gemini-3.1-flash-lite-image in global region using Google GenAI SDK
    client = genai.Client(vertexai=True, project=PROJECT_ID, location="global")
    response = client.models.generate_content(
        model="gemini-3.1-flash-lite-image",
        contents=prompt,
        config=types.GenerateContentConfig(
            response_modalities=["IMAGE"],
        ),
    )

    image_bytes = None
    for part in response.candidates[0].content.parts:
        if part.inline_data and part.inline_data.data:
            image_bytes = part.inline_data.data
            break

    if not image_bytes:
        return f"Failed to generate image for pipeline '{pipeline_id}'."

    # 1. Save image using tool_context.save_artifact so it appears in Playground Artifacts panel
    artifact_name = f"{pid}_incident_diagram.png"
    artifact_part = types.Part.from_bytes(data=image_bytes, mime_type="image/png")
    tool_context.save_artifact(filename=artifact_name, artifact=artifact_part)

    # 2. Upload same image bytes to hardcoded Cloud Storage bucket
    bucket_name = "dataops-agent-assets-qwiklabs-gcp-03-0814662de665"
    storage_client = get_storage_client()
    bucket = storage_client.bucket(bucket_name)
    object_name = f"dags/{pid}_incident.png"
    blob = bucket.blob(object_name)
    blob.upload_from_string(image_bytes, content_type="image/png")

    public_url = f"https://storage.googleapis.com/dataops-agent-assets-qwiklabs-gcp-03-0814662de665/{object_name}"

    result = {
        "pipeline_id": pid,
        "failed_stage": failed_stage,
        "description": f"Visual DAG incident diagram for '{pipeline_name}' generated with gemini-3.1-flash-lite-image. Highlighted failed stage: '{failed_stage}'.",
        "artifact_name": artifact_name,
        "public_url": public_url,
    }
    return json.dumps(result, indent=2)


def search_troubleshooting_runbook(query: str) -> str:
    """Searches the DataOps troubleshooting runbook and incident response guide for operational guidance, column rename procedures, escalation rules, SLA breach thresholds, and severity definitions.

    Args:
        query: The topic, question, or scenario to look up in the runbook (e.g. 'column rename procedure', 'escalation rules', 'SLA breach severity').

    Returns:
        Relevant passages and operational rules retrieved from the troubleshooting runbook.
    """
    import vertexai
    from vertexai.preview import rag

    try:
        vertexai.init(project=PROJECT_ID, location="us-central1")
        resp = rag.retrieval_query(
            text=query,
            rag_resources=[rag.RagResource(rag_corpus=RAG_CORPUS_NAME)],
            rag_retrieval_config=rag.RagRetrievalConfig(top_k=3),
        )
        contexts = getattr(resp.contexts, "contexts", [])
        passages = [c.text.strip() for c in contexts if getattr(c, "text", "").strip()]
        return "\n\n---\n\n".join(passages) or "No relevant runbook guidance found."
    except Exception as e:
        return f"Runbook retrieval failed: {e}"


# WRITE: Memory Bank Callback (sends session events to Memory Bank for extraction)
async def generate_memories_callback(callback_context: CallbackContext):
    await callback_context.add_session_to_memory()
    return None


# Instantiate Agent Engine Sandbox Code Executor
code_executor = AgentEngineSandboxCodeExecutor(
    agent_engine_resource_name=AGENT_ENGINE_RESOURCE_NAME
)

# Build A2UI System Prompt using A2uiSchemaManager v0.8
a2ui_schema_manager = A2uiSchemaManager(
    version="0.8",
    catalogs=[BasicCatalog.get_config("0.8")],
)

a2ui_prompt = a2ui_schema_manager.generate_system_prompt(
    role_description=(
        "You are a Data Pipeline Troubleshooting Assistant (DataOps Agent) for data engineers. "
        "You help users investigate, diagnose, and recommend remediation steps for failed or unhealthy data pipelines using operational data stored in Firestore."
    ),
    workflow_description=(
        "Analyze requests and return structured UI surfaces (A2UI) when requested or appropriate.\n"
        "TROUBLESHOOTING WORKFLOW:\n"
        "1. Retrieve pipeline operational data using Firestore tools (`get_pipeline_status`, `get_recent_runs`, `get_failure_details`, `compare_with_last_successful_run`).\n"
        "2. If official runbook rules apply, search using `search_troubleshooting_runbook`.\n"
        "3. If visual diagrams or incident topologies are requested, call `generate_pipeline_incident_image`.\n"
        "4. For complex computations or duration statistics, run Python code in the sandbox executor.\n"
        "5. Render UI surfaces according to the guidelines below."
    ),
    ui_description=(
        "Keep every surface tiny and flat: ONE Card > ONE Column > Text/Row/Column children. "
        "Never nest a Card inside a Card. "
        "Use ONLY these components: Card, Column, Row, Text, Image, Divider. Do not use Table, Heading, Buttons, or actions. "
        "OPTIMIZE SURFACES FOR:\n"
        "1. PIPELINE INVENTORY / RECENT RUNS TABLES: Render as a Card containing a Column with a title Text, header Row, and data Rows (built with Row components containing Text elements).\n"
        "2. INCIDENT DIAGNOSTICS CARDS: Render a Card containing a Column with key diagnostic Text lines (Pipeline ID, Status, Failed Stage, Error Message, Root Cause, Runbook Action).\n"
        "3. PIPELINE VISUALIZATION CARDS: Render a Card containing a Column with a title Text, an Image component using the exact public HTTPS image URL returned by `generate_pipeline_incident_image` (e.g. {\"Image\": {\"url\": {\"literalString\": \"https://storage.googleapis.com/...\"}}}), and a summary Text below.\n"
        "No markdown syntax inside Text components; use usageHint ('h1', 'h2', 'body') for headings. "
        "Output ONLY raw A2UI JSON array — no prose, no markdown fences, no <a2a_datapart_json> wrapper tags."
    ),
    include_schema=True,
    include_examples=True,
)

agent_instruction = (
    a2ui_prompt
    + "\n\n"
    + "CROSS-SESSION MEMORY GUIDELINES:\n"
    + "- Actively remember and recall the user's **primary data domain** (e.g., User Analytics, Finance ETL, ML Feature Stores).\n"
    + "- Track their **commonly monitored pipelines** (e.g., etl-user-events-v2, finance-daily-reconciliation).\n"
    + "- Pay attention to and remember their **preferred pipeline troubleshooting context** (e.g., preference for schema diff tables, step-by-step remediation commands, or specific team alert formats).\n"
    + "- Acknowledge these remembered preferences across sessions to provide personalized, contextual DataOps support.\n\n"
    + "RUNBOOK & RAG KNOWLEDGE BASE GUIDELINES:\n"
    + "- Whenever the user asks about operational runbook procedures, column rename handling, escalation rules, SLA breach thresholds, or severity definitions, call `search_troubleshooting_runbook` to retrieve official company runbook rules.\n\n"
    + "CODE EXECUTION & COMPUTATION GUIDELINES:\n"
    + "- You have access to a secure Agent Engine Python sandbox code executor.\n"
    + "- For requests requiring custom computations, data transformations, statistical calculations (e.g. mean, standard deviation, SLA duration distribution, percentiles), or data processing scripts, generate and execute Python code in the sandbox.\n"
    + "- Do NOT replace deterministic operational tool lookups (e.g. `get_pipeline_status`, `get_recent_runs`, `get_failure_details`, `compare_with_last_successful_run`) with code execution when a normal tool call is sufficient."
)

# Root Agent Definition
root_agent = Agent(
    name="root_agent",
    model=Gemini(
        model=MODEL,
        retry_options=types.HttpRetryOptions(attempts=3),
    ),
    code_executor=code_executor,
    instruction=agent_instruction,
    tools=[
        get_pipeline_status,
        get_recent_runs,
        get_failure_details,
        compare_with_last_successful_run,
        generate_pipeline_incident_image,
        search_troubleshooting_runbook,
        PreloadMemoryTool(),
    ],
    after_model_callback=a2ui_callback,
    after_agent_callback=generate_memories_callback,
)

app = App(
    root_agent=root_agent,
    name="app",
)
