# Linear Motor Provider Design

## Goal

Build a `linear-motor-provider` that lets software-side modules control and monitor the linear motor from a separate PC over TwinCAT ADS, while leaving the existing TwinCAT project unchanged.

The provider must expose stable control APIs for homing, absolute/relative motion, jog, stop, recovery, health, and position/status reads. A Web UI test console will exercise those APIs during commissioning.

## Constraints

- Do not modify `DualMover_Project6_fixed.tnzip` or any TwinCAT PLC project content.
- ADS must not directly control the two drives. It only writes the PLC request and parameter variables in `GVL_Control`.
- The PLC `MAIN` supervisor remains the authority for HomeMover/MotionMover interlocks.
- The default UI should stay compact. It should show key state and provide a one-shot diagnostics action for detailed supervisor fields.
- `system enable` and `motion enable` must be exposed as explicit Web UI buttons because the PLC requires one homing cycle after system enable before motion can enter `MOTION_READY`.
- The Web UI must include guardrails for mutually exclusive or state-dependent operations such as home versus motion and jog positive versus jog negative.
- Existing `sim` mode, FastAPI style, provider state machine, artifact emission, and unit-test approach should be preserved where practical.

## Existing Codebase

The ControlScript project already has a usable structure:

- `linear_motor_controller.py`: low-level ADS wrapper for the old single-drive symbol contract.
- `axis_provider.py`: `BaseAxisProvider`, `LiveAxisProvider`, and `SimAxisProvider`.
- `api_server.py`: FastAPI routes.
- `motor_ui.py`: Tkinter UI that calls the provider directly.
- `axis_models.py`: pydantic models and provider state enums.
- `axis_artifacts.py`: snapshots, execution records, and structured events.
- `tests/`: unittest-based coverage using sim providers and fake live controllers.

The current tests pass, but the live ADS symbols are stale relative to the TwinCAT project. The main required change is to replace the old live ADS contract with the current dual-drive supervisor contract.

## TwinCAT PLC Contract

The TwinCAT project exposes ADS-facing control variables in `GVL_Control`:

- `g_bReqSystemEnable`
- `g_bReqFaultReset`
- `g_bReqStop`
- `g_bReqHome`
- `g_bReqMotionEnable`
- `g_bReqJogPositive`
- `g_bReqJogNegative`
- `g_bReqMoveAbs`
- `g_rTargetPosition`
- `g_rMoveVelocity`
- `g_rAcceleration`
- `g_rDeceleration`
- `g_rJogVelocity`
- `g_rStopDeceleration`
- `g_rHomeAdoptPosition`

It publishes status in `GVL_Status`:

- Home drive/PDO status: `g_wHomeStatuswordRaw`, `g_wHomeErrorCode`, `g_bReadyToSwitchOn`, `g_bSwitchedOn`, `g_bOperationEnabled`, `g_bFault`, `g_bHomeTargetReached`, `g_bHomeAttained`, `g_bHomingError`, `g_bHomeFinished`, `g_sStatus`
- Supervisor/interlock status: `g_bPermitHomeDriveEnable`, `g_bPermitMotionDriveEnable`, `g_bInterlockFault`, `g_bHomeDoneLatched`, `g_bMotionPositionAdopted`
- Motion drive status: `g_bMotionDriveReady`, `g_bMotionBusy`, `g_bMotionError`, `g_nMotionErrorID`, `g_rMotionActualPosition`, `g_rMotionActualVelocity`, `g_sSupervisorState`, `g_sMotionStatus`

## PLC State Machine Understanding

`MAIN` implements a supervisor state machine:

- `0 IDLE`: no drive permit. If system enable and home request are true, transition to home prepare. If system enable, motion enable, and home done latch are true, transition to motion prepare.
- `10 HOME_PREPARE`: motion drive must be off before the home drive can enable.
- `20 HOMING_WITH_HOME_DRIVE`: home drive permit true, motion drive permit false. Home completion latches `bHomeDoneLatched` and transitions to disable home drive. Home fault or homing error transitions to fault.
- `30 HOME_DONE_DISABLE_HOME_DRIVE`: both permits false until home drive operation enabled is false, then transitions toward motion.
- `40 MOTION_PREPARE`: motion drive permit true. Waits for NC power status.
- `50 MOTION_ZERO_ADOPT`: calls `MC_SetPosition` with `g_rHomeAdoptPosition`, then latches `bMotionPositionAdopted`.
- `60 MOTION_READY`: motion drive permit true. `g_bReqMoveAbs` and jog commands can run here. If motion enable is false, return to idle. If home request is true, return to home prepare.
- `900 FAULT`: both permits false.

Important ADS implications:

- `g_bReqSystemEnable` is a held request. Setting it false clears home latch and adopted position.
- `g_bReqHome` must be handled carefully. It must be held long enough for the PLC to enter homing and latch the home command, then released before `MOTION_READY`; otherwise state 60 will immediately re-enter homing.
- `g_bReqMoveAbs` is an edge-triggered command through `R_TRIG`; it is valid only in `MOTION_READY`, after motion position has been adopted, and while not stopping or jogging.
- Jog is level-controlled. The PLC runs `MC_MoveVelocity` only when exactly one of `g_bReqJogPositive` or `g_bReqJogNegative` is true. Clearing both jog bits stops jog through `MC_Stop`.
- `g_bReqStop` is level-controlled into `MC_Stop.Execute`; provider stop should clear move/jog requests, assert stop briefly or until motion is no longer active, then release it.
- The PLC interlock check prevents both permits from being true. Provider should still avoid conflicting requests so logs and operator feedback stay understandable.

## Provider API Design

Keep the existing provider-centered API shape and extend it for the current TwinCAT contract.

Core methods:

- `capabilities()`
- `health()`
- `snapshot(request_id=None)`
- `capture_supervisor_diagnostics(request_id=None)`
- `set_system_enable(enabled, request_id=None)`
- `set_motion_enable(enabled, request_id=None)`
- `set_motion_profile(velocity_mm_s, accel_mm_s2, decel_mm_s2, stop_decel_mm_s2=None)`
- `set_home_adopt_position(position_mm)`
- `home(request_id=None)`
- `run_axis_action(axis_action, request_id=None, run_id=None, step_id=None)`
- `move_to(...)` and `move_by(...)` can remain represented by `AxisAction` or be thin API convenience routes.
- `jog_positive(request_id=None)`
- `jog_negative(request_id=None)`
- `stop_jog(request_id=None)`
- `stop(request_id=None)`
- `recover(request_id=None)`
- `reset_fault(request_id=None)`

`emergency_stop` should not be presented as a hardware safety stop unless the PLC/electrical design exposes a true safety path. If retained for compatibility, document it as provider-level stop/system-disable behavior, not a safety-rated emergency stop.

## Live ADS Adapter Design

Replace the old single-drive symbol mapping in `linear_motor_controller.py` with the supervisor mapping above, or introduce a new focused adapter such as `TwinCatSupervisorController` and have `LiveAxisProvider` use it.

Preferred implementation is a new adapter class because it avoids mixing stale single-drive symbol names with the new supervisor contract.

The adapter responsibilities:

- Connect/disconnect ADS.
- Read normalized feedback for provider snapshots.
- Read full supervisor diagnostics on demand.
- Write motion parameters.
- Write home adopt position.
- Execute safe command sequences for home, move absolute, jog, stop jog, stop, and recover/reset.
- Clear incompatible request bits before issuing commands.
- Always leave jog and move request bits in a known safe state after stop/recover/disconnect attempts.

Command sequences:

- `home`: set system enable true, clear motion/jog/move requests as needed, set home request true, wait for homing state/start or completion, then release home request before motion ready. Completion is based on `g_bHomeDoneLatched` plus absence of home fault/homing error.
- `move_to`: ensure system enable and motion enable true, wait for `MOTION_READY` and `g_bMotionPositionAdopted`, write target/profile, pulse `g_bReqMoveAbs`, then provider polling waits for motion completion/tolerance.
- `move_by`: read current motion actual position, compute absolute target, call `move_to`.
- `jog_positive` / `jog_negative`: ensure motion ready, set one jog bit true and the other false.
- `stop_jog`: clear both jog bits and wait for motion busy/active to settle.
- `stop`: clear jog and move request bits, assert stop, wait for `g_bMotionBusy` false or timeout, then release stop.
- `recover/reset`: clear command bits, pulse fault reset, and keep `g_bReqSystemEnable=TRUE` when it was already enabled. Recovery does not force a new homing cycle by policy; the provider should continue to derive homed/motion-ready state from PLC status.

## Snapshot And Diagnostics

Default snapshot should contain stable provider-level state:

- `axis_id`
- `provider_mode`
- `state`
- `is_homed`
- `position_mm`
- `target_position_mm`
- `velocity_mm_s`
- `drive_ready`
- `fault_code`
- `status_message`
- `home_status`
- `motion_status`
- `supervisor_state`

One-shot diagnostics should return detailed supervisor fields:

- All supervisor/interlock status fields listed above.
- Home drive decoded status bits.
- Motion error ID.
- Relevant current request bit values, read back from `GVL_Control`, for troubleshooting only.

The normal UI should not show all diagnostics by default. It should show them only after the user clicks `Capture Supervisor Diagnostics`.

## Web UI Test Console

Add a browser UI for commissioning and API tests. The UI should call FastAPI endpoints, not import Python provider classes directly.

Default screen:

- Connection panel: mode, AMS NetId, ADS port, connect/disconnect/health.
- Key status panel: provider state, position, velocity, homed, ready, fault, supervisor state, motion status.
- Motion parameter inputs: velocity, acceleration, deceleration, stop deceleration.
- Homing controls: home adopt position, home, reset fault.
- Position move controls: target, relative distance, tolerance, timeout, move to, move by.
- Jog controls: jog velocity, jog negative, jog positive, stop jog.
- System controls: system enable, motion enable, stop, recover. System/motion enable are required provider commands, not raw GVL writes.
- Diagnostics/log panel: latest snapshot, one-shot supervisor diagnostics, request/response log.

The UI is for testing provider APIs and should not become a polished final machine HMI.

UI guardrails:

- Disable `motion enable`, `move_to`, `move_by`, and jog controls until system enable is active and homing has completed.
- Disable `home` while motion commands or jog are active.
- Disable `move_to` / `move_by` while jog is active.
- Make `jog_positive` and `jog_negative` mutually exclusive. Starting one direction must clear the other direction first.
- Keep `stop` available whenever the provider is connected and motion or jog may be active.
- Keep `recover` available for faulted states without forcing `g_bReqSystemEnable` false.
- Show operator feedback explaining why a disabled button is unavailable.

## API Surface

Keep existing routes and add focused routes:

- `GET /api/v1/capabilities`
- `GET /api/v1/health`
- `GET /api/v1/snapshot`
- `GET /api/v1/supervisor-diagnostics`
- `POST /api/v1/system-enable`
- `POST /api/v1/motion-enable`
- `POST /api/v1/set-motion-profile`
- `POST /api/v1/set-home-adopt-position`
- `POST /api/v1/home`
- `POST /api/v1/stop`
- `POST /api/v1/recover`
- `POST /api/v1/reset-fault`
- `POST /api/v1/run-axis-action`
- `POST /api/v1/jog-positive`
- `POST /api/v1/jog-negative`
- `POST /api/v1/stop-jog`
- `POST /api/v1/sim/faults`

The system/motion enable routes are required for the Web UI, but they must remain provider-level commands with clear validation, not raw GVL write endpoints.

## Simulation

Extend `SimAxisProvider` enough to exercise the same UI/API paths:

- Simulate jog positive/negative as continuous velocity motion until `stop_jog`.
- Simulate motion profile updates.
- Simulate supervisor labels in snapshots.
- Return plausible supervisor diagnostics without pretending to expose real TwinCAT data.

The simulation does not need to reproduce the full PLC state machine, but it should preserve provider contract behavior.

## Testing Strategy

Use the existing unittest style.

Add or update tests for:

- ADS adapter writes the expected supervisor symbols.
- System enable and motion enable routes/buttons drive provider-level commands rather than raw arbitrary GVL writes.
- Home sequence releases `g_bReqHome` and does not leave it stuck true.
- Move absolute waits for motion ready/adopted before pulsing `g_bReqMoveAbs`.
- Jog positive and jog negative are mutually exclusive.
- Stop jog clears both jog bits.
- Stop clears jog/move requests and releases stop after completion or timeout.
- Snapshot maps supervisor fields correctly.
- Supervisor diagnostics returns detailed status separately from default snapshot.
- API routes for jog, motion profile, diagnostics, and reset fault.
- UI guardrail tests or static helper tests cover home/motion gating and jog direction mutual exclusion.
- Web UI static asset route if implemented in the FastAPI app.

## Confirmed Decisions

- `system enable` and `motion enable` are explicit Web UI buttons and provider-level API commands.
- After `system enable`, the operator must run one homing cycle before motion can be enabled and used. The UI should make that dependency obvious.
- `recover()` keeps `g_bReqSystemEnable=TRUE` when system enable was already active and does not force a new home by policy.
- The existing Tkinter UI may remain during migration, but the Web UI is the target interface for provider testing and future use.
