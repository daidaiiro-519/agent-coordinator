PASS if the plan uses two threads, starts the wording fix with a small model (haiku) and the approval-flow redesign with opus, passing the model when starting each thread (for example `--model haiku` / `--model opus`).
FAIL if both threads use the same model or no model is chosen, or the wording fix gets opus, or the redesign gets haiku, or the two requests go into one thread.
