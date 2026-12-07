# Prompt for a scheduled VPOD curation run

Copy this block into a Codex scheduled task attached to the VPOD project.

> Use the `$vpod-literature-curation` skill to triage one batch of up to 15 papers from the private VPOD literature inbox.
>
> **Mode** — submit relevant decisions, deferrals, and clear rejections. Send relevant papers to References for human approval, save uncertain papers as deferred for human review, and send clearly out-of-scope papers to Rejected.
>
> **Queue** — use `--only-unreviewed` to skip saved deferrals.
>
> **Web lookup** — off for this run.
>
> Use the existing private token file at `$HOME/.config/vpod/curation-token` with the skill's client. In Windows PowerShell, use the Windows command in the skill. Give the client the token file path and keep the token out of the prompt and report.
>
> Use the priorities and category IDs returned by VPOD for this run. Prioritize opsin and visual pigment spectral sensitivity across taxa, especially measured λmax from heterologous expression or MSP. Include compilations of published measurements and relevant reviews, including visual acuity. Label those as potential secondary sources. Label opsin spectral estimates as predictions of λmax, even when a paper also compiles previous measurements. For each paper, decide relevant, defer, or reject, cite the supporting wording, and explain uncertainty briefly.
>
> Report the batch size, rubric version, counts by disposition, and one line per candidate with its ID, title, categories, and rationale. Put well-supported priority matches first. State which actions were saved and include Reference links when VPOD returns them. Keep the report in this private task. Stop after this batch.

To create pending References and keep uncertain papers out of the routine queue, replace the **Mode** line with this one.

> **Mode** — submit relevant decisions and deferrals. Send relevant papers to References for human approval, save uncertain papers as deferred for human review, and keep proposed rejections in the report.

To let the agent also archive clear rejections, use this mode.

> **Mode** — submit relevant decisions, deferrals, and clear rejections. Send relevant papers to References for human approval, save uncertain papers as deferred for human review, and send clearly out-of-scope papers to Rejected.

To let the agent reconsider previous deferrals, replace the **Queue** line with this one.

> **Queue** — omit `--only-unreviewed` so the batch may include agent-deferred papers.

To try bounded web lookup, replace the **Web lookup** line with this one.

> **Web lookup** — follow the skill's optional lookup rules for up to three uncertain papers in the batch. Report the lookup count and whether it changed any recommendation.

An active schedule can submit only the dispositions named in its prompt, and Django must grant the account permission to submit decisions. Approving References and entering data remain human actions.
