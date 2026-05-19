const translations = {
  zh: {
    eyebrow: "Provider 测试台",
    languageLabel: "语言 / Language",
    connected: "已连接",
    disconnected: "未连接",
    mode: "模式",
    amsNetId: "AMS NetId",
    targetIp: "目标 IP",
    adsPort: "ADS 端口",
    connect: "连接",
    disconnect: "断开",
    health: "健康检查",
    keyStatus: "关键状态",
    state: "状态",
    position: "位置",
    velocity: "速度",
    homed: "已回零",
    ready: "就绪",
    fault: "故障",
    supervisor: "Supervisor",
    motion: "运动状态",
    polarity: "极性",
    controls: "控制",
    velocityInput: "运动速度",
    accelInput: "加速度",
    decelInput: "减速度",
    stopDecelInput: "停止减速度",
    homeAdoptInput: "回零采用坐标",
    targetInput: "目标位置",
    distanceInput: "相对距离",
    jogVelocityInput: "Jog 速度",
    invertMotionAxis: "反转运动轴",
    systemEnable: "系统使能",
    systemDisable: "关闭系统使能",
    motionEnable: "运动使能",
    motionDisable: "关闭运动使能",
    applyProfile: "应用参数",
    home: "回零",
    moveTo: "绝对运动",
    moveBy: "相对运动",
    jogNegative: "Jog -",
    jogPositive: "Jog +",
    stopJog: "停止 Jog",
    stop: "停止",
    recover: "恢复",
    diagnostics: "抓取 Supervisor 诊断",
    snapshot: "快照",
    diagnosticsLog: "诊断 / API 日志",
    yes: "是",
    no: "否",
    normalPolarity: "正常",
    invertedPolarity: "反向",
    connectFirst: "请先连接。",
    homeFirst: "System Enable 后必须先回零，才能运动或 Jog。",
    disableMotionBeforeHome: "回零前请先关闭运动使能。",
    stopBeforeHome: "回零前请先停止运动或 Jog。",
    requiresHomedIdle: "需要已回零且空闲。",
    requiresHomedNoMotion: "需要已回零且无运动。",
    motionEnableFirst: "请先开启运动使能。",
    jogNotActive: "Jog 当前未激活。",
    polarityLocked: "停止运动或 Jog 后才能切换极性。",
    recoverWhenFaulted: "仅故障状态需要恢复。",
    readyHint: "已回零。运动使能后可以执行 Move 或 Jog。",
    homeHint: "先执行 System Enable，再 Home，之后才能 Motion Enable / Move / Jog。",
    uiError: "界面错误",
    connectError: "连接错误",
    disconnectError: "断开错误",
    healthError: "健康检查错误",
    polarityError: "极性设置错误",
    initialSnapshotError: "初始快照错误",
    snapshotRefreshError: "快照刷新错误",
    systemEnableText: "系统使能",
    systemDisableText: "关闭系统使能",
  },
  en: {
    eyebrow: "Provider Test Console",
    languageLabel: "Language / 语言",
    connected: "Connected",
    disconnected: "Disconnected",
    mode: "Mode",
    amsNetId: "AMS NetId",
    targetIp: "Target IP",
    adsPort: "ADS Port",
    connect: "Connect",
    disconnect: "Disconnect",
    health: "Health",
    keyStatus: "Key Status",
    state: "State",
    position: "Position",
    velocity: "Velocity",
    homed: "Homed",
    ready: "Ready",
    fault: "Fault",
    supervisor: "Supervisor",
    motion: "Motion",
    polarity: "Polarity",
    controls: "Controls",
    velocityInput: "Velocity",
    accelInput: "Acceleration",
    decelInput: "Deceleration",
    stopDecelInput: "Stop Decel",
    homeAdoptInput: "Home Adopt",
    targetInput: "Target",
    distanceInput: "Distance",
    jogVelocityInput: "Jog Velocity",
    invertMotionAxis: "Invert Motion Axis",
    systemEnable: "System Enable",
    systemDisable: "System Disable",
    motionEnable: "Motion Enable",
    motionDisable: "Motion Disable",
    applyProfile: "Apply Profile",
    home: "Home",
    moveTo: "Move To",
    moveBy: "Move By",
    jogNegative: "Jog -",
    jogPositive: "Jog +",
    stopJog: "Stop Jog",
    stop: "Stop",
    recover: "Recover",
    diagnostics: "Capture Supervisor Diagnostics",
    snapshot: "Snapshot",
    diagnosticsLog: "Diagnostics / API Log",
    yes: "yes",
    no: "no",
    normalPolarity: "normal",
    invertedPolarity: "inverted",
    connectFirst: "Connect first.",
    homeFirst: "Home once after System Enable before motion or jog.",
    disableMotionBeforeHome: "Disable motion before homing.",
    stopBeforeHome: "Stop motion or jog before homing.",
    requiresHomedIdle: "Requires homed idle state.",
    requiresHomedNoMotion: "Requires homed state and no active motion.",
    motionEnableFirst: "Enable motion before Move or Jog.",
    jogNotActive: "Jog is not active.",
    polarityLocked: "Stop motion or jog before switching polarity.",
    recoverWhenFaulted: "Recover is available when faulted.",
    readyHint: "Homed. Enable motion before Move or Jog.",
    homeHint: "Run System Enable, then Home before Motion Enable / Move / Jog.",
    uiError: "UI error",
    connectError: "Connect error",
    disconnectError: "Disconnect error",
    healthError: "Health error",
    polarityError: "Polarity error",
    initialSnapshotError: "Initial snapshot error",
    snapshotRefreshError: "Snapshot refresh error",
    systemEnableText: "System Enable",
    systemDisableText: "System Disable",
  },
};

const state = {
  connected: false,
  snapshot: null,
  language: localStorage.getItem("linearMotorLanguage") || "zh",
  refreshTimerId: null,
  refreshInFlight: false,
};

const UI_CONNECTED_STATUS_INTERVAL_MS = 300;
const UI_DISCONNECTED_STATUS_INTERVAL_MS = 1000;

const $ = (id) => document.getElementById(id);
const t = (key) => translations[state.language][key] || key;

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
  return value ? t("yes") : t("no");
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
    refreshSnapshot().catch((error) => log(t("snapshotRefreshError"), { message: error.message }));
  }, intervalMs);
}

function setLanguage(language) {
  state.language = language;
  localStorage.setItem("linearMotorLanguage", language);
  document.documentElement.lang = language === "zh" ? "zh-CN" : "en";
  document.querySelectorAll("[data-i18n]").forEach((node) => {
    node.textContent = t(node.dataset.i18n);
  });
  if (state.snapshot) {
    applySnapshot(state.snapshot);
  }
}

function applySnapshot(snapshot) {
  state.connected = snapshot.state !== "DISCONNECTED";
  $("connectionStatus").textContent = state.connected ? t("connected") : t("disconnected");
  $("stateValue").textContent = snapshot.state || "-";
  $("positionValue").textContent = `${Number(snapshot.position_mm || 0).toFixed(3)} mm`;
  $("velocityValue").textContent = `${Number(snapshot.velocity_mm_s || 0).toFixed(3)} mm/s`;
  $("homedValue").textContent = snapshot.is_homed ? t("yes") : t("no");
  $("readyValue").textContent = snapshot.drive_ready ? t("yes") : t("no");
  $("faultValue").textContent = snapshot.fault_code || "-";
  $("supervisorValue").textContent = snapshot.supervisor_state || "-";
  $("motionValue").textContent = snapshot.motion_status || "-";
  $("polarityValue").textContent = snapshot.motion_axis_inverted ? t("invertedPolarity") : t("normalPolarity");
  $("motionAxisInverted").checked = Boolean(snapshot.motion_axis_inverted);
  $("snapshotJson").textContent = JSON.stringify(snapshot, null, 2);
  applyGuardrails(snapshot);
}

function setActionEnabled(action, enabled, reasonKey) {
  const button = document.querySelector(`[data-action="${action}"]`);
  if (!button) return;
  button.disabled = !enabled;
  button.title = enabled ? "" : t(reasonKey);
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
  const homeReason = motionPermit ? "disableMotionBeforeHome" : (moving || jog ? "stopBeforeHome" : "connectFirst");
  setActionEnabled("systemEnable", connected, "connectFirst");
  setActionEnabled("systemDisable", connected, "connectFirst");
  setActionEnabled("motionEnable", connected && homed && !faulted, homed ? "connectFirst" : "homeFirst");
  setActionEnabled("motionDisable", connected, "connectFirst");
  setActionEnabled("applyProfile", connected, "connectFirst");
  setActionEnabled("home", connected && !moving && !jog && !motionPermit, homeReason);
  const moveReason = motionPermit ? "requiresHomedIdle" : "motionEnableFirst";
  const jogReason = motionPermit ? "requiresHomedNoMotion" : "motionEnableFirst";
  setActionEnabled("moveTo", canMove, moveReason);
  setActionEnabled("moveBy", canMove, moveReason);
  setActionEnabled("jogNegative", canJog, jogReason);
  setActionEnabled("jogPositive", canJog, jogReason);
  setActionEnabled("stopJog", connected && jog, "jogNotActive");
  setActionEnabled("stop", connected, "connectFirst");
  setActionEnabled("recover", connected && faulted, "recoverWhenFaulted");
  setActionEnabled("diagnostics", connected, "connectFirst");
  $("motionAxisInverted").disabled = !canSwitchPolarity;
  $("motionAxisInverted").title = canSwitchPolarity ? "" : t("polarityLocked");
  $("guardrailHint").textContent = homed ? t("readyHint") : t("homeHint");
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
    if (action) action().catch((error) => log(t("uiError"), { message: error.message }));
  });
});

$("languageSelect").value = state.language;
$("languageSelect").addEventListener("change", (event) => setLanguage(event.target.value));
$("connectBtn").addEventListener("click", () => post("/api/v1/connect", {
  request_id: requestId("REQ-CONNECT"),
  mode: $("mode").value,
  ams_netid: $("amsNetId").value,
  target_ip: $("targetIp").value || null,
  port: Number($("adsPort").value),
}).catch((error) => log(t("connectError"), { message: error.message })));
$("disconnectBtn").addEventListener("click", () => post("/api/v1/disconnect", {
  request_id: requestId("REQ-DISCONNECT"),
}).catch((error) => log(t("disconnectError"), { message: error.message })));
$("healthBtn").addEventListener("click", () => api("/api/v1/health").catch((error) => log(t("healthError"), { message: error.message })));
$("motionAxisInverted").addEventListener("change", () => post("/api/v1/motion-polarity", {
  request_id: requestId("REQ-POLARITY"),
  inverted: $("motionAxisInverted").checked,
}).catch((error) => log(t("polarityError"), { message: error.message })));

setLanguage(state.language);
refreshSnapshot().catch((error) => log(t("initialSnapshotError"), { message: error.message }));
