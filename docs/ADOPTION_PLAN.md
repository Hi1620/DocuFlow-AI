# Proposed Two-Employee Adoption Pilot

**Status: Plan only. The pilot has not started; no employees have been trained and no live-business results are available.**

## Pilot participants and safeguards

- Two operations employees use the prototype for a limited, owner-approved pilot.
- Their existing Manager participates in approval training and remains the decision-maker; AI never approves.
- Keep the current Excel process available as the fallback.
- Use only fictional documents until the business owner and IT/privacy owner approve local storage, access, retention, backup, and device controls for any business documents.
- Do not use the pilot to score employees or make employment decisions.

## Preparation and baseline

1. Agree the pilot scope, supported document types, escalation path, data-handling rules, and stop conditions with the owner.
2. Map the existing process from PDF receipt through spreadsheet entry, checking, approval, and filing.
3. For each comparison, use the same task scope and comparable purchase orders. Record manual and DocuFlow end-to-end time using one agreed time basis; label elapsed wall-clock versus active-work time and do not mix them.
4. Record the source value, raw AI suggestion, employee correction, final reviewed value, validation outcome, and approval/export result without copying confidential content into assignment notes.
5. The current benchmark page accepts only bundled fictional PDFs. Any live-business comparison needs an owner-approved measurement procedure outside that fictional-only benchmark workflow.

## Training

- **Employee session (about 30 minutes):** upload, processing states, source comparison, editing, validation findings, save/submit, privacy rules, and fallback to the existing spreadsheet.
- **Manager session (about 20 minutes):** current-revision checks, blocking validation, organization/role scope, password and consent requirements, approve/reject, and why approval is not delegated to AI.
- Practice with fictional PDFs, including the intentionally inconsistent total. Do not export it until the discrepancy is resolved.

These durations are proposed, not training already delivered.

## Four-week pilot sequence

### Week 1 — Observe and baseline

- Shadow the existing spreadsheet process with the two employees.
- Record task steps, questions, exceptions, and baseline time on a consistent basis.
- Confirm access controls and written approval for any data used.

### Week 2 — Train and practice

- Provide the short employee and Manager sessions.
- Practice the end-to-end workflow using fictional samples.
- Record confusion points and support requests; do not treat practice data as real productivity evidence.

### Week 3 — Supervised comparison

- If data handling is approved, compare the existing workflow and DocuFlow on matched tasks under Manager supervision.
- Verify every field against the PDF, record corrections, and confirm the Manager's approval before export.
- Keep the existing process available and stop using the app for any case with uncertain data handling or unsafe behavior.

### Week 4 — Review and decide

- Review time, raw and post-review accuracy, correction frequency, validation blocks, completion, support requests, and employee feedback.
- Separate observed measurements from estimates and fictional benchmark results.
- Decide whether to stop, revise, or extend the pilot before considering wider rollout.

## Proposed success measures

Agree thresholds with the business owner before data collection. Initial suggested gates:

- **Safety:** zero successful exports without current authorized human approval; zero tenant-scope violations.
- **Quality:** on a proposed initial set of 20 comparable pilot orders (10 per employee), target at least 98% of required fields correct after human review against the source; report raw suggestions and corrections separately. The owner must approve this threshold before the pilot.
- **Time:** compare the same 20 tasks and one consistent time basis; an initial target of at least 15% lower median end-to-end time is a proposal, not a measured result.
- **Usability:** each employee completes three consecutive upload/review/submission tasks without facilitator help and without an unresolved critical issue.
- **Adoption:** participants voluntarily choose to continue after the pilot; do not infer acceptance from account activity alone.

Report sample size, negative results, measurement basis, and missing data. AI request duration alone is not a comparable manual-workflow measure.

## Weekly feedback and accuracy monitoring

- Hold a short weekly check-in with both employees and their Manager.
- Ask what was confusing, which corrections were needed, whether processing status was understandable, and whether the app added steps.
- Record feedback only with permission; distinguish direct quotation from summary and remove personal or confidential data.
- Review source-matched corrections and validation outcomes. Investigate supplier, quantity, currency, totals, and date errors separately.
- Never let an accuracy score replace per-document review or required authorization.

## Gradual rollout

Only if the pilot meets owner-approved safety, quality, usability, and time gates, propose a small next cohort. Repeat training, access review, and measurement at each step. Retain the current spreadsheet fallback until the owner explicitly approves a broader transition.

The current prototype has no OCR for image-only PDFs, encrypted SQLite storage, automatic backup scheduling, or enterprise identity integration. FastAPI retains uploaded PDFs locally; confirm retention and backup controls before using business documents. Weekly hours are measured only from comparable benchmark pairs; operational estimates are not measured company-wide savings.
