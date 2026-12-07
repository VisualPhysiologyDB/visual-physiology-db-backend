# Curation submission and reporting

Write one decision object per candidate. Copy the candidate's `version` from the fetched batch. Choose distinct category IDs for `relevant` and use an empty list for the other dispositions. Include a concise rationale and up to five exact excerpts from the supplied title or abstract. Use an excerpt at least four characters long and at most 500. Relevant and reject each require at least one excerpt. Use `priorities` only for relevant decisions with supported matches. Supply `model` only if the runtime gives you its identifier.

For relevant decisions, set `source_kind` to `primary`, `secondary`, or `mixed` when supported. Use `predicts_lambda_max: true` independently for opsin spectral predictions. VPOD adds the corresponding labels to the saved notes. A prediction-only paper can omit `source_kind`. An authorized `defer` saves the uncertainty reason without creating a Reference.

```json
{
  "version": "<version from this candidate>",
  "decision": "relevant",
  "categories": ["msp"],
  "source_kind": "primary",
  "rationale": "The authors report photoreceptor absorbance measured by MSP.",
  "evidence": [
    {"field": "abstract", "quote": "measured photoreceptor absorbance by microspectrophotometry"}
  ],
  "priorities": []
}
```

For an authorized decision, save the object to a temporary UTF-8 JSON file. Use the same executable and credential source as the queue call. Replace the entire `queue` subcommand and its options with `decide CANDIDATE_ID --input PATH_TO_JSON`. Remove the temporary file when the decision is resolved or the run ends.

- Treat a successful response as the source for the actual state. Show the returned `reference_path` on the configured VPOD site and report the returned `reference_status`. A handoff can link an existing Reference.
- If a transport error makes the result unknown, retry once with the identical candidate ID and payload. A repeated failure leaves the outcome unconfirmed.
- If the API returns `409`, report the candidate as skipped and leave it for a later run. Report validation errors for the affected candidate and continue. Stop on `401` or `403` and report the access issue. If the queue call fails, end the run before classifying.

Report the run mode, rubric version, batch size, and counts for proposed relevant, defer, and reject decisions. List the candidate ID, title, proposed categories, applicable priorities, source and prediction labels, and short rationale. Mark which actions succeeded, stayed in preview, or failed. Include Reference links and statuses for confirmed handoffs. If web lookups ran, report how many changed a recommendation. For an empty queue, report that there were no eligible papers.
