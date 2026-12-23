# Selection rule (written before any chart was generated)

Panel: `panel()` in `scripts/movement_gen.py`, 40 validation charts (32 at 12-14+, 8 easier), seeds 0 and 1,
chart tempo maps, temperature 0.9, top-p 0.95, no charter token, one pass.
Candidates: A, and steps 500 / 1000 / 2000 of B (`movement_ce`) and C (`movement_rank`).

Primary metric: `effort_outliers`. Supporting: `speed_outliers`, `reversal_excess`, `flags_per_note`.
Independent of the ranking loss edits: `reversal_excess`, `pattern_nll`, `flags_per_note`.

A candidate is disqualified if, against A (paired mean), any of these holds:
- `onset_f1` lower by more than 0.01, or `note_ratio` changes by more than 0.03;
- `jack_share` or `trill_share` up by more than 0.03, `pattern_entropy` down by more than 0.1, or `repeat_bars` up by more than 0.5;
- `flags_per_note` interval entirely above 0.

For each of B and C the qualifying step with the lowest `effort_outliers` goes to test (step 2000 if none qualifies).
A credible gain needs the 95% paired interval for `effort_outliers` below 0 against **both** A and the selected B.
The test split is generated once, after this choice, and is not used to choose anything.

# Outcome of selection (recorded before the test panel was generated)

B: steps 1000 and 2000 qualify, 500 fails on `jack_share` (+0.042). Lowest `effort_outliers`: **step 1000**.
C: every step fails on `pattern_entropy` (-0.28 to -0.35), so the fallback **step 2000** is tested. No C step can be promoted.
