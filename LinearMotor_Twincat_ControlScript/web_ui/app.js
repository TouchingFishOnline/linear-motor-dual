const state = {
  connected: false,
  snapshot: null,
  systemEnabled: false,
  motionEnabled: false,
  jogActive: false,
  refreshTimerId: null,
  refreshInFlight: false,
};

const UI_CONNECTED_STATUS_INTERVAL_MS = 300;
const UI_DISCONNECTED_STATUS_INTERVAL_MS = 1000;

const $ = (id) => document.getElementById(id);

function requestId(prefix) {
  return `${prefix}-${Date.now()}`;
}

function numberValue(id) {
  return Number($(id).value);
}

function log(title, payload) {
  const line = `[${new Date().toLocaleTimeString()}] ${title}\n${JSON.stringify(payload, null, 2)}\n\n`;
  $("logOutput").textContent = line + $("logOutput").textContent;
}

function yesNo(value) {
  return value ? "yes" : "no";
}

function renderCommandFeedback(data) {
  const result = data && data.result;
  const output = $("commandFeedback");
  if (!result || !output) return;

  let text = "";
  if (Object.prototype.hasOwnProperty.call(result, "actual_enabled")) {
    text = [
      `requested=${result.requested_enabled ? "ON" : "OFF"}`,
      `actual=${result.actual_enabled ? "ON" : "OFF"}`,
      `verified=${yesNo(result.verified)}`,
      `state=${result.state_after || "-"}`,
      `motionPermit=${yesNo(result.permit_motion_drive_enable)}`,
    ].join(" | ");
  } else if (Object.prototype.hasOwnProperty.call(result, "connected") || Object.prototype.hasOwnProperty.call(result, "disconnected")) {
    const connected = Object.prototype.hasOwnProperty.call(result, "connected") ? result.connected : !result.disconnected;
    text = `connected=${yesNo(connected)} | state=${result.snapshot ? result.snapshot.state : "-"}`;
  } else if (result.outcome || result.state_after) {
    text = `outcome=${result.outcome || "-"} | state=${result.state_after || "-"}`;
  }
  if (text) {
    output.textContent = `Last command: ${text}`;
    output.dataset.verified = result.verified === false ? "false" : "true";
  }
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await response.json();
  log(`${options.method || "GET"} ${path}`, data);
  renderCommandFeedback(data);
  await refreshSnapshot();
  return data;
}

async function refreshSnapshot() {
  if (state.refreshInFlight) return;
  state.refreshInFlight = true;
  try {
    const response = await fetch("/api/v1/snapshot");
    const data = await response.json();
    state.snapshot = data.snapshot;
    applySnapshot(data.snapshot);
  } finally {
    state.refreshInFlight = false;
    scheduleSnapshotRefresh();
  }
}

function scheduleSnapshotRefresh() {
  if (state.refreshTimerId) {
    clearTimeout(state.refreshTimerId);
  }
  const intervalMs = state.connected ? UI_CONNECTED_STATUS_INTERVAL_MS : UI_DISCONNECTED_STATUS_INTERVAL_MS;
  state.refreshTimerId = setTimeout(() => {
    refreshSnapshot().catch((error) => log("Snapshot refresh error", { message: error.message }));
  }, intervalMs);
}

function applySnapshot(snapshot) {
  state.connected = snapshot.state !== "DISCONNECTED";
  state.jogActive = snapshot.motion_status === "MOTION_JOG";
  $("connectionStatus").textContent = state.connected ? "Connected" : "Disconnected";
  $("stateValue").textContent = snapshot.state || "-";
  $("positionValue").textContent = `${Number(snapshot.position_mm || 0).toFixed(3)} mm`;
  $("velocityValue").textContent = `${Number(snapshot.velocity_mm_s || 0).toFixed(3)} mm/s`;
  $("homedValue").textContent = snapshot.is_homed ? "yes" : "no";
  $("readyValue").textContent = snapshot.drive_ready ? "yes" : "no";
  $("faultValue").textContent = snapshot.fault_code || "-";
  $("supervisorValue").textContent = snapshot.supervisor_state || "-";
  $("motionValue").textContent = snapshot.motion_status || "-";
  $("polarityValue").textContent = snapshot.motion_axis_inverted ? "inverted" : "normal";
  $("motionAxisInverted").checked = Boolean(snapshot.motion_axis_inverted);
  $("snapshotJson").textContent = JSON.stringify(snapshot, null, 2);
  applyGuardrails(snapshot);
}

function setActionEnabled(action, enabled, reason) {
  const button = document.querySelector(`[data-action="${action}"]`);
  if (!button) return;
  button.disabled = !enabled;
  button.title = enabled ? "" : reason;
}

function applyGuardrails(snapshot) {
  const connected = snapshot.state !== "DISCONNECTED";
  const homed = Boolean(snapshot.is_homed);
  const faulted = snapshot.state === "FAULTED";
  const moving = snapshot.state === "MOVING";
  const jog = snapshot.motion_status === "MOTION_JOG";
  const motionPermit = Boolean(snapshot.permit_motion_drive_enable);
  const canMove = connected && homed && motionPermit && !faulted && !jog && !moving;
  const canJog = connected && homed && motionPermit && !faulted && !moving;
  const canSwitchPolarity = connected && !moving && !jog;
  const reasonHome = motionPermit ? "Disable motion before homing." : (moving || jog ? "Stop motion or jog before homing." : "Connect first.");
  const reasonMotion = homed ? "Connect first." : "Home once after system enable before motion.";
  setActionEnabled("systemEnable", connected, "Connect first.");
  setActionEnabled("systemDisable", connected, "Connect first.");
  setActionEnabled("motionEnable", connected && homed && !faulted, reasonMotion);
  setActionEnabled("motionDisable", connected, "Connect first.");
  setActionEnabled("applyProfile", connected, "Connect first.");
  setActionEnabled("home", connected && !moving && !jog && !motionPermit, reasonHome);
  const reasonMove = motionPermit ? "Requires homed idle state." : "Enable motion before Move or Jog.";
  const reasonJog = motionPermit ? "Requires homed state and no active motion." : "Enable motion before Move or Jog.";
  setActionEnabled("moveTo", canMove, reasonMove);
  setActionEnabled("moveBy", canMove, reasonMove);
  setActionEnabled("jogNegative", canJog, reasonJog);
  setActionEnabled("jogPositive", canJog, reasonJog);
  setActionEnabled("stopJog", connected && jog, "Jog is not active.");
  setActionEnabled("stop", connected, "Connect first.");
  setActionEnabled("recover", connected && faulted, "Recover is available when faulted.");
  setActionEnabled("diagnostics", connected, "Connect first.");
  $("motionAxisInverted").disabled = !canSwitchPolarity;
  $("motionAxisInverted").title = canSwitchPolarity ? "" : "Stop motion or jog before switching polarity.";
  $("guardrailHint").textContent = homed ? "Ready for motion when motion enable is active." : "Run System Enable, then Home before motion or jog.";
}

async function post(path, payload) {
  return api(path, { method: "POST", body: JSON.stringify(payload) });
}

const actions = {
  systemEnable: () => post("/api/v1/system-enable", { request_id: requestId("REQ-SYS"), enabled: true }),
  systemDisable: () => post("/api/v1/system-enable", { request_id: requestId("REQ-SYS"), enabled: false }),
  motionEnable: () => post("/api/v1/motion-enable", { request_id: requestId("REQ-MOTION"), enabled: true }),
  motionDisable: () => post("/api/v1/motion-enable", { request_id: requestId("REQ-MOTION"), enabled: false }),
  applyProfile: () => post("/api/v1/set-motion-profile", {
    request_id: requestId("REQ-PROFILE"),
    velocity_mm_s: numberValue("velocity"),
    accel_mm_s2: numberValue("accel"),
    decel_mm_s2: numberValue("decel"),
    stop_decel_mm_s2: numberValue("stopDecel"),
  }),
  home: async () => {
    await post("/api/v1/set-home-adopt-position", { request_id: requestId("REQ-HOME-ADOPT"), position_mm: numberValue("homeAdopt") });
    return post("/api/v1/home", { request_id: requestId("REQ-HOME") });
  },
  moveTo: () => post("/api/v1/run-axis-action", {
    request_id: requestId("REQ-MOVE"),
    run_id: requestId("RUN-UI"),
    step_id: "web.move_to",
    axis_action: {
      axis_id: "linear-axis-01",
      action_id: requestId("ACT"),
      action_type: "move_to",
      target_position_mm: numberValue("target"),
      velocity_mm_s: numberValue("velocity"),
      accel_mm_s2: numberValue("accel"),
      tolerance_mm: 0.2,
      timeout_ms: 15000,
      requires_homed: true,
    },
  }),
  moveBy: () => post("/api/v1/run-axis-action", {
    request_id: requestId("REQ-MOVE"),
    run_id: requestId("RUN-UI"),
    step_id: "web.move_by",
    axis_action: {
      axis_id: "linear-axis-01",
      action_id: requestId("ACT"),
      action_type: "move_by",
      target_position_mm: numberValue("distance"),
      velocity_mm_s: numberValue("velocity"),
      accel_mm_s2: numberValue("accel"),
      tolerance_mm: 0.2,
      timeout_ms: 15000,
      requires_homed: true,
    },
  }),
  jogNegative: async () => {
    await post("/api/v1/set-motion-profile", {
      request_id: requestId("REQ-JOG-PROFILE"),
      velocity_mm_s: numberValue("jogVelocity"),
      accel_mm_s2: numberValue("accel"),
      decel_mm_s2: numberValue("decel"),
      stop_decel_mm_s2: numberValue("stopDecel"),
    });
    return post("/api/v1/jog-negative", { request_id: requestId("REQ-JOG-N") });
  },
  jogPositive: async () => {
    await post("/api/v1/set-motion-profile", {
      request_id: requestId("REQ-JOG-PROFILE"),
      velocity_mm_s: numberValue("jogVelocity"),
      accel_mm_s2: numberValue("accel"),
      decel_mm_s2: numberValue("decel"),
      stop_decel_mm_s2: numberValue("stopDecel"),
    });
    return post("/api/v1/jog-positive", { request_id: requestId("REQ-JOG-P") });
  },
  stopJog: () => post("/api/v1/stop-jog", { request_id: requestId("REQ-JOG-STOP") }),
  stop: () => post("/api/v1/stop", { request_id: requestId("REQ-STOP") }),
  recover: () => post("/api/v1/recover", { request_id: requestId("REQ-RECOVER") }),
  diagnostics: () => api(`/api/v1/supervisor-diagnostics?request_id=${requestId("REQ-DIAG")}`),
};

document.querySelectorAll("[data-action]").forEach((button) => {
  button.addEventListener("click", () => {
    const action = actions[button.dataset.action];
    if (action) action().catch((error) => log("UI error", { message: error.message }));
  });
});

$("connectBtn").addEventListener("click", () => post("/api/v1/connect", {
  request_id: requestId("REQ-CONNECT"),
  mode: $("mode").value,
  ams_netid: $("amsNetId").value,
  target_ip: $("targetIp").value || null,
  port: Number($("adsPort").value),
}).catch((error) => log("Connect error", { message: error.message })));
$("disconnectBtn").addEventListener("click", () => post("/api/v1/disconnect", {
  request_id: requestId("REQ-DISCONNECT"),
}).catch((error) => log("Disconnect error", { message: error.message })));
$("healthBtn").addEventListener("click", () => api("/api/v1/health").catch((error) => log("Health error", { message: error.message })));
$("motionAxisInverted").addEventListener("change", () => post("/api/v1/motion-polarity", {
  request_id: requestId("REQ-POLARITY"),
  inverted: $("motionAxisInverted").checked,
}).catch((error) => log("Polarity error", { message: error.message })));

refreshSnapshot().catch((error) => log("Initial snapshot error", { message: error.message }));
