(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const SHAPES = ["▲", "◆", "●", "■"];

  const state = {
    view: "viewHome",
    lanIp: null,
    useLanUrl: false,
    // Scanner
    stream: null,
    scanning: false,
    scanRaf: null,
    facingMode: "environment",
    detector: null,
    // Host
    hostWs: null,
    roomCode: null,
    hostToken: null,
    hostTimerInterval: null,
    currentHostOptions: [],
    // Player
    playerWs: null,
    playerName: "",
    playerAvatar: "🦊",
    playerTimerInterval: null,
    currentQIndex: -1,
    hasAnswered: false,
    playerScore: 0,
  };

  function showView(viewId) {
    if (state.view === "viewJoin" && viewId !== "viewJoin") {
      stopCamera();
    }
    if (state.view === "viewHostLive" && viewId !== "viewHostLive") {
      if (state.hostTimerInterval) clearInterval(state.hostTimerInterval);
      if (state.hostWs) {
        state.hostWs.onclose = null;
        state.hostWs.close();
        state.hostWs = null;
      }
    }
    if (state.view === "viewPlayerLive" && viewId !== "viewPlayerLive") {
      if (state.playerTimerInterval) clearInterval(state.playerTimerInterval);
      if (state.playerWs) {
        state.playerWs.onclose = null;
        state.playerWs.close();
        state.playerWs = null;
      }
      state.playerId = null;
    }
    state.view = viewId;
    document.querySelectorAll(".view").forEach((el) => {
      el.classList.toggle("active", el.id === viewId);
    });
  }

  function escapeHtml(str) {
    const div = document.createElement("div");
    div.textContent = str ?? "";
    return div.innerHTML;
  }

  function extractRoomCode(raw) {
    if (!raw) return null;
    const trimmed = raw.trim();
    try {
      const url = new URL(trimmed);
      const param = url.searchParams.get("room");
      if (param && /^[A-Za-z0-9]{4,10}$/.test(param.trim())) {
        return param.trim().toUpperCase();
      }
    } catch {
      // Not a URL, check regex below
    }
    const match = trimmed.match(/(?:room=|\/)([A-Za-z0-9]{6})\b/i);
    if (match) return match[1].toUpperCase();
    if (/^[A-Za-z0-9]{6}$/.test(trimmed)) return trimmed.toUpperCase();
    return null;
  }

  function playBeep() {
    try {
      const ctx = new (window.AudioContext || window.webkitAudioContext)();
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.setValueAtTime(880, ctx.currentTime);
      gain.gain.setValueAtTime(0.08, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.16);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start();
      osc.stop(ctx.currentTime + 0.17);
    } catch {
      // Audio optional
    }
  }

  // ==================== QR SCANNER ====================
  async function initDetector() {
    if (state.detector) return state.detector;
    if ("BarcodeDetector" in window) {
      try {
        const formats = await window.BarcodeDetector.getSupportedFormats();
        if (formats.includes("qr_code")) {
          state.detector = new window.BarcodeDetector({ formats: ["qr_code"] });
          return state.detector;
        }
      } catch {
        // Fallback to jsQR
      }
    }
    return null;
  }

  async function decodeCanvas(canvas, ctx) {
    const detector = await initDetector();
    if (detector) {
      try {
        const codes = await detector.detect(canvas);
        if (codes.length > 0 && codes[0].rawValue) {
          return codes[0].rawValue;
        }
      } catch {
        // Fallback to jsQR
      }
    }
    if (typeof window.jsQR === "function") {
      const imgData = ctx.getImageData(0, 0, canvas.width, canvas.height);
      const code = window.jsQR(imgData.data, imgData.width, imgData.height, {
        inversionAttempts: "dontInvert",
      });
      if (code && code.data) return code.data;
    }
    return null;
  }

  function setDirectJoinMode(enabled, roomCode = "") {
    $("scannerCard").hidden = enabled;
    $("btnShowScanner").hidden = !enabled;
    $("joinSplitPanel").classList.toggle("direct-join", enabled);
    $("joinFormSubtitle").textContent = enabled && roomCode
      ? `Room ${roomCode} ready — enter your nickname and tap Join!`
      : "Room code auto-fills when you scan a QR code";
  }

  function handleScannedText(rawText) {
    const code = extractRoomCode(rawText);
    if (!code) {
      $("scannerMessage").textContent = `Scanned "${rawText}", but no valid room code was found.`;
      return false;
    }
    playBeep();
    $("joinRoomCode").value = code;
    $("scannerMessage").textContent = `Scanned Room ${code}! Enter your nickname and click Join.`;
    $("scannerStatus").textContent = "Scanned ✓";
    stopCamera();
    setDirectJoinMode(true, code);
    $("joinNickname").focus();
    return true;
  }

  async function startCamera() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      $("scannerMessage").textContent =
        "Camera API unavailable in this browser context. Upload a QR image or enter the code manually.";
      return;
    }
    stopCamera();
    $("scannerMessage").textContent = "Starting camera…";
    $("scannerStatus").textContent = "Starting";
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: state.facingMode, width: { ideal: 1280 }, height: { ideal: 720 } },
        audio: false,
      });
      state.stream = stream;
      state.scanning = true;
      const video = $("scannerVideo");
      video.srcObject = stream;
      await video.play();

      $("scannerPlaceholder").hidden = true;
      $("btnStopCamera").hidden = false;
      $("btnToggleCamera").hidden = false;
      $("scannerStatus").textContent = "Scanning…";
      $("scannerMessage").textContent = "Align the QR code inside the frame.";

      const canvas = $("scannerCanvas");
      const ctx = canvas.getContext("2d", { willReadFrequently: true });

      const tick = async () => {
        if (!state.scanning) return;
        if (video.readyState >= 2 && video.videoWidth > 0) {
          canvas.width = video.videoWidth;
          canvas.height = video.videoHeight;
          ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
          const raw = await decodeCanvas(canvas, ctx);
          if (raw && handleScannedText(raw)) {
            return;
          }
        }
        state.scanRaf = requestAnimationFrame(tick);
      };
      state.scanRaf = requestAnimationFrame(tick);
    } catch (err) {
      $("scannerStatus").textContent = "No Camera";
      $("scannerPlaceholder").hidden = false;
      $("scannerMessage").textContent =
        `Camera access denied or unavailable (${err.message}). You can upload a QR image or type the room code.`;
    }
  }

  function stopCamera() {
    state.scanning = false;
    if (state.scanRaf) {
      cancelAnimationFrame(state.scanRaf);
      state.scanRaf = null;
    }
    if (state.stream) {
      state.stream.getTracks().forEach((t) => t.stop());
      state.stream = null;
    }
    const video = $("scannerVideo");
    if (video) video.srcObject = null;
    $("scannerPlaceholder").hidden = false;
    $("btnStopCamera").hidden = true;
    $("btnToggleCamera").hidden = true;
  }

  async function handleQrImageUpload(file) {
    if (!file) return;
    $("scannerMessage").textContent = "Reading QR image…";
    const img = new Image();
    const url = URL.createObjectURL(file);
    img.onload = async () => {
      const canvas = $("scannerCanvas");
      const ctx = canvas.getContext("2d", { willReadFrequently: true });
      canvas.width = img.naturalWidth || 512;
      canvas.height = img.naturalHeight || 512;
      ctx.drawImage(img, 0, 0);
      URL.revokeObjectURL(url);
      const raw = await decodeCanvas(canvas, ctx);
      if (!raw) {
        $("scannerMessage").textContent = "Could not detect a QR code in that image.";
      } else {
        handleScannedText(raw);
      }
    };
    img.onerror = () => {
      URL.revokeObjectURL(url);
      $("scannerMessage").textContent = "Failed to load the selected image.";
    };
    img.src = url;
  }

  // ==================== HOST SETUP & BUILDER ====================
  async function loadQuizzes() {
    const res = await fetch("/api/quizzes");
    const data = await res.json();
    const grid = $("quizGrid");
    grid.innerHTML = "";
    data.quizzes.forEach((quiz) => {
      const card = document.createElement("article");
      card.className = "glass-card quiz-card";
      card.innerHTML = `
        <div>
          <span class="quiz-cat">${escapeHtml(quiz.category)} · ${quiz.questions.length} Qs</span>
          <h3>${escapeHtml(quiz.title)}</h3>
          <p class="muted">${escapeHtml(quiz.description || "")}</p>
        </div>
        <button class="btn btn-primary full-width" type="button">Host Live Room</button>
      `;
      card.querySelector("button").addEventListener("click", () => createHostRoom(quiz.id));
      grid.appendChild(card);
    });
  }

  function addBuilderQuestion(prefill = null) {
    const container = $("builderQuestions");
    const idx = container.children.length;
    const radioName = `correct_${Date.now()}_${idx}`;
    const item = document.createElement("div");
    item.className = "builder-q-item";
    item.innerHTML = `
      <div class="builder-q-head">
        <strong>Question ${idx + 1}</strong>
        <button type="button" class="btn btn-danger btn-sm remove-q-btn">Remove</button>
      </div>
      <label class="field">
        <span>Prompt</span>
        <input type="text" class="bq-prompt" placeholder="Enter your question…" value="${escapeHtml(prefill?.prompt || "")}" required />
      </label>
      <div class="builder-opts">
        ${[0, 1, 2, 3]
          .map(
            (i) => `
          <label class="field">
            <span>
              <input type="radio" name="${radioName}" value="${i}" ${i === (prefill?.correct_index ?? 0) ? "checked" : ""} />
              Option ${i + 1} (correct?)
            </span>
            <input type="text" class="bq-opt" placeholder="Option ${i + 1}" value="${escapeHtml(prefill?.options?.[i] || "")}" required />
          </label>
        `
          )
          .join("")}
      </div>
      <label class="field">
        <span>Time Limit (seconds)</span>
        <input type="number" class="bq-time" min="5" max="90" value="${prefill?.time_limit ?? 20}" />
      </label>
    `;
    item.querySelector(".remove-q-btn").addEventListener("click", () => {
      if (container.children.length > 1) item.remove();
    });
    container.appendChild(item);
  }

  function openBuilderModal() {
    $("builderQuestions").innerHTML = "";
    addBuilderQuestion();
    $("builderModal").hidden = false;
  }

  async function submitCustomQuiz(e) {
    e.preventDefault();
    const title = $("builderTitle").value.trim();
    const category = $("builderCategory").value.trim();
    const description = $("builderDesc").value.trim();
    const qItems = [...$("builderQuestions").querySelectorAll(".builder-q-item")];
    const questions = qItems.map((el) => {
      const prompt = el.querySelector(".bq-prompt").value.trim();
      const options = [...el.querySelectorAll(".bq-opt")].map((o) => o.value.trim());
      const checked = el.querySelector('input[type="radio"]:checked');
      const correct_index = checked ? Number(checked.value) : 0;
      const time_limit = Number(el.querySelector(".bq-time").value) || 20;
      return { prompt, options, correct_index, time_limit };
    });

    const res = await fetch("/api/quizzes", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title, category, description, questions }),
    });
    if (!res.ok) {
      alert("Please check all question fields and try again.");
      return;
    }
    $("builderModal").hidden = true;
    $("builderForm").reset();
    await loadQuizzes();
  }

  // ==================== HOST LIVE ROOM ====================
  async function fetchServerInfo() {
    if (state.lanIp) return state.lanIp;
    try {
      const res = await fetch("/api/server-info");
      const data = await res.json();
      state.lanIp = data.lan_ip;
    } catch {
      state.lanIp = window.location.hostname;
    }
    return state.lanIp;
  }

  function getJoinUrl() {
    const port = window.location.port ? `:${window.location.port}` : "";
    const base = state.useLanUrl && state.lanIp
      ? `${window.location.protocol}//${state.lanIp}${port}`
      : window.location.origin;
    return `${base}/?room=${state.roomCode}`;
  }

  function refreshHostQr() {
    const url = getJoinUrl();
    $("hostJoinUrl").value = url;
    $("hostQrImg").src = `/api/qr?text=${encodeURIComponent(url)}`;
    $("btnToggleLanUrl").textContent = state.useLanUrl ? "Use Browser Origin" : "Use Wi-Fi LAN IP";
  }

  async function createHostRoom(quizId) {
    await fetchServerInfo();
    const res = await fetch("/api/rooms", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ quiz_id: quizId }),
    });
    const data = await res.json();
    state.roomCode = data.room_code;
    state.hostToken = data.host_token;
    state.useLanUrl =
      window.location.hostname === "localhost" || window.location.hostname === "127.0.0.1";

    $("hostQuizTitle").textContent = data.quiz.title;
    $("hostRoomCode").textContent = data.room_code;
    $("hostPlayerCount").textContent = "0";
    $("hostPlayerList").innerHTML = '<div class="empty-state">Waiting for players to scan the QR code…</div>';
    $("hostLeaderboardList").innerHTML = "";
    $("hostPodium").innerHTML = "";
    $("hostFinalList").innerHTML = "";
    refreshHostQr();

    $("hostLobbyPanel").hidden = false;
    $("hostQuestionPanel").hidden = true;
    $("hostFinishedPanel").hidden = true;
    showView("viewHostLive");

    connectHostWs();
  }

  function connectHostWs(onReady = null) {
    if (state.hostWs) {
      state.hostWs.onclose = null;
      state.hostWs.close();
    }
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const ws = new WebSocket(`${proto}//${window.location.host}/ws/host/${state.roomCode}?token=${encodeURIComponent(state.hostToken)}`);
    state.hostWs = ws;

    ws.onopen = () => {
      if (typeof onReady === "function") onReady();
    };
    ws.onmessage = (event) => {
      const msg = JSON.parse(event.data);
      handleHostMessage(msg);
    };
    ws.onclose = () => {
      if (state.view === "viewHostLive" && state.roomCode && state.hostToken) {
        setTimeout(() => {
          if (state.view === "viewHostLive" && state.hostWs === ws) {
            connectHostWs();
          }
        }, 1500);
      }
    };
  }

  function sendHostAction(action, extra = {}) {
    const payload = { action, ...extra };
    if (state.hostWs && state.hostWs.readyState === WebSocket.OPEN) {
      state.hostWs.send(JSON.stringify(payload));
    } else if (state.roomCode && state.hostToken) {
      connectHostWs(() => {
        state.hostWs?.send(JSON.stringify(payload));
      });
    }
  }

  function startCountdown(seconds, labelEl, fillEl, intervalKey) {
    if (state[intervalKey]) clearInterval(state[intervalKey]);
    const total = Math.max(1, seconds);
    const deadline = Date.now() + total * 1000;
    const update = () => {
      const rem = Math.max(0, (deadline - Date.now()) / 1000);
      labelEl.textContent = `${Math.ceil(rem)}s`;
      fillEl.style.width = `${Math.max(0, (rem / total) * 100)}%`;
      if (rem <= 0) clearInterval(state[intervalKey]);
    };
    update();
    state[intervalKey] = setInterval(update, 200);
  }

  function formatOrdinalRank(rank) {
    const n = Number(rank) || 0;
    const mod100 = n % 100;
    if (mod100 >= 11 && mod100 <= 13) return `${n}th`;
    const mod10 = n % 10;
    if (mod10 === 1) return `${n}st`;
    if (mod10 === 2) return `${n}nd`;
    if (mod10 === 3) return `${n}rd`;
    return `${n}th`;
  }

  function renderLeaderboardRows(container, board, limit = 15, selfName = null, allowRemove = false) {
    container.innerHTML = "";
    const medals = { 1: "🥇 ", 2: "🥈 ", 3: "🥉 " };
    board.slice(0, limit).forEach((p) => {
      const row = document.createElement("div");
      const isMe = selfName && p.name === selfName;
      row.className = isMe ? "lb-row is-me" : "lb-row";
      const rankLabel = `${medals[p.rank] || ""}${formatOrdinalRank(p.rank)}`;
      const delta = p.last_points > 0 ? ` <small style="color:#6ee7b7">(+${p.last_points.toLocaleString()})</small>` : "";
      row.innerHTML = `
        <div class="lb-left">
          <span class="lb-rank-badge">${rankLabel}</span>
          <span>${escapeHtml(p.avatar)}</span>
          <span>${escapeHtml(p.name)}${isMe ? " (You)" : ""}</span>
        </div>
        <div style="display:flex;align-items:center;gap:8px;">
          <span class="lb-score">${p.score.toLocaleString()} pts${delta}</span>
          ${allowRemove ? `<button type="button" class="remove-player-btn" title="Remove ${escapeHtml(p.name)}">✕</button>` : ""}
        </div>
      `;
      if (allowRemove) {
        row.querySelector(".remove-player-btn").addEventListener("click", () => {
          sendHostAction("remove_player", { player_id: p.player_id });
        });
      }
      container.appendChild(row);
    });
  }

  function renderPodium(podiumEl, listEl, board, selfName = null) {
    podiumEl.innerHTML = "";
    const medals = ["🥇", "🥈", "🥉"];
    board.slice(0, 3).forEach((p, idx) => {
      const card = document.createElement("div");
      card.className = `podium-card rank-${idx + 1}`;
      card.innerHTML = `
        <div class="podium-medal">${medals[idx]}</div>
        <div style="font-size:1.8rem">${escapeHtml(p.avatar)}</div>
        <strong>${escapeHtml(p.name)}</strong>
        <div class="lb-score">${p.score.toLocaleString()} pts</div>
      `;
      podiumEl.appendChild(card);
    });
    renderLeaderboardRows(listEl, board, 20, selfName);
  }

  function handleHostMessage(msg) {
    if (msg.type === "lobby_update") {
      const connected = msg.players.filter((p) => p.connected);
      $("hostPlayerCount").textContent = connected.length;
      const list = $("hostPlayerList");
      if (connected.length === 0) {
        list.innerHTML = '<div class="empty-state">Waiting for players to scan the QR code…</div>';
      } else {
        list.innerHTML = "";
        connected.forEach((p) => {
          const chip = document.createElement("div");
          chip.className = "player-chip";
          chip.innerHTML = `<span>${escapeHtml(p.avatar)} ${escapeHtml(p.name)}</span><button type="button" class="remove-player-btn" title="Remove ${escapeHtml(p.name)}">✕</button>`;
          chip.querySelector(".remove-player-btn").addEventListener("click", () => {
            sendHostAction("remove_player", { player_id: p.player_id });
          });
          list.appendChild(chip);
        });
      }
    } else if (msg.type === "question_start") {
      $("hostLobbyPanel").hidden = true;
      $("hostQuestionPanel").hidden = false;
      $("hostFinishedPanel").hidden = true;
      $("hostLeaderboardBox").hidden = true;
      $("btnRevealNow").hidden = false;
      $("btnNextQuestion").hidden = false;
      $("btnNextQuestion").textContent =
        msg.question_index >= msg.total_questions - 1 ? "Finish Quiz" : "Next Question →";

      $("hostQProgress").textContent = `Question ${msg.question_index + 1} / ${msg.total_questions}`;
      $("hostAnswerCounter").textContent = `${msg.answered_count} / ${msg.total_players} Answered`;
      $("hostQPrompt").textContent = msg.prompt;
      state.currentHostOptions = msg.options;

      const grid = $("hostOptionsGrid");
      grid.innerHTML = msg.options
        .map(
          (opt, idx) => `
          <div class="host-option-card" data-opt="${idx}">
            <div class="option-bar" style="width:0%"></div>
            <span class="option-label">${SHAPES[idx] || "•"} ${escapeHtml(opt)}</span>
            <span class="option-count"></span>
          </div>
        `
        )
        .join("");

      startCountdown(msg.time_limit, $("hostTimer"), $("hostTimerFill"), "hostTimerInterval");
    } else if (msg.type === "answer_count") {
      $("hostAnswerCounter").textContent = `${msg.answered_count} / ${msg.total_players} Answered`;
    } else if (msg.type === "question_reveal") {
      if (state.hostTimerInterval) clearInterval(state.hostTimerInterval);
      $("hostTimer").textContent = "Time's Up";
      $("hostTimerFill").style.width = "0%";
      $("btnRevealNow").hidden = true;
      $("btnNextQuestion").hidden = false;
      $("btnNextQuestion").textContent = msg.is_last ? "Show Final Podium" : "Next Question";

      const totalVotes = msg.option_counts.reduce((a, b) => a + b, 0) || 1;
      [...$("hostOptionsGrid").children].forEach((card, idx) => {
        const count = msg.option_counts[idx] || 0;
        const pct = Math.round((count / totalVotes) * 100);
        card.querySelector(".option-bar").style.width = `${pct}%`;
        card.querySelector(".option-count").textContent = `${count}`;
        if (idx === msg.correct_index) {
          card.classList.add("correct");
        } else {
          card.classList.add("dimmed");
        }
      });

      $("hostLeaderboardBox").hidden = false;
      renderLeaderboardRows($("hostLeaderboardList"), msg.leaderboard, 15, null, true);
    } else if (msg.type === "quiz_finished") {
      if (state.hostTimerInterval) clearInterval(state.hostTimerInterval);
      $("hostLobbyPanel").hidden = true;
      $("hostQuestionPanel").hidden = true;
      $("hostFinishedPanel").hidden = false;
      $("hostFinalTitle").textContent = `${msg.quiz_title} — Final Standings`;
      renderPodium($("hostPodium"), $("hostFinalList"), msg.leaderboard);
    }
  }

  // ==================== PLAYER JOIN & LIVE ====================
  async function joinRoomAsPlayer(e) {
    e.preventDefault();
    const code = $("joinRoomCode").value.trim().toUpperCase();
    const name = $("joinNickname").value.trim();
    const errEl = $("joinError");
    errEl.textContent = "";

    if (!code || code.length < 4) {
      errEl.textContent = "Please scan a QR code or enter a valid room code.";
      return;
    }
    if (!name) {
      errEl.textContent = "Please enter your nickname.";
      return;
    }

    const check = await fetch(`/api/rooms/${encodeURIComponent(code)}`);
    if (!check.ok) {
      errEl.textContent = `Room "${code}" was not found. Check the code and try again.`;
      return;
    }

    state.roomCode = code;
    state.playerName = name;
    state.playerId = null;
    state.playerScore = 0;
    connectPlayerWs();
  }

  function connectPlayerWs() {
    if (state.playerWs) {
      state.playerWs.onclose = null;
      state.playerWs.close();
    }
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const idParam = state.playerId ? `&player_id=${encodeURIComponent(state.playerId)}` : "";
    const wsUrl = `${proto}//${window.location.host}/ws/player/${encodeURIComponent(state.roomCode)}?name=${encodeURIComponent(state.playerName)}&avatar=${encodeURIComponent(state.playerAvatar)}${idParam}`;
    const ws = new WebSocket(wsUrl);
    state.playerWs = ws;

    ws.onmessage = (event) => {
      const msg = JSON.parse(event.data);
      handlePlayerMessage(msg);
    };
    ws.onclose = () => {
      if (state.view === "viewPlayerLive" && state.roomCode && state.playerId) {
        setTimeout(() => {
          if (state.view === "viewPlayerLive" && state.playerWs === ws) {
            connectPlayerWs();
          }
        }, 1500);
      }
    };
  }

  function handlePlayerMessage(msg) {
    if (msg.type === "kicked") {
      if (state.playerTimerInterval) clearInterval(state.playerTimerInterval);
      if (state.playerWs) {
        state.playerWs.onclose = null;
        state.playerWs.close();
        state.playerWs = null;
      }
      state.playerId = null;
      showView("viewJoin");
      $("joinError").textContent = msg.message || "You were removed by the host.";
      return;
    }
    if (msg.type === "error") {
      $("joinError").textContent = msg.message;
      return;
    }
    if (msg.type === "joined") {
      state.playerId = msg.player_id;
      state.playerName = msg.name;
      $("playerSelfBadge").textContent = `${msg.avatar} ${msg.name}`;
      $("playerRoomSubtitle").textContent = `${msg.quiz_title} · Room ${msg.room_code}`;
      $("playerLobbyPanel").hidden = false;
      $("playerQuestionPanel").hidden = true;
      $("playerRevealPanel").hidden = true;
      $("playerFinishedPanel").hidden = true;
      showView("viewPlayerLive");
    } else if (msg.type === "lobby_update") {
      const connected = msg.players.filter((p) => p.connected);
      $("playerLobbyRoster").innerHTML = connected
        .map((p) => `<span class="player-chip">${escapeHtml(p.avatar)} ${escapeHtml(p.name)}</span>`)
        .join("");
    } else if (msg.type === "question_start") {
      state.currentQIndex = msg.question_index;
      state.hasAnswered = Boolean(msg.already_answered);
      $("playerLobbyPanel").hidden = true;
      $("playerRevealPanel").hidden = true;
      $("playerFinishedPanel").hidden = true;
      $("playerQuestionPanel").hidden = false;

      $("playerQProgress").textContent = `Q${msg.question_index + 1} / ${msg.total_questions}`;
      $("playerScorePill").textContent = `Score: ${state.playerScore.toLocaleString()}`;
      $("playerQPrompt").textContent = msg.prompt;
      $("playerStatusMsg").textContent = state.hasAnswered
        ? "Answer locked in! Rankings will appear when the timer ends…"
        : "Tap an option before time runs out!";

      const grid = $("playerAnswerGrid");
      grid.innerHTML = "";
      msg.options.forEach((opt, idx) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "answer-btn";
        if (state.hasAnswered && msg.selected_option === idx) {
          btn.classList.add("selected");
        }
        btn.disabled = state.hasAnswered;
        btn.dataset.idx = String(idx);
        btn.innerHTML = `<span class="opt-shape">${SHAPES[idx] || "•"}</span><span>${escapeHtml(opt)}</span>`;
        btn.addEventListener("click", () => submitPlayerAnswer(idx, btn));
        grid.appendChild(btn);
      });

      startCountdown(msg.time_limit, $("playerTimer"), $("playerTimerFill"), "playerTimerInterval");
    } else if (msg.type === "answer_ack") {
      $("playerStatusMsg").textContent = "Answer locked in! Rankings will appear when the timer ends…";
    } else if (msg.type === "question_reveal") {
      if (state.playerTimerInterval) clearInterval(state.playerTimerInterval);
      $("playerLobbyPanel").hidden = true;
      $("playerQuestionPanel").hidden = true;
      $("playerFinishedPanel").hidden = true;
      $("playerRevealPanel").hidden = false;

      state.playerScore = msg.your_score;
      const ans = msg.your_answer;
      const banner = $("playerFeedbackBanner");
      if (ans && ans.is_correct) {
        banner.className = "feedback-banner correct";
        banner.textContent = `Correct! +${ans.points.toLocaleString()} pts`;
      } else if (ans) {
        banner.className = "feedback-banner wrong";
        banner.textContent = "Incorrect! Better luck next question";
      } else {
        banner.className = "feedback-banner wrong";
        banner.textContent = "Time's Up! No answer submitted";
      }

      $("playerCorrectAnswer").textContent = msg.correct_answer
        ? `✅ Correct Answer: ${msg.correct_answer}`
        : "";
      $("playerRevealScore").textContent = msg.your_score.toLocaleString();
      $("playerRevealStreak").textContent = `${msg.your_streak} 🔥`;
      $("playerRevealRank").textContent = formatOrdinalRank(msg.your_rank);
      renderLeaderboardRows($("playerRevealLeaderboard"), msg.leaderboard, 15, state.playerName);
    } else if (msg.type === "quiz_finished") {
      if (state.playerTimerInterval) clearInterval(state.playerTimerInterval);
      $("playerLobbyPanel").hidden = true;
      $("playerQuestionPanel").hidden = true;
      $("playerRevealPanel").hidden = true;
      $("playerFinishedPanel").hidden = false;
      $("playerFinalTitle").textContent = `${msg.quiz_title} — Final Results`;
      renderPodium($("playerPodium"), $("playerFinalList"), msg.leaderboard, state.playerName);
    }
  }

  function submitPlayerAnswer(optionIndex, btnEl) {
    if (state.hasAnswered || !state.playerWs) return;
    state.hasAnswered = true;
    btnEl.classList.add("selected");
    [...$("playerAnswerGrid").children].forEach((b) => {
      b.disabled = true;
    });
    state.playerWs.send(
      JSON.stringify({
        action: "submit_answer",
        question_index: state.currentQIndex,
        option_index: optionIndex,
      })
    );
  }

  // ==================== EVENT BINDINGS ====================
  function bindEvents() {
    $("btnHome").addEventListener("click", () => showView("viewHome"));
    $("navJoin").addEventListener("click", () => {
      setDirectJoinMode(false);
      showView("viewJoin");
    });
    $("btnShowScanner").addEventListener("click", () => {
      setDirectJoinMode(false);
      startCamera();
    });
    $("homeScanBtn").addEventListener("click", () => {
      setDirectJoinMode(false);
      showView("viewJoin");
      startCamera();
    });

    const goHost = async () => {
      showView("viewHostSetup");
      await loadQuizzes();
    };
    $("navHost").addEventListener("click", goHost);
    $("homeHostBtn").addEventListener("click", goHost);
    $("btnHostAnother").addEventListener("click", goHost);
    $("btnPlayerJoinAnother").addEventListener("click", () => showView("viewJoin"));

    // Scanner controls
    $("btnStartCamera").addEventListener("click", startCamera);
    $("btnStopCamera").addEventListener("click", stopCamera);
    $("btnToggleCamera").addEventListener("click", () => {
      state.facingMode = state.facingMode === "environment" ? "user" : "environment";
      startCamera();
    });
    $("qrFileInput").addEventListener("change", (e) => {
      if (e.target.files?.[0]) handleQrImageUpload(e.target.files[0]);
      e.target.value = "";
    });

    // Avatar picker
    $("avatarGrid").addEventListener("click", (e) => {
      const btn = e.target.closest(".avatar-btn");
      if (!btn) return;
      document.querySelectorAll(".avatar-btn").forEach((b) => b.classList.remove("selected"));
      btn.classList.add("selected");
      state.playerAvatar = btn.dataset.avatar;
    });

    $("joinForm").addEventListener("submit", joinRoomAsPlayer);

    // Builder modal
    $("btnOpenBuilder").addEventListener("click", openBuilderModal);
    $("btnCloseBuilder").addEventListener("click", () => ($("builderModal").hidden = true));
    $("btnAddQuestion").addEventListener("click", () => addBuilderQuestion());
    $("builderForm").addEventListener("submit", submitCustomQuiz);

    // Host live actions
    $("btnCopyUrl").addEventListener("click", async () => {
      await navigator.clipboard.writeText($("hostJoinUrl").value);
      $("btnCopyUrl").textContent = "Copied!";
      setTimeout(() => ($("btnCopyUrl").textContent = "Copy"), 1500);
    });
    $("btnToggleLanUrl").addEventListener("click", () => {
      state.useLanUrl = !state.useLanUrl;
      refreshHostQr();
    });
    $("btnDownloadQr").addEventListener("click", () => {
      const url = getJoinUrl();
      const a = document.createElement("a");
      a.href = `/api/qr.png?text=${encodeURIComponent(url)}`;
      a.download = `qrquiz-${state.roomCode}.png`;
      a.click();
    });

    $("btnStartQuiz").addEventListener("click", () => sendHostAction("start_quiz"));
    $("btnRevealNow").addEventListener("click", () => sendHostAction("reveal_answer"));
    $("btnNextQuestion").addEventListener("click", () => sendHostAction("next_question"));
    $("btnEndQuiz").addEventListener("click", () => sendHostAction("end_quiz"));

    // Auto-handle ?room=CODE from native phone camera scan
    const params = new URLSearchParams(window.location.search);
    const roomParam = params.get("room");
    if (roomParam) {
      const cleanCode = roomParam.trim().toUpperCase();
      $("joinRoomCode").value = cleanCode;
      $("joinNickname").value = "";
      $("scannerMessage").textContent = `Room ${cleanCode} loaded from QR link!`;
      setDirectJoinMode(true, cleanCode);
      showView("viewJoin");
      $("joinNickname").focus();
    }
  }

  document.addEventListener("DOMContentLoaded", bindEvents);
})();
