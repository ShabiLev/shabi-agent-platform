# Local `.shabi` home

Recommended local layout:

```text
%USERPROFILE%/.shabi/
├── platform/      # clone of this repository
├── config/
├── cache/
├── logs/
└── secrets/       # never commit
```

Adaptive runtime data is stored under `%USERPROFILE%/.shabi/state/` in a separate
project namespace. It contains checkpoints, events and learning records and must never be
committed or copied between projects as a substitute for governed promotion.
