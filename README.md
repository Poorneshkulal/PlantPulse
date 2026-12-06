# PlantPulse# PlantPulse 🏭🎙️
**Real-Time Voice-Powered Shopfloor Knowledge & Decision Agent**  
*Built by Team **VoiceSparks** for the Build with Google Gemini: Voice & Conversational AI Challenge*

## Project Structure

- `app.py` — FastAPI backend bridge serving the Web UI and `/ws/live` WebSocket connecting 16 kHz / 24 kHz PCM Web Audio to the **Gemini Multimodal Live API** (`gemini-3.8-live`) with Function Calling and an offline Demo Simulator fallback.
- `sop_kb.py` — English CNC Standard Operating Procedure (SOP) knowledge base (`E-402`, `E-108`, `E-215`, `E-309`, `E-504`) with cross-language Hinglish/Kannada-English symptom RAG.
- `ticketing.py` — SAP PM Work Order & Jira Maintenance ticketing store (`data/tickets.json`) with spare-part warehouse reservation and a mandatory **Safety Read-Back Gate**.
- `demo_engine.py` — Offline simulator mirroring the RAG, Safety Read-Back Gate, and ticketing loop when running without a Gemini API key.
- `static/` — Hands-free shopfloor Web Audio UI (`index.html`, `styles.css`, `app.js`, `pcm-processor.js` AudioWorklet for 16 kHz PCM capture and 24 kHz PCM playback with instant barge-in cancellation).
- `tests/test_plantpulse.py` — Automated tests for cross-language RAG, Safety Read-Back Gate, REST APIs, and WebSocket flow.

## Quick Start

1. **Configure your Gemini API key** (optional for Demo Mode, required for Live Voice):
   ```powershell
   Copy-Item .env.example .env
   # Edit .env and set GEMINI_API_KEY=...
   ```

2. **Run the server**:
   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000 --reload
   ```

3. **Open in browser**:
   Navigate to `http://127.0.0.1:8000` (microphone capture requires `localhost` or HTTPS).

4. **Run tests**:
   ```powershell
   .\.venv\Scripts\python.exe -m pytest -v
   ```
