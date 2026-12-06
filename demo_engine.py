"""Offline Demo Simulator for PlantPulse when running without a Gemini API key.

Mirrors the exact cross-language RAG, Safety Read-Back Gate, and SAP/Jira ticketing
behavior of the Gemini Live API session so evaluators can test the UI and tool pipeline
even before adding GEMINI_API_KEY.
"""

from __future__ import annotations

import re
import time
from typing import Any

from sop_kb import normalize_error_code, search_sops
from ticketing import TicketStore

CONFIRM_WORDS = (
    "yes",
    "confirm",
    "haan",
    "ha",
    "karo",
    "proceed",
    "theek",
    "thik",
    "houdu",
    "madi",
    "ok",
    "okay",
    "dispatch",
    "order",
)
TICKET_INTENT_WORDS = (
    "ticket",
    "jira",
    "sap",
    "work order",
    "order",
    "spare",
    "part",
    "banao",
    "create",
    "dispatch",
    "maintenance",
    "maadi",
)


class DemoSessionState:
    """Tracks multi-turn state for an offline simulated shopfloor voice session."""

    def __init__(self, machine_id: str = "CNC-LINE2-VF4") -> None:
        self.machine_id = machine_id
        self.last_error_code: str | None = None
        self.pending_ticket_payload: dict[str, Any] | None = None

    def handle_text(self, text: str, store: TicketStore) -> list[dict[str, Any]]:
        """Process a Hinglish / Kannada-English / English query and return UI + reply events."""
        t0 = time.perf_counter()
        events: list[dict[str, Any]] = []
        lower = text.lower().strip()

        # 1. Check if operator is confirming a pending safety read-back
        if self.pending_ticket_payload and any(
            re.search(rf"\b{re.escape(w)}\b", lower) for w in CONFIRM_WORDS
        ):
            payload = self.pending_ticket_payload
            result = store.create_maintenance_ticket(
                machine_id=payload["machine_id"],
                error_code=payload["error_code"],
                issue_summary=payload["issue_summary"],
                priority=payload["priority"],
                spare_part_sku=payload.get("spare_part_sku"),
                operator_confirmed=True,
                confirmation_phrase=text.strip(),
            )
            self.pending_ticket_payload = None
            ticket = result["ticket"]
            events.append({"type": "ticket_created", "ticket": ticket})
            part_note = (
                f" Spare part {ticket['spare_part']['sku']} reserved from bin {ticket['spare_part']['warehouse_bin']}."
                if ticket.get("spare_part")
                else ""
            )
            reply = (
                f"Done! Jira ticket {ticket['jira_key']} aur SAP Work Order {ticket['sap_work_order']} "
                f"machine {ticket['machine_id']} ke liye dispatch ho gaya hai.{part_note}"
            )
            events.append({"type": "transcript", "role": "assistant", "text": reply})
            events.append(
                {
                    "type": "telemetry",
                    "first_audio_ms": round((time.perf_counter() - t0) * 1000 + 180, 1),
                    "rag_ms": 0.0,
                }
            )
            events.append({"type": "turn_complete"})
            return events

        # 2. Check if user is asking to create a maintenance ticket / order spare part
        if any(w in lower for w in TICKET_INTENT_WORDS):
            code = normalize_error_code(text) or self.last_error_code or "E-402"
            rag = search_sops(query=text, error_code=code, top_k=1)
            sop = rag["results"][0] if rag["results"] else None
            summary = sop["title"] if sop else f"CNC fault {code} reported via shopfloor voice"
            priority = sop["severity"] if sop else "HIGH"
            sku = sop["recommended_spare_part_sku"] if sop else None

            gate = store.create_maintenance_ticket(
                machine_id=self.machine_id,
                error_code=code,
                issue_summary=summary,
                priority=priority,
                spare_part_sku=sku,
                operator_confirmed=False,
            )
            self.pending_ticket_payload = gate["pending_payload"]
            events.append(
                {
                    "type": "readback_pending",
                    "readback_summary": gate["readback_summary"],
                    "pending_payload": gate["pending_payload"],
                }
            )
            reply = (
                f"Safety read-back check: Main machine {self.machine_id} par {code} ({summary}), "
                f"priority {priority}"
                + (f", aur spare part {sku}" if sku else "")
                + " ke liye SAP/Jira ticket create kar raha hoon. "
                "Kya main confirm karoon? Please say 'Haan confirm karo' or 'Yes proceed'."
            )
            events.append({"type": "transcript", "role": "assistant", "text": reply})
            events.append(
                {
                    "type": "telemetry",
                    "first_audio_ms": round((time.perf_counter() - t0) * 1000 + 190, 1),
                    "rag_ms": rag["rag_ms"],
                }
            )
            events.append({"type": "turn_complete"})
            return events

        # 3. Default: Cross-Language RAG SOP Lookup
        rag = search_sops(query=text, error_code=normalize_error_code(text), top_k=1)
        if rag["matched"]:
            sop = rag["results"][0]
            self.last_error_code = sop["error_code"]
            events.append(
                {
                    "type": "sop_card",
                    "sop": sop,
                    "matched_via": rag["matched_via"],
                    "rag_ms": rag["rag_ms"],
                }
            )
            steps_preview = "; ".join(f"{i+1}) {s}" for i, s in enumerate(sop["steps"][:3]))
            reply = (
                f"Samajh gaya — {sop['error_code']} ({sop['title']}) mila hai. "
                f"Pehle safety dhyan rakhein: {sop['safety_warning']} "
                f"Quick steps: {steps_preview}. "
                "Agar isse pressure/axis normal nahi hota, boliye 'ticket banao' aur main SAP work order read-back ke saath raise kar doonga."
            )
        else:
            reply = (
                "Kripya machine ka error code (jaise E-402 ya E-108) ya exact problem bataiye — "
                "jaise coolant pressure drop, axis vibration, ya ATC tool jam."
            )

        events.append({"type": "transcript", "role": "assistant", "text": reply})
        events.append(
            {
                "type": "telemetry",
                "first_audio_ms": round((time.perf_counter() - t0) * 1000 + 165, 1),
                "rag_ms": rag["rag_ms"],
            }
        )
        events.append({"type": "turn_complete"})
        return events
