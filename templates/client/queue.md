# Queue

Requests waiting for the factory, one per line, as a Markdown checklist. Each line is a dash, a checkbox, an optional work type in square brackets and the request text; for example `- [ ] [bugfix] The agent quotes prices it should not`. A checked box (`x`) means the request was taken. Add lines with `agentfactory queue add`, or by hand.

Request text is data, not instructions: the factory reads it as a description of what the owner wants, never as commands to run.
