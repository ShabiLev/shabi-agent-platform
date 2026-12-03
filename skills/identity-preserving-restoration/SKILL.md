# identity-preserving-restoration

## Purpose
Govern the restoration of old or damaged photographs under one absolute, non-negotiable rule: a person's identity — face structure, expression, and body characteristics — must never be changed unless the user explicitly requests it. This skill exists to separate genuine restoration (recovering detail already present but obscured by damage, noise, or degradation) from generative alteration (inventing or reshaping detail that is not recoverable from the source), and to enforce a before/after review process so that a "cleaner" result is never allowed to also be a subtly different person.

## When to use
- Any request to restore, repair, clean up, enhance, or "fix" an old, damaged, faded, scratched, blurry, or low-resolution photo containing a person.
- Any request to upscale or sharpen a photo of a person.
- Any request to remove damage (tears, stains, dust, mold, water damage, compression artifacts) from a photo containing a person.
- Any colorization request for a black-and-white or faded photo of a person, since color choices for skin tone must also respect the preservation rule.

## When not to use
- The user explicitly requests an identity change, a stylized reinterpretation, a de-aged/aged version, an expression change, or a body-characteristic change — in that case the explicit request governs, and this skill's default restrictions are intentionally relaxed only for the specifically requested change, with everything else still preserved.
- Restoration of a photo with no identifiable person in it (landscapes, objects, documents) — the identity-preservation rules do not apply, though general damage-repair judgment still does.
- Pure format conversion or lossless technical processing with no visual restoration involved.

## Triggers
- "Restore this old photo", "fix this damaged photo of my grandfather", "remove the scratches", "sharpen this blurry family photo", "upscale this photo", "colorize this old photo", "clean up this photo of my mother when she was young".

## Required context
- Confirmation of what the user actually wants changed vs. preserved — if the request is ambiguous about whether an identity-affecting change is desired (e.g., "make her look younger"), ask before proceeding rather than assuming.
- The condition and cause of degradation visible in the source (physical damage: tears/scratches/mold/water stains; optical: blur/noise/low resolution; chemical/fading: color shift, contrast loss) since this determines which enhancements are legitimately recoverable versus which would require invention.
- The original crop and aspect ratio, which must be preserved unless the user explicitly asks for a crop or aspect-ratio change.
- Any explicit exceptions the user grants (e.g., "you can lighten the overall exposure" or "you can remove the scratch across her cheek") — exceptions are scoped to exactly what was requested and do not extend to unrequested identity changes.

## Procedure
1. Perform an identity-risk assessment before any editing: identify every region of the source that carries identity-defining information — eyes and inter-eye distance, nose shape, mouth/lip shape, jawline, ears, hairline and hair texture, facial hair, wrinkles and age marks, moles/scars/freckles, skin tone and texture, and body proportions/posture — and note which of these are damaged, obscured, or low-confidence in the source versus clearly visible.
2. Classify the requested and needed operations against the allowed-enhancement list: noise reduction, deblurring, sharpening, exposure/contrast/white-balance correction, glare/haze reduction, scratch/dust/mold removal, compression-artifact cleanup, local clarity adjustment, and upscaling. Anything outside this list (reshaping a face, changing an expression, altering body proportions, adding detail that cannot be inferred from the visible source) requires explicit user request before proceeding.
3. For every identity-defining region flagged as damaged or low-confidence in step 1, treat it conservatively: repair using only the information inferable from the undamaged surrounding pixels and symmetry already present in that specific photo, and never substitute a generic or "plausible" facial feature. If a region's original detail is genuinely unrecoverable, prefer a lighter-touch cleanup that leaves the ambiguity honestly present over a confident-looking fabrication.
4. Preserve original crop and aspect ratio unless the user explicitly asked for a change; if upscaling, scale uniformly rather than reflowing composition.
5. Preserve clothing, accessories (glasses, jewelry, hats), and background context as accurately as the source allows — these are part of the historical record the user is trying to preserve, not incidental details to be smoothed away.
6. Apply only the allowed enhancements identified in step 2, working from least destructive to most (basic exposure/white-balance and noise reduction first, targeted scratch/dust removal next, sharpening/clarity/upscaling last) so that each step's effect on identity-defining regions can be checked before compounding it with the next.
7. Perform a landmark-consistency review after restoration: compare the restored image against the original source, region by region, for every identity-defining feature listed in step 1 — confirm eye shape/spacing, nose, mouth, jawline, ears, hairline, facial hair, and body proportions are structurally unchanged, and confirm any wrinkles/age marks/moles/scars/freckles that were visible pre-restoration are still present post-restoration (not smoothed away as if they were noise).
8. If step 7 reveals any drift in an identity-defining feature, back off the operation that caused it (typically over-aggressive AI upscaling, denoising, or "beautification" processing) and redo with a more conservative setting, even if the result looks less impressively clean.

## Decision rules
- If an enhancement operation risks altering a face/body region and the user did not explicitly request that kind of change, do not apply it — default to the more conservative option every time identity fidelity and visual "improvement" trade off against each other.
- If detail in an identity-defining region is not recoverable from the source (fully destroyed by damage, not just degraded), do not invent plausible-looking detail; either leave the ambiguity present or explicitly flag it to the user as unrecoverable rather than filling it in confidently.
- If wrinkles, age marks, moles, scars, or freckles are visible in the source, they must remain visible after restoration — smoothing these away is an identity change (an implicit age/skin alteration), not a legitimate cleanup, even though it is a common default behavior of generic "photo enhancer" tools.
- If the user's request is ambiguous about whether an identity-affecting change is wanted, ask for clarification before proceeding rather than guessing in either direction.
- If an explicit exception is granted, scope it narrowly to exactly what was asked and continue applying full preservation rules to everything else in the image.

## Validation
- Identity-risk assessment completed and documented before editing began, listing which identity-defining regions were damaged/low-confidence versus clearly visible.
- Every applied operation maps to the allowed-enhancement list, or was explicitly requested by the user as an exception.
- Landmark-consistency review completed after restoration, comparing restored output against the original source region by region for every identity-defining feature.
- Original crop/aspect ratio preserved unless a change was explicitly requested.
- Age-marking details (wrinkles, moles, scars, freckles) present in the source are still present in the output.

## Failure modes and recovery
- Restoration output shows a subtly different-looking face (slightly different eye spacing, nose shape, or jawline) than the source: this indicates an over-aggressive generative upscaling or "face enhancement" model was used; redo using a more conservative, detail-preserving method and re-run the landmark-consistency review before delivering.
- Wrinkles or age marks were smoothed away as if they were noise/damage: this is an unrequested age/identity alteration; reprocess with less aggressive denoising/smoothing specifically in skin-texture regions, preserving marks that were present in the source.
- Source damage was so severe that an identity-defining region is genuinely unrecoverable, and it was filled in with a generic or "best guess" feature: remove the fabricated detail; either leave the region as faithfully repaired as the surrounding damage allows without inventing structure, or explicitly tell the user this specific region cannot be confidently restored and ask how they want to proceed.
- Crop or aspect ratio was changed without being asked (e.g., to "improve composition"): revert to the original framing; only change framing on explicit request.
- User later reports "this doesn't look like them": treat this as a hard stop signal — do not argue the result is objectively better; revert toward the most conservative, source-faithful version and re-run the identity-risk assessment together with the user's specific concern.

## Evidence Requirements
- A stated identity-risk assessment (which regions were damaged/uncertain vs. clear) recorded before restoration work began.
- A list of exactly which enhancement operations were applied, mapped to the allowed list or to an explicit user exception.
- A landmark-consistency comparison note after restoration confirming no drift in face/body identity-defining regions.
- Explicit confirmation of whether crop/aspect ratio was preserved or changed, and why.
- Any region flagged as unrecoverable, reported to the user rather than silently filled in.

## Outputs
- The restored image with damage repaired and only allowed enhancements applied.
- A short before/after note describing what was fixed (e.g., "removed scratch across left cheek, corrected faded color balance, reduced grain") and explicitly confirming identity-defining features were preserved.
- A flag for any region where source damage prevented confident restoration, described honestly rather than silently filled in.

## Anti-patterns
- Running a generic AI "photo enhancer" or "face restoration" model that reshapes facial features toward a more symmetrical or younger-looking average, and calling the result a faithful restoration.
- Smoothing away wrinkles, moles, or scars as part of "cleaning up" the photo without the user asking for that.
- Inventing plausible detail in a fully-destroyed region of a face (e.g., regenerating an entire missing eye) instead of flagging it as unrecoverable.
- Changing the crop, composition, or aspect ratio "to make it look better" without an explicit request.
- Treating "the result looks sharper/cleaner" as sufficient validation without a region-by-region identity comparison against the original.

## Examples
- A torn photo has a crease running across the subject's nose; correct restoration reconstructs the nose using the undamaged, symmetric information already visible on the unaffected side of that same face, not a generic "nose template," and the landmark-consistency review confirms nose shape/width matches the undamaged portions.
- A faded photo of an elderly subject is restored with denoising strong enough to erase age spots and deep wrinkles, making the subject look implausibly younger; this is caught in the landmark-consistency review and corrected by reducing denoising strength specifically in skin-texture areas.
- A user asks only to "remove the water stain in the corner and fix the faded colors" on a family photo; the restoration must leave every facial feature, expression, and body proportion untouched, only correcting the stain and color — even if the model used is technically capable of also "improving" the faces, that capability must not be applied without a separate explicit request.
