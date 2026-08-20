#!/usr/bin/env python3
"""Seed script for populating Firestore with mock data pipeline operational data.

Target GCP Project: qwiklabs-gcp-03-0814662de665 (hardcoded for Agent Platform compatibility).
"""

import sys
from google.cloud import firestore

PROJECT_ID = "qwiklabs-gcp-03-0814662de665"

PIPELINES_DATA = [
    {
        "pipeline_id": "etl-user-events-v2",
        "name": "User Events ETL v2",
        "domain": "User Analytics",
        "owner": "data-team-alpha@corp.com",
        "status": "FAILED",
        "last_run_id": "run-20260820-0200",
        "last_run_status": "FAILED",
        "last_run_time": "2026-08-20T02:00:00Z",
        "last_successful_run_id": "run-20260819-0200",
        "source_schema": ["account_id", "event_type", "timestamp", "payload_data"],
        "description": "Ingests raw streaming user web and app events into the analytics data warehouse.",
        "stages": [
            {"name": "Ingestion Source", "status": "SUCCESS"},
            {"name": "Schema Validation", "status": "FAILED", "error": "KeyError: 'user_id'"},
            {"name": "Transformation", "status": "SKIPPED"},
            {"name": "BigQuery Target", "status": "SKIPPED"},
        ],
    },
    {
        "pipeline_id": "finance-daily-reconciliation",
        "name": "Finance Daily Reconciliation",
        "domain": "Finance ETL",
        "owner": "fin-eng@corp.com",
        "status": "SUCCESS",
        "last_run_id": "run-20260820-0130",
        "last_run_status": "SUCCESS",
        "last_run_time": "2026-08-20T01:30:00Z",
        "last_successful_run_id": "run-20260820-0130",
        "source_schema": ["transaction_id", "amount", "currency", "timestamp"],
        "description": "Daily batch job reconciling multi-gateway financial transactions.",
        "stages": [
            {"name": "Gateway Ingest", "status": "SUCCESS"},
            {"name": "Reconciliation", "status": "SUCCESS"},
            {"name": "Audit Target", "status": "SUCCESS"},
        ],
    },
    {
        "pipeline_id": "ml-churn-feature-store",
        "name": "ML Churn Feature Store Sync",
        "domain": "User Analytics",
        "owner": "mlops@corp.com",
        "status": "RUNNING",
        "last_run_id": "run-20260820-0315",
        "last_run_status": "RUNNING",
        "last_run_time": "2026-08-20T03:15:00Z",
        "last_successful_run_id": "run-20260819-0315",
        "source_schema": ["user_id", "session_count", "churn_score", "last_active"],
        "description": "Hourly sync of customer behavioral features to the online ML feature store.",
        "stages": [
            {"name": "Feature Extraction", "status": "SUCCESS"},
            {"name": "Feature Store Sync", "status": "RUNNING"},
        ],
    },
]

RUNS_DATA = [
    # etl-user-events-v2 runs
    {
        "run_id": "run-20260820-0200",
        "pipeline_id": "etl-user-events-v2",
        "status": "FAILED",
        "start_time": "2026-08-20T02:00:00Z",
        "end_time": "2026-08-20T02:01:30Z",
        "duration_minutes": 1.5,
        "records_processed": 0,
        "source_schema": ["account_id", "event_type", "timestamp", "payload_data"],
        "error_type": "SchemaValidationError",
        "error_message": "KeyError: 'user_id' not found in source JSON payload. Available keys: ['account_id', 'event_type', 'timestamp', 'payload_data']",
        "failure_details": (
            "ValidationError: Source schema change detected during ingestion step in ingest_user_events.py line 42 "
            "(user_id = record['user_id']). Downstream transformation expected field 'user_id', but upstream producer "
            "renamed the column to 'account_id' between runs."
        ),
    },
    {
        "run_id": "run-20260819-0200",
        "pipeline_id": "etl-user-events-v2",
        "status": "SUCCESS",
        "start_time": "2026-08-19T02:00:00Z",
        "end_time": "2026-08-19T02:14:12Z",
        "duration_minutes": 14.2,
        "records_processed": 1450000,
        "source_schema": ["user_id", "event_type", "timestamp", "payload_data"],
        "error_type": None,
        "error_message": None,
        "failure_details": None,
    },
    {
        "run_id": "run-20260818-0200",
        "pipeline_id": "etl-user-events-v2",
        "status": "SUCCESS",
        "start_time": "2026-08-18T02:00:00Z",
        "end_time": "2026-08-18T02:13:48Z",
        "duration_minutes": 13.8,
        "records_processed": 1420000,
        "source_schema": ["user_id", "event_type", "timestamp", "payload_data"],
        "error_type": None,
        "error_message": None,
        "failure_details": None,
    },
    # finance-daily-reconciliation runs
    {
        "run_id": "run-20260820-0130",
        "pipeline_id": "finance-daily-reconciliation",
        "status": "SUCCESS",
        "start_time": "2026-08-20T01:30:00Z",
        "end_time": "2026-08-20T01:45:00Z",
        "duration_minutes": 15.0,
        "records_processed": 85000,
        "source_schema": ["transaction_id", "amount", "currency", "timestamp"],
        "error_type": None,
        "error_message": None,
        "failure_details": None,
    },
    # ml-churn-feature-store runs
    {
        "run_id": "run-20260820-0315",
        "pipeline_id": "ml-churn-feature-store",
        "status": "RUNNING",
        "start_time": "2026-08-20T03:15:00Z",
        "end_time": None,
        "duration_minutes": 5.0,
        "records_processed": 12000,
        "source_schema": ["user_id", "session_count", "churn_score", "last_active"],
        "error_type": None,
        "error_message": None,
        "failure_details": None,
    },
]


def seed():
    print(f"Connecting to Firestore database with hardcoded project '{PROJECT_ID}'...")
    db = firestore.Client(project=PROJECT_ID)

    print("Seeding 'pipelines' collection...")
    for p in PIPELINES_DATA:
        pid = p["pipeline_id"]
        doc_ref = db.collection("pipelines").document(pid)
        doc_ref.set(p)
        print(f"  ✓ Seeded pipeline: {pid}")

    print("Seeding 'runs' collection and subcollections...")
    for r in RUNS_DATA:
        rid = r["run_id"]
        pid = r["pipeline_id"]
        
        # 1. Top-level runs collection
        db.collection("runs").document(rid).set(r)
        
        # 2. Subcollection under pipeline: pipelines/{pid}/runs/{rid}
        db.collection("pipelines").document(pid).collection("runs").document(rid).set(r)
        print(f"  ✓ Seeded run: {rid} (Pipeline: {pid})")

    print("\n✅ Firestore seeding complete successfully!")


if __name__ == "__main__":
    try:
        seed()
    except Exception as e:
        print(f"❌ Error seeding Firestore: {e}", file=sys.stderr)
        sys.exit(1)
