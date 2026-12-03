# Reporting a defect

1. Check `KNOWN_LIMITATIONS.md` first; known items still help if you add a new reproduction.
2. Reproduce it on the synthetic sample project or another throwaway folder. Never attach a real project, real logs or credentials.
3. Report it with the bug template (`.github/ISSUE_TEMPLATE/bug_report.md`) in `https://github.com/ShabiLev/shabi-agent-platform`, or send it to the facilitator if the beta export has no issue tracker. Include:
   - what you ran (exact commands), expected, actual;
   - platform version (`python -m pip show shabi-agent-platform`), Python version, OS;
   - the relevant output, after removing secrets, tokens, usernames and personal paths (replace with `<USER>`, `<PATH>`).
4. Label the impact honestly: `blocker` (cannot finish the first task), `wrong-result` (a label or status says something untrue, for example a task shown as verified that was not), `confusing` (works but unclear), `docs`, `idea`. A wrong-result report is the most valuable kind; do not soften it.
5. Security problems (for example a command that wrote outside your project, leaked a secret into output, or ran something you did not allow): do NOT post details publicly. Follow `SECURITY.md`: use the repository's private advisory feature if enabled, otherwise the private channel named in the repository profile. Include version and steps only.

What happens next (proposed, subject to the owner committing to it; see `the maintainer's triage notes`): acknowledgement within 3 working days, a label within 7 days, no promised fix date.
