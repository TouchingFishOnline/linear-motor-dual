# Linear Motor Provider Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement the TwinCAT supervisor-backed linear motor provider, provider API extensions, and Web UI test console without modifying the TwinCAT project.

**Architecture:** Add a focused `TwinCatSupervisorController` live ADS adapter for the current `GVL_Control` / `GVL_Status` contract, then update `LiveAxisProvider`, `SimAxisProvider`, FastAPI routes, and a static Web UI to call provider-level commands. Keep existing Tkinter UI available and preserve existing provider models/artifact behavior where possible.

**Tech Stack:** Python 3, pyads, FastAPI, Pydantic v2, unittest, static HTML/CSS/JavaScript served by FastAPI.

---

### Task 1: TwinCAT Supervisor ADS Adapter

**Files:**
- Create: `LinearMotor_Twincat_ControlScript/twincat_supervisor_controller.py`
- Test: `LinearMotor_Twincat_ControlScript/tests/test_twincat_supervisor_controller.py`

- [ ] Write fake PLC tests for connection, feedback read mapping, system/motion enable writes, motion profile writes, home request release, move absolute pulse, jog mutual exclusion, stop clearing command bits, and diagnostics reads.
- [ ] Run the adapter tests and verify they fail because the adapter does not exist.
- [ ] Implement `TwinCatSupervisorController` with pyads fallback handling and supervisor symbol constants.
- [ ] Run the adapter tests and verify they pass.

### Task 2: Provider Model And State Extensions

**Files:**
- Modify: `LinearMotor_Twincat_ControlScript/axis_models.py`
- Modify: `LinearMotor_Twincat_ControlScript/axis_provider.py`
- Test: `LinearMotor_Twincat_ControlScript/tests/test_axis_provider.py`

- [ ] Write provider tests for supervisor fields in snapshots, `set_system_enable`, `set_motion_enable`, jog commands, `stop_jog`, and supervisor diagnostics.
- [ ] Run provider tests and verify they fail on missing behavior.
- [ ] Extend `AxisSnapshot` with optional supervisor fields.
- [ ] Add abstract/provider methods and implement live delegation plus sim behavior.
- [ ] Update live provider to use `TwinCatSupervisorController`.
- [ ] Run provider tests and verify they pass.

### Task 3: FastAPI Routes

**Files:**
- Modify: `LinearMotor_Twincat_ControlScript/api_server.py`
- Test: `LinearMotor_Twincat_ControlScript/tests/test_api_server.py`

- [ ] Write API tests for `/api/v1/system-enable`, `/api/v1/motion-enable`, `/api/v1/set-motion-profile`, `/api/v1/set-home-adopt-position`, `/api/v1/jog-positive`, `/api/v1/jog-negative`, `/api/v1/stop-jog`, and `/api/v1/supervisor-diagnostics`.
- [ ] Run API tests and verify they fail.
- [ ] Add request models and routes.
- [ ] Run API tests and verify they pass.

### Task 4: Web UI Test Console

**Files:**
- Create: `LinearMotor_Twincat_ControlScript/web_ui/index.html`
- Create: `LinearMotor_Twincat_ControlScript/web_ui/app.js`
- Create: `LinearMotor_Twincat_ControlScript/web_ui/styles.css`
- Modify: `LinearMotor_Twincat_ControlScript/api_server.py`
- Test: `LinearMotor_Twincat_ControlScript/tests/test_api_server.py`

- [ ] Write static route test for `/ui`.
- [ ] Run the route test and verify it fails.
- [ ] Serve static UI from FastAPI.
- [ ] Build the Web UI test console with compact status, motion parameters, home/move/jog controls, system/motion enable buttons, diagnostics capture, and request log.
- [ ] Implement UI guardrails in JavaScript: system/home/motion gating, home/motion mutual exclusion, jog direction mutual exclusion, and disabled reasons.
- [ ] Run API/static tests and verify they pass.

### Task 5: Verification

**Files:**
- All touched code and tests.

- [ ] Run `python -m unittest discover -s tests -v`.
- [ ] Start FastAPI in `sim` mode and inspect `/ui` in the browser.
- [ ] Verify the TwinCAT `.tnzip` file remains untouched.
- [ ] Report remaining hardware-only validation gaps.
