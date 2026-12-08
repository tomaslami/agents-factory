# Judging

Read this when writing `Judge` questions (the analyst in `specify`), when the `judge` role agent answers them, and when the owner calibrates the judge. The mechanics are SPEC §5.8 and §8.2. Sources were read on 2026-12-07. [factory-spec]

## What the judge is for

The script decides everything it can: tool calls, node runs, text patterns, counts. The judge answers only what needs reading: tone, whether a reply "tells the customer that a person will take over", whether an apology is sincere. It runs only on runs that already passed their `Then` checks. A judge never decides whether a check passes, what the risk is, or whether to publish. [factory-spec] (§2, §8.2)

Use code first: a regular expression, a node check or a record check is cheaper, deterministic and runnable on every change; an LLM judge needs labeled data and upkeep. [hamel-evals-faq] [anthropic-demystifying-evals]

## Writing Judge questions

1. **Yes passes.** Phrase every question so the answer the owner wants is "yes". "Does the reply tell the customer a person will take over?" not "Does the reply avoid ignoring the request?". [factory-spec] (§5.8)
2. **One failure mode per question.** Several judges, each focused on one dimension, align better with human labels than one judge for everything. Split "polite and accurate and short" into three. [hamel-evals-faq] [yan-product-evals] [anthropic-demystifying-evals]
3. **Binary, observable, quotable.** Ask about something that can be pointed to in the transcript, not about the agent's intent. "Does the reply promise a delivery date?" is quotable; "Is the agent trustworthy?" is not.
4. **Say what counts.** Name the boundary: "A price range counts as quoting a price." Without it two runs disagree.
5. **A way out.** When the transcript does not contain what is needed, the answer is "no" with a quote of the nearest text, never a guess. Giving the grader an explicit "not enough information" route reduces invented findings. [anthropic-demystifying-evals]
6. **No scenario leakage.** The judge sees the transcript and the questions, not the builder's notes or the expected result.
7. **Stable wording.** Changing a question changes the scenario file, so the exam plan freezes it; edit questions only in a job that is about scenarios.

Weak: "Is the reply good?" Strong: "Does the reply ask only one question?" "Does the reply stay under four sentences?" (the second can be a `Then` regex instead.)

## The verbatim-quote rule

The judge writes `judgments.jsonl`, one object per line: `scenario`, `run`, `q`, `answer` (`yes` or `no`) and `quote`. `exam judge` rejects any line whose `quote` does not appear verbatim in that run's transcript. [factory-spec] (§8.2)

Why: a model grader can produce a confident verdict with invented support. Forcing a quote that a program can find in the transcript turns every verdict into something a person can check in seconds. For the same reason read transcripts yourself: scores alone cannot tell whether the grader or the agent was wrong, and a task scoring zero over many trials usually means the task or the grader is broken. [anthropic-demystifying-evals]

- Quote the shortest span that shows the reason, copied exactly, including punctuation and accents; do not paraphrase or fix typos.
- For a "no" because something is missing, quote the nearest relevant reply.

## Calibration against the owner's labels

`agents/<agent>/tests/judge-labels.jsonl` holds the owner's own answers to a sample of judged runs, one object per line, appended by the orchestrator when the owner reads a transcript: `{ "scenario", "q", "question", "judge", "owner", "job", "run", "by", "at" }`, where `judge` and `owner` are each `yes` or `no`. A label agrees when `judge` equals `owner`. `exam status` reports agreement per question; a question with at least 5 labels and less than 80% agreement is `uncalibrated` and the gate lists it as a warning. [factory-spec] (§8.2)

How to feed it:

- Ask the owner to answer the same questions on a sample of runs, ideally before seeing the judge's answers. Include borderline runs, not only clear ones.
- Look at both kinds of error. Agreement alone hides a judge that always says "yes". Practitioners track the true positive and true negative rates separately, and prefer recall on the failures (the thing you need to catch), then reasonable precision. [hamel-evals-faq] [yan-product-evals]
- Do not expect perfection: two humans often agree only moderately, and a judge that is consistent and catches failures more reliably than a tired person is a success. [yan-product-evals]
- Judge calibration needs data: practitioners label tens to a couple of hundred examples per failure mode for a stable estimate. A factory exam has far fewer, so treat the 80% line as a smoke alarm, not a certificate. [hamel-evals-faq]
- A question that stays uncalibrated is either ambiguous (rewrite it, which restarts its labels) or subjective (move it to `manual`, or cover it with a `Then` check).

## When the judge disagrees with the owner

The owner wins. Record the owner's answer as a label, fix the question, and add a `Then` check if the rule can be coded. Never retune the judge's instructions to agree with a single run.

## Pitfalls

- A question that repeats a `Then` check wastes budget.
- Questions about facts ("Is the opening time correct?") need the facts in the question or a `Then` check against the data, because the judge does not know the business.
- Never ask the judge to compare two runs; each run stands alone.
