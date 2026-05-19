# Local TwinCAT Provider Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deploy the existing linear motor Provider on the TwinCAT target machine so ADS is local-only and external clients use HTTP.

**Architecture:** Keep the current TwinCAT PLC/NC/EtherCAT project as the real-time controller. Run the Python FastAPI Provider as a Windows service on the TwinCAT target, connect to PLC port 851 through local ADS, and expose only provider-level HTTP endpoints to trusted clients.

**Tech Stack:** Python 3, pyads, FastAPI, uvicorn, Windows service wrapper such as NSSM or WinSW, TwinCAT runtime, existing `TwinCatSupervisorController`.

---

### Task 1: Confirm Local ADS Contract

**Files:**
- Inspect: `LinearMotor_Twincat_ControlScript/config.py`
- Inspect: `LinearMotor_Twincat_ControlScript/twincat_supervisor_controller.py`
- Inspect: `LinearMotor_Twincat_ControlScript/provider_cli.py`
- Inspect: `DualMover_Project6_fixed.tnzip`

- [ ] **Step 1: Record target machine identity**

On the TwinCAT target, record:

```powershell
hostname
ipconfig
```

Also record the local AMS NetId from TwinCAT Router settings.

- [ ] **Step 2: Verify TwinCAT runtime state**

Open TwinCAT XAE or use the TwinCAT tray tool and confirm:

- Runtime is in `Run`.
- PLC project is loaded and autostarted.
- PLC port is `851`.

- [ ] **Step 3: Test Provider doctor without ADS probe**

Run from `LinearMotor_Twincat_ControlScript`:

```powershell
python provider_cli.py doctor --target-ip 127.0.0.1
```

Expected: provider environment checks pass or only report known API-not-running warnings.

- [ ] **Step 4: Test local ADS probe**

Try the preferred local connection first:

```powershell
$env:LINEAR_AXIS_MODE="live"
$env:LINEAR_AXIS_TARGET_IP="192.168.31.222"
$env:LINEAR_AXIS_AMS_PORT="851"
$env:LINEAR_AXIS_AMS_NETID="192.168.31.222.1.1"
python provider_cli.py doctor --ads-probe --target-ip 192.168.31.222
```

Expected: ADS opens and PLC state is readable.

- [ ] **Step 5: Test fallback target IP if localhost fails**

If Step 4 fails, retry with localhost:

```powershell
$env:LINEAR_AXIS_TARGET_IP="127.0.0.1"
python provider_cli.py doctor --ads-probe --target-ip 127.0.0.1
```

Expected: one connection mode is selected and documented.

### Task 2: Define Target Machine Environment

**Files:**
- Create: `docs/deployment/local-twincat-provider-env.example.ps1`
- Create: `docs/deployment/local-twincat-provider-runbook.zh.md`

- [ ] **Step 1: Add deployment docs directory**

Create `docs/deployment` if it does not exist.

- [ ] **Step 2: Write environment example**

Create `docs/deployment/local-twincat-provider-env.example.ps1` with:

```powershell
$env:LINEAR_AXIS_MODE = "live"
$env:LINEAR_AXIS_AMS_NETID = "192.168.31.222.1.1"
$env:LINEAR_AXIS_TARGET_IP = "192.168.31.222"
$env:LINEAR_AXIS_AMS_PORT = "851"
$env:LINEAR_AXIS_AUTO_CONNECT = "true"
$ProviderDataRoot = Join-Path $env:ProgramData "LinearMotorProvider"
$env:LINEAR_AXIS_ARTIFACT_ROOT = Join-Path $ProviderDataRoot "runtime_artifacts"
```

- [ ] **Step 3: Write target runbook**

Create `docs/deployment/local-twincat-provider-runbook.zh.md` covering:

- Python installation location.
- Dependency install command.
- Environment variables.
- Doctor commands.
- Manual API start command.
- Service install command.
- Firewall rule.
- Startup and recovery checks.

- [ ] **Step 4: Review commands on a clean shell**

Open a fresh PowerShell and confirm the runbook commands do not rely on current shell state.

### Task 3: Run Provider Manually On Target

**Files:**
- Inspect: `LinearMotor_Twincat_ControlScript/api_server.py`
- Inspect: `LinearMotor_Twincat_ControlScript/requirements.txt`

- [ ] **Step 1: Install dependencies**

Run:

```powershell
$RepoRoot = (Get-Location).Path
$ProviderRoot = Join-Path $RepoRoot "LinearMotor_Twincat_ControlScript"
Set-Location $ProviderRoot
python -m pip install -r requirements.txt
```

Expected: dependencies install successfully, including `pyads`, `fastapi`, and `uvicorn`.

- [ ] **Step 2: Start API manually in live mode**

Run:

```powershell
$env:LINEAR_AXIS_MODE="live"
$env:LINEAR_AXIS_AMS_NETID="192.168.31.222.1.1"
$env:LINEAR_AXIS_TARGET_IP="192.168.31.222"
$env:LINEAR_AXIS_AMS_PORT="851"
python api_server.py
```

Expected: FastAPI starts and remains running.

- [ ] **Step 3: Check health locally**

From another PowerShell:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/v1/health
Invoke-RestMethod http://127.0.0.1:8000/api/v1/snapshot
```

Expected: responses include live provider status and no remote ADS dependency.

- [ ] **Step 4: Open Web UI locally**

Open:

```text
http://127.0.0.1:8000/ui
```

Expected: UI loads and health/snapshot polling works.

### Task 4: Install As Windows Service

**Files:**
- Create: `docs/deployment/install-local-twincat-provider-service.ps1`
- Modify: `docs/deployment/local-twincat-provider-runbook.zh.md`

- [ ] **Step 1: Choose service wrapper**

Use either NSSM or WinSW. Prefer the wrapper already accepted by the site IT policy.

- [ ] **Step 2: Write service install script**

Create `docs/deployment/install-local-twincat-provider-service.ps1` that records the intended command, environment variables, working directory, stdout/stderr log paths, and restart policy.

- [ ] **Step 3: Install service on target**

Install service name:

```text
LinearMotorProvider
```

Expected:

- Startup type is automatic.
- Working directory is `LinearMotor_Twincat_ControlScript`.
- Process starts after reboot.
- Logs are written under a fixed directory.

- [ ] **Step 4: Verify service restart behavior**

Stop and start the service:

```powershell
Restart-Service LinearMotorProvider
Get-Service LinearMotorProvider
```

Expected: service returns to `Running`, API health responds.

### Task 5: Configure Network Boundary

**Files:**
- Modify: `docs/deployment/local-twincat-provider-runbook.zh.md`

- [ ] **Step 1: Decide Provider listen address**

For local-only testing use:

```text
127.0.0.1:8000
```

For trusted LAN clients use:

```text
192.168.31.222:8000
```

- [ ] **Step 2: Add firewall allow rule**

Allow TCP 8000 only from trusted client IP ranges.

- [ ] **Step 3: Test remote HTTP access**

From a trusted client:

```powershell
Invoke-RestMethod http://192.168.31.222:8000/api/v1/health
```

Expected: HTTP works without any ADS route on the client.

- [ ] **Step 4: Confirm remote ADS is unnecessary**

On the client, do not configure TwinCAT ADS route. Confirm Provider HTTP still works.

### Task 6: Hardware Validation

**Files:**
- Inspect: `LinearMotor_Twincat_ControlScript/web_ui/index.html`
- Inspect: `LinearMotor_Twincat_ControlScript/runtime_artifacts/axis_provider`

- [ ] **Step 1: Capture initial diagnostics**

Run:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/v1/health
Invoke-RestMethod http://127.0.0.1:8000/api/v1/snapshot
Invoke-RestMethod http://127.0.0.1:8000/api/v1/supervisor-diagnostics
```

Expected: diagnostics show connected PLC and current supervisor state.

- [ ] **Step 2: Execute system enable and home**

Use Web UI or API:

```powershell
Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/v1/system-enable -ContentType "application/json" -Body '{"enabled":true}'
Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/v1/home -ContentType "application/json" -Body '{}'
```

Expected: home completes, `home_done_latched` becomes true, no homing error.

- [ ] **Step 3: Execute motion enable and small move**

Use a conservative target and speed:

```powershell
Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/v1/motion-enable -ContentType "application/json" -Body '{"enabled":true}'
```

Then run a small `move_to` from the Web UI.

Expected: motion completes within tolerance and no following error appears.

- [ ] **Step 4: Validate jog and stop**

Use Web UI:

- jog positive briefly
- stop jog
- jog negative briefly
- stop

Expected: jog directions are mutually exclusive, stop clears active motion, supervisor remains recoverable.

- [ ] **Step 5: Validate fault reset / recover flow**

If safe to do so, trigger a controlled recover path or use an existing recoverable fault.

Expected: Provider clears command bits, calls reset/recover, and reports final state accurately.

### Task 7: Reboot And Acceptance Test

**Files:**
- Modify: `docs/deployment/local-twincat-provider-runbook.zh.md`

- [ ] **Step 1: Reboot target machine**

Run a controlled reboot.

- [ ] **Step 2: Confirm startup order**

After reboot, confirm:

- TwinCAT runtime is Run.
- PLC project is active.
- `LinearMotorProvider` service is Running.
- API health responds.

- [ ] **Step 3: Confirm external client access**

From a trusted remote client:

```powershell
Invoke-RestMethod http://192.168.31.222:8000/api/v1/health
```

Expected: remote HTTP works and the remote client has no ADS dependency.

- [ ] **Step 4: Archive acceptance artifacts**

Save:

- doctor output
- health output
- initial and final snapshots
- supervisor diagnostics
- Web UI screenshots if useful
- runtime artifact execution records

### Task 8: Hardening Follow-Ups

**Files:**
- Modify: `docs/deployment/local-twincat-provider-runbook.zh.md`
- Modify: `LinearMotor_Twincat_ControlScript/api_server.py` if authentication is added later

- [ ] **Step 1: Add access control decision**

Choose one:

- firewall-only for lab use
- static API token for limited production
- mTLS or reverse proxy auth for stricter production

- [ ] **Step 2: Add service log retention**

Define retention location and cleanup policy for stdout/stderr and Provider artifacts.

- [ ] **Step 3: Add monitoring**

Monitor:

- service process running
- `/api/v1/health`
- ADS connected
- supervisor not faulted

- [ ] **Step 4: Document rollback**

Rollback path:

- stop `LinearMotorProvider`
- keep TwinCAT runtime running
- use local TwinCAT/XAE manual control or previous ADS route if required
