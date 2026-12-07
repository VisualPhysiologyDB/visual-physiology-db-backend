# Scheduled VPOD literature curation

Install the [VPOD literature curation skill](../.agents/skills/vpod-literature-curation/SKILL.md) in the scheduled environment. The skill reads a private batch from VPOD over HTTPS. The queue includes current priorities, category IDs, and counts of approved References with linked measurements. Edit [literature-curation.json](../config/literature-curation.json) to update priorities and increment the rubric version when the rubric changes.

## Prepare VPOD access

1. Deploy the code and apply the committed Django migration with `python manage.py migrate`.
2. Use a dedicated, active Django account. Grant **Can view literature inbox item** for a read-only pilot, then add **Can triage literature through the agent API** when the account should submit decisions. Both permissions work on an account without admin access. The API uses a dedicated bearer credential.
3. Generate a high-entropy random token in your secret manager. Set `VPOD_CURATION_USERNAME` and `VPOD_CURATION_TOKEN_SHA256` (the lowercase SHA-256 hex digest of the raw token) on the VPOD server, then reload the web workers. Set the raw `VPOD_CURATION_TOKEN` on the scheduled client only.

The client defaults to `https://visphys.eemb.ucsb.edu`. Set `VPOD_CURATION_URL` to an HTTPS staging origin when testing. The API is disabled until the account and token digest are configured.

## Schedule a pilot

Create a Codex desktop scheduled task in a checkout that contains the skill and client. Give its runtime HTTPS access to VPOD and access to the configured private token file or `VPOD_CURATION_TOKEN` environment variable. Copy the [scheduled task prompt](../.agents/skills/vpod-literature-curation/references/scheduled-prompt.md). It starts in preview mode and includes the line to use when the task is authorized to hand off relevant papers.

After reviewing preview quality, explicitly authorize the task to submit the chosen decisions. Saving a deferral records the uncertainty for curators. Routine runs use `queue --only-unreviewed` to skip these saved deferrals. Omit the flag when revisiting agent-deferred papers. Preview recommendations remain eligible for future runs because preview leaves the inbox unchanged. A submitted reject moves the candidate to **Rejected** and suppresses exact repeat submissions until a curator reopens it.

A web-only ChatGPT scheduled task needs a connected tool that can call the two private API endpoints with the dedicated credential. The local client provides the Codex path. A web connection should expose the queue and decision operations and store credentials in the connection, with separate preview and write authorizations.

## API contract

- `GET /api/curation/queue/?limit=15&only_unreviewed=true` returns the rubric, approved coverage counts, and up to 30 eligible candidates. Leave out `only_unreviewed` to include agent deferrals that still await human review. These entries include the previous agent rationale. Each candidate version covers the text, review state, and rubric.
- `POST /api/curation/candidates/{id}/decision/` accepts a disposition, category IDs, rationale, title or abstract excerpts, and the candidate version. Relevant decisions can include a `source_kind` of `primary`, `secondary`, or `mixed`, and independently set `predicts_lambda_max` to true. VPOD writes those labels into the review notes. A reevaluation preserves the previous decision in the history. An identical retry is safe, and a stale decision returns `409`.

Example decision using an excerpt from the supplied abstract.

```json
{
  "version": "<version returned in the queue>",
  "decision": "relevant",
  "categories": ["heterologous"],
  "rationale": "The abstract reports a spectrum measured after heterologous expression.",
  "evidence": [{"field": "abstract", "quote": "We measured the absorbance spectrum after heterologous expression"}],
  "priorities": []
}
```

Open **Literature inbox → Sent to References** to see handoffs. A new Reference is pending and the agent's categories stay advisory. Curators can override the categories in the inbox detail, and approve or reject from **References**. VPOD permits linked data entry once the human approves the Reference. The **Rejected** tab retains inbox and linked Reference rejections for later review. Existing curator decisions and the original agent recommendation remain in the review history.
