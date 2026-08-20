"""Minimal FastAPI proxy for a deployed A2A agent (Agent Runtime, agents-cli 1.1.0+).

The browser talks ONLY to this proxy (same origin, no CORS, no GCP creds in the
browser). The proxy authenticates with Application Default Credentials and
forwards chat to the deployed agent over the A2A protocol, returning replies as
structured parts the chat UI knows how to show:

  * {"kind": "text", "text": ...}  -> a normal chat bubble
  * {"kind": "a2ui", "data": ...}  -> one A2UI message (beginRendering /
    surfaceUpdate); static/index.html renders these as a card.
"""

import json
import os
import uuid

import google.auth
import google.auth.transport.requests
import httpx
from a2a.client import ClientConfig, ClientFactory
from a2a.types import (
    AgentCard,
    Message,
    Part,
    Role,
    SendMessageRequest,
)
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from google.protobuf.json_format import MessageToDict, ParseDict

RESOURCE = os.environ.get(
    "AGENT_ENGINE_RESOURCE_NAME",
    "projects/574579030983/locations/us-east1/reasoningEngines/2956560378810597376",
)
# The agent's app directory (matches agent_directory in agents-cli-manifest.yaml).
AGENT_DIRECTORY = os.environ.get("AGENT_DIRECTORY", "app")
# Location is embedded in the resource name: projects/<p>/locations/<loc>/reasoningEngines/<id>.
LOCATION = RESOURCE.split("/locations/")[1].split("/")[0]

# A2A endpoint for an Agent Runtime deployment, via the Agent Engine HTTP
# passthrough. The card lives at the well-known path under this base.
A2A_BASE = (
    f"https://{LOCATION}-aiplatform.googleapis.com/reasoningEngines/v1/"
    f"{RESOURCE}/api/a2a/{AGENT_DIRECTORY}"
)
A2A_CARD_URL = f"{A2A_BASE}/.well-known/agent-card.json"

# The agent tags its A2UI data parts with this mime type.
_A2UI_MIME = "application/json+a2ui"

# One set of ADC credentials, refreshed per request (access tokens expire ~1h).
_creds, _ = google.auth.default(
    scopes=["https://www.googleapis.com/auth/cloud-platform"]
)


def _auth_headers() -> dict[str, str]:
    _creds.refresh(google.auth.transport.requests.Request())
    return {
        "Authorization": f"Bearer {_creds.token}",
        "Content-Type": "application/json",
        "X-Goog-User-Project": "qwiklabs-gcp-03-0814662de665",
    }


app = FastAPI()


@app.exception_handler(Exception)
async def _json_errors(request: Request, exc: Exception):
    return JSONResponse(
        status_code=200,
        content={
            "parts": [{"kind": "text", "text": f"Error: {type(exc).__name__}: {exc}"}]
        },
    )


# Reuse ONE A2A context per user so the agent remembers the conversation.
_contexts: dict[str, str] = {}
# Cache the agent card after the first fetch.
_card: AgentCard | None = None


def _build_agent_card(data: dict) -> AgentCard:
    data["url"] = A2A_BASE
    try:
        if hasattr(AgentCard, "model_validate"):
            try:
                return AgentCard.model_validate(data)
            except Exception:
                return AgentCard.model_construct(**data)
        elif hasattr(AgentCard, "parse_obj"):
            try:
                return AgentCard.parse_obj(data)
            except Exception:
                return AgentCard.construct(**data)
        else:
            return AgentCard(**data)
    except Exception:
        try:
            return ParseDict(data, AgentCard(), ignore_unknown_fields=True)
        except Exception:
            return AgentCard()


async def _get_card(client: httpx.AsyncClient) -> AgentCard:
    global _card
    if _card is None:
        resp = await client.get(A2A_CARD_URL)
        resp.raise_for_status()
        _card = _build_agent_card(resp.json())
    return _card


def _extract_parts(parts: list) -> list[dict]:
    out: list[dict] = []
    for p in parts:
        d = None
        if hasattr(p, "DESCRIPTOR") or hasattr(type(p), "DESCRIPTOR"):
            try:
                d = MessageToDict(p, preserving_proto_field_name=True)
            except Exception:
                pass
        elif hasattr(p, "model_dump"):
            try:
                d = p.model_dump()
            except Exception:
                pass
        elif isinstance(p, dict):
            d = p

        if d is not None:
            text = d.get("text", "")
            data = d.get("data")
            file_obj = d.get("file")

            if text:
                out.append({"kind": "text", "text": text})
            elif data is not None:
                meta = d.get("metadata") or {}
                mime = meta.get("mimeType") or meta.get("mime_type")

                actual_data = data
                if isinstance(data, dict) and "data" in data:
                    inner_meta = data.get("metadata") or {}
                    if inner_meta.get("mimeType") == _A2UI_MIME or inner_meta.get("mime_type") == _A2UI_MIME:
                        mime = _A2UI_MIME
                    actual_data = data.get("data")

                if mime == _A2UI_MIME or (isinstance(actual_data, (str, dict)) and ("beginRendering" in str(actual_data) or "surfaceUpdate" in str(actual_data))):
                    if isinstance(actual_data, (dict, list)):
                        out.append({"kind": "a2ui", "data": actual_data})
                    elif isinstance(actual_data, (bytes, bytearray)):
                        try:
                            out.append({"kind": "a2ui", "data": json.loads(actual_data.decode("utf-8"))})
                        except Exception:
                            out.append({"kind": "a2ui", "data": actual_data.decode("utf-8")})
                    else:
                        try:
                            out.append({"kind": "a2ui", "data": json.loads(str(actual_data))})
                        except Exception:
                            out.append({"kind": "a2ui", "data": str(actual_data)})
                elif isinstance(actual_data, (bytes, bytearray)):
                    try:
                        out.append({"kind": "text", "text": actual_data.decode("utf-8")})
                    except Exception:
                        pass
                elif isinstance(actual_data, str):
                    out.append({"kind": "text", "text": actual_data})
            elif file_obj and isinstance(file_obj, dict) and file_obj.get("uri"):
                out.append({"kind": "text", "text": file_obj["uri"]})
            continue

        # Object attribute fallback
        root = getattr(p, "root", p)
        text = getattr(root, "text", "")
        data = getattr(root, "data", None)
        file_obj = getattr(root, "file", None)

        if text:
            out.append({"kind": "text", "text": str(text)})
        elif data is not None:
            meta = getattr(root, "metadata", None) or {}
            mime = meta.get("mimeType") if isinstance(meta, dict) else getattr(meta, "mime_type", None)

            actual_data = data
            if isinstance(data, dict) and "data" in data:
                actual_data = data.get("data")

            if mime == _A2UI_MIME or (isinstance(actual_data, (str, dict)) and ("beginRendering" in str(actual_data) or "surfaceUpdate" in str(actual_data))):
                if isinstance(actual_data, (dict, list)):
                    out.append({"kind": "a2ui", "data": actual_data})
                elif isinstance(actual_data, (bytes, bytearray)):
                    try:
                        out.append({"kind": "a2ui", "data": json.loads(actual_data.decode("utf-8"))})
                    except Exception:
                        out.append({"kind": "a2ui", "data": actual_data.decode("utf-8")})
                else:
                    try:
                        out.append({"kind": "a2ui", "data": json.loads(str(actual_data))})
                    except Exception:
                        out.append({"kind": "a2ui", "data": str(actual_data)})
            elif isinstance(actual_data, (bytes, bytearray)):
                try:
                    out.append({"kind": "text", "text": actual_data.decode("utf-8")})
                except Exception:
                    pass
            elif isinstance(actual_data, str):
                out.append({"kind": "text", "text": actual_data})
        elif file_obj is not None:
            uri = getattr(file_obj, "uri", None)
            if uri:
                out.append({"kind": "text", "text": str(uri)})
    return out


def _build_message(text: str, context_id: str | None = None) -> Message:
    role_val = getattr(Role, "ROLE_USER", getattr(Role, "user", "user"))
    part_obj = Part(text=text) if not hasattr(Part, "root") else Part(root={"text": text})
    try:
        return Message(
            message_id=str(uuid.uuid4()),
            role=role_val,
            parts=[part_obj],
            context_id=context_id if context_id else "",
        )
    except Exception:
        if hasattr(Message, "model_construct"):
            return Message.model_construct(
                message_id=str(uuid.uuid4()),
                role=role_val,
                parts=[part_obj],
                context_id=context_id if context_id else "",
            )
        raise


def _build_request(msg: Message) -> SendMessageRequest:
    try:
        return SendMessageRequest(message=msg)
    except Exception:
        if hasattr(SendMessageRequest, "model_construct"):
            return SendMessageRequest.model_construct(message=msg)
        raise


@app.post("/chat")
async def chat(req: Request):
    body = await req.json()
    message = body.get("message", "")
    user_id = body.get("user_id") or "web-user"
    parts: list[dict] = []

    async with httpx.AsyncClient(headers=_auth_headers(), timeout=120) as client:
        card = await _get_card(client)
        factory = ClientFactory(ClientConfig(httpx_client=client))
        a2a_client = factory.create(card)

        context_id = _contexts.get(user_id)
        msg = _build_message(message, context_id)

        last_task = None
        got_artifact_update = False

        async def _stream_events():
            try:
                async for evt in a2a_client.send_message(_build_request(msg)):
                    yield evt
            except Exception:
                async for evt in a2a_client.send_message(msg):
                    yield evt

        async for event in _stream_events():
            # If event is a tuple (task, update)
            if isinstance(event, tuple):
                task, update = event
                if task is not None:
                    last_task = task
                    if getattr(task, "context_id", None):
                        _contexts[user_id] = task.context_id
                if getattr(update, "artifact", None):
                    art = getattr(update, "artifact")
                    if getattr(art, "parts", None):
                        got_artifact_update = True
                        parts.extend(_extract_parts(art.parts))
            else:
                # Check for task / context_id update
                task = getattr(event, "task", None)
                if task is not None:
                    last_task = task
                    if getattr(task, "context_id", None):
                        _contexts[user_id] = task.context_id

                # Check for artifact_update event
                artifact_update = getattr(event, "artifact_update", None)
                if artifact_update is not None:
                    if getattr(event, "context_id", None):
                        _contexts[user_id] = event.context_id
                    artifact = getattr(artifact_update, "artifact", None)
                    if artifact and getattr(artifact, "parts", None):
                        got_artifact_update = True
                        parts.extend(_extract_parts(artifact.parts))

        # Fallback if no artifact_update event was yielded
        if not got_artifact_update and last_task is not None:
            for artifact in (getattr(last_task, "artifacts", None) or []):
                parts.extend(_extract_parts(getattr(artifact, "parts", [])))
            if not parts and getattr(last_task, "history", None):
                for h in last_task.history:
                    if getattr(h, "role", None) in ("ROLE_AGENT", "agent", 2) and getattr(h, "parts", None):
                        parts.extend(_extract_parts(h.parts))

    if not parts:
        parts = [{"kind": "text", "text": "(The agent didn't return a reply.)"}]
    return JSONResponse({"parts": parts})


# Serve the chat UI (keep this mount last so /chat wins).
static_dir = "frontend/static" if os.path.exists("frontend/static") else "static"
app.mount("/", StaticFiles(directory=static_dir, html=True), name="static")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", 8080)))
