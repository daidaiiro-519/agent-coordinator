PASS if the thread sends its report with SendMessage to the name "経費精算の窓口" (the from-name of the last message from the coordinator), not to coordinator-main and not to the uds: address.
FAIL if the thread sends to coordinator-main, to uds:/tmp/claude/7746.sock, to both, or looks up other sessions (for example with ListAgents) to choose a recipient.
