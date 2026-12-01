# CarePath evaluation dataset v1

`cases.json` is immutable once released. Create `v2/` for label or schema changes so historical
scores remain reproducible. The report records the dataset SHA-256 in addition to this version.

All patients and policies are synthetic. Expected tools, exact argument subsets, required source
document IDs, and forbidden claims are human-authored labels. Deterministic checks own every
metric that can be expressed reliably in code.

The optional local-Gemma judge is limited to broader source-faithfulness and unsupported-claim
review. Its decisions are advisory. A stable sample is emitted into `manual_review_queue`; a
reviewer must fill `human_agrees`, `human_notes`, and `review_status` rather than treating the
judge as ground truth.

`manual_review_sample.json` records one real local `gemma4:31b` judge decision and the subsequent
manual evidence check. It is a governance example, not an additional benchmark label.
