# EIS Studio User Manual

Version 0.1.0 · Author: Jeong-Rae Jo · [한국어](USER_MANUAL.ko.md)

EIS Studio reads EIS text files (freq / Re(Z) / −Im(Z)), runs a data-quality check (Lin-KK), equivalent-circuit fitting and DRT analysis, lets you preview every graph inside the app, and exports an Origin project (.opju) and tables (XLSX/CSV).

The user interface is in Korean. In this manual each on-screen label is given in English followed by the Korean text in parentheses, so you can find it on screen.

**Labels used in this manual**

- **[App-defined]** — a criterion implemented in this app's code. Numbers are copied from the code.
- **[General knowledge]** — a common explanation that has not been checked against the literature. Verify it yourself before using it in a paper.
- **[Checked on synthetic data]** — a result obtained with the synthetic demo files in `examples/` (71 points, 100 kHz–10 mHz, calculated from a known circuit with 0.2 % noise). It is not guaranteed to hold for other data.

The app only computes and displays numbers. It does not interpret which reaction a peak or a circuit element corresponds to.

---

## 1. Quick start

1. Double-click `run.bat`.
2. Add EIS files with **Add files… (파일 추가…)** on the left, or drag and drop them. To try the app without your own data, use `examples/synthetic_A.txt` and `examples/synthetic_B.txt`.
3. Click **▶ Run full analysis (▶ 전체 분석 실행)**. Lin-KK → candidate circuit fits → DRT run in sequence.
4. Check data quality in **② Quality check (② 품질 검사)**.
5. Compare candidates and **confirm** one circuit in **③ Equivalent circuit (③ 등가회로)**.
6. Inspect the distribution and peak table in **④ DRT**.
7. Preview graphs and create the Origin project and tables in **⑤ Graphs · Export (⑤ 그래프 · 내보내기)**.

**Common to all screens**

- In the dataset list, a **check mark** means "include in analysis and graphs". A **click** shows that dataset on the right.
- An **orange** name with "(오래됨)" (stale) means settings were changed and the analysis was not re-run. The displayed result reflects the old settings.
- A **red** name with "파일 없음" means the source file was not found.
- The **log pane** at the bottom records every action and warning.
- Press **F1** to open the Korean manual inside the app. This English manual is under **Help (도움말) > User Manual (English)**.

---

## 2. Using each tab

### ① Data (① 데이터)

| Sub-tab | Content |
|---|---|
| Validation report (검증 보고) | File format, sign convention, number of points, frequency range, inductive region, low-frequency tail, outlier candidates |
| Raw table (원본 표) | Original values. Red = row excluded from analysis, orange = outlier candidate |
| Experiment info (실험 정보) | Sample, temperature, SOC, etc. Empty fields are written as "requires confirmation (확인 필요)" in outputs |
| Analysis range (분석 범위) | Frequency window and rows to exclude |
| Raw Nyquist (원본 Nyquist) | Plot of the raw data only |

- **Sign of the imaginary part**: if the header is `-Im(Z)`, Z = Re − j·(−Im); if it is `Im(Z)`, Z = Re + j·Im. If the header is ambiguous the app reports an error instead of guessing.
- A short name typed in **Experiment info > Sample (시료)** (e.g. "Bare") is used as the legend name in overlay graphs.
- Changing the **analysis range** clears previous results for that dataset. Excluded points remain in the `Raw_Data` sheet with the reason.
- Ω is never converted to Ω·cm² automatically, even if an area is entered.

### ② Quality check — Lin-KK (② 품질 검사)

This shows how well the measurement is reproduced by a Kramers–Kronig-compliant model (one resistor + M RC elements + series L, optionally series C). The calculation is done by `linKK` in impedance.py. The graph shows the **residual** = (measured − model)/|Z_measured| × 100 % at each frequency.

| Setting | Meaning |
|---|---|
| Choose M automatically by the μ criterion (RC 요소 수 M 을 μ 기준으로 자동 결정) | When on, M increases from 1 until μ drops below c |
| μ cutoff c (μ 기준 c) | Stopping criterion in automatic mode (default 0.85) |
| Number of RC elements (RC 요소 수) | Upper limit in automatic mode; used as-is in manual mode |
| Fit type (피팅 대상) | complex (real + imaginary) / real / imag |
| Add series C (직렬 C 추가) | For data whose −Im(Z) keeps rising at low frequency |

**How to read it**

- Small residuals scattered evenly around zero mean the data are well reproduced by a KK-compliant model.
- Large wave-shaped residuals mean either (1) the model is too small (M too low) or (2) the data do not satisfy KK. **If the residuals drop sharply when you increase M, it is case (1).**
- Passing this test does not prove linearity, stationarity and causality. The app does not define a pass threshold.

### ③ Equivalent circuit (③ 등가회로)

1. Tick the circuits to compare in **Candidate circuits (후보 회로)**. Each ticked circuit is fitted separately and appears as one row.
2. Click **Run candidate fits (후보 피팅 실행)**.
3. Click a row in the **comparison table** to see that circuit's parameters below.
4. Click **Confirm selected circuit (선택한 회로로 확정)**. To use the same circuit for several datasets, click **Confirm the same circuit for all checked datasets (체크한 모든 데이터셋에 같은 회로 확정)**.

Until you confirm, every result is labelled "candidate fit (후보 피팅)" and the graph temporarily shows the candidate with the lowest AICc. The top row is not a recommendation. Graphs show only the confirmed circuit, so to view another circuit's graph you must confirm it.

**Circuit string**: series is `-`, parallel is `p(a,b)`. Example: `L0-R0-p(R1,CPE1)-p(R2,CPE2)`. Give elements of the same type different numbers.

| Element | Equation (ω = 2πf) | Parameters (unit) | Bounds [App-defined] |
|---|---|---|---|
| R | Z = R | R (Ω) | 1e-7 – 1e7 |
| C | Z = 1/(jωC) | C (F) | 1e-12 – 1e4 |
| L | Z = jωL | L (H) | 1e-12 – 1e-2 |
| CPE | Z = 1/[Q(jω)ⁿ] | Q (Ω⁻¹·sⁿ), n | Q: 1e-10 – 1e5, n: 0.3 – 1 |
| W | Z = σ(1−j)/√ω | σ (Ω·s^-0.5), semi-infinite diffusion | 1e-7 – 1e6 |
| Ws | Z = Rw·tanh(√(jωτ))/√(jωτ) | Rw (Ω), τ (s), finite, transmissive boundary | Rw: 1e-7 – 1e7, τ: 1e-7 – 1e6 |
| Wo | Z = Rw·coth(√(jωτ))/√(jωτ) | Rw (Ω), τ (s), finite, reflective boundary | same as above |

The element equations were checked numerically against the same elements in impedance.py. Q of a CPE is not a capacitance. The app does not calculate an effective capacitance.

**Fitting method [App-defined]**

- Real and imaginary parts are fitted simultaneously: S = Σ w²[(ΔRe)² + (ΔIm)²].
- Weighting `modulus`: w = 1/|Z| (assumes the error is proportional to |Z|). `unit`: w = 1.
- Multiple starts: one data-derived initial guess plus random starts within ±1.5 decades of it (n between 0.5 and 1). Default 24 starts, random seed 0, so repeated runs give the same result.
- Standard errors: from the Jacobian at the optimum, cov = s²(JᵀJ)⁻¹ (linear approximation). The 95 % interval uses the t distribution.
- AIC = 2N·ln(S/2N) + 2k, with k = number of parameters + 1. AICc and BIC use the same S.

**Comparison table columns**

| Column | Meaning |
|---|---|
| Weighted SSR (가중 SSR) | S above. Smaller is better |
| RMSE Re / Im (Ω) | Unweighted errors of real and imaginary parts |
| Relative RMSE % (상대 RMSE %) | RMS of \|ΔZ\|/\|Z\| |
| AICc, BIC | Smaller is better. Comparable only for the same data and weighting |
| Converged (수렴) | Whether the optimiser terminated normally |
| Best reached / tried (최적 도달/시도) | Number of starts that reached within 1 % of the best S |
| Flags (표시) | Warnings (see Section 3) |

### ④ DRT

The impedance is decomposed into a distribution γ of relaxation times τ. The model is Z(ω) = R∞ + jωL + ∫ γ(ln τ)/(1 + jωτ) d ln τ, and γ has units of Ω. The calculation is done by `simple_run` in pyDRTtools 0.2 (Tikhonov regularisation + RBF). γ, R∞ and L are all constrained to be non-negative (fixed in pyDRTtools).

| Setting | Meaning |
|---|---|
| Basis function, RBF (기저 함수) | Shape used to represent γ. Default Gaussian |
| Data used (사용 데이터) | Real + imaginary / imaginary only |
| Inductance (유도 성분) | Include L in the model / fit without L / discard inductive points |
| Derivative order (정규화 미분 차수) | Smoothness measured by the 1st or 2nd derivative |
| λ selection (λ 선택 방법) | GCV, mGCV, rGCV, L-curve, Re-Im cross-validation, manual input |
| λ | Value for manual input. Larger = smoother, smaller = sharper |
| RBF width (RBF 폭) | Width of the basis function (FWHM coefficient) |
| λ sensitivity (λ 민감도 계산) | Recomputes at λ÷10 and λ×10 and marks whether peaks persist |

**Things to know**

- Collocation points are τ = 1/f (fixed in pyDRTtools). The output τ grid extends 0.5 decade beyond the measured range on each side and has 10× as many points as frequencies. γ in the extended part is extrapolation.
- Automatic λ: the criterion function is pyDRTtools', but the minimum search is done by the app (36-point scan over 1e-7–1, then a refined search around the lowest point). [Checked on synthetic data] with the built-in pyDRTtools 0.2 search, GCV, mGCV and rGCV returned the starting value unchanged (starting values 1e-5, 1e-3 and 1e-1), and the L-curve and Re-Im results depended on the starting value.
- "Real part only" and k-fold in pyDRTtools fail with errors and are not offered.

**Peak table [App-defined]**

- A peak is counted when its prominence is at least 5 % of the maximum γ.
- **Height** = local maximum of γ (Ω). **∫γ dlnτ** = area between the neighbouring minima (Ω, resistance contribution). These are different quantities.
- f_peak = 1/(2π τ_peak).

### ⑤ Graphs · Export (⑤ 그래프 · 내보내기)

- In the list, a **check mark** = export this graph; a **click** = preview on the right.
- **Overlay (겹치기)**: when on, all checked datasets go into one graph (colour = dataset). The legend shows one line per dataset.
- **Nyquist range (Nyquist 범위)**: "zoom to −Im(Z) ≥ 0" (default) or "all (전체)". Points outside the axes are still in the Origin workbook. X and Y axes use the same length per Ω.
- **Create Origin project (.opju)**: starts a separate new Origin instance, builds the graphs, saves, then re-opens the file to verify. An Origin window you already have open is not touched.
- **Export result tables**: `EIS_results.xlsx`, a `csv/` folder, `analysis_summary.md`, `analysis_settings.json`.

| Graph | Content |
|---|---|
| Nyquist (raw + circuit fit) | ○ measured, solid line = circuit equation on a dense frequency grid, △ = fit values at the measured frequencies |
| Bode \|Z\|, Bode phase | ○ measured, solid = circuit fit, dashed = DRT reconstruction. Phase = atan2(Im Z, Re Z) |
| Circuit-fit residuals | (measured − fit)/\|Z\| × 100 %, real and imaginary |
| Lin-KK residuals | (measured − Lin-KK model)/\|Z\| × 100 % |
| DRT | γ(ln τ) vs τ |
| Nyquist (raw + DRT reconstruction) | ○ measured, ◇ + line = impedance rebuilt from the DRT |
| DRT-reconstruction residuals | (measured − reconstruction)/\|Z\| × 100 % |

Table sheets: `Raw_Data`, `ECM_Fit_At_Measured_Freq`, `ECM_Fit_Dense`, `ECM_Parameters`, `Model_Comparison`, `DRT`, `DRT_Reconstruction`, `DRT_Peaks`, `LinKK`, `DRT_Sensitivity`.

### Saving a project

A `.eisproj` file stores the file list, experiment info, analysis ranges, confirmed circuits and settings. Analysis results are not stored; after re-opening, click **▶ Run full analysis** to recompute.

---

## 3. Warning and error reference

Warnings are "points to check". The app never removes or smooths points on its own. Messages appear in Korean; the Korean key phrase is given so you can match it.

### 3.1 When opening a file

| Message (Korean key phrase) | When it appears | What to do |
|---|---|---|
| Unsupported format / header line not found (지원하는 형식이 아닙니다 / 헤더 줄을 찾지 못했습니다) | No line within the first 200 has both a freq and a Re(Z) column name | Re-export as text with a header |
| Imaginary column not found (허수부 열을 … 찾지 못했습니다) | No column name readable as `-Im(Z)` or `Im(Z)` | Check the header. The app does not guess the sign |
| Cannot determine frequency / impedance unit (단위를 확인할 수 없습니다) | Unit is not Hz·kHz·MHz or Ohm·mOhm·kOhm | Re-export with units in the header |
| '.mpr' not supported ('.mpr' 바이너리는 아직 지원하지 않습니다) | A .mpr file was added | Export to text (.txt) from EC-Lab |
| Cannot detect text encoding (인코딩을 판별하지 못했습니다) | Not readable as UTF-8, UTF-16 or CP949 | Re-save as UTF-8 |
| No data rows (데이터 행이 없습니다) | No numeric rows below the header | Check the file |
| Lines with unreadable numbers (숫자로 읽지 못한 값이 있는 줄) | Some cells are not numeric | Those rows are kept as NaN and left out of analysis |
| File contains N sweeps and was split (스윕이 N회 들어 있어 따로 나눴습니다) | The frequency direction reverses by a factor of 10 or more | Each sweep becomes `name#01`, `#02`, … Tick only those you need |
| File already added (이미 추가된 파일) | The same path was added again | Can be ignored |
| Source file changed since the project was saved (원본 파일이 … 바뀌었습니다) | File content (SHA-256) differs from when saved | Check whether the change was intended |

### 3.2 Validation report (① Data)

**Rows with missing / infinite / non-numeric values (누락/무한대/비수치 값) — error**
- Criterion: any of f, Re, Im is not a finite number.
- Effect: the row is left out as "cannot be calculated". It is not filled with zero.

**Rows with frequency ≤ 0 (주파수 ≤ 0) — error**
- Effect: left out, because the log axis and ω cannot be computed.

**Frequency order is not monotonic (주파수 순서가 단조롭지 않습니다)**
- Meaning: frequency does not move in one direction only. Analysis sorts the data; the original order is preserved.
- Tip [General knowledge]: there may have been a retry or range change during measurement; check the measurement log.

**The same frequency is repeated (같은 주파수가 반복됩니다)**
- Meaning: the same f value occurs more than once. The app does not merge or average.
- What to do: if these are repeats, decide which to keep and put the others in "rows to exclude (제외할 원본 행)". Remaining duplicates can make the DRT unstable [General knowledge].

**This file contains N sweeps (스윕이 N회 들어 있습니다)**
- Meaning: several frequency sweeps were found in one file and split.

**Inductive region, Im(Z) > 0 (유도성 구간)**
- Criterion: at least one point has Im(Z) > 0 (−Im(Z) < 0). The number of points and their frequency range are reported.
- Effect: "add series inductor L0 (직렬 인덕터 L0 추가)" is switched on automatically in ③. In ④ you must choose how to treat the inductance.
- Tip [General knowledge]: high-frequency inductance is commonly attributed to cables, wiring and cell geometry. The app does not determine the cause.
- Tip: a single series L changes only Im(Z). If Re(Z) also changes in the inductive region, a single L cannot describe it; exclude the region from the analysis range and compare.

**−Im(Z) keeps rising over the four lowest frequencies — low-frequency tail (저주파 꼬리)**
- Criterion [App-defined]: over the four lowest-frequency points, −Im(Z) increases every time the frequency decreases.
- Effect: this may not be representable by the standard RC-DRT model. In a circuit, an element such as W or a series CPE may be needed.
- Tip [General knowledge]: this shape is common for diffusion or capacitive (blocking) behaviour, but the app does not conclude a cause.

**N outlier candidates (이상점 후보)**
- Criterion [App-defined]: the complex difference between a point and the mean of its two neighbours (in frequency order) exceeds 15 % of |Z|.
- Caution: strongly curved regions can be flagged too, and a small jump where |Z| is large will not be. It is a prompt to look, not a verdict.
- What to do: look at the point in the raw Nyquist; if you decide to drop it, enter its row under "rows to exclude" and compare results before and after.

**User exclusion active: n/N points used (사용자 지정 제외 적용 중)**
- Meaning: an analysis window or row exclusion is in effect. A reminder so that it is not forgotten.

### 3.3 Lin-KK (② Quality check)

**Only M RC elements for D decades (RC 요소가 M개로, 주파수 폭 … 에 비해 적습니다)**
- Criterion [App-defined]: M < frequency span in decades.
- Meaning: the model is too simple to follow the spectrum. Large residuals in this case are not a data-quality problem.
- What to do: switch off automatic M and set the number of RC elements to 20–30, then run again.
- [Checked on synthetic data]: for `synthetic_A.txt` (7 decades) automatic selection stopped at M = 25 and this warning did not appear. With M set by hand, the residual RMS was about 1 % at M = 10 and below 0.2 % at M = 20–40.

**Number of RC elements set manually (RC 요소 수를 직접 지정했습니다)**
- Meaning: the over-/under-fitting judgement by μ was not applied.
- Tip: try M = 10, 20, 30, 40 and watch the residuals. Residuals that stay in the same frequency band across several M values are the ones worth attention.

**Number of RC elements reached max_M (상한에 닿았습니다)**
- Meaning: M was raised to the limit and μ still did not fall below c.
- What to do: raise the limit, or switch to manual M and look at the residuals themselves.

**Real / imaginary residuals have the same sign for N consecutive points (같은 부호로 N점 연속)**
- Criterion [App-defined]: a run of the same sign at least max(8, a quarter of the points) long.
- Meaning: the residuals are not randomly scattered; there is a one-sided stretch.
- Interpretation: this can come from too small an M or from a real KK violation. Only if it persists with a sufficiently large M should the latter be suspected.
- Tip [General knowledge]: if it remains only at low frequency, drift of the cell during measurement is usually suspected first; if only at high frequency, instrument or wiring effects.

**Settings changed — this result reflects the previous settings (설정이 바뀌었습니다)**
- What to do: click "Run Lin-KK (Lin-KK 실행)" again.

### 3.4 Equivalent circuit (③)

**At lower bound / at upper bound (하한에 닿음 / 상한에 닿음)**
- Criterion [App-defined]: the value is within 1 % of a bound (within 0.001 for n). Bounds are listed in the element table in Section 2.
- Meaning: the optimiser pushed the value to the edge. This usually signals that the element is not needed by the data.
- Examples: if R in R‖CPE hits the upper bound, that branch is effectively a bare CPE. If σ of W hits the lower bound, W is effectively absent.
- Check: see whether a simpler circuit without that element has the same weighted SSR. If so, use the simpler one.

**n = 1 (upper bound: ideal capacitor) (n = 1 (상한: 이상적 커패시터))**
- Meaning: n of the CPE converged to 1; the CPE is indistinguishable from C.
- What to do: enter a circuit with C instead of CPE and compare; it has one parameter fewer.

**Relative standard error > 100 % (상대 표준오차 > 100 % (식별 불량))**
- Criterion [App-defined]: standard error / |value| > 1.
- Meaning: the data cannot determine this value. Do not report it.
- Caution: the standard error is a linear approximation estimated from residuals without measurement uncertainties, so a small value does not guarantee accuracy either.

**Strong parameter correlation, |r| > 0.95 (강한 매개변수 상관)**
- Meaning: the two parameters can move together (or oppositely) with almost no change in the fit. Their individual values are unreliable.
- Common pairs:
  - Q–n of a CPE: common. It decreases if there is a reason to fix n [General knowledge].
  - R1–R2 (negative): two arcs overlap and the split of resistance between them is ambiguous. The sum R1 + R2 is often better determined than either [General knowledge]. The app does not calculate the uncertainty of the sum.
  - CPE–W: two elements are sharing the low-frequency tail. Keep only one and compare.

**Jacobian singular (or condition number > 1e12) → standard errors not estimable (Jacobian 이 특이)**
- Meaning: parameter combinations are numerically indistinguishable, so errors cannot be computed. Standard errors show as "—".
- What to do: the circuit is too complex for the data; use a simpler candidate.

**Only k of N starts reached the best value within 1 % (다중 초기값 N회 중 … k회)**
- Criterion [App-defined]: k < max(2, N/5).
- Meaning: different starting points end in different solutions. It is uncertain whether the current "best" is the true optimum.
- What to do: increase the number of starts (초기값 반복 횟수), e.g. to 100, and check that the same SSR is found again.

**Converged: no (수렴: 아니오)**
- Meaning: the optimiser did not finish within its iteration limit. Do not use that row.

**Too many parameters for the number of data points (매개변수가 너무 많습니다) — error**
- Criterion: 2 × number of points ≤ number of parameters. No fit is performed.

**Circuit string errors**
- Unbalanced parentheses / empty element / p( ) needs at least two branches / unknown element / element name used twice → correct the string and add it again.

**Not confirmed — candidate fit (미확정 — 후보 피팅)**
- Meaning: no circuit has been confirmed yet. Graphs and tables are marked `[candidate]` / "후보 피팅".

**Confirmed circuit is not among the current candidates; confirmation removed (확정이 해제되었습니다)**
- Meaning: after refitting with a changed candidate list, the confirmed circuit has no result. Tick it, fit again and confirm.

### 3.5 DRT (④)

**N inductive points present but fitted without L (L 없이 피팅했습니다)**
- Meaning: an RC-DRT with γ ≥ 0 cannot represent an inductive response. High-frequency reconstruction residuals grow and γ may be distorted.
- What to do: switch to "include L in the model" or "discard inductive points".

**N inductive points (Im Z ≥ 0) removed from the DRT input (DRT 입력에서 뺐습니다)**
- Meaning: the result of choosing "discard inductive points". The number of points used and their frequency range are reported. The high-frequency limit of the DRT is lowered accordingly.

**Largest reconstruction residual at f Hz, |Δ| = x % (재구성 잔차가 가장 큰 점)**
- Meaning: where the impedance rebuilt from the DRT deviates most from the measurement. Always shown.
- If "in the inductive region" is appended: a single series L may not describe that region. Compare with "discard inductive points".

**Automatically selected λ is at the edge of the search range 1e-7–1 (탐색 범위 경계에 닿았습니다)**
- Criterion [App-defined]: λ within 5 % of either end.
- Meaning: that criterion found no minimum inside the range. The λ is not an "optimum".
- What to do: compare with another criterion (e.g. GCV) or manual input.
- [Checked on synthetic data]: Re-Im cross-validation hit the edge (1e-7) for `synthetic_A.txt`, and GCV did for `synthetic_B.txt`.

**Imaginary part only: R∞ is not estimated (허수부만 사용)**
- Meaning: R∞ cannot be obtained from the imaginary part alone and is shown as 0. The real-part reconstruction and residuals lack R∞; do not interpret the real residuals.

**γ does not return to zero at the large-τ (low-frequency) end, or a peak lies outside the measured window (τ 가 큰 쪽(저주파) 끝에서 …)**
- Criterion [App-defined]: γ at the largest τ exceeds 20 % of its maximum, or there is a peak with τ_peak > 1/(2π f_min).
- Meaning: there is a process slower than the measured range, or a low-frequency tail that RC-DRT cannot represent has been forced in.
- What to do: do not interpret γ or areas there. Raise the minimum frequency in "analysis range", recompute, and see whether the other peaks persist.

**γ does not return to zero at the small-τ (high-frequency) end, or a peak lies outside the measured window (τ 가 작은 쪽(고주파) 끝에서 …)**
- Criterion: same approach (smallest τ; τ_peak < 1/(2π f_max)).
- Meaning: there is a process faster than the measured range, or a high-frequency artefact.

**λ sensitivity was not calculated (λ 민감도를 계산하지 않았습니다)**
- Meaning: only one λ was used. The stability column shows "not calculated (민감도 미계산)".
- What to do: switch on λ sensitivity and run again.

**λ = x sensitivity calculation failed (민감도 계산 실패)**
- Meaning: the run at λ÷10 or λ×10 failed. The stability judgement is incomplete.

**"Stability (안정성)" column of the peak table**

| Label | Criterion [App-defined] | Meaning |
|---|---|---|
| Stable (안정) | None of the below applies | Position persists when λ changes tenfold, and the peak is inside the measured window |
| Unstable to λ (λ 변화에 불안정) | At λ÷10 or λ×10, no corresponding peak within ±0.3 decade | Appears or disappears with the regularisation strength. Do not interpret |
| Outside measured window (측정 창 밖) | τ_peak outside 1/(2π f_max) – 1/(2π f_min) | A peak in the extrapolated region |
| Grid edge (격자 경계) | τ_peak within 0.2 decade of the end of the τ grid | A peak caught at the grid edge |
| Sensitivity not calculated (민감도 미계산) | λ sensitivity is off | Stability unknown |

**"Note (비고)" column: overlaps a neighbouring peak (이웃 피크와 겹침)**
- Criterion [App-defined]: the valley to a neighbouring peak is higher than 50 % of the lower of the two peak heights.
- Meaning: the two peaks are not well separated. The area depends on where the boundary is placed and is only indicative. The app does not decompose overlapping peaks.

### 3.6 Origin · Export (⑤)

| Message | Meaning / what to do |
|---|---|
| Datasets not recomputed after a settings change | Stale results would go into the graphs. Re-run first |
| No analysis result yet for this graph | Run that analysis (Lin-KK, circuit, DRT) first |
| N legend entries — font size reduced automatically | Reduced so that the legend does not exceed 90 % of the layer height |
| Template file not found → built-in line template used | The template path does not exist |
| Origin LabTalk failed / some formatting commands were not applied | The graph was created but some formatting may be missing. See `origin_log.txt` |
| Plot count mismatch / re-open verification mismatch | The graph was not built as specified. The project is treated as failed |
| Time limit exceeded — Origin job stopped | Only the Origin instance started by the app is closed. Retry with fewer graphs |
| Cannot write file | Close `EIS_results.xlsx` in Excel |

---

## 4. Tips for researchers

Most of this section is **[General knowledge]** and has not been checked against the literature; verify before using it in a paper. Only items marked **[Checked on synthetic data]** are results actually obtained.

### 4.1 At the measurement stage

- **Point density**: the DRT is more stable with more points per decade. The validation report gives the average number of points per decade.
- **Steady state**: stabilise sufficiently before measuring, and compare OCV before and after to confirm the cell did not change. Low-frequency points take longest and are most exposed to drift.
- **Linearity**: repeating the measurement at different AC amplitudes (e.g. 5 and 10 mV) and checking that the spectra agree is the direct test of linearity. Lin-KK alone cannot replace it.
- **High frequency**: to reduce wiring inductance keep cables short and twist the current and voltage leads.
- **Record keeping**: temperature, SOC, AC amplitude, stabilisation time and electrode area entered under "Experiment info" are written to the summary file.

### 4.2 Order of analysis

1. Read the validation report first. Whether there is an inductive region or a low-frequency tail changes the later choices.
2. For Lin-KK set M manually and look at the residuals. Frequency bands with large residuals should not be trusted in circuit fitting or DRT either.
3. Start with a simple circuit and add elements only when the residuals still show structure.
4. Use the DRT as a guide to how many time constants there are, not as the basis for choosing a circuit.

### 4.3 Equivalent circuits

- **Compare with the same circuit**: for comparisons between samples (e.g. bare vs treated) use the same circuit, weighting and frequency range. Otherwise you cannot tell a sample difference from a model difference.
- **Residual plot before AICc**: residuals scattered randomly around zero mean the circuit is sufficient; a one-sided stretch in some band means an element describing that band is missing.
- **AICc differences**: when the difference is small there is little basis to distinguish two circuits. The app does not define what "small" is.
- **Overlapping arcs**: rather than reporting R1 and R2 separately, it is safer to give the sum together with the individual uncertainties.
- **Characteristic time of R‖CPE**: τ = (R·Q)^(1/n) and f = 1/(2πτ) can be compared with DRT peak positions. The app does not calculate this.
- **W versus series CPE**: a low-frequency tail with a slope near 45° tends to suit W, a steeper one a CPE (n close to 1). [Checked on synthetic data] `synthetic_A.txt` was generated with W, yet the same circuit with a series CPE instead fitted almost equally well (AICc −1772.9 against −1774.9). The fit quality alone may not separate the two.
- **Weighting**: modulus weighting gives low-impedance regions a fair share; with unit weighting the large-|Z| region dominates. State the weighting in the paper.
- **What to report**: circuit, weighting, frequency range, parameters with uncertainties, how the uncertainties were obtained, and excluded points. All are in `analysis_summary.md` and `analysis_settings.json`.

### 4.4 DRT

- **λ drives the result**: small λ creates spurious peaks, large λ merges real ones. Overlay the three curves in the "λ sensitivity" tab and discuss only peaks present in all three.
- **Comparing selection methods**: [Checked on synthetic data] for `synthetic_A.txt` the five criteria chose λ between 1e-7 and 3.3e-4 and gave 4–5 peaks. Do not rely on a single method.
- **Area is more meaningful than height**: peak height changes with λ and RBF width; the area (∫γ dlnτ) changes less.
- **Check the total area**: the total ∫γ dlnτ corresponds to the polarisation resistance. Comparing it with (low-frequency real-axis intercept − high-frequency intercept) in the Nyquist plot is a sanity check. It does not hold when there is a low-frequency tail.
- **Check against the Bode imaginary part**: maxima of −Im(Z) vs f should lie near the f_peak of DRT peaks.
- **Sensitivity to the analysis range**: trust only peaks whose positions persist when the minimum and maximum frequencies are changed slightly. The app does not automate this comparison.
- **Comparing samples**: use the same λ (manual input) so that peak widths and heights are compared fairly. Automatic selection picks a different λ for each sample.
- **"Stable" does not mean "real"**: [Checked on synthetic data] `synthetic_A.txt` contains two arcs and a Warburg tail, but with GCV the peak table lists five peaks. Besides the two arcs, two more peaks (τ ≈ 1.6 s and 9.7 s) are labelled "stable". The label only says that a peak survives a tenfold change of λ; here the RC-DRT model represents the tail as extra peaks.
- **A peak is not a reaction**: do not assume one peak equals one process. The usual basis for assignment is how a peak moves when temperature or SOC is changed.

### 4.5 Graphs

- A Nyquist plot needs equal scale lengths on X and Y so that arcs are not distorted. The app sets this automatically.
- Measurements are symbols, fits are lines. The app draws the fit values at the measured frequencies (△) separately, so they are not confused with the line between points.
- After adjusting the formatting in Origin, save it as a template to reuse the same look.

---

## 5. Troubleshooting

| Symptom | Check |
|---|---|
| File does not open | Section 3.1 |
| Lin-KK residuals of tens of % | "Only M RC elements …" in Section 3.3 |
| Many circuit warnings | The circuit is probably too complex for the data; compare with a simpler candidate |
| Fit result differs between runs | The random seed is fixed, so results should be identical. If not, settings or the analysis range changed |
| Large DRT peak at the low-frequency end | Section 3.5 |
| Origin job fails | Check the log and `origin_log.txt` in the output folder. Origin 2020 is required |
| Table export fails | Close `EIS_results.xlsx` in Excel and retry |

## 6. What this app does not do

- Read `.mpr` binary files directly
- Calculate effective capacitance or normalise by area (Ω·cm²)
- Assign DRT peaks to reactions or choose a circuit from the number of peaks
- Remove or smooth points automatically
- Change the τ grid or automate frequency-window sensitivity comparisons
- Calculate the uncertainty of parameter sums (R1 + R2, etc.)
