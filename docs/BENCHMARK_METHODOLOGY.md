# Benchmark Methodology

## Purpose and scope

The Business Reports benchmark is for comparing the manual and AI-assisted workflows using only the five bundled fictional purchase orders. It is not a production accuracy test, a customer-data processing workflow, or proof of company-wide time savings. Benchmark records are stored in the separate `benchmark_runs` SQLite table and are excluded from operational document counts and history.

The AI benchmark validates both the selected sample filename and its SHA-256 digest against the bundled PDF. The configured local Ollama model is used; there is no cloud service or model fallback. A failed or interrupted extraction is not counted as a completed result.

## Manual baseline — instructions for the tester

1. In **Business Reports → Manual baseline**, choose a fictional sample and download its PDF and blank Excel template.
2. Select **Start manual timer** before beginning the task.
3. Enter the purchase-order details and line items in Excel without AI. Verify the values against the PDF and save the workbook.
4. Return to DocuFlow, confirm that the task was completed without AI, and stop the timer.

The app timer records elapsed wall-clock time, including time away, the template/PDF download, data entry, checking, and saving. It is not active-work time. Use the external-duration form only for an actually completed task measured elsewhere; declare `active_work` or `elapsed_wall_clock`. Externally entered values are labeled `user_reported`. Do not enter a guessed or target duration.

The blank template follows the same four-sheet enterprise layout as the approved workbook and contains no extracted or expected data. Its product section includes rows for the selected fictional sample's product lines.

## AI-assisted measurement

1. In **AI-assisted workflow**, select a sample and optionally choose a completed manual run for that same PDF.
2. Upload the exact bundled PDF. A filename and content-hash check rejects modified or unrelated documents.
3. Start local extraction, compare every suggestion with the PDF, make and save any needed corrections, and resolve validation issues.
4. Confirm the review, enter a reviewer name, approve the result, and generate the benchmark workbook.

The AI end-to-end timer starts when the verified PDF is accepted for a new run and ends after approval and workbook generation. It is elapsed wall-clock time and includes employee pauses. PDF reading, local model request, elapsed review, approval action, and workbook-generation durations are retained separately where measured. The local AI duration covers the extraction request and response validation; it excludes the Ollama connection/model-availability check and is not employee handling time.

The review duration is the remaining elapsed interval after measured PDF, AI, approval-action, and workbook-generation time are subtracted. It can include time spent selecting/starting processing and all pauses. It must not be interpreted as active work. A separate active correction duration is not currently measured. The recorded approval-action duration measures the application action, not the time spent deciding whether to approve.

## Pairing and time-saved calculation

- A new AI-assisted run can be left unpaired; the workflow warns that it will not contribute to time-saved reporting until paired.
- Existing runs can be paired from **Business Reports → Pair existing benchmark runs**. Both must be completed, use the exact same supported sample, have a valid duration, and use `elapsed_wall_clock` timing. The AI record must contain the expected field count for that sample. Active-work timings cannot be paired with elapsed timings.
- If both records store an output-requirements version, the versions must match. Older records without that metadata require an explicit employee confirmation that the fields and task scope were equivalent. Every pairing requires explicit confirmation, is written to the local pairing audit table, and cannot reuse either run.
- Pairing changes only the runs' pair association; it does not rewrite their original timestamps or durations. The audit records run IDs, sources, time basis, original durations, confirmation, and confirmation time. A stale association to an incomplete or failed attempt does not prevent selecting an otherwise eligible completed run.
- Only a completed manual run and completed AI-assisted run for the same sample and pair ID contribute to paired reporting.
- A failed, incomplete, unpaired, or different-sample run does not contribute to time-saved results.
- `time saved (seconds) = manual duration (seconds) - AI end-to-end duration (seconds)`.
- `time saved (%) = time saved (seconds) / manual duration (seconds) × 100`.
- Negative values are valid and mean the measured AI-assisted workflow took longer.
- App-timed and user-reported elapsed values retain their source and time basis in the audit. Do not pair active-work measures with elapsed wall-clock measures.

The Overview and Business Reports recalculate average seconds saved and percentage reduction from completed pairs only. Pairing a valid existing pair also refreshes the comparison chart, business-impact scenario, and downloadable report. With no completed pairs, savings remain **Not measured**.

## Field-accuracy calculation

Expected values come from the coding-agent-authored `sample_data/expected_extractions.json`; they are not customer-provided or independently certified ground truth.

- Raw AI accuracy is measured immediately after extraction, before review.
- Final accuracy is measured after the reviewed result is approved.
- Each expected scalar field and each ordered line-item field is evaluated.
- The displayed denominator is correct + incorrect + missing expected fields. A field expected to be null counts correct only if the result is also absent. Unexpected output fields count incorrect.
- Text comparison collapses whitespace and applies Unicode NFC normalization while otherwise preserving case and product-line order.
- Numeric values compare as finite decimals. Known currency symbols/codes normalize to their currency code. Unambiguous dates normalize; ambiguous numeric dates are not guessed.

Raw AI and final approved accuracy are shown separately and identify their populations:

- Raw accuracy includes every saved extraction output from completed or `review_required` AI runs. Each repeat is a separate attempt; failed attempts with no saved extraction are excluded.
- Final approved accuracy includes only completed AI runs with a saved final result. Failed and review-required runs do not contribute.
- The report shows raw attempt count, distinct-sample count, repeats, failed attempts, incomplete attempts, and approved-run count alongside the field denominators.

A high score on five synthetic examples is not a real-world accuracy percentage or an acceptance guarantee.

## Business-impact scenario

The Reports page accepts editable scenario inputs for orders per day, working days per month, and employee hourly cost in INR. Inputs default to zero and are not captured as measured company facts.

The displayed scenario is calculated as:

- `monthly hours = average paired seconds saved × orders per day × working days per month / 3600`
- `annual hours = monthly hours × 12`
- `monthly staff-time value = monthly hours × employee hourly cost`

Negative paired savings produce negative scenario values. The output is a user-entered projection, not a financial forecast, cash saving, or measured return on investment.

## Export contents and privacy

The benchmark report workbook contains **Benchmark Runs**, **Paired Results**, and **Methodology**, plus **Pairing Audit** when confirmed pairings exist. It records source, time basis, timestamps, model, optional hardware description, durations, field counts, comparisons, and pairing confirmations; it does not export source PDF contents.

The per-run benchmark workbook is produced only after approval and successful blocking validation checks. It contains **PO Summary**, **Purchase Order Data**, **Product Analysis**, and **Validation and Audit**. The app does not retain the benchmark upload. Benchmark run data remains in the local SQLite database, which is not encrypted by the app. Keep confidential files out of synchronized folders unless that storage is approved.

## Evidence status

Automated benchmark tests use mocked AI output and temporary databases. They verify workflow and calculation behavior, not model accuracy or employee task duration. Existing manually and locally measured runs are not paired automatically when their pair IDs differ; pairing them requires the checks and explicit confirmation above. Live local Ollama extraction measurements recorded in the historical AI log are separate functional checks and not paired manual-versus-AI benchmarks.
