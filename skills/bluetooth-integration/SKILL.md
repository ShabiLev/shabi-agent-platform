# bluetooth-integration

## Purpose
Guide implementation and review of Android Bluetooth audio integration, specifically A2DP (high-quality media/output audio) and HFP/HSP (hands-free voice call/microphone) profiles, connection-state handling, reconnection logic, and audio-route selection. Bluetooth audio is one of the least forgiving domains for "worked in the demo" claims because real headsets vary widely by OEM stack, connection state changes asynchronously and out of the app's control, and profile selection (A2DP vs HFP) determines whether the app even has a usable microphone path. This skill also covers scenario-specific behavior such as a driving- or motorcycle-mode feature that activates based on a specific paired Bluetooth device.

## When to use
- Implementing or reviewing any feature that plays audio to, or records audio from, a Bluetooth device.
- Debugging "the headset doesn't reconnect", "audio still plays from the phone speaker", "the mic doesn't work over Bluetooth", or "driving mode didn't turn on when I connected my car's Bluetooth."
- Verifying reconnection behavior after a headset goes out of range and comes back, or after Bluetooth is toggled off/on.
- Reviewing logic that detects a specific paired device (e.g., a car or motorcycle headset) to trigger a mode change.

## When not to use
- Voice recognition accuracy or TTS pronunciation quality itself — use voice-tts-stt for that (this skill covers getting audio to/from the right hardware, not what is said).
- General Bluetooth data-transfer profiles (e.g., file transfer, GATT/BLE sensor data) with no audio component — that is a distinct domain not covered by this skill's guidance.
- UI review of a Bluetooth settings screen with no connection-state logic involved — use ui-consistency instead.

## Triggers
- "Add Bluetooth headset support", "audio still comes from phone speaker with headset connected", "reconnect logic for Bluetooth", "detect when driving mode should turn on", "headset mic isn't being used", "test Bluetooth disconnect mid-call".

## Required context
- Which profiles the feature needs: A2DP alone (media/TTS output only), HFP/HSP (needed for microphone input over Bluetooth, e.g., STT or calls), or both.
- How the app currently detects Bluetooth connection state: `BluetoothProfile.ServiceListener`, `ACTION_ACL_CONNECTED`/`ACTION_ACL_DISCONNECTED` broadcasts, `AudioManager` device-callback APIs, or a mix.
- Whether a specific device (by name, address, or class) must be recognized to trigger scenario-specific behavior (e.g., a car system triggering a driving mode), and how that identification is intended to happen.
- Required permissions in scope: `BLUETOOTH_CONNECT` (API 31+ runtime permission), legacy `BLUETOOTH`/`BLUETOOTH_ADMIN`, and location permission history for BLE scanning if relevant.
- What the product intends to happen when no headset is available, when the headset disconnects mid-operation, and when the user has multiple paired devices.

## Procedure
1. Confirm the app requests and holds `BLUETOOTH_CONNECT` (API 31+) before querying paired/connected devices, and handles the permission being denied without crashing.
2. Verify profile-specific proxy setup: `BluetoothAdapter.getProfileProxy()` for A2DP and/or HEADSET (HFP/HSP), with proper `ServiceListener` teardown (`closeProfileProxy`) to avoid leaks.
3. Verify headset-availability detection at feature start: does the app correctly report "no Bluetooth audio device available" when none is connected, rather than silently defaulting to phone speaker/mic without telling the user or feature logic.
4. Verify audio-route selection: for microphone input needing HFP, confirm SCO is explicitly started (`startBluetoothSco()`/communication-device selection) before recording begins, and that output routes to the correct device for the operation type (A2DP for high-quality playback, SCO for two-way voice).
5. Verify reconnection logic: simulate the headset going out of range (or toggling its power off) and returning; confirm the app detects the disconnect promptly, updates any dependent state (e.g., falls back to phone audio or pauses the feature), and re-establishes the correct route automatically on reconnect without requiring an app restart.
6. Verify behavior across Bluetooth adapter toggling: turn Bluetooth off entirely while the feature is active, confirm graceful fallback, then turn it back on and confirm the app recovers state rather than requiring a restart.
7. Verify multi-device handling: with two Bluetooth audio devices paired, confirm the app selects the actually-connected one and does not send audio to a paired-but-not-connected device.
8. For scenario-triggered modes (e.g., driving/motorcycle mode keyed to a specific paired device), verify the identification logic (name/address/class match) is specific enough to avoid false triggers from an unrelated paired device, and verify the mode both activates on connect and deactivates on disconnect.
9. Test mid-call/mid-operation disconnects: physically disconnect the headset while audio is playing or recording is active, and confirm no crash, no stuck audio-focus state, and a clear fallback or stop.

## Decision rules
- If the feature needs microphone input over Bluetooth, HFP/HSP (SCO) is required — A2DP alone does not provide a Bluetooth microphone path, and code that only sets up A2DP for a voice-input feature is incomplete by construction.
- If a headset is not connected when the feature starts, the app must either explicitly fall back to phone audio with the user's awareness or explicitly block the feature with a clear message — silent, unannounced fallback is a defect for any feature where audio source matters (e.g., driving mode).
- If reconnection after disconnect does not restore the previous audio route automatically, this is a defect unless the product explicitly specifies manual reconnect is required.
- If a scenario-specific mode is triggered by device identity, matching on a fuzzy/partial name is a decision that must be justified (real device names can collide or vary by firmware); prefer the most specific stable identifier available and document the fallback risk.
- If Bluetooth permission is denied, the feature must degrade to phone-audio behavior (or explain why it can't) rather than crash or hang.

## Validation
- Profile setup and teardown (`getProfileProxy`/`closeProfileProxy`) verified to not leak across activity/service lifecycle.
- Reconnection tested explicitly: disconnect and reconnect the same physical headset and confirm automatic recovery of the correct audio route.
- Bluetooth-off-then-on tested explicitly with the feature active at the time of the toggle.
- Mid-operation disconnect (during active playback or recording) tested and confirmed to fail gracefully.
- Scenario-triggered mode (if applicable) tested with the intended device and with at least one other, unrelated paired device to confirm no false trigger.

## Failure modes and recovery
- Audio keeps playing from the phone speaker despite a connected A2DP headset: check that the app is not relying solely on default `AudioManager` routing and is not missing an explicit device-selection call on the API level in use.
- Microphone recording silently uses the phone mic instead of the Bluetooth headset: confirm SCO was started before recording began and that recording did not begin before the SCO connection callback confirmed readiness (a common race condition).
- App crashes or hangs after the headset is powered off mid-session: add explicit disconnect-broadcast handling that releases audio resources and updates UI/feature state instead of assuming the connection is durable.
- Driving mode does not turn off after disconnecting from the car: verify a disconnect listener (not just a connect listener) is registered and that mode-deactivation logic runs on it.
- Driving mode falsely activates from an unrelated paired headset: tighten the device-matching logic (exact MAC address or a more specific identifier) rather than a loose name substring match.

## Evidence Requirements
- Specific headset/car-kit model and its Bluetooth profile support (A2DP only vs. A2DP+HFP) for every test performed.
- Explicit connect, disconnect, and reconnect test results with observed audio-route outcome for each.
- Confirmation of behavior with Bluetooth adapter toggled off and back on during active use.
- For scenario-triggered modes, the exact device identifier used for matching and a negative test result with a different paired device.
- Device model and Android version tested, since Bluetooth stack behavior is materially OEM- and version-dependent.

## Outputs
- A Bluetooth connection/profile test report covering connect, disconnect, reconnect, toggle, and multi-device scenarios with pass/fail per case.
- A defect list for any incorrect audio routing, missed reconnection, or false/missed scenario-mode triggers, each with device model and repro steps.
- Recommended fixes tied to specific API calls (e.g., explicit SCO start ordering, disconnect-listener additions, device-matching tightening).

## Anti-patterns
- Assuming A2DP setup is sufficient for a feature that actually needs microphone input.
- Testing only the initial connect case and never testing disconnect, reconnect, or Bluetooth-off/on toggling.
- Matching a scenario-triggered mode on a loose device-name substring without testing for false positives from other paired devices.
- Starting audio recording immediately after requesting SCO without waiting for the connection-ready callback, then blaming intermittent failures on "flaky Bluetooth."
- Declaring Bluetooth support "done" after testing with only one headset model, when OEM Bluetooth stack differences are a primary source of real-world bugs.

## Examples
- A voice-command feature calls `startBluetoothSco()` and immediately starts `AudioRecord`, which intermittently captures phone-mic audio instead of headset audio because SCO had not finished connecting; fixed by gating recording start on the `ACTION_SCO_AUDIO_STATE_UPDATED` connected broadcast.
- A driving-mode feature matches on the substring "Car" in the paired device name, which also matches an unrelated headset named "CarPlay Buds", falsely activating driving mode; fixed by matching the specific MAC address paired during setup.
- A media-playback feature does not listen for A2DP disconnect broadcasts, so when the headset goes out of range mid-song, audio silently stops with no fallback to phone speaker and no user-visible indication of why.
