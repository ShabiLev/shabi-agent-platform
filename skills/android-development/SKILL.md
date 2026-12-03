# android-development

## Purpose

Implement Android/Kotlin features correctly across the platform components that this class of app relies on:
Activities, Services, Foreground Services, `NotificationListenerService`, `BroadcastReceiver`, permission
handling (contacts/SMS/microphone/Bluetooth/notification-access/overlay), background execution under battery
optimization and Do-Not-Disturb constraints, local persistence (Room/DataStore), Gradle/APK/AAB versioning,
and crash/log handling. This skill is deliberately generic across the "notification-driven read-aloud app"
problem family (e.g. an app that listens to incoming notifications and speaks some of them aloud while
distinguishing calls from messages and avoiding duplicate/repeated prompts) without encoding any one app's
specific business rules -- those belong in that app's own agent/skill layer, not here.

## When to use

- Implementing or modifying a `NotificationListenerService` that reacts to posted/removed notifications.
- Implementing a foreground service that must keep running reliably (e.g. audio playback, background
  listening) despite battery optimization and Doze.
- Handling runtime permissions for contacts, SMS, microphone, Bluetooth, notification access, or overlay
  (draw-over-other-apps).
- Working with `BroadcastReceiver`s for system events (boot completed, Bluetooth connection state, screen
  on/off).
- Adding/adjusting Room database entities or DataStore preferences for local persistence.
- Bumping Gradle version codes/names for a release, or investigating a crash/log from a device.
- Designing de-duplication logic for repeated or overlapping triggers (e.g. the same notification re-posted,
  or a call and a message arriving close together) at a generic, reusable level.

## When not to use

- Store submission checklists, screenshots, and release-readiness review -- use `android-store-readiness`
  once implementation is done, not this skill.
- Deep permission/privacy audit specifically for microphone/audio/Bluetooth behavior -- use
  `android-permissions-audio` for the audit angle; use this skill for the implementation itself.
- Hebrew RTL layout/UI review specifically -- use `android-rtl-hebrew`/`accessibility-rtl-review` for the
  review; this skill covers general implementation, not RTL-specific UI QA.
- Encoding one specific app's exact business rule (e.g. "always read caller name before message body for App
  X") directly into this shared skill -- that rule belongs in that app's own project-level
  agent/skill/config, keeping this skill reusable across apps.
- General manual/exploratory mobile QA test execution -- use `mobile-qa-testing`.

## Triggers

- Mentions of "NotificationListenerService", "foreground service", "BroadcastReceiver", "Room", "DataStore",
  "Jetpack Compose", "AAB"/"APK", "versionCode"/"versionName", or Android permission names (RECEIVE_SMS,
  RECORD_AUDIO, BLUETOOTH_CONNECT, POST_NOTIFICATIONS, SYSTEM_ALERT_WINDOW).
- A request to make a background service "survive" battery optimization, Doze, or app-standby restrictions.
- A bug where a notification/message is read aloud (or otherwise processed) twice, or where a call is
  mishandled as a message (or vice versa) at the generic dispatch level.
- A request to add a new permission flow (rationale UI, runtime request, settings-redirect fallback).
- A crash report or ANR (Application Not Responding) needing triage from Logcat/crash logs.

## Required context

- Minimum SDK / target SDK versions the app currently supports, since permission model and background-
  execution restrictions differ significantly across API levels (especially 26+ foreground service types, 33+
  `POST_NOTIFICATIONS`, 34+ foreground service type declarations).
- Which permissions are already granted/declared in the manifest and which runtime-request flow already exists,
  so a new feature reuses existing permission plumbing instead of duplicating it.
- The current notification/event dispatch architecture (how `NotificationListenerService` events currently
  flow into the rest of the app) before adding new trigger types or de-duplication logic on top of it.
- Whether the target device/OEM has known aggressive background-kill behavior (common on several Android OEM
  skins) that the app already works around, so a new service change doesn't reintroduce a known battery-
  optimization problem.
- The existing Gradle version-catalog/build-variant setup before bumping versionCode/versionName, to avoid
  breaking an existing release pipeline.

## Procedure

1. **Confirm the permission(s) needed** for the feature and check the manifest/runtime-request code that
   already exists; only add a new permission declaration and request flow if genuinely not already covered,
   and always pair a runtime request with a clear rationale shown to the user before the system dialog.
2. **Choose the right component for background work**: a `Foreground Service` with an explicit, correctly
   declared foreground service type (e.g. `mediaPlayback`, `microphone`, `connectedDevice`) for continuous
   user-visible background work; a `BroadcastReceiver` for reacting to discrete system events; avoid unbounded
   background services that the OS is likely to kill under Doze/App Standby.
3. **Implement `NotificationListenerService` carefully**: override `onNotificationPosted`/`onNotificationRemoved`,
   extract only the fields needed (package name, category, extras) without over-reading sensitive notification
   content, and route events through a single, generic dispatch point rather than branching business logic
   directly inside the listener.
4. **Design de-duplication generically**: track recently-processed notification keys (package + id + a content
   hash or timestamp window) with a bounded, expiring cache so the same underlying event isn't processed twice,
   and keep the "is this a duplicate" decision as a reusable utility rather than hardcoding one app's specific
   fields into the dedup key.
5. **Distinguish event categories generically**: use notification category/extras (e.g.
   `Notification.CATEGORY_CALL` vs `Notification.CATEGORY_MESSAGE`) and telephony state
   (`TelephonyManager`/`PhoneStateListener` or `TelecomManager` where applicable) to classify an event's
   *type* at a generic level; leave the decision of *what to do* with each type (what to say, when to suppress)
   to the app-specific layer that consumes this classification.
6. **Handle battery optimization/Doze interplay explicitly**: if the feature needs to keep running reliably,
   guide the user through requesting exemption from battery optimization
   (`ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS`) with a clear rationale, and design the feature to degrade
   gracefully (not crash, not silently stop with no user-visible indication) if the exemption is denied.
7. **Respect Do Not Disturb**: check `NotificationManager.getCurrentInterruptionFilter()`/policy access before
   triggering audible behavior, and provide a way for the feature to honor DND rather than overriding it
   unless the user has explicitly configured an override.
8. **Use Room for structured local persistence** (entities/DAOs with migrations planned from the start) and
   DataStore for simple key-value preferences; avoid mixing `SharedPreferences` and DataStore for the same
   logical settings once a migration to DataStore has started.
9. **Version deliberately**: bump `versionCode` (always increasing integer) and `versionName` (semantic,
   user-facing) together in the Gradle config for every release build, and confirm the AAB/APK build succeeds
   before considering a version bump complete.
10. **Triage crashes/logs systematically**: reproduce with Logcat attached, identify the exact exception/stack
    trace and the triggering component (which Service/Activity/Receiver), and check whether the crash correlates
    with a specific permission state, OEM, or Android version before writing a fix.

## Decision rules

- If a background feature must run continuously and be user-visible, it is a foreground service with a
  correctly declared type; if it only reacts to occasional system events, a `BroadcastReceiver` is enough and
  a persistent service is unnecessary battery/resource overhead.
- If a permission is not strictly required for the feature being built right now, do not request it "for
  future use" -- request permissions only when the feature that needs them is being implemented.
- If de-duplication logic needs an app-specific field to work, that field-specific rule belongs in the
  app-specific layer; the generic dedup utility should only need package name, notification id/key, and a
  content signature/timestamp window.
- If a feature's reliability depends on surviving Doze/App Standby, battery-optimization exemption must be
  requested with a clear rationale, and the feature must still fail gracefully (not crash) if the exemption
  is refused.
- Prefer Jetpack Compose for new UI surfaces unless the surrounding screen/module is still View-based and a
  full migration isn't in scope for the current change.

## Validation

- Test the permission flow on a device/emulator where the permission is denied, then re-tested where it is
  granted, confirming the app degrades gracefully in the denied state rather than crashing.
- Test the feature with the screen locked and after several minutes idle (to trigger Doze) to confirm the
  foreground service/listener continues behaving as designed, or fails visibly rather than silently.
- Deliberately trigger the same underlying notification event twice in quick succession and confirm the
  de-duplication logic suppresses the repeat.
- Trigger a call-category and a message-category event close together and confirm the generic classification
  correctly distinguishes them (verified at the classification layer, independent of app-specific handling).
- Toggle Do Not Disturb on and confirm the feature checks/respects the interruption filter as designed.
- Build the signed AAB/APK after any version bump and confirm the build succeeds and the version fields are
  correct in the built artifact.

## Failure modes and recovery

- **Foreground service gets killed shortly after starting**: missing or incorrect foreground service type
  declaration for the target SDK, or battery optimization wasn't exempted; declare the correct type and check
  the battery-optimization exemption flow.
- **Same notification triggers the feature twice**: no de-duplication cache, or the cache key is too narrow
  (e.g. missing a content signature so two rapid but distinct notifications get merged/ignored incorrectly, or
  too broad so genuine repeats aren't caught) -- tune the dedup key composition and expiry window.
- **Call notification is misclassified as a message (or vice versa)**: relying on package name alone instead of
  category/telephony state; add the category/telephony-state check rather than inferring type from package
  name heuristics alone.
- **Feature works on the test device but not on a specific OEM device**: OEM-specific aggressive background
  kill behavior; check for known OEM battery-management quirks and guide the user to the OEM-specific
  exemption settings in addition to the standard Android battery-optimization flow.
- **App crashes only when a permission is revoked mid-session** (user revokes via Settings while app is
  running): the code assumed a permission check at startup is still valid later; re-check permission state at
  the point of use, not only at startup.
- **Room migration crash after a schema change**: a migration path wasn't defined for the new schema version;
  add an explicit `Migration` (or, only in early development, accept destructive migration deliberately and
  document it as such).

## Evidence Requirements

- Logcat output (or crash report) demonstrating the specific failure being fixed, and a second Logcat capture
  after the fix showing the expected behavior.
- Confirmation of the permission state matrix tested (granted/denied for each permission touched) and the
  observed app behavior in each state.
- Evidence that the de-duplication fix was tested against a genuine rapid-repeat scenario, not just reasoned
  about.
- The final `versionCode`/`versionName` values and confirmation the release build (AAB/APK) completed
  successfully.

## Outputs

- The implemented Kotlin/Compose code change (Activity/Service/Receiver/Room/DataStore as applicable) with
  permission handling and de-duplication logic kept generic and app-agnostic.
- A short manual test log covering the permission-state matrix, Doze/DND behavior, and de-duplication scenario
  actually exercised.
- Updated Gradle version fields (when part of a release) and confirmation of a successful build.

## Anti-patterns

- Hardcoding one specific app's business rule (e.g. "always speak the caller's name from contact X's
  notification format") directly into the generic notification-dispatch or de-duplication logic instead of
  keeping it in that app's own configuration/business layer.
- Requesting every permission the app might ever need at first launch "to get it out of the way," instead of
  requesting each permission at the point the corresponding feature is actually used.
- Starting a foreground service without declaring (or with an incorrect) foreground service type on modern
  target SDKs, relying on it "working on my test device" without checking OS version-specific requirements.
- Building de-duplication logic keyed only on notification package name, causing legitimate distinct
  notifications from the same app to be incorrectly suppressed.
- Ignoring Do Not Disturb state entirely and triggering audible behavior regardless of the user's
  interruption-filter setting.
- Bumping `versionName` without bumping `versionCode` (or vice versa), which can break store upload or update
  detection.

## Examples

Generic, app-agnostic de-duplication key composition (Kotlin, illustrative):

```kotlin
data class NotificationSignature(
    val packageName: String,
    val notificationKey: String,
    val contentHash: Int,
)

class DedupCache(private val windowMillis: Long = 4000L) {
    private val seen = mutableMapOf<NotificationSignature, Long>()

    fun isDuplicate(signature: NotificationSignature): Boolean {
        val now = System.currentTimeMillis()
        seen.entries.removeAll { now - it.value > windowMillis }
        val duplicate = seen.containsKey(signature)
        seen[signature] = now
        return duplicate
    }
}
```

Generic call-vs-message classification at the dispatch layer (Kotlin, illustrative -- what to *do* with each
category is left to the app-specific layer):

```kotlin
enum class EventCategory { CALL, MESSAGE, OTHER }

fun classify(sbn: StatusBarNotification): EventCategory {
    val category = sbn.notification.category
    return when (category) {
        Notification.CATEGORY_CALL -> EventCategory.CALL
        Notification.CATEGORY_MESSAGE -> EventCategory.MESSAGE
        else -> EventCategory.OTHER
    }
}
```
