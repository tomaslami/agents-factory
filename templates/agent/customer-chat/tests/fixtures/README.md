# Fixtures

Files that scenarios refer to, always by a path starting with `fixtures/`.

- `- input: fixtures/<file>.json` (behavior and manual scenarios): the payload given to the test door for a non-chat input, such as a form submission or a webhook body.
- `- pin: fixtures/<file>.json` (plumbing scenarios): the complete pin data, keyed by node name, for one `test_workflow` run.

Rules:

- Invented values only. No real names, phone numbers, e-mail addresses or message ids from customers.
- No secrets and no credentials.
- One purpose per file, named after the scenario it serves, for example `duplicate-delivery.json`.
- Fixtures are frozen with the scenarios when an exam plan is made: change them in a job that is allowed to change scenarios.

Base scenarios of this archetype expect these fixtures to be written by the analyst from the agent's real trigger payload: `duplicate-delivery.json`, `unsigned-webhook.json`, and, if the follow-up scenario is run, `outside-window-followup.json`.
