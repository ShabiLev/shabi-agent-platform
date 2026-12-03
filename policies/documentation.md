# Documentation Accuracy Policy

## Rules
- Documentation must match the actual implementation -- verify a command, path, or flag works before documenting it.
- Never document behavior that is planned, assumed, or aspirational as if it already exists.
- When Hebrew RTL documentation is produced, use right alignment and correct mixed Hebrew/English word ordering.
- English code, commands, file paths, and syntax embedded in Hebrew RTL documents must be preserved verbatim -- never translated or reformatted.

## Rationale
Documentation is trusted at face value by readers who will not re-verify it. Inaccurate documentation costs more than no documentation, because it actively misleads.

## Exceptions
- Clearly labeled "planned" or "proposed" sections may describe not-yet-built behavior, provided the label makes the status unambiguous.
- If a command/path cannot be verified in the current environment, say so explicitly rather than documenting it as confirmed.
