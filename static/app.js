/* Фронтенд TeleBit: вкладки, REST и WebSocket. */

const STATUS_LABELS = {
  recognized: "Распознан",
  executed: "Исполнен",
  error: "Ошибка",
  breakeven: "Безубыток активирован",
  ignored: "Пропущен",
};

const state = {
  ws: null,
  dialogs: [],
};

function $(id) {
  return document.getElementById(id);
}

function showTab(name) {
  document.querySelectorAll(".tab-panel").forEach((panel) => panel.classList.add("hidden"));
  document.querySelectorAll(".tab-btn").forEach((btn) => btn.classList.remove("active"));
  $(`tab-${name}`).classList.remove("hidden");
  document.querySelector(`.tab-btn[data-tab="${name}"]`).classList.add("active");
  if (name === "dashboard") {
    refreshDashboard().catch((err) => appendLog({ ts: "", level: "ERROR", message: err.message }));
  }
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = data.detail || data.message || response.statusText;
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return data;
}

function appendLog(row) {
  const line = `[${row.ts || ""}] ${row.level || "INFO"}  ${row.message || ""}\n`;
  const box = $("log-console");
  box.textContent += line;
  box.scrollTop = box.scrollHeight;
}

function renderTelegram(tg) {
  const status = $("tg-status");
  if (!tg) return;
  if (tg.state === "connected") {
    status.textContent = `Connected: ${tg.account || "аккаунт"}`;
    status.className = "text-sm text-accent";
  } else if (tg.state === "qr_pending") {
    status.textContent = "Статус: ожидание QR-кода";
    status.className = "text-sm text-warn";
  } else if (tg.state === "password_required") {
    status.textContent = "Статус: нужен облачный пароль 2FA";
    status.className = "text-sm text-warn";
  } else {
    status.textContent = "Статус: не подключено";
    status.className = "text-sm text-slate-400";
  }
  $("qr-box").classList.toggle("hidden", tg.state !== "qr_pending" || !tg.qr_png);
  $("pwd-box").classList.toggle("hidden", tg.state !== "password_required");
  if (tg.qr_png) {
    $("qr-image").src = `data:image/png;base64,${tg.qr_png}`;
  }
}

function renderBybit(bybit) {
  const el = $("bybit-status");
  if (bybit && bybit.connected) {
    const mode = bybit.demo ? "Demo" : "Mainnet";
    el.textContent = `Статус: подключено (${mode}), USDT ${bybit.balance_usdt || "0"}`;
    el.className = "text-sm text-accent";
  } else {
    el.textContent = "Статус: ключи не проверены";
    el.className = "text-sm text-slate-400";
  }
  if (bybit) $("bybit-demo").checked = bybit.demo !== false;
}

let oneTradePerSymbol = true;

function renderSettings(settings) {
  if (!settings) return;
  oneTradePerSymbol = settings.one_trade_per_symbol !== false;
  $("tg-api-id").value = settings.telegram_api_id || "";
  $("tg-api-hash").placeholder = settings.telegram_api_hash_set
    ? `сохранён ${settings.telegram_api_hash_mask}`
    : "api_hash";
  $("llm-key").placeholder = settings.llm_api_key_set
    ? `сохранён ${settings.llm_api_key_mask}`
    : "API key";
  $("llm-provider").value = settings.llm_provider || "grok";
  $("grok-model").value = settings.grok_model || "grok-3-mini";
  $("llm-enabled").checked = Boolean(settings.llm_enabled);
  $("risk-mode").value = settings.risk_mode || "usdt";
  $("risk-usdt").value = settings.risk_usdt ?? 10;
  $("risk-percent").value = settings.risk_percent ?? 1;
  $("leverage").value = settings.leverage ?? 10;
  $("be-enabled").checked = Boolean(settings.breakeven_enabled);
  $("be-trigger").value = settings.breakeven_trigger || "tp1";
  $("be-trigger-pct").value = settings.breakeven_trigger_percent ?? 1;
  $("be-offset").value = settings.breakeven_offset_percent ?? 0.05;
  $("bybit-demo").checked = settings.bybit_demo !== false;
}

function renderStats(stats) {
  if (!stats) return;
  $("stat-signals").textContent = stats.total_signals ?? 0;
  $("stat-open").textContent = stats.open_positions ?? 0;
  $("stat-pnl").textContent = stats.pnl_usdt ?? 0;
  $("stat-winrate").textContent = `${stats.winrate ?? 0}%`;
}

function renderSignals(rows) {
  const body = $("signals-body");
  if (!rows || !rows.length) {
    body.innerHTML = `<tr><td colspan="5" class="px-4 py-6 text-slate-500">Сигналов пока нет.</td></tr>`;
    return;
  }
  body.innerHTML = rows
    .map((row) => {
      const status = STATUS_LABELS[row.trade_status || row.status] || row.trade_status || row.status;
      return `<tr class="border-t border-line/70">
        <td class="px-4 py-2 text-slate-400">${row.parsed_at || ""}</td>
        <td class="px-4 py-2">${row.symbol || "—"}</td>
        <td class="px-4 py-2">${row.side || "—"}</td>
        <td class="px-4 py-2">${row.action || "—"}</td>
        <td class="px-4 py-2">${status}</td>
      </tr>`;
    })
    .join("");
}

function renderChannels(rows) {
  const box = $("channel-list");
  if (!rows || !rows.length) {
    box.innerHTML = `<p class="text-slate-500 text-xs">Список пуст. Нажмите «Обновить список».</p>`;
    return;
  }
  box.innerHTML = rows
    .map(
      (row) => `<label class="flex items-center gap-2 py-1">
        <input type="checkbox" data-channel-id="${row.id}" ${row.enabled ? "checked" : ""} />
        <span>${row.title}</span>
        <span class="text-xs text-slate-500">${row.kind || ""}</span>
      </label>`
    )
    .join("");
}

function connectWs() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/ws`);
  state.ws = ws;
  ws.onopen = () => {
    $("ws-dot").className = "inline-block w-2.5 h-2.5 rounded-full bg-accent";
    $("ws-label").textContent = "онлайн";
  };
  ws.onclose = () => {
    $("ws-dot").className = "inline-block w-2.5 h-2.5 rounded-full bg-danger";
    $("ws-label").textContent = "переподключение…";
    setTimeout(connectWs, 1500);
  };
  ws.onmessage = (event) => {
    const msg = JSON.parse(event.data);
    if (msg.type === "hello") {
      renderTelegram(msg.payload.telegram);
      renderBybit(msg.payload.bybit);
      renderStats(msg.payload.stats);
    } else if (msg.type === "auth") {
      renderTelegram(msg.payload);
    } else if (msg.type === "qr") {
      $("qr-box").classList.remove("hidden");
      $("qr-image").src = `data:image/png;base64,${msg.payload.png}`;
    } else if (msg.type === "log") {
      appendLog(msg.payload);
    } else if (msg.type === "stats") {
      renderStats(msg.payload);
    } else if (msg.type === "signal" || msg.type === "trade") {
      refreshDashboard();
    }
  };
}

async function refreshDashboard() {
  const data = await api("/api/dashboard");
  renderStats(data.stats);
  renderSignals(data.signals);
}

async function loadStatus() {
  const data = await api("/api/status");
  renderTelegram(data.telegram);
  renderBybit(data.bybit);
  renderSettings(data.settings);
  renderStats(data.stats);
  renderSignals(data.signals);
  if (data.channels && data.channels.length) renderChannels(data.channels);
  $("log-console").textContent = "";
  (data.logs || []).forEach(appendLog);
}

function bindUi() {
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => showTab(btn.dataset.tab));
  });

  $("btn-save-tg-keys").onclick = async () => {
    try {
      await api("/api/telegram/keys", {
        method: "POST",
        body: JSON.stringify({ api_id: $("tg-api-id").value, api_hash: $("tg-api-hash").value }),
      });
      $("tg-api-hash").value = "";
      await loadStatus();
    } catch (err) {
      alert(err.message);
    }
  };

  $("btn-tg-connect").onclick = async () => {
    try {
      const snap = await api("/api/telegram/qr/start", { method: "POST", body: "{}" });
      renderTelegram(snap);
    } catch (err) {
      alert(err.message);
    }
  };

  $("btn-tg-password").onclick = async () => {
    try {
      const snap = await api("/api/telegram/password", {
        method: "POST",
        body: JSON.stringify({ password: $("tg-password").value }),
      });
      $("tg-password").value = "";
      renderTelegram(snap);
    } catch (err) {
      alert(err.message);
    }
  };

  $("btn-tg-logout").onclick = async () => {
    renderTelegram(await api("/api/telegram/logout", { method: "POST", body: "{}" }));
  };

  $("btn-tg-delete").onclick = async () => {
    renderTelegram(await api("/api/telegram/session/delete", { method: "POST", body: "{}" }));
  };

  $("btn-refresh-dialogs").onclick = async () => {
    try {
      const data = await api("/api/telegram/dialogs");
      state.dialogs = data.dialogs || [];
      renderChannels(state.dialogs);
    } catch (err) {
      alert(err.message);
    }
  };

  $("btn-save-channels").onclick = async () => {
    const enabled = [...document.querySelectorAll("#channel-list input[type=checkbox]:checked")].map(
      (el) => el.dataset.channelId
    );
    try {
      await api("/api/telegram/channels", {
        method: "POST",
        body: JSON.stringify({ enabled_ids: enabled }),
      });
    } catch (err) {
      alert(err.message);
    }
  };

  $("btn-bybit-connect").onclick = async () => {
    try {
      const data = await api("/api/bybit/connect", {
        method: "POST",
        body: JSON.stringify({
          api_key: $("bybit-key").value,
          api_secret: $("bybit-secret").value,
          demo: $("bybit-demo").checked,
        }),
      });
      $("bybit-key").value = "";
      $("bybit-secret").value = "";
      renderBybit({ connected: true, demo: data.demo, balance_usdt: data.balance_usdt });
    } catch (err) {
      alert(err.message);
    }
  };

  $("llm-provider").onchange = () => {
    $("llm-key").value = "";
    $("llm-key").placeholder = "API key";
  };

  $("btn-save-settings").onclick = async () => {
    try {
      await api("/api/settings", {
        method: "POST",
        body: JSON.stringify({
          llm_api_key: $("llm-key").value,
          llm_provider: $("llm-provider").value,
          grok_model: $("grok-model").value,
          llm_enabled: $("llm-enabled").checked,
          risk_mode: $("risk-mode").value,
          risk_basis: "margin",
          risk_usdt: Number($("risk-usdt").value),
          risk_percent: Number($("risk-percent").value),
          leverage: Number($("leverage").value),
          breakeven_enabled: $("be-enabled").checked,
          breakeven_trigger: $("be-trigger").value,
          breakeven_trigger_percent: Number($("be-trigger-pct").value),
          breakeven_offset_percent: Number($("be-offset").value),
          one_trade_per_symbol: oneTradePerSymbol,
        }),
      });
      $("llm-key").value = "";
      $("settings-msg").textContent = "Настройки сохранены.";
      await loadStatus();
    } catch (err) {
      $("settings-msg").textContent = err.message;
    }
  };

  $("btn-probe-llm").onclick = async () => {
    try {
      const data = await api("/api/settings/llm/probe", { method: "POST", body: "{}" });
      $("settings-msg").textContent = data.message;
    } catch (err) {
      $("settings-msg").textContent = err.message;
    }
  };
}

bindUi();
loadStatus().catch((err) => appendLog({ ts: "", level: "ERROR", message: err.message }));
connectWs();
