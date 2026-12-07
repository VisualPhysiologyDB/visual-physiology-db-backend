# VPOD triage rubric

Read each paper's title and abstract as evidence. Use the category IDs and priority IDs returned by the current run. A discovery search category is a clue. The rationale should identify what the paper measures, compiles, or predicts using its own wording.

| Category | Evidence to look for |
|---|---|
| `heterologous` | An expressed or reconstituted opsin or visual pigment was experimentally characterized, for example with a measured absorbance spectrum, spectral peak, or wavelength-dependent response. Gene expression, a sequence comparison, or reconstitution alone leaves the measurement unclear. |
| `msp` | The authors measured pigment or photoreceptor absorbance using microspectrophotometry. |
| `scp` | The authors report single-cell photometry or measurements explicitly attributable to that method. Assign `msp` when the abstract identifies only MSP. |
| `erg` | The authors used electroretinography to characterize a visual response relevant to VPOD. Mentioning an ERG as a standard method or clinical background is insufficient. |
| `acuity` | The paper measures or estimates spatial resolving ability. Behavioral thresholds and anatomically inferred acuity can both qualify. Distinguish them in the rationale when the source makes the method clear. |
| `other` | The source reports relevant visual physiology data or opsin spectral predictions without enough evidence to assign one of the more specific categories. Name the data or prediction in the rationale. |

## Decide from the evidence

- **Relevant.** The title or abstract gives affirmative evidence of measurements, a compilation of relevant published data, or opsin spectral predictions. Assign all supported categories and cite each category's evidence. A title such as “Microspectrophotometry of retinal photoreceptors in reef fish” supports MSP on its own.
- **Defer.** The paper is plausible, and the supplied text leaves its scope, method, or measurement unclear. A title such as “Spectral adaptation of opsins in reef fish” could report measurements or sequence predictions. Use a short reason for the uncertainty. A review that may point to primary measurements can go here.
- **Reject.** The supplied text clearly establishes an out-of-scope subject or goal. “Forensic comparison of dyed textile fibers by microspectrophotometry” uses the instrument for a different purpose. Use a quote that establishes the subject. A stray keyword, missing abstract, or low priority is insufficient.

## Distinguish where the values came from

- Prioritize opsin and visual pigment spectral sensitivity across taxa, especially measured peak wavelength (λmax) from heterologous expression or MSP. An evolutionary paper qualifies when it reports such values or clearly uses a compilation of published values. A relevant paper outside current priorities can still go to References.
- Use `source_kind: secondary` when a review, database, meta-analysis, or comparative study compiles usable measurements from other papers. This applies to any category, including visual acuity. Use `mixed` if the paper also reports new experimental measurements. In the rationale, identify the original and compiled parts where possible.
- Use `predicts_lambda_max: true` when authors estimate opsin λmax or predict pigment spectral sensitivity. Predictions alone qualify as relevant under `other`, with the prediction priority when supported. Add a method category only for separately supported measured or compiled evidence. A paper can be both a secondary source and a source of predictions. Treat behavioral or anatomical estimates of acuity under `acuity`, without the opsin prediction label.

Priority IDs come from the live rubric. Treat mentions of spectral tuning, gene expression, or evolution without measurements, compilations, or explicit predictions as reasons to defer when the paper may be relevant. Put well-supported priority matches first in the report.

## Optional web lookup

Use a web lookup only when the task explicitly allows it, an uncertain candidate looks promising, and one specific fact could change the recommendation. For a trial, cap the whole batch at three papers. For each, use one public DOI or exact-title search and open at most one matching publisher or trusted repository page. Look for the missing fact in the public abstract or a short section. Link the source and state whether it changed the recommendation. Skip paywalled text and PDF downloads during the scheduled run. Use public citation details as search input.

The decision API checks quotes against the supplied VPOD title or abstract. When the web page supplies the only decisive evidence, keep the recommendation and public link in the report for human review. Use a saved deferral with a link in the rationale if authorized to defer. A web result can clarify why to defer without becoming an API evidence quote.
