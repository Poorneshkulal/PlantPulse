"""PlantPulse FastAPI Backend Bridge.

Bridges bidirectional 16 kHz / 24 kHz PCM WebSocket audio between the shopfloor
Web Audio UI and Google Gemini Multimodal Live API (`gemini-3.8-live`), with
cross-language English SOP RAG (`lookup_machine_manual`) and safety-gated
SAP/Jira maintenance ticketing (`create_maintenance_ticket`).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import time
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from google import genai
from google.genai import types
from pydantic import BaseModel

from demo_engine import DemoSessionState
from sop_kb import list_all_sops, search_sops
from ticketing import TicketStore

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_LIVE_MODEL = os.getenv("GEMINI_LIVE_MODEL", "gemini-3.8-live").strip()
GEMINI_VOICE_NAME = os.getenv("GEMINI_VOICE_NAME", "Kore").strip()
DEMO_FALLBACK_ENABLED = os.getenv("PLANTPULSE_DEMO_FALLBACK", "true").strip().lower() in {
    "1",
    "true",
    "yes",
}


def has_live_api_key() -> bool:
    """Return True if a non-placeholder Gemini API key is configured."""
    return bool(GEMINI_API_KEY) and GEMINI_API_KEY != "your_gemini_api_key_here"


SYSTEM_INSTRUCTION = """You are PlantPulse, a real-time voice shopfloor troubleshooting and maintenance copilot for Indian CNC manufacturing technicians.

Core Operating Rules:
1. Multilingual Fluency: Understand natural code-switched Hinglish, Kannada-English, and English despite CNC shopfloor background noise. Reply concisely in the same language/style the operator uses.
2. Brevity & Safety First: Operators wear safety gear near loud machinery. Always state critical LOTO/PPE safety warnings first, then give short, numbered, actionable steps.
3. Grounded Cross-Language RAG: Whenever an operator mentions a machine fault, symptom, or error code (e.g., E-402, E-108, E-215, E-309, E-504), ALWAYS call `lookup_machine_manual` to retrieve the official English SOP before giving troubleshooting instructions. Never fabricate procedures or part numbers.
4. Mandatory Spoken Safety Read-Back: Before dispatching any Jira/SAP maintenance ticket or ordering a spare part, you MUST:
   - First call `create_maintenance_ticket` with `operator_confirmed=false` (or gather machine_id, error_code, priority, issue_summary, and spare_part_sku),
   - Speak a clear safety read-back of the exact machine ID, error code, priority, and spare part SKU to the operator,
   - Wait for their explicit spoken confirmation (e.g., "Haan confirm karo", "Yes proceed", "Houdu maadi"),
   - Only AFTER confirmation, call `create_maintenance_ticket` with `operator_confirmed=true` and announce the Jira key and SAP Work Order ID.
5. Barge-In Ready: If the operator interrupts you mid-sentence, stop immediately and address their new input directly.
"""


def build_gemini_tools() -> list[types.Tool]:
    """Build Gemini Live API FunctionDeclarations for SOP RAG and ticketing."""
    lookup_decl = types.FunctionDeclaration(
        name="lookup_machine_manual",
        description=(
            "Search the English CNC Standard Operating Procedures (SOPs) using an error code "
            "(e.g. E-402, E-108) or translated English/Hinglish fault symptoms. Call this before "
            "giving troubleshooting steps."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "query": types.Schema(
                    type=types.Type.STRING,
                    description="Fault symptoms, machine behavior, or error description in English or Hinglish.",
                ),
                "error_code": types.Schema(
                    type=types.Type.STRING,
                    description="Optional CNC alarm/error code such as E-402 or E-108.",
                ),
            },
            required=["query"],
        ),
    )

    ticket_decl = types.FunctionDeclaration(
        name="create_maintenance_ticket",
        description=(
            "Create a SAP PM Work Order and Jira maintenance ticket, optionally reserving a spare part. "
            "Must first be called with operator_confirmed=false to trigger safety read-back, and only "
            "called with operator_confirmed=true after the technician verbally confirms."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "machine_id": types.Schema(
                    type=types.Type.STRING,
                    description="Shopfloor CNC machine identifier, e.g. CNC-LINE2-VF4.",
                ),
                "error_code": types.Schema(
                    type=types.Type.STRING,
                    description="CNC alarm/error code, e.g. E-402.",
                ),
                "issue_summary": types.Schema(
                    type=types.Type.STRING,
                    description="Concise English summary of the verified fault for SAP/Jira.",
                ),
                "priority": types.Schema(
                    type=types.Type.STRING,
                    description="Ticket priority: CRITICAL, HIGH, MEDIUM, or LOW.",
                ),
                "spare_part_sku": types.Schema(
                    type=types.Type.STRING,
                    description="Optional spare part SKU from the SOP (e.g. SKU-COOL-402-PUMP).",
                ),
                "operator_confirmed": types.Schema(
                    type=types.Type.BOOLEAN,
                    description="False until the operator explicitly confirms the spoken safety read-back; True afterwards.",
                ),
                "confirmation_phrase": types.Schema(
                    type=types.Type.STRING,
                    description="Exact confirmation phrase spoken by the operator.",
                ),
            },
            required=["machine_id", "error_code", "issue_summary", "priority", "operator_confirmed"],
        ),
    )

    return [types.Tool(function_declarations=[lookup_decl, ticket_decl])]


app = FastAPI(
    title="PlantPulse Voice Shopfloor Agent",
    description="Real-time voice-powered CNC troubleshooting & SAP/Jira action agent powered by Gemini Live API.",
    version="1.0.0",
)

ticket_store = TicketStore()

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class TicketRequest(BaseModel):
    machine_id: str
    error_code: str
    issue_summary: str
    priority: str = "HIGH"
    spare_part_sku: str | None = None
    operator_confirmed: bool = False
    confirmation_phrase: str | None = None


@app.get("/")
async def index() -> FileResponse:
    """Serve the shopfloor voice UI."""
    index_path = STATIC_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="UI index.html not found")
    return FileResponse(str(index_path))


@app.get("/api/health")
async def health() -> dict[str, Any]:
    """Return service health and Gemini Live configuration readiness."""
    return {
        "status": "ok",
        "service": "PlantPulse",
        "live_api_configured": has_live_api_key(),
        "demo_fallback_enabled": DEMO_FALLBACK_ENABLED,
        "model": GEMINI_LIVE_MODEL,
        "voice": GEMINI_VOICE_NAME,
    }


@app.get("/api/sops")
async def get_sops() -> dict[str, Any]:
    """List all available English CNC SOPs."""
    sops = list_all_sops()
    return {"count": len(sops), "sops": sops}


@app.get("/api/sops/search")
async def search_sops_endpoint(
    q: str = Query("", description="Symptom query or error code"),
    error_code: str | None = Query(None, description="Optional explicit error code"),
) -> dict[str, Any]:
    """Query the cross-language English SOP RAG index."""
    return search_sops(query=q, error_code=error_code)


@app.get("/api/tickets")
async def get_tickets() -> dict[str, Any]:
    """List created Jira/SAP maintenance tickets and spare-part inventory."""
    return {
        "tickets": ticket_store.list_tickets(),
        "spare_parts": ticket_store.list_spare_parts(),
    }


@app.post("/api/tickets")
async def post_ticket(payload: TicketRequest) -> dict[str, Any]:
    """REST endpoint for ticket creation (enforces the same Safety Read-Back Gate)."""
    return ticket_store.create_maintenance_ticket(
        machine_id=payload.machine_id,
        error_code=payload.error_code,
        issue_summary=payload.issue_summary,
        priority=payload.priority,
        spare_part_sku=payload.spare_part_sku,
        operator_confirmed=payload.operator_confirmed,
        confirmation_phrase=payload.confirmation_phrase,
    )


async def _execute_tool_call(
    fn_name: str,
    fn_args: dict[str, Any],
    websocket: WebSocket,
    default_machine_id: str,
) -> dict[str, Any]:
    """Execute a Gemini function call and push corresponding UI events over WebSocket."""
    if fn_name == "lookup_machine_manual":
        query = str(fn_args.get("query", ""))
        error_code = fn_args.get("error_code")
        rag = search_sops(query=query, error_code=error_code, top_k=2)
        if rag["matched"]:
            await websocket.send_json(
                {
                    "type": "sop_card",
                    "sop": rag["results"][0],
                    "matched_via": rag["matched_via"],
                    "rag_ms": rag["rag_ms"],
                }
            )
        await websocket.send_json({"type": "telemetry", "rag_ms": rag["rag_ms"]})
        return rag

    if fn_name == "create_maintenance_ticket":
        result = ticket_store.create_maintenance_ticket(
            machine_id=str(fn_args.get("machine_id") or default_machine_id),
            error_code=str(fn_args.get("error_code") or "E-402"),
            issue_summary=str(fn_args.get("issue_summary") or "Shopfloor CNC fault"),
            priority=str(fn_args.get("priority") or "HIGH"),
            spare_part_sku=fn_args.get("spare_part_sku"),
            operator_confirmed=bool(fn_args.get("operator_confirmed", False)),
            confirmation_phrase=fn_args.get("confirmation_phrase"),
        )
        if result["status"] == "CONFIRMATION_REQUIRED":
            await websocket.send_json(
                {
                    "type": "readback_pending",
                    "readback_summary": result["readback_summary"],
                    "pending_payload": result["pending_payload"],
                }
            )
        elif result["status"] == "CREATED":
            await websocket.send_json({"type": "ticket_created", "ticket": result["ticket"]})
        return result

    return {"error": f"Unknown tool: {fn_name}"}


async def _run_live_gemini_session(
    websocket: WebSocket,
    machine_id: str,
    language_hint: str,
) -> None:
    """Bridge browser WebSocket audio <-> Gemini Multimodal Live API session."""
    client = genai.Client(
        api_key=GEMINI_API_KEY,
        http_options={"api_version": "v1beta"},
    )

    hint_clause = ""
    if language_hint and language_hint != "auto":
        hint_clause = f"\nCurrent operator language preference hint: {language_hint}."

    config = types.LiveConnectConfig(
        response_modalities=[types.Modality.AUDIO],
        system_instruction=types.Content(
            parts=[
                types.Part(
                    text=(
                        f"{SYSTEM_INSTRUCTION}\nActive Machine ID on operator terminal: {machine_id}."
                        f"{hint_clause}"
                    )
                )
            ]
        ),
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=GEMINI_VOICE_NAME)
            )
        ),
        input_audio_transcription=types.AudioTranscriptionConfig(
            custom_vocabulary=[
                "PlantPulse",
                "E-402",
                "E-108",
                "E-215",
                "E-309",
                "E-504",
                "LOTO",
                "Haas",
                "Fanuc",
                "Mazak",
                "SAP",
                "Jira",
            ]
        ),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        tools=build_gemini_tools(),
    )

    metrics: dict[str, Any] = {
        "last_input_ts": None,
        "turn_audio_sent": False,
        "barge_in_count": 0,
        "audio_chunks_in": 0,
        "audio_chunks_out": 0,
    }

    async with client.aio.live.connect(model=GEMINI_LIVE_MODEL, config=config) as session:
        await websocket.send_json(
            {
                "type": "session_ready",
                "mode": "live",
                "model": GEMINI_LIVE_MODEL,
                "voice": GEMINI_VOICE_NAME,
                "machine_id": machine_id,
            }
        )

        async def browser_to_gemini() -> None:
            while True:
                msg = await websocket.receive()
                if msg.get("type") == "websocket.disconnect":
                    break

                if msg.get("bytes") is not None:
                    pcm_bytes = msg["bytes"]
                    metrics["audio_chunks_in"] += 1
                    metrics["last_input_ts"] = time.perf_counter()
                    metrics["turn_audio_sent"] = False
                    await session.send_realtime_input(
                        audio=types.Blob(data=pcm_bytes, mime_type="audio/pcm;rate=16000")
                    )
                elif msg.get("text") is not None:
                    payload = json.loads(msg["text"])
                    msg_type = payload.get("type")
                    if msg_type == "text_input":
                        text = str(payload.get("text", "")).strip()
                        if text:
                            metrics["last_input_ts"] = time.perf_counter()
                            metrics["turn_audio_sent"] = False
                            await websocket.send_json(
                                {"type": "transcript", "role": "user", "text": text}
                            )
                            await session.send_realtime_input(text=text)
                    elif msg_type == "ping":
                        await websocket.send_json({"type": "pong", "ts": payload.get("ts")})

        async def gemini_to_browser() -> None:
            async for response in session.receive():
                server_content = getattr(response, "server_content", None)
                if server_content is not None:
                    if getattr(server_content, "interrupted", False):
                        metrics["barge_in_count"] += 1
                        metrics["turn_audio_sent"] = False
                        await websocket.send_json(
                            {
                                "type": "interrupted",
                                "barge_in_count": metrics["barge_in_count"],
                            }
                        )
                        continue

                    in_tx = getattr(server_content, "input_transcription", None)
                    if in_tx and getattr(in_tx, "text", None):
                        await websocket.send_json(
                            {"type": "transcript", "role": "user", "text": in_tx.text}
                        )

                    out_tx = getattr(server_content, "output_transcription", None)
                    if out_tx and getattr(out_tx, "text", None):
                        await websocket.send_json(
                            {"type": "transcript", "role": "assistant", "text": out_tx.text}
                        )

                    model_turn = getattr(server_content, "model_turn", None)
                    if model_turn and getattr(model_turn, "parts", None):
                        for part in model_turn.parts:
                            inline_data = getattr(part, "inline_data", None)
                            if inline_data and getattr(inline_data, "data", None):
                                metrics["audio_chunks_out"] += 1
                                if not metrics["turn_audio_sent"] and metrics["last_input_ts"]:
                                    first_audio_ms = round(
                                        (time.perf_counter() - metrics["last_input_ts"]) * 1000, 1
                                    )
                                    metrics["turn_audio_sent"] = True
                                    await websocket.send_json(
                                        {
                                            "type": "telemetry",
                                            "first_audio_ms": first_audio_ms,
                                            "audio_chunks_in": metrics["audio_chunks_in"],
                                            "audio_chunks_out": metrics["audio_chunks_out"],
                                            "barge_in_count": metrics["barge_in_count"],
                                        }
                                    )
                                await websocket.send_bytes(inline_data.data)
                            elif getattr(part, "text", None) and not out_tx:
                                await websocket.send_json(
                                    {
                                        "type": "transcript",
                                        "role": "assistant",
                                        "text": part.text,
                                    }
                                )

                    if getattr(server_content, "turn_complete", False):
                        metrics["turn_audio_sent"] = False
                        await websocket.send_json({"type": "turn_complete"})

                tool_call = getattr(response, "tool_call", None)
                if tool_call and getattr(tool_call, "function_calls", None):
                    fn_responses: list[types.FunctionResponse] = []
                    for fc in tool_call.function_calls:
                        result = await _execute_tool_call(
                            fn_name=fc.name,
                            fn_args=dict(fc.args or {}),
                            websocket=websocket,
                            default_machine_id=machine_id,
                        )
                        fn_responses.append(
                            types.FunctionResponse(
                                name=fc.name,
                                id=fc.id,
                                response={"result": result},
                            )
                        )
                    await session.send_tool_response(function_responses=fn_responses)

        up_task = asyncio.create_task(browser_to_gemini())
        down_task = asyncio.create_task(gemini_to_browser())
        try:
            done, pending = await asyncio.wait(
                {up_task, down_task}, return_when=asyncio.FIRST_COMPLETED
            )
            for task in pending:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            for task in done:
                exc = task.exception()
                if exc and not isinstance(exc, (WebSocketDisconnect, asyncio.CancelledError)):
                    raise exc
        finally:
            for task in (up_task, down_task):
                if not task.done():
                    task.cancel()


async def _run_demo_session(websocket: WebSocket, machine_id: str) -> None:
    """Run an interactive offline Demo Simulator WebSocket session."""
    demo = DemoSessionState(machine_id=machine_id)
    barge_in_count = 0
    audio_chunks_in = 0

    await websocket.send_json(
        {
            "type": "session_ready",
            "mode": "demo",
            "model": f"{GEMINI_LIVE_MODEL} (Demo Simulator)",
            "voice": GEMINI_VOICE_NAME,
            "machine_id": machine_id,
        }
    )

    while True:
        msg = await websocket.receive()
        if msg.get("type") == "websocket.disconnect":
            break

        if msg.get("bytes") is not None:
            audio_chunks_in += 1
            if audio_chunks_in % 25 == 0:
                await websocket.send_json(
                    {"type": "telemetry", "audio_chunks_in": audio_chunks_in}
                )
            continue

        if msg.get("text") is not None:
            payload = json.loads(msg["text"])
            msg_type = payload.get("type")
            if msg_type == "config":
                if payload.get("machine_id"):
                    demo.machine_id = str(payload["machine_id"])
            elif msg_type == "interrupt":
                barge_in_count += 1
                await websocket.send_json(
                    {"type": "interrupted", "barge_in_count": barge_in_count}
                )
            elif msg_type == "text_input":
                text = str(payload.get("text", "")).strip()
                if not text:
                    continue
                await websocket.send_json({"type": "transcript", "role": "user", "text": text})
                for ev in demo.handle_text(text, ticket_store):
                    await websocket.send_json(ev)
            elif msg_type == "ping":
                await websocket.send_json({"type": "pong", "ts": payload.get("ts")})


@app.websocket("/ws/live")
async def ws_live(
    websocket: WebSocket,
    mode: str = Query("auto"),
    machine_id: str = Query("CNC-LINE2-VF4"),
    language_hint: str = Query("auto"),
) -> None:
    """WebSocket endpoint for real-time voice streaming and tool execution."""
    await websocket.accept()
    use_live = mode == "live" or (mode == "auto" and has_live_api_key())

    try:
        if use_live:
            if not has_live_api_key():
                await websocket.send_json(
                    {
                        "type": "error",
                        "message": "GEMINI_API_KEY is not configured. Add it to .env or switch to Demo mode.",
                    }
                )
                return
            await _run_live_gemini_session(websocket, machine_id=machine_id, language_hint=language_hint)
        else:
            if not DEMO_FALLBACK_ENABLED:
                await websocket.send_json(
                    {
                        "type": "error",
                        "message": "GEMINI_API_KEY missing and demo fallback is disabled.",
                    }
                )
                return
            await _run_demo_session(websocket, machine_id=machine_id)
    except WebSocketDisconnect:
        pass
    except Exception as exc:  # noqa: BLE001
        with contextlib.suppress(Exception):
            await websocket.send_json({"type": "error", "message": f"Session error: {exc}"})
