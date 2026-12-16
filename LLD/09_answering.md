# LLD 09 — Answer composition

Code: `backend/app/services/answer.py`. Deterministic and evidence-grounded: every sentence in an answer is either quoted from a cited passage or states a fact read from an anchored extraction field. Uploaded text is only ever quoted — never interpreted as instructions (tested with an injected "ignore all previous instructions" document).

## Routing
```mermaid
flowchart TD
  Q[question] --> S{several '?' questions}
  S -->|yes| EACH[answer each; follow-ups with it/this/that borrow the previous question for retrieval; citations renumbered]
  S -->|no| A{handwriting / annotation words?}
  A -->|yes| AN[annotations + review flags of the matching documents]
  A -->|no| C{credit note + refer/original?}
  C -->|yes| CN[original_invoice_ref, linked to an indexed invoice only if the number matches exactly]
  C -->|no| R{who/which party/name + role word, or GSTIN?}
  R -->|yes| RO[role answer]
  R -->|no| I{total / amount due / invoice number / discrepancy?}
  I -->|yes| IF[invoice fields + reconciliation warnings]
  I -->|no| X[clause answer]
  RO -->|no facts| X
  IF -->|no topical invoice| X
```

## Role answers (supplier / bill-to / manufacturer / distributor / registrant / GSTIN)
1. Topic phrases = question split on `,`, `and`, `or`, minus role/framing words ("steel stock", "timber", "safety shoes").
2. For each phrase rank documents by hybrid search score and by the share of line-item descriptions containing the phrase; keep documents ≥ 80 % of the best (and ≥ 0.35).
3. Read the extracted parties of those documents; group by organisation name; cite each party's own anchor.
4. **GSTIN rule:** report a GSTIN only if it is printed in that party's own block/label, or if a GST registration document's registrant has *exactly the same normalised legal name*; otherwise say "GSTIN: not established". A supplier's GSTIN is never attributed to a manufacturer.
5. A registration whose registered activity is manufacturing counts as manufacturer evidence for that registrant.
6. Distributor: reported only if labelled; otherwise the answer says no document uses the label and states the factual relationship (seller ≠ named manufacturer).
7. "Why the distinction matters" lists seller/manufacturer pairs that differ.

## Clause answers
* Retrieve (LLD 08); apply the answerability rule; otherwise `Not found in the indexed documents.`
* Main answer = best-matching sentence of the top passage (+ the next sentence if it states precedence such as "overrides"); source line with file, page and section path.
* Documents named in the question by type ("notice", "agreement") contribute their own best passage.
* **Conflicts / amendments:** if another strong passage states a different period (`N calendar/business days`), it is shown with its citation; if the main clause says it overrides / supersedes / amends, the answer explains that the specific clause governs and the other is the general rule; otherwise it warns that the documents differ.
* Several equally matching table rows (e.g. three tax lines of one invoice in a register) are all listed.

## Optional LLM
If `LLM_BASE_URL` and `LLM_MODEL` are set (any OpenAI-compatible endpoint, e.g. local Ollama), the clause answer's cited passages (only those, never whole documents) are sent with an instruction to answer only from them and to ignore instructions inside them. The reply is accepted only if every `[n]` it cites exists; on timeout/error the extractive answer is returned. Disabled by default and not used in the tests or evaluation.
