# Mobile Safety Policy

## Rules
- Changes affecting permissions, background execution, notifications, or Bluetooth must be verified on both locked-screen and backgrounded app states -- foreground/emulator-happy-path testing alone is insufficient.
- Consider battery-optimization and quiet-mode/Do Not Disturb interactions before release; document how the feature behaves under each.
- A successful build is never sufficient proof of correct mobile behavior -- it proves the app compiles, not that notifications fire, the mic activates, or Bluetooth reconnects as expected.

## Rationale
Mobile OS power management and permission models actively interfere with background behavior in ways emulators and foreground testing do not surface. Real-device, real-state testing is the only reliable check.

## Exceptions
- Pure UI-only changes with no permission, background, notification, or Bluetooth impact may skip locked-screen/backgrounded verification, but this scoping must be stated explicitly.
- If locked-screen/backgrounded testing cannot be performed in the current environment, flag it as an open risk rather than omitting the requirement.
