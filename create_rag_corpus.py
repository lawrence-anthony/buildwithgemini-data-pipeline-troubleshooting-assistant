#!/usr/bin/env python3
"""Create a serverless Vertex AI RAG corpus and import the DataOps troubleshooting runbook."""

import sys
import vertexai
from vertexai.preview import rag
from vertexai.preview.rag.utils import resources as rr

PROJECT_ID = "qwiklabs-gcp-03-0814662de665"
LOCATION = "us-central1"  # Serverless RAG Engine is us-central1
GCS_PATH = "gs://dataops-agent-assets-qwiklabs-gcp-03-0814662de665/rag/dataops_troubleshooting_runbook.txt"

PARSING_PROMPT = (
    "Extract all operational procedures, escalation guidelines, SLA breach rules, and step-by-step troubleshooting actions for data pipeline failures."
)

def create_and_index():
    print(f"Initializing Vertex AI RAG Engine in {LOCATION} (Serverless Mode)...")
    vertexai.init(project=PROJECT_ID, location=LOCATION)

    cfg = f"projects/{PROJECT_ID}/locations/{LOCATION}/ragEngineConfig"
    try:
        rag.update_rag_engine_config(
            rag_engine_config=rag.RagEngineConfig(
                name=cfg,
                rag_managed_db_config=rag.RagManagedDbConfig(mode=rr.Serverless()),
            )
        )
        print("✓ Serverless RAG Engine config updated.")
    except Exception as e:
        print(f"Note on RAG Engine config update: {e}")

    print("Creating RAG corpus 'dataops-runbook-corpus'...")
    corpus = rag.create_corpus(
        display_name="dataops-runbook-corpus",
        embedding_model_config=rag.EmbeddingModelConfig(
            publisher_model="publishers/google/models/text-embedding-005"
        ),
    )
    corpus_name = corpus.name
    print(f"✓ Corpus created: {corpus_name}")

    print(f"Importing document from {GCS_PATH}...")
    resp = rag.import_files(
        corpus_name=corpus_name,
        paths=[GCS_PATH],
        transformation_config=rag.TransformationConfig(
            chunking_config=rag.ChunkingConfig(chunk_size=512, chunk_overlap=100)
        ),
        llm_parser=rag.LlmParserConfig(
            model_name="gemini-2.5-flash",
            custom_parsing_prompt=PARSING_PROMPT,
        ),
    )
    print(f"✓ Document import complete. Imported count: {getattr(resp, 'imported_rag_files_count', 1)}")
    print(f"\nFinal Corpus Resource Name:\n{corpus_name}")

if __name__ == "__main__":
    create_and_index()
