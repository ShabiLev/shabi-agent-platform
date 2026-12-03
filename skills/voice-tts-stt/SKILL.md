# voice-tts-stt

## Purpose
Guide the design, implementation review, and QA of text-to-speech (TTS) and speech-to-text (STT) features on Android, with emphasis on the failure modes that only appear on real devices: audio focus contention, recognition timeouts, Hebrew/English language detection and mid-session switching, Bluetooth headset audio routing, and locked-screen/background constraints. Voice features are unusually easy to "pass" in a quiet demo and unusually easy to break in real use (a phone call interrupts, a headset disconnects, the screen locks, the user speaks half in Hebrew and half in English), so this skill centers on those transition points rather than the isolated happy path.

## When to use
- Implementing or reviewing any feature that plays TTS output or listens via STT/speech recognition.
- Debugging reports of "the voice cut out", "it didn't hear me", "it spoke over another app", or "it stopped working when I connected my headset."
- Verifying Hebrew/English mixed-language behavior in either TTS pronunciation or STT recognition accuracy.
- Reviewing behavior when the screen is locked or the app is backgrounded during a voice interaction.
- Auditing timeout and retry behavior for speech recognition failures (no match, low confidence, silence).

## When not to use
- Pure Bluetooth pairing/connection-state logic with no audio-focus or voice-recognition component — use bluetooth-integration instead.
- General audio playback (e.g., media player) with no TTS/STT engine involved.
- UI-only review of a voice feature's screen layout with no audio behavior in scope — use ui-consistency or accessibility-rtl-review instead.

## Triggers
- "Add text-to-speech", "add voice recognition", "the TTS stopped mid-sentence", "STT isn't picking up Hebrew", "voice cuts out when a call comes in", "test voice with Bluetooth headset", "app doesn't listen when screen is locked".

## Required context
- Which TTS/STT engine and API is in use (Android `TextToSpeech`/`SpeechRecognizer`, a cloud STT/TTS service, or a hybrid), including how it is initialized and torn down.
- The audio focus strategy in place: whether `AudioManager.requestAudioFocus` (or `AudioFocusRequest`) is used, what focus type is requested (transient, transient-ducking, exclusive), and what happens on focus loss.
- Expected language behavior: is language auto-detected from input, user-selected, or fixed per locale build; how is a Hebrew/English code-switch within one utterance or session expected to behave.
- Whether the feature must function with the screen locked or the app backgrounded, and what the product intends to happen in that state (continue, pause, or block).
- Whether Bluetooth headset audio routing is in scope (SCO for STT input, A2DP/SCO for TTS output) and which headset profiles are supported.

## Procedure
1. Confirm audio focus is requested before TTS playback or STT listening begins, and released/abandoned when the operation ends or is interrupted; verify the app's behavior on `AUDIOFOCUS_LOSS` (stop), `AUDIOFOCUS_LOSS_TRANSIENT` (pause/duck), and regain.
2. Verify TTS queuing behavior: does a new utterance interrupt (`QUEUE_FLUSH`) or queue (`QUEUE_ADD`) after a prior one, and is that the intended behavior for the feature (e.g., navigation prompts should usually flush; sequential announcements should usually queue).
3. Verify STT timeout handling: confirm `EXTRA_SPEECH_INPUT_COMPLETE_SILENCE_LENGTH_MILLIS` / equivalent timeouts are tuned for real speech pacing (not just demo-quiet-room timing), and that a "no match" or timeout result surfaces a clear retry path to the user rather than a silent failure.
4. Verify retry logic: after a recognition error (`ERROR_NO_MATCH`, `ERROR_SPEECH_TIMEOUT`, `ERROR_NETWORK`), confirm the app offers a bounded, user-visible retry rather than looping silently or requiring a full feature restart.
5. Verify Hebrew/English handling explicitly: test TTS pronunciation of Hebrew text in a Hebrew locale voice, English text in an English locale voice, and mixed-language strings (e.g., a Hebrew sentence containing an English brand name); test STT recognition set to Hebrew vs. English and confirm the app does not silently mis-route recognized text between them.
6. Verify Bluetooth headset routing: with a headset connected, confirm STT input actually comes from the headset mic (not the phone mic) when expected, and confirm TTS output routes to the headset speaker; test disconnecting the headset mid-utterance and mid-listen.
7. Verify locked-screen and backgrounded behavior against the product's intended contract: if voice interaction must continue when locked, confirm a foreground service with the correct type and notification is in place; if it must not, confirm it stops cleanly rather than silently listening or crashing.
8. Test interruption by a phone call: confirm TTS pauses/stops and STT listening is aborted gracefully rather than producing garbled or crashed output, and that the feature can resume or must be manually restarted per the intended design.

## Decision rules
- If audio focus is not explicitly requested and released around every TTS/STT operation, treat this as a defect regardless of whether a demo happened to sound fine — silent audio-focus conflicts are the most common real-world failure.
- If the product requires bilingual support, both Hebrew and English must be tested independently plus at least one mixed-language case; testing only one language is insufficient sign-off.
- If a headset is a supported input/output path, audio routing must be verified with a real Bluetooth device connected, not assumed from API documentation.
- If STT can time out or fail to recognize speech, a silent failure (no error shown, no retry offered) is always a defect; some visible feedback and retry path is required.
- If the feature is expected to keep working with the screen locked, a foreground service (with correct type declared, e.g., microphone) is required — background listening without one will be killed by the OS and must be flagged.

## Validation
- Audio focus request/release verified around every TTS and STT operation, including behavior on interruption (call, other app's media).
- TTS and STT both explicitly tested in Hebrew, in English, and in at least one mixed-language scenario.
- Bluetooth headset routing tested on a physical device with a real headset connected and then disconnected mid-operation.
- Locked-screen/backgrounded behavior matches the documented product intent (continues via foreground service, or stops cleanly) — neither silently misbehaving nor crashing.
- Recognition failure and timeout paths produce a visible, actionable result for the user rather than silence.

## Failure modes and recovery
- TTS output is inaudible or gets cut off because focus was never requested or another app (music, notification sound) grabbed focus: add explicit `AudioFocusRequest` with the correct duration hint and handle `onAudioFocusChange` to pause/resume/stop as appropriate.
- STT recognizes Hebrew speech but the app treats the result as English text (or vice versa), producing garbled downstream behavior: confirm the recognizer's configured locale matches the actual UI/session language, and add an explicit language-switch path if the product needs to support both without an app restart.
- Voice feature silently stops working when the screen locks: check for a missing foreground service or a missing `RECORD_AUDIO`/microphone foreground-service-type declaration (required on API 34+); add the service or explicitly document that the feature is foreground-only.
- Bluetooth headset connected but audio still routes through phone speaker/mic: check that `AudioManager.startBluetoothSco()`/`setBluetoothScoOn()` (or the modern `AudioDeviceInfo`/communication-device API) is invoked before starting STT, since SCO routing is not automatic.
- Recognition times out repeatedly in real (non-silent) environments: the timeout values were likely tuned against a quiet test setup; re-tune `SPEECH_INPUT_COMPLETE_SILENCE_LENGTH_MILLIS` and related constants against real ambient-noise recordings.

## Evidence Requirements
- Device/OS version and whether a physical device or emulator was used (emulator microphone/Bluetooth behavior is not representative for this domain).
- Explicit test results per language (Hebrew, English, mixed) with what was spoken/expected vs. what was recognized or spoken back.
- Confirmation of audio-focus behavior observed via logcat (`AudioFocusRequest` grant/loss callbacks) or explicit manual verification steps.
- Bluetooth headset model used and routing outcome (mic source, speaker output) for both connect and mid-session-disconnect cases.
- Screen-lock/background test outcome with the specific product-intended behavior stated alongside the observed behavior.

## Outputs
- A voice-interaction test/review report covering audio focus, language handling, Bluetooth routing, and lock/background behavior with pass/fail per area.
- A defect list for any silent failure, mis-routed audio, or unhandled interruption, each with reproduction steps.
- Recommended code-level fixes (e.g., specific `AudioFocusRequest` configuration, foreground-service-type addition, SCO routing call placement) tied to the exact defect found.

## Anti-patterns
- Verifying TTS/STT only in a quiet room with no other audio-focus contention, then calling it "tested."
- Testing only one language when the product requires Hebrew/English bilingual support.
- Assuming Bluetooth audio routing works because the code calls the SCO API, without confirming on a real connected headset.
- Treating a silent recognition failure (no error, no retry, nothing spoken) as acceptable because "it doesn't crash."
- Ignoring locked-screen/background behavior because the demo was always run with the screen on and the app in the foreground.

## Examples
- A navigation-style TTS prompt uses `QUEUE_ADD` instead of `QUEUE_FLUSH`, so rapid successive prompts queue up and play late/out of order after the situation that triggered them has passed; the fix is switching to flush semantics for time-sensitive prompts.
- An STT feature is hard-coded to `Locale("en")`, so Hebrew speech is transcribed as nonsense English phonetic text; the fix is detecting or exposing the active app language and passing the matching locale to the recognizer.
- A voice assistant feature keeps listening after the screen locks in testing purely because the test device had "stay awake while charging" enabled, masking a missing foreground service that fails on a real unplugged device.
