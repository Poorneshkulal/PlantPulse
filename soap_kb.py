"""English CNC Standard Operating Procedure (SOP) Knowledge Base & Cross-Language RAG."""

from __future__ import annotations

import math
import re
import time
from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class SOPDocument:
    """Represents an English technical SOP entry for CNC shopfloor troubleshooting."""

    error_code: str
    sop_id: str
    title: str
    machine_models: list[str]
    severity: str
    estimated_downtime_mins: int
    ppe_required: list[str]
    loto_required: bool
    safety_warning: str
    symptoms: list[str]
    root_causes: list[str]
    steps: list[str]
    recommended_spare_part_sku: str
    recommended_spare_part_name: str
    manual_reference: str
    vernacular_aliases: list[str] = field(default_factory=list)


SOP_DOCUMENTS: list[SOPDocument] = [
    SOPDocument(
        error_code="E-402",
        sop_id="SOP-CNC-402-REV4",
        title="Spindle Coolant Pressure Drop & Thermal Overload",
        machine_models=["Haas VF-4SS", "Mazak VCN-530C", "BFW Gaurav BMV-45"],
        severity="HIGH",
        estimated_downtime_mins=18,
        ppe_required=["Safety Glasses", "Cut-Resistant Nitrile Gloves", "Face Shield (coolant flush)"],
        loto_required=True,
        safety_warning=(
            "Wait 3 minutes for spindle housing to cool below 45°C and engage Lockout/Tagout (LOTO) "
            "before opening coolant manifold or strainer."
        ),
        symptoms=[
            "Coolant pressure gauge drops below 1.8 bar during high-RPM cutting",
            "Spindle bearing housing temperature exceeds 62°C",
            "High-pitched cavitation whine from coolant pump motor",
            "Intermittent coolant flow at through-spindle nozzles",
        ],
        root_causes=[
            "Clogged primary 100-micron suction strainer with aluminum/cast-iron swarf",
            "Coolant tank level below minimum pickup mark",
            "Worn coolant pump impeller or air lock in suction line",
        ],
        steps=[
            "Press FEED HOLD and let the spindle come to a complete stop; do not cut power abruptly while tool is engaged.",
            "Check the coolant tank sight glass; top up mixed emulsion (6-8% Brix) if below the MIN line.",
            "Turn the main isolator OFF and apply Lockout/Tagout (LOTO) before opening the pump strainer housing.",
            "Remove and flush the 100-micron primary suction strainer using clean compressed air (< 2 bar) away from your face.",
            "Bleed air from the coolant pump priming port, restore power, and run M08 test for 60 seconds; verify >= 2.5 bar steady pressure.",
            "If pressure remains below 1.8 bar or pump trips again, keep machine idle and raise a maintenance ticket for pump replacement.",
        ],
        recommended_spare_part_sku="SKU-COOL-402-PUMP",
        recommended_spare_part_name="Grundfos High-Pressure Coolant Pump & Strainer Kit",
        manual_reference="CNC-SOP-VOL2.pdf § 14.3 (pp. 212-215)",
        vernacular_aliases=[
            "coolant kam",
            "coolant nahi aa raha",
            "spindle garam",
            "spindle heat",
            "pressure down",
            "pump aawaz",
            "thanda nahi ho raha",
            "coolant barthilla",
            "spindle bisi aagtide",
            "neeru barthilla",
            "402",
        ],
    ),
    SOPDocument(
        error_code="E-108",
        sop_id="SOP-CNC-108-REV7",
        title="X/Z-Axis Servo Following Error & Ballscrew Vibration",
        machine_models=["Fanuc 0i-MF Plus", "Siemens Sinumerik 828D", "LMW JV-55"],
        severity="CRITICAL",
        estimated_downtime_mins=30,
        ppe_required=["Safety Glasses", "Steel-Toe Safety Shoes", "Hearing Protection"],
        loto_required=True,
        safety_warning=(
            "Do NOT jog axes near mechanical hard stops. Engage Emergency Stop and LOTO before "
            "clearing swarf near ballscrews or servo couplings."
        ),
        symptoms=[
            "CNC alarms with Servo Following Error / Contour Deviation > 0.05 mm",
            "Audible shudder or knocking vibration during rapid traverse (G00)",
            "Servo drive LED flashes overload code AL-410 or AL-411",
            "Axis stalls mid-cut leaving chatter marks on workpiece",
        ],
        root_causes=[
            "Metal chip wedged in telescopic way cover or linear guideway wiper",
            "Loose encoder feedback connector on X/Z-axis servo motor",
            "Ballscrew nut preload wear or dry lubrication line",
        ],
        steps=[
            "Note exact axis (X, Y, or Z) and position coordinates shown on the CNC diagnostic screen.",
            "Engage E-STOP and apply LOTO before opening telescopic way covers.",
            "Inspect guideways and ballscrew wipers for packed swarf; clear debris with a brass brush and vacuum (never bare hands).",
            "Verify central lubrication tank level (ISO VG 68 way oil) and trigger a manual lube pulse.",
            "Inspect the servo motor encoder cannon plug for oil ingress or vibration loosening; hand-tighten locking collar.",
            "Clear alarm, perform slow handwheel MPG test at 10% override; if vibration persists, log a Critical ticket for encoder/ballscrew service.",
        ],
        recommended_spare_part_sku="SKU-ENC-108-FAN",
        recommended_spare_part_name="Fanuc Alpha-i Pulse Coder & Shielded Feedback Cable",
        manual_reference="CNC-SOP-VOL1.pdf § 7.8 (pp. 104-109)",
        vernacular_aliases=[
            "axis atak raha",
            "servo error",
            "vibration",
            "jaam ho gaya",
            "hil raha hai",
            "kharkhar aawaz",
            "axis baralla",
            "kampa aagtide",
            "servo jaam",
            "108",
        ],
    ),
    SOPDocument(
        error_code="E-215",
        sop_id="SOP-CNC-215-REV3",
        title="Automatic Tool Changer (ATC) Arm Jam Mid-Cycle",
        machine_models=["Haas VF-4SS", "DMG Mori CMX-600V", "Jyoti PX-20"],
        severity="HIGH",
        estimated_downtime_mins=25,
        ppe_required=["Safety Glasses", "Cut-Resistant Gloves", "Bump Cap"],
        loto_required=True,
        safety_warning=(
            "Keep hands clear of the ATC double-arm pinch zone. Support heavy tool holders (> 6 kg) "
            "before releasing pneumatic drawbar."
        ),
        symptoms=[
            "ATC arm stops at 60° rotation between spindle and magazine pot",
            "M06 tool change times out after 12 seconds",
            "Pneumatic air pressure gauge reads below 5.5 bar",
        ],
        root_causes=[
            "Shop air supply drop below 5.5 bar causing incomplete unclamp",
            "Proximity sensor SQ12 covered in coolant mist/chips",
            "Tool taper dirty or drawbar solenoid valve sticking",
        ],
        steps=[
            "Check FRL pneumatic regulator gauge at rear cabinet; confirm >= 6.0 bar steady supply.",
            "Switch control panel to MDI/ATC RECOVERY mode per machine badge instructions.",
            "Apply LOTO if manual cranking of the ATC cam box is needed; use the 14 mm hex recovery wrench.",
            "Clean BT40/CAT40 tool taper and proximity sensor SQ12 with lint-free wipe.",
            "Verify drawbar unclamp solenoid actuates crisply; if solenoid sticks, create a maintenance ticket for valve replacement.",
        ],
        recommended_spare_part_sku="SKU-ATC-215-SOL",
        recommended_spare_part_name="5/2-Way Pneumatic ATC Unclamp Solenoid Valve (24V DC)",
        manual_reference="CNC-SOP-VOL2.pdf § 11.2 (pp. 168-171)",
        vernacular_aliases=[
            "tool changer atak",
            "atc jam",
            "tool change nahi ho raha",
            "hawa pressure kam",
            "air pressure low",
            "tool fas gaya",
            "215",
        ],
    ),
    SOPDocument(
        error_code="E-309",
        sop_id="SOP-CNC-309-REV5",
        title="Hydraulic Chuck Clamping Pressure Fault",
        machine_models=["Mazak Quick Turn 250", "Ace Micromatic Jobber XL"],
        severity="CRITICAL",
        estimated_downtime_mins=22,
        ppe_required=["Safety Glasses", "Oil-Resistant Gloves", "Steel-Toe Shoes"],
        loto_required=True,
        safety_warning=(
            "NEVER start spindle rotation if chuck clamp confirmation LED is amber or flashing. "
            "Risk of workpiece ejection."
        ),
        symptoms=[
            "Chuck clamp/unclamp foot pedal unresponsive or delayed",
            "Hydraulic pressure drops below 18 bar during OD turning",
            "Oil weep around rotary hydraulic union at spindle rear",
        ],
        root_causes=[
            "Low hydraulic tank oil (ISO VG 46) or clogged return filter",
            "Worn rotary actuator O-ring seal leaking internal pressure",
            "Drifted chuck pressure switch threshold",
        ],
        steps=[
            "Halt cycle immediately and confirm spindle RPM = 0 before approaching chuck.",
            "Check hydraulic power pack gauge (target 22-26 bar) and oil sight glass.",
            "Inspect rear rotary union drain hose for continuous oil stream indicating seal blow-by.",
            "Clean chuck jaw serrations and verify stroke proximity switches are within 2 mm gap.",
            "If pressure drops > 3 bar over 60 seconds with pump stopped, tag out lathe and order seal kit.",
        ],
        recommended_spare_part_sku="SKU-HYD-309-SEAL",
        recommended_spare_part_name="Rotary Hydraulic Union Viton Seal & Filter Kit",
        manual_reference="CNC-SOP-VOL3.pdf § 4.1 (pp. 58-61)",
        vernacular_aliases=[
            "chuck loose",
            "hydraulic pressure",
            "job pakad nahi raha",
            "oil leak",
            "chuck pedal kaam nahi",
            "309",
        ],
    ),
    SOPDocument(
        error_code="E-504",
        sop_id="SOP-CNC-504-REV2",
        title="Safety Interlock / Emergency Stop Loop Open",
        machine_models=["All Shopfloor CNC Cells (VF-4SS, VCN-530C, Jobber XL)"],
        severity="MEDIUM",
        estimated_downtime_mins=10,
        ppe_required=["Safety Glasses", "Safety Shoes"],
        loto_required=False,
        safety_warning="Never bypass or tape down door interlock switches.",
        symptoms=[
            "Machine refuses to reset servo power; 'E-STOP / DOOR OPEN' banner stays active",
            "Front sliding enclosure door closes but interlock green LED stays off",
        ],
        root_causes=[
            "Secondary E-stop button latched on chip conveyor or operator pendant",
            "Swarf blocking door interlock tongue key from seating fully",
            "Failing dual-channel safety relay K1 contact",
        ],
        steps=[
            "Twist-release all mushroom E-stop buttons (main pendant, chip conveyor, rear enclosure).",
            "Open and close the sliding guard door firmly; inspect the interlock slot for aluminum chips.",
            "Press RESET followed by MACHINE READY (green) pushbutton.",
            "If safety relay K1 fails to pull in after door closure, log a maintenance ticket for electrical inspection.",
        ],
        recommended_spare_part_sku="SKU-REL-504-K1",
        recommended_spare_part_name="Pilz PNOZ Dual-Channel Safety Relay Module",
        manual_reference="CNC-SOP-VOL1.pdf § 2.4 (pp. 29-31)",
        vernacular_aliases=[
            "door open",
            "darwaza band hai par error",
            "emergency stop",
            "e-stop reset nahi ho raha",
            "interlock",
            "machine chalu nahi ho rahi",
            "504",
        ],
    ),
]


def normalize_error_code(raw: str | None) -> str | None:
    """Normalize inputs like 'e402', 'E 402', '402', or 'E-402' into 'E-402'."""
    if not raw:
        return None
    match = re.search(r"(?:e[\s\-_]*)?(\d{3})", raw.strip(), flags=re.IGNORECASE)
    if not match:
        return None
    return f"E-{match.group(1)}"


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def _build_corpus_tokens(sop: SOPDocument) -> list[str]:
    joined = " ".join(
        [
            sop.error_code,
            sop.error_code.replace("-", ""),
            sop.title,
            " ".join(sop.machine_models),
            " ".join(sop.symptoms),
            " ".join(sop.root_causes),
            " ".join(sop.steps),
            " ".join(sop.vernacular_aliases),
        ]
    )
    return _tokenize(joined)


_DOC_TOKENS: dict[str, list[str]] = {doc.error_code: _build_corpus_tokens(doc) for doc in SOP_DOCUMENTS}


def _compute_idf() -> dict[str, float]:
    n_docs = len(SOP_DOCUMENTS)
    df: dict[str, int] = {}
    for tokens in _DOC_TOKENS.values():
        for tok in set(tokens):
            df[tok] = df.get(tok, 0) + 1
    return {tok: math.log((n_docs + 1) / (count + 0.5)) + 1.0 for tok, count in df.items()}


_IDF = _compute_idf()


def list_all_sops() -> list[dict[str, Any]]:
    """Return all SOP documents as JSON-serializable dictionaries."""
    return [asdict(doc) for doc in SOP_DOCUMENTS]


def get_sop_by_code(error_code: str) -> dict[str, Any] | None:
    """Retrieve a single SOP by normalized error code."""
    norm = normalize_error_code(error_code)
    if not norm:
        return None
    for doc in SOP_DOCUMENTS:
        if doc.error_code == norm:
            return asdict(doc)
    return None


def search_sops(
    query: str = "",
    error_code: str | None = None,
    top_k: int = 2,
) -> dict[str, Any]:
    """Search English technical SOPs using exact error-code lookup + cross-language BM25-style RAG.

    Supports English queries as well as Hinglish/Kannada-English symptom descriptions.
    Returns matched SOP documents plus retrieval latency telemetry.
    """
    t0 = time.perf_counter()
    norm_code = normalize_error_code(error_code) or normalize_error_code(query)

    if norm_code:
        exact = get_sop_by_code(norm_code)
        if exact is not None:
            rag_ms = round((time.perf_counter() - t0) * 1000, 2)
            return {
                "matched": True,
                "matched_via": "exact_error_code",
                "normalized_error_code": norm_code,
                "rag_ms": rag_ms,
                "results": [exact],
            }

    q_tokens = _tokenize(query)
    if not q_tokens:
        rag_ms = round((time.perf_counter() - t0) * 1000, 2)
        return {
            "matched": False,
            "matched_via": "empty_query",
            "normalized_error_code": norm_code,
            "rag_ms": rag_ms,
            "results": [],
        }

    scored: list[tuple[float, SOPDocument]] = []
    q_lower = query.lower()
    for doc in SOP_DOCUMENTS:
        doc_toks = _DOC_TOKENS[doc.error_code]
        tf: dict[str, int] = {}
        for tok in doc_toks:
            tf[tok] = tf.get(tok, 0) + 1

        score = 0.0
        for qt in q_tokens:
            if qt in tf:
                score += _IDF.get(qt, 1.0) * (1.0 + math.log1p(tf[qt]))
            else:
                # Partial prefix/substring boost for transliterated Hinglish/Kannada variants
                for dtok in tf:
                    if len(qt) >= 4 and (qt in dtok or dtok in qt):
                        score += 0.6 * _IDF.get(dtok, 1.0)
                        break

        # Phrase boost for vernacular symptom aliases
        for alias in doc.vernacular_aliases:
            if alias in q_lower:
                score += 4.5

        if score > 0:
            scored.append((score, doc))

    scored.sort(key=lambda item: item[0], reverse=True)
    results = [asdict(doc) for _, doc in scored[:top_k]]
    rag_ms = round((time.perf_counter() - t0) * 1000, 2)
    return {
        "matched": len(results) > 0,
        "matched_via": "cross_language_rag" if results else "no_match",
        "normalized_error_code": norm_code,
        "rag_ms": rag_ms,
        "results": results,
    }
