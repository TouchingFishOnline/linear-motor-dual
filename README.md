# Linear Motor TwinCAT Provider

This repository contains the TwinCAT-local provider, Web UI, diagnostics scripts, and deployment notes used for the v3.2 linear motor remote-control validation.

Primary paths:

- `LinearMotor_Twincat_ControlScript/`: Provider service, ADS controller, Web UI, tests, and diagnostics tools.
- `docs/deployment/`: Deployment runbooks and debug findings.
- `twincat_project6_provider_fixes/`: v3.2 TwinCAT restore/validation helpers and solution archive.

Current architecture:

```text
Remote client -> HTTP API -> Provider on TwinCAT runtime PC -> local ADS -> PLC / NC / EtherCAT
```

