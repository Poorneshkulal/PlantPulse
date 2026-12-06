"""Automated tests for PlantPulse SOP RAG, Safety Read-Back Gate, FastAPI & WebSocket bridge."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

import app as plantpulse_app
from sop_kb import normalize_error_code, search_sops
from ticketing import TicketStore


def test_error_code_normalization_and_cross_language_rag() -> None:
    assert normalize_error_code("e402") == "E-402"
    assert normalize_error_code("error 108") == "E-108"

    hinglish_res = search_sops("Bhai spindle garam ho raha hai aur coolant kam aa raha hai")
    assert hinglish_res["matched"] is True
    assert hinglish_res["results"][0]["error_code"] == "E-402"

    kannada_res = search_sops("CNC axis vibration aagtide kampa")
    assert kannada_res["matched"] is True
    assert kannada_res["results"][0]["error_code"] == "E-108"


def test_safety_readback_gate_and_spare_part_reservation(tmp_path: Path) -> None:
    store = TicketStore(storage_path=tmp_path / "tickets.json")

    pending = store.create_maintenance_ticket(
        machine_id="CNC-LINE2-VF4",
        error_code="E-402",
        issue_summary="Coolant pressure dropped below 1.8 bar",
        priority="HIGH",
        spare_part_sku="SKU-COOL-402-PUMP",
        operator_confirmed=False,
    )
    assert pending["status"] == "CONFIRMATION_REQUIRED"
    assert pending["ticket_created"] is False
    assert store.list_tickets() == []

    created = store.create_maintenance_ticket(
        machine_id="CNC-LINE2-VF4",
        error_code="E-402",
        issue_summary="Coolant pressure dropped below 1.8 bar",
        priority="HIGH",
        spare_part_sku="SKU-COOL-402-PUMP",
        operator_confirmed=True,
        confirmation_phrase="Haan confirm karo",
    )
    assert created["status"] == "CREATED"
    assert created["ticket_created"] is True
    ticket = created["ticket"]
    assert ticket["jira_key"].startswith("PLANT-")
    assert ticket["sap_work_order"].startswith("SAP-WO-")
    assert ticket["safety_readback_verified"] is True
    assert ticket["spare_part"]["status"] == "RESERVED_FOR_DISPATCH"
    assert ticket["spare_part"]["remaining_stock"] == 3


def test_fastapi_routes_and_gemini_tool_schema(tmp_path: Path, monkeypatch) -> None:
    test_store = TicketStore(storage_path=tmp_path / "api_tickets.json")
    monkeypatch.setattr(plantpulse_app, "ticket_store", test_store)

    tools = plantpulse_app.build_gemini_tools()
    assert len(tools) == 1
    decl_names = [d.name for d in tools[0].function_declarations]
    assert decl_names == ["lookup_machine_manual", "create_maintenance_ticket"]

    client = TestClient(plantpulse_app.app)

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["service"] == "PlantPulse"
    assert health.json()["model"] == "gemini-3.8-live"

    index_resp = client.get("/")
    assert index_resp.status_code == 200
    assert "PlantPulse" in index_resp.text

    sops_resp = client.get("/api/sops/search?q=coolant+kam")
    assert sops_resp.status_code == 200
    assert sops_resp.json()["results"][0]["error_code"] == "E-402"


def test_websocket_demo_flow_with_readback_and_barge_in(tmp_path: Path, monkeypatch) -> None:
    test_store = TicketStore(storage_path=tmp_path / "ws_tickets.json")
    monkeypatch.setattr(plantpulse_app, "ticket_store", test_store)

    client = TestClient(plantpulse_app.app)
    with client.websocket_connect("/ws/live?mode=demo&machine_id=CNC-LINE2-VF4") as ws:
        ready = ws.receive_json()
        assert ready["type"] == "session_ready"
        assert ready["mode"] == "demo"

        # 1. Hinglish fault query triggers SOP Card
        ws.send_json({"type": "text_input", "text": "Machine mein E-402 aa raha hai"})
        events = [ws.receive_json() for _ in range(5)]
        types_seen = [e["type"] for e in events]
        assert "sop_card" in types_seen
        assert "turn_complete" in types_seen

        # 2. Request ticket -> must stop at Safety Read-Back Gate
        ws.send_json({"type": "text_input", "text": "E-402 ke liye SAP ticket banao"})
        events = [ws.receive_json() for _ in range(5)]
        assert any(e["type"] == "readback_pending" for e in events)
        assert test_store.list_tickets() == []

        # 3. Spoken confirmation -> creates ticket
        ws.send_json({"type": "text_input", "text": "Haan confirm karo"})
        events = [ws.receive_json() for _ in range(5)]
        assert any(e["type"] == "ticket_created" for e in events)
        assert len(test_store.list_tickets()) == 1

        # 4. Barge-in interrupt telemetry
        ws.send_json({"type": "interrupt"})
        intr = ws.receive_json()
        assert intr["type"] == "interrupted"
        assert intr["barge_in_count"] == 1
