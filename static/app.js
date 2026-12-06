(() => {
  const connectBtn = document.getElementById("connectBtn");
  const micBtn = document.getElementById("micBtn");
  const interruptBtn = document.getElementById("interruptBtn");
  const machineSelect = document.getElementById("machineSelect");
  const languageSelect = document.getElementById("languageSelect");
  const modeSelect = document.getElementById("modeSelect");
  const statusPill = document.getElementById("statusPill");
  const metricMode = document.getElementById("metricMode");
  const metricLatency = document.getElementById("metricLatency");
  const metricRag = document.getElementById("metricRag");
  const metricBargeIn = document.getElementById("metricBargeIn");
  const micMeterFill = document.getElementById("micMeterFill");
  const speakingState = document.getElementById("speakingState");
  const transcriptBox = document.getElementById("transcriptBox");
  const textForm = document.getElementById("textForm");
  const textInput = document.getElementById("textInput");
  const sopContainer = document.getElementById("sopContainer");
  const sopMatchBadge = document.getElementById("sopMatchBadge");
  const ticketsList = document.getElementById("ticketsList");
  const refreshTicketsBtn = document.getElementById("refreshTicketsBtn");
  const readbackBanner = document.getElementById("readbackBanner");
  const readbackText = document.getElementById("readbackText");
  const confirmReadbackBtn = document.getElementById("confirmReadbackBtn");
  const demoTtsToggle = document.getElementById("demoTtsToggle");

  let ws = null;
  let sessionMode = null;
  let captureCtx = null;
  let playbackCtx = null;
  let micStream = null;
  let workletNode = null;
  let isMicActive = false;
  let nextPlayTime = 0;
  let activeAudioSources = [];
  let bargeInLocalCount = 0;

  function addMessage(role, text) {
    const div = document.createElement("div");
    div.className = `msg ${role}`;
    div.textContent = text;
    transcriptBox.appendChild(div);
    transcriptBox.scrollTop = transcriptBox.scrollHeight;
  }

  function stopPlaybackQueue(notifyServer = false) {
    for (const src of activeAudioSources) {
      try {
        src.stop();
      } catch (_) {}
    }
    activeAudioSources = [];
    if (playbackCtx) {
      nextPlayTime = playbackCtx.currentTime;
    }
    if ("speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
    speakingState.textContent = "Interrupted";
    if (notifyServer && ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ type: "interrupt" }));
    }
  }

  function playPcm24k(arrayBuffer) {
    if (!playbackCtx) {
      playbackCtx = new (window.AudioContext || window.webkitAudioContext)({
        sampleRate: 24000,
      });
      nextPlayTime = playbackCtx.currentTime;
    }
    if (playbackCtx.state === "suspended") {
      playbackCtx.resume();
    }

    const int16 = new Int16Array(arrayBuffer);
    const float32 = new Float32Array(int16.length);
    for (let i = 0; i < int16.length; i++) {
      float32[i] = int16[i] / 32768;
    }

    const audioBuffer = playbackCtx.createBuffer(1, float32.length, 24000);
    audioBuffer.getChannelData(0).set(float32);

    const source = playbackCtx.createBufferSource();
    source.buffer = audioBuffer;
    source.connect(playbackCtx.destination);

    const startAt = Math.max(playbackCtx.currentTime + 0.02, nextPlayTime);
    source.start(startAt);
    nextPlayTime = startAt + audioBuffer.duration;
    activeAudioSources.push(source);
    speakingState.textContent = "Speaking (24kHz PCM)";

    source.onended = () => {
      activeAudioSources = activeAudioSources.filter((s) => s !== source);
      if (activeAudioSources.length === 0) {
        speakingState.textContent = isMicActive ? "Listening" : "Idle";
      }
    };
  }

  function speakDemoFallback(text) {
    if (!demoTtsToggle.checked || !("speechSynthesis" in window)) return;
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(text);
    utter.lang = "en-IN";
    utter.rate = 1.05;
    speakingState.textContent = "Speaking (Demo TTS)";
    utter.onend = () => {
      speakingState.textContent = isMicActive ? "Listening" : "Idle";
    };
    window.speechSynthesis.speak(utter);
  }

  function renderSopCard(sop, matchedVia, ragMs) {
    sopMatchBadge.textContent = `${matchedVia} (${ragMs} ms)`;
    const ppeTags = (sop.ppe_required || []).map((p) => `<span>&bull; ${p}</span>`).join(" ");
    const stepsHtml = (sop.steps || []).map((s) => `<li>${s}</li>`).join("");

    sopContainer.className = "sop-card-body";
    sopContainer.innerHTML = `
      <div class="sop-head">
        <div>
          <span class="error-code-pill">${sop.error_code}</span>
          <strong>${sop.title}</strong>
        </div>
        <span class="badge-muted">${sop.sop_id} &bull; ${sop.severity}</span>
      </div>
      <div class="safety-box">
        <strong>Safety / LOTO:</strong> ${sop.safety_warning}
      </div>
      <div class="sop-meta">
        <span><strong>Machines:</strong> ${(sop.machine_models || []).join(", ")}</span>
        <span><strong>PPE:</strong> ${ppeTags}</span>
      </div>
      <ol class="sop-steps">${stepsHtml}</ol>
      <div class="sop-meta">
        <span><strong>Manual:</strong> ${sop.manual_reference}</span>
        <span><strong>Spare Part:</strong> <code>${sop.recommended_spare_part_sku}</code> (${sop.recommended_spare_part_name})</span>
      </div>
    `;
  }

  function renderTickets(tickets) {
    if (!tickets || tickets.length === 0) {
      ticketsList.innerHTML = `<div class="sop-empty">No maintenance tickets dispatched yet.</div>`;
      return;
    }
    ticketsList.innerHTML = tickets
      .map((t) => {
        const partHtml = t.spare_part
          ? `<div class="ticket-sub">Spare: ${t.spare_part.sku} &bull; ${t.spare_part.status} (Bin ${t.spare_part.warehouse_bin})</div>`
          : "";
        return `
          <div class="ticket-card">
            <div class="ticket-top">
              <span class="ticket-ids">${t.jira_key} / ${t.sap_work_order}</span>
              <span class="badge-muted">${t.priority} &bull; ${t.status}</span>
            </div>
            <div><strong>${t.machine_id}</strong> &mdash; ${t.error_code}: ${t.issue_summary}</div>
            ${partHtml}
            <div class="ticket-sub">Safety Read-Back Verified: ${t.safety_readback_verified ? "YES" : "NO"}</div>
          </div>
        `;
      })
      .join("");
  }

  async function refreshTickets() {
    try {
      const res = await fetch("/api/tickets");
      const data = await res.json();
      renderTickets(data.tickets);
    } catch (err) {
      console.error("Failed to fetch tickets", err);
    }
  }

  function setConnectedUi(connected) {
    statusPill.textContent = connected ? "Connected" : "Disconnected";
    statusPill.className = `status-pill ${connected ? "connected" : "disconnected"}`;
    connectBtn.textContent = connected ? "Disconnect" : "Connect Live Session";
    micBtn.disabled = !connected;
    interruptBtn.disabled = !connected;
  }

  async function startMic() {
    if (isMicActive) return;
    micStream = await navigator.mediaDevices.getUserMedia({
      audio: {
        channelCount: 1,
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    });

    captureCtx = new (window.AudioContext || window.webkitAudioContext)();
    await captureCtx.audioWorklet.addModule("/static/pcm-processor.js");

    const source = captureCtx.createMediaStreamSource(micStream);
    workletNode = new AudioWorkletNode(captureCtx, "pcm-16k-processor");
    workletNode.port.onmessage = (event) => {
      const { pcm, rms } = event.data;
      const level = Math.min(100, Math.round(rms * 420));
      micMeterFill.style.width = `${level}%`;

      // Client-side voice barge-in detection in Demo mode
      if (sessionMode === "demo" && rms > 0.08 && window.speechSynthesis?.speaking) {
        stopPlaybackQueue(true);
      }

      if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(pcm);
      }
    };

    source.connect(workletNode);
    workletNode.connect(captureCtx.destination);
    isMicActive = true;
    micBtn.textContent = "Stop Mic";
    micBtn.classList.add("recording");
    speakingState.textContent = "Listening";
  }

  function stopMic() {
    if (!isMicActive) return;
    isMicActive = false;
    micBtn.textContent = "Start Mic (16kHz PCM)";
    micBtn.classList.remove("recording");
    micMeterFill.style.width = "0%";
    speakingState.textContent = "Idle";

    if (workletNode) {
      workletNode.disconnect();
      workletNode = null;
    }
    if (captureCtx) {
      captureCtx.close();
      captureCtx = null;
    }
    if (micStream) {
      micStream.getTracks().forEach((t) => t.stop());
      micStream = null;
    }
  }

  function connectWebSocket() {
    if (ws && ws.readyState === WebSocket.OPEN) {
      stopMic();
      stopPlaybackQueue(false);
      ws.close();
      return;
    }

    const proto = window.location.protocol === "https:" ? "wss" : "ws";
    const params = new URLSearchParams({
      mode: modeSelect.value,
      machine_id: machineSelect.value,
      language_hint: languageSelect.value,
    });
    ws = new WebSocket(`${proto}://${window.location.host}/ws/live?${params.toString()}`);
    ws.binaryType = "arraybuffer";

    ws.onopen = () => {
      setConnectedUi(true);
    };

    ws.onclose = () => {
      stopMic();
      setConnectedUi(false);
      addMessage("system", "Session closed.");
    };

    ws.onmessage = (event) => {
      if (event.data instanceof ArrayBuffer) {
        playPcm24k(event.data);
        return;
      }

      const data = JSON.parse(event.data);
      switch (data.type) {
        case "session_ready":
          sessionMode = data.mode;
          metricMode.textContent = `${data.mode.toUpperCase()} (${data.model})`;
          addMessage("system", `Connected in ${data.mode.toUpperCase()} mode for ${data.machine_id}.`);
          break;
        case "transcript":
          addMessage(data.role, data.text);
          if (data.role === "assistant" && sessionMode === "demo") {
            speakDemoFallback(data.text);
          }
          break;
        case "interrupted":
          stopPlaybackQueue(false);
          bargeInLocalCount = data.barge_in_count ?? bargeInLocalCount + 1;
          metricBargeIn.textContent = String(bargeInLocalCount);
          addMessage("system", "Barge-in detected: playback cleared immediately.");
          break;
        case "telemetry":
          if (data.first_audio_ms !== undefined) {
            metricLatency.textContent = `${data.first_audio_ms} ms`;
          }
          if (data.rag_ms !== undefined) {
            metricRag.textContent = `${data.rag_ms} ms`;
          }
          if (data.barge_in_count !== undefined) {
            metricBargeIn.textContent = String(data.barge_in_count);
          }
          break;
        case "sop_card":
          renderSopCard(data.sop, data.matched_via, data.rag_ms);
          break;
        case "readback_pending":
          readbackText.textContent = data.readback_summary;
          readbackBanner.classList.remove("hidden");
          break;
        case "ticket_created":
          readbackBanner.classList.add("hidden");
          refreshTickets();
          break;
        case "error":
          addMessage("system", `Error: ${data.message}`);
          break;
      }
    };
  }

  function sendTextQuery(text) {
    const clean = text.trim();
    if (!clean) return;
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      addMessage("system", "Connecting session automatically...");
      connectWebSocket();
      setTimeout(() => {
        if (ws && ws.readyState === WebSocket.OPEN) {
          ws.send(JSON.stringify({ type: "text_input", text: clean }));
        }
      }, 350);
      return;
    }
    ws.send(JSON.stringify({ type: "text_input", text: clean }));
  }

  connectBtn.addEventListener("click", connectWebSocket);
  micBtn.addEventListener("click", () => (isMicActive ? stopMic() : startMic()));
  interruptBtn.addEventListener("click", () => stopPlaybackQueue(true));
  refreshTicketsBtn.addEventListener("click", refreshTickets);

  confirmReadbackBtn.addEventListener("click", () => {
    sendTextQuery("Haan confirm karo, ticket dispatch kar do");
  });

  textForm.addEventListener("submit", (e) => {
    e.preventDefault();
    sendTextQuery(textInput.value);
    textInput.value = "";
  });

  document.querySelectorAll(".chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      sendTextQuery(chip.getAttribute("data-prompt") || "");
    });
  });

  refreshTickets();
})();
