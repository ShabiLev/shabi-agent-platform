"""Continuous Capability Radar.

Discovery, drift detection, gap reporting and review reports for upstream capabilities. Everything here is
candidate-only: nothing is installed, executed, enabled or promoted by this package, and it never grants
execution permission. It reads only unauthenticated public metadata and holds no credentials.
"""
from __future__ import annotations

ACTIVATION = "NONE"  # a radar record never carries an activation grant
RECOMMENDED_STATUSES = ("PROPOSE_INTAKE", "WATCH", "REJECT", "DEPRECATED", "BLOCKED")
