"""SAP PM & Jira Maintenance Ticketing + Spare Parts Store with Safety Read-Back Gate."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sop_kb import get_sop_by_code, normalize_error_code

VALID_PRIORITIES = {"CRITICAL", "HIGH", "MEDIUM", "LOW"}

SPARE_PARTS_CATALOG: dict[str, dict[str, Any]] = {
    "SKU-COOL-402-PUMP": {
        "name": "Grundfos High-Pressure Coolant Pump & Strainer Kit",
        "warehouse_bin": "BLR-PLANT2-B14",
        "stock_qty": 4,
        "unit_price_inr": 18500,
    },
    "SKU-ENC-108-FAN": {
        "name": "Fanuc Alpha-i Pulse Coder & Shielded Feedback Cable",
        "warehouse_bin": "BLR-PLANT2-A03",
        "stock_qty": 2,
        "unit_price_inr": 34200,
    },
    "SKU-ATC-215-SOL": {
        "name": "5/2-Way Pneumatic ATC Unclamp Solenoid Valve (24V DC)",
        "warehouse_bin": "BLR-PLANT2-C09",
        "stock_qty": 7,
        "unit_price_inr": 4800,
    },
    "SKU-HYD-309-SEAL": {
        "name": "Rotary Hydraulic Union Viton Seal & Filter Kit",
        "warehouse_bin": "BLR-PLANT2-B02",
        "stock_qty": 5,
        "unit_price_inr": 6900,
    },
    "SKU-REL-504-K1": {
        "name": "Pilz PNOZ Dual-Channel Safety Relay Module",
        "warehouse_bin": "BLR-PLANT2-E11",
        "stock_qty": 6,
        "unit_price_inr": 9200,
    },
}


class TicketStore:
    """Thread-safe persistent store for Jira/SAP maintenance tickets and spare-part orders."""

    def __init__(self, storage_path: Path | None = None) -> None:
        self._path = storage_path or (Path(__file__).resolve().parent / "data" / "tickets.json")
        self._lock = threading.Lock()
        self._path.parent.mkdir(parents=True, exist_ok=True)
        if not self._path.exists():
            self._write_state({"next_seq": 1041, "tickets": [], "parts": SPARE_PARTS_CATALOG})

    def _read_state(self) -> dict[str, Any]:
        with self._path.open("r", encoding="utf-8") as fh:
            return json.load(fh)

    def _write_state(self, state: dict[str, Any]) -> None:
        with self._path.open("w", encoding="utf-8") as fh:
            json.dump(state, fh, indent=2)

    def list_tickets(self) -> list[dict[str, Any]]:
        """Return tickets ordered newest first."""
        with self._lock:
            state = self._read_state()
            return list(reversed(state.get("tickets", [])))

    def list_spare_parts(self) -> dict[str, dict[str, Any]]:
        """Return current warehouse spare-part inventory."""
        with self._lock:
            state = self._read_state()
            return state.get("parts", SPARE_PARTS_CATALOG)

    def create_maintenance_ticket(
        self,
        machine_id: str,
        error_code: str,
        issue_summary: str,
        priority: str = "HIGH",
        spare_part_sku: str | None = None,
        operator_confirmed: bool = False,
        confirmation_phrase: str | None = None,
        reported_by: str = "Shopfloor Operator (Voice)",
    ) -> dict[str, Any]:
        """Create a Jira/SAP maintenance ticket only after spoken safety read-back confirmation."""
        norm_code = normalize_error_code(error_code) or error_code.strip().upper()
        norm_priority = priority.strip().upper()
        if norm_priority not in VALID_PRIORITIES:
            norm_priority = "HIGH"

        sop = get_sop_by_code(norm_code)
        resolved_sku = (spare_part_sku or "").strip().upper() or None
        if not resolved_sku and sop:
            resolved_sku = sop["recommended_spare_part_sku"]

        part_info = SPARE_PARTS_CATALOG.get(resolved_sku) if resolved_sku else None

        readback_summary = (
            f"Machine: {machine_id.strip()} | Error: {norm_code} | Priority: {norm_priority} | "
            f"Issue: {issue_summary.strip()}"
            + (
                f" | Spare Part Order: {resolved_sku} ({part_info['name']})"
                if part_info
                else ""
            )
        )

        # Mandatory Safety Read-Back Verification Gate
        if not operator_confirmed:
            return {
                "status": "CONFIRMATION_REQUIRED",
                "ticket_created": False,
                "readback_summary": readback_summary,
                "pending_payload": {
                    "machine_id": machine_id.strip(),
                    "error_code": norm_code,
                    "issue_summary": issue_summary.strip(),
                    "priority": norm_priority,
                    "spare_part_sku": resolved_sku,
                },
                "instruction": (
                    "SAFETY READ-BACK REQUIRED: Do NOT confirm a ticket yet. Read back the "
                    f"details ({readback_summary}) clearly to the operator in their spoken language "
                    "and ask for explicit verbal confirmation (e.g., 'Haan confirm karo' / 'Yes, proceed'). "
                    "Only call create_maintenance_ticket again with operator_confirmed=True after they confirm."
                ),
            }

        with self._lock:
            state = self._read_state()
            seq = int(state.get("next_seq", 1041))
            state["next_seq"] = seq + 1

            parts_inventory = state.setdefault("parts", dict(SPARE_PARTS_CATALOG))
            part_reservation: dict[str, Any] | None = None
            if resolved_sku and resolved_sku in parts_inventory:
                part_entry = parts_inventory[resolved_sku]
                if part_entry["stock_qty"] > 0:
                    part_entry["stock_qty"] -= 1
                    part_reservation = {
                        "sku": resolved_sku,
                        "name": part_entry["name"],
                        "warehouse_bin": part_entry["warehouse_bin"],
                        "status": "RESERVED_FOR_DISPATCH",
                        "remaining_stock": part_entry["stock_qty"],
                    }
                else:
                    part_reservation = {
                        "sku": resolved_sku,
                        "name": part_entry["name"],
                        "warehouse_bin": part_entry["warehouse_bin"],
                        "status": "BACKORDER_TRIGGERED",
                        "remaining_stock": 0,
                    }

            ticket = {
                "jira_key": f"PLANT-{seq}",
                "sap_work_order": f"SAP-WO-{88000 + seq}",
                "machine_id": machine_id.strip(),
                "error_code": norm_code,
                "issue_summary": issue_summary.strip(),
                "priority": norm_priority,
                "status": "DISPATCHED",
                "reported_by": reported_by,
                "safety_readback_verified": True,
                "confirmation_phrase": confirmation_phrase or "Verbal operator confirmation",
                "spare_part": part_reservation,
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            state.setdefault("tickets", []).append(ticket)
            self._write_state(state)

        return {
            "status": "CREATED",
            "ticket_created": True,
            "ticket": ticket,
        }
