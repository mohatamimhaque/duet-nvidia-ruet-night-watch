# 01 — Source Documents

## Authority

Use the challenge PDFs and companion JSON as the source of truth. This documentation summarizes them; it does not replace them.

| Document | Contents | Authority |
|---|---|---|
| `problem_set/Night_Watch_Problem_Statement.pdf` (17 pages) | API contract, event and response schemas, ordering, ledger, decision pipeline, scoring, and operational limits | Normative API and behavior requirements |
| `problem_set/Night_Watch_Rule_Language.pdf` (16 pages) | Rule grammar, English phrasing conventions, operators, facts, features, and compilation failure behavior | Normative rule-engine requirements |
| `problem_set/Night_Watch_Night_0.json` (266 lines) | Practice session `S-014`, seven deliveries, one out-of-order wave, and expected responses | Exact regression example; not a substitute for hidden-case coverage |
| `problem_set/Byte-City-Rulebook.pdf` (10 pages) | Competition dates, eligibility, conduct, submissions, and onsite requirements | Competition policy; not the API specification |

## Reading Notes

- The problem statement and rule-language document are complementary: consult both for `/decide` behavior.
- Night 0 supplies expected results for its deliveries only. Its values and answers must not be generalized into hard-coded behavior.
- The rulebook's project and submission restrictions apply independently of API correctness.
