# mobile-qa-testing

## Purpose
Provide an independent-QA mindset and concrete test strategy for Android features that must survive real-world device conditions, not just a clean emulator run. This skill covers emulator-plus-physical-device coverage, ADB-driven verification, Appium-based scripted flows, and the specific state matrices (permissions, Bluetooth, lock screen, background/foreground) that most commonly hide regressions. It exists because "the build succeeded and nothing crashed" is not evidence a feature works; only targeted, reproducible checks against real transitions are. Use it whenever a change touches notifications, microphone/TTS, Bluetooth, foreground services, permissions, or any lifecycle-sensitive behavior.

## When to use
- Before signing off on any Android feature or bugfix that touches permissions, background services, notifications, audio, or Bluetooth.
- When a PR claims a fix is "verified" but the verification was only "app opened, no crash."
- Before a release candidate build, or when validating a Play Store readiness checklist item.
- When investigating a bug report that only reproduces on a locked screen, after backgrounding, or after a reboot.
- When a feature must be re-verified across Android OS versions (e.g., API 26 background limits, API 31+ notification permission, API 33+ granular media/notification permissions).

## When not to use
- Pure backend/API logic changes with no UI, permission, or lifecycle surface — use api-testing or backend-development instead.
- Unit-test-level logic verification of a single pure function — this skill is for system/integration-level device behavior, not algorithm correctness.
- Early-stage exploratory prototyping where the feature is not yet stable enough to warrant a full matrix (use exploratory-testing first, then return here before release).

## Triggers
- "Test this on a real device", "verify the notification still works", "does this survive being backgrounded", "check permission flows", "regression test the Bluetooth headset path", "Play Store readiness", "does this work when the screen is locked", "test the upgrade path from the last release".

## Required context
- The exact Android API levels / OS versions the app targets (minSdk, targetSdk) and which ones are in the user's real device fleet.
- The permission set the feature touches (RECORD_AUDIO, BLUETOOTH_CONNECT, POST_NOTIFICATIONS, notification listener access, battery optimization exemption, etc.) and whether each is runtime-requested, install-time, or special-access.
- Whether the feature runs as a foreground service, a background service, or only in the active Activity — this determines which lifecycle tests matter.
- The previous app version installed on test devices, if upgrade/migration behavior is in scope.
- Access to at least one physical device in addition to an emulator; emulator-only sign-off is explicitly insufficient for Bluetooth, real microphone, and true Doze/battery-optimization behavior.

## Procedure
1. Build the test matrix first: cross the feature's states (permission granted/denied/revoked-mid-session, Bluetooth connected/disconnected/mid-call, screen locked/unlocked, app foreground/background/killed, network on/off) against the feature's entry points.
2. Run baseline checks on emulator for fast iteration (layout, basic flow, crash-free happy path) using `adb shell am start`, `adb logcat`, and `adb shell dumpsys` to confirm service/process state.
3. Escalate to a physical device for anything involving real audio hardware, real Bluetooth pairing, real battery/Doze behavior, or real notification-shade interaction — emulators fake or omit these.
4. Exercise permission-state transitions explicitly: fresh install grant, deny-then-retry, revoke via Settings while app is running, and revoke while a foreground service is active; confirm the app degrades gracefully rather than crashing or silently no-op'ing.
5. Exercise lifecycle transitions: rotate/change configuration mid-flow, send to background via Home button, kill via `adb shell am kill` or Recents swipe, lock the screen during an active operation (e.g., mid-TTS, mid-recording, mid-Bluetooth-call), then resume and verify state recovery.
6. Test Bluetooth-state scenarios if relevant: no headset paired, headset paired but disconnected, headset connected mid-flow, headset disconnected mid-flow, switching between two paired devices.
7. Test notification behavior: posted correctly, actionable while locked, actionable from a killed-app state, correct behavior after "Don't keep activities" developer option is enabled (a strong proxy for process-death resilience).
8. Test battery-optimization scenarios: app under "Optimized", "Unrestricted", and manufacturer-specific battery managers (Samsung/Xiaomi/Huawei are common real-world failure sources) if the feature relies on background execution.
9. Test install/upgrade: fresh install, upgrade from previous version with existing data/permissions, and confirm no crash-on-first-launch-after-upgrade due to migration or schema changes.
10. For scripted/regression coverage, encode the above matrix as Appium flows so the highest-value transitions are repeatable without manual re-execution each time.
11. Record exact repro steps, device model/OS version, and log excerpts for every failure so the developer does not need to re-discover the state.

## Decision rules
- If a check can only be done reliably in one environment (physical device for Bluetooth/audio/battery, emulator for fast layout iteration), do not substitute the other and call it equivalent.
- If a feature depends on a permission, always test the denied and revoked-mid-session paths, not only the granted path — a granted-only test plan is automatically incomplete.
- If the feature can run in the background, the locked-screen and killed-process cases are mandatory, not optional, before sign-off.
- If manual testing found "no crash", that is necessary but not sufficient evidence; only explicit confirmation that the intended behavior occurred (correct audio played, correct notification shown, correct data persisted) counts as a pass.
- If OS-version-specific behavior exists (e.g., background start restrictions, notification permission prompts), test on the oldest and newest supported API levels, not just whichever emulator image is already running.

## Validation
- Every row of the state matrix (permission x lifecycle x connectivity) relevant to the feature has an explicit pass/fail result, not an inferred one.
- At least one physical-device pass exists for any feature touching microphone, Bluetooth, or background/battery behavior.
- Locked-screen and backgrounded-app behavior has been explicitly exercised and observed, with logcat or screen-recording evidence.
- Upgrade-path testing (old version -> new version, existing data intact) has been performed if the release includes a schema, permission, or settings-migration change.
- No claim of "verified" is made based solely on "app compiled" or "app opened without crashing."

## Failure modes and recovery
- Emulator-only sign-off missed a real Bluetooth/audio bug: re-run the specific failing scenario on a physical device before considering the issue closed; do not downgrade severity based on emulator-only re-tests.
- Feature works foregrounded but silently stops in background: capture `adb shell dumpsys activity services` and `adb logcat` around the transition, check for missing foreground-service declaration, Doze whitelist, or OEM battery killer; recommend a foreground service or WorkManager fallback.
- Permission revoked mid-session causes a crash instead of a graceful prompt: file with exact revoke step and stack trace; this is a release blocker for any feature exposed to real users.
- Notification action fails only when the app process was killed: this indicates the action's PendingIntent or receiver is not resilient to process death; reproduce with "Don't keep activities" enabled and report as a distinct bug from the foregrounded case.
- Upgrade test crashes on first launch: capture whether it is a migration/schema issue vs. a stale-permission issue vs. a corrupted-preferences issue, and isolate which by testing a clean install of the new version alongside the upgrade.

## Evidence Requirements
- Device model, Android OS/API level, and app version/build number for every test executed.
- `adb logcat` excerpts (or screen recordings) covering the exact transition under test, not just a final screenshot.
- Explicit note of which checks ran on emulator vs. physical device.
- Pass/fail per matrix cell, with reproduction steps for every fail.
- For Bluetooth/audio findings, the specific headset/device model used, since behavior varies by OEM Bluetooth stack.

## Outputs
- A completed test matrix (states x entry points) with pass/fail and evidence references.
- A prioritized bug list with severity, exact repro steps, device/OS context, and logcat/video evidence.
- A go/no-go recommendation for release, explicitly separating "verified on real device" items from "emulator-only, needs physical follow-up" items.
- Optional Appium script updates for any newly-covered regression scenario.

## Anti-patterns
- Treating "it built and launched in the emulator" as proof a notification/TTS/Bluetooth feature works.
- Testing only the happy path where every permission is already granted and the screen stays unlocked and foregrounded.
- Skipping physical-device Bluetooth testing because "the emulator has a Bluetooth toggle" — emulator Bluetooth stacks do not exercise real A2DP/HFP hardware paths.
- Reporting "tested on Android" without recording which specific API level(s) and device(s) were used.
- Closing a bug as fixed after only re-running the original crash step, without re-running the full adjacent state matrix (lock, background, permission-revoke) that could reveal a regression elsewhere.

## Examples
- A Bluetooth-headset-triggered driving mode feature passes in the emulator (no real Bluetooth stack engaged) but fails to detect disconnection on a physical device mid-drive; the fix is only confirmed once re-tested with a real paired headset disconnected mid-session.
- A microphone-permission flow works when granted at first launch but crashes when the user revokes RECORD_AUDIO from Settings while a recording is in progress; caught only because permission-revoke-mid-session was in the required matrix.
- An upgrade from v1.4 to v1.5 wipes a user's saved Bluetooth device preference because the migration script assumed a new preference key existed; caught by explicit upgrade-path testing rather than fresh-install-only testing.
