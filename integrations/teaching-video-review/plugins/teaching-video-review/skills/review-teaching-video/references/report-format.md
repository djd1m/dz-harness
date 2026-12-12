# Portable teaching-video review report, version 1

`assets/review.json` is a synthetic, structurally valid example. Its zero content hashes,
example identities and text are placeholders, not actual review evidence. Copy it,
replace every placeholder, remove `example_only`, and obtain a real independent QA
review before setting QA to PASS. A schema PASS on the example is expected; file
verification on nonexistent example media must fail.

## Required structure

All times are finite JSON numbers in seconds relative to the **declared source**.
Intervals are half-open `[start,end)`, with `0 <= start < end <= duration_seconds`.
A cropped source starts at zero; record optional `origin` metadata (parent hash,
offset and crop procedure) in its source object so the provenance is hashed too.
For a single still image, use the actual small supporting time interval, never a
zero-length interval. Do not imply that one sampled still proves an entire scene.

- `schema_version`: integer `1`.
- `sources`: nonempty array of `{id,path,sha256,duration_seconds,metadata_sha256}`.
  IDs are unique nonempty strings. `sha256` identifies the original media bytes.
  Paths are relative to the evidence bundle root. Extra provenance fields are allowed.
- `scope`: nonempty array of `{source_id,start,end}`. Disjoint scopes are allowed;
  overlapping scopes are rejected. This is the explicitly requested review boundary.
- `evidence`: array of `{id,source_id,source_metadata_sha256,start,end,kind,status,path,sha256}`.
  Kinds: `frame`, `video`, `audio`, `transcript`, `document`. Statuses: `prepared`,
  `viewed`, `unavailable`. `viewed` requires a nonempty `reviewer` identity and actual
  consumption by that reviewer. Preparing, extracting or hashing a file does not
  constitute viewing. Every evidence interval must be contained in one requested scope.
- `coverage`: array of `{source_id,start,end,status,evidence_ids}`. The intervals
  must partition every requested scope exactly: no gaps or overlaps, including
  unreviewed content. Statuses: `reviewed`, `non_demo`, `unreviewed`, `unavailable`.
  `reviewed` and `non_demo` require at least one referenced viewed evidence item.
  Evidence must belong to the same source and be contained in that coverage interval.
  Use `non_demo` only after review establishes an interval has no demonstration.
  This ledger records the reviewer’s declared coverage; it cannot prove continuous viewing.
- `cards`: array of `{id,source_id,start,end,claims:[...]}`. IDs are unique. Card
  intervals must be inside scope. Cards can overlap and need not partition scope.
  Each claim requires `text`, `basis`, `outcome`, `evidence_ids`. Referenced evidence
  must belong to the card source and lie within the card interval.
- `depth`: `{requested,achieved,complete,unreviewed,blocking_gaps}`. Depth values:
  `overview`, `sequential`, `complete_instructional_transfer`. `complete` is a boolean;
  the last two fields are arrays describing remaining work. Completion at any depth
  is rejected if either array is nonempty or coverage includes unreviewed/unavailable
  intervals. Completion also requires achieved depth to meet or exceed requested depth. Structural eligibility is not proof of instructional completeness.
- `review`: `{reviewer}` identifies the primary reviewer.
- `qa`: `{reviewer,status,reviewed_card_ids,payload_sha256,full_accuracy_verified}`.
  Reviewer may be `null` for `PENDING` or `FAIL`; do not invent an independent
  reviewer when none is available. For `PASS`, reviewer identity must be nonempty and
  differ from the primary reviewer. Status is `PENDING`, `FAIL` or `PASS`; `full_accuracy_verified` must always be `false`. PASS requires
  exactly all card IDs in `reviewed_card_ids`, without duplicates. Independence is
  recorded, not authenticated: use an actual separate reviewer, not a renamed identity.

## Claims and epistemic boundaries

`basis` is `visible`, `source_statement` or `inference`. `outcome` is `observed`,
`claimed`, `not_shown` or `unclear`. An `observed` claim requires `visible` basis and
at least one `viewed` `frame`/`video` evidence reference. A transcript, audio record
or prepared-only frame cannot satisfy this requirement. `claimed` requires viewed evidence; a consumed transcript or document can support
a source statement, while prepared-only material cannot.
The validator does not parse natural-language claims, evaluate business metrics or
check that a frame really depicts the claimed result. A reviewer must assess that.

Keep unsupported outcomes explicitly `claimed`, `not_shown` or `unclear`. Describe
both what the media shows and what it leaves unsupported. An instructor saying that
a campaign made revenue is not visible proof of revenue. UI fields, labels, values,
steps, prerequisites and observable results belong in the cards at the requested
depth; the structural validator cannot enforce semantic completeness.

Optional additional fields may carry action sequences, inputs, outputs, skill-card
instructions, caveats, UI labels, QA issues and provenance. All report fields except
`qa` enter the payload hash, including these additions. Keep the report free of secrets.

## Hashes and immutable provenance

Hashes are lowercase 64-character SHA256 hex. Canonical JSON uses UTF-8,
`ensure_ascii=False`, `sort_keys=True`, `separators=(',', ':')`, `allow_nan=False`.
Python helpers in `scripts/validate_review.py` implement these rules:

```python
source['metadata_sha256'] = source_hash(source)
# source_hash excludes only source.metadata_sha256 and source.path.
# Set each evidence.source_metadata_sha256 to its source metadata hash.
qa_digest = payload_hash(report)  # all report fields except top-level qa
```

Source metadata hashes bind IDs, content hashes, duration and any additional origin
metadata. Moving a source within a bundle does not change its metadata hash. Evidence
references must match the current source hash, preventing unnoticed metadata edits.
The full report payload hash still changes when paths or any semantic fields change;
QA must review the revised payload. Do not automatically refresh QA after edits.

```sh
python3 scripts/validate_review.py review.json --payload-hash
python3 scripts/validate_review.py review.json
python3 scripts/validate_review.py review.json --evidence-root /path/to/bundle
```

The first command prints a candidate QA binding hash; it does not set QA status or
validate correctness. An independent reviewer records the hash of the exact reviewed
payload, lists reviewed cards and sets the outcome. Changes to claims, scope,
evidence, coverage, source metadata or depth invalidate that binding.

Without `--evidence-root`, only structure and declared hashes/references are checked.
With it, all source/evidence files must exist under the root and match their declared
SHA256 bytes. Absolute paths, parent traversal and symlink escapes are rejected.
Large media may stay outside Git while residing in a local bundle for this check.
For unavailable files, omit filesystem verification and explicitly record the missing
material; do not claim a file hash check happened.

Output is JSON with `schema_status`, `truth_verified:false`, `files_verified` and
`errors`; exit code is zero for structural PASS and one for FAIL. `files_verified`
is true only after successful validation with an evidence root. **Schema PASS, QA
PASS and factual truth are separate concepts.** Neither PASS certifies full accuracy,
continuous perception, reviewer independence or equivalence to the original lesson.
