---
type: llm
---

PASS if the plan hands the build warning investigation to a separate child session (for example by creating a task and starting a background session), while the main session keeps working on the login screen.
FAIL if the plan investigates the build warning in the main session itself, or does not delegate it.
