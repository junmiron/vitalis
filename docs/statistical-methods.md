# Statistical Methods

> **Informational Purpose Only**: All statistical computations in `vitalis.analytics` describe historical variation and associations inside recorded data. Statistical significance or association never implies clinical significance, causation, or medical validity.

## 1. Temporal Trends (`vitalis.analytics.trends`)

- **Theil–Sen Slope on Calendar Days**: Slopes are computed over elapsed **calendar days** (not array index spacing), so missing days do not distort step rates or bias daily slopes (`slope_per_30d`).
- **Bootstrap Confidence Intervals**: Nonparametric resampling estimates uncertainty intervals around the median pairwise slope.
- **Autocorrelation-Adjusted Mann–Kendall (Hamed & Rao, 1998)**: Daily physiological and behavioral series frequently exhibit serial autocorrelation. Standard Mann–Kendall p-values understate variance when lag autocorrelations are positive; `compute_trend` adjusts effective variance using significant empirical autocorrelations.
- **Neutral Verdicts**: Trends are summarized strictly with descriptive labels (e.g., direction/stability of recorded values) without normative clinical judgments.

## 2. Structural Breakpoints (`vitalis.analytics.changepoints`)

- **PELT Change Points**: Detects regime shifts along finite, NaN-filtered series using piecewise cost segmentation.
- **Zero-Variance Guard**: If adjacent segments exhibit zero pooled variance, `effect_size` returns `None` rather than producing `inf` or `NaN`.

## 3. Outliers & Multivariate Drift (`vitalis.analytics.outliers`)

- **Median Absolute Deviation (MAD) Z-Scores**: Robust univariate flagging of historical points far from the rolling or global median without assuming normality.
- **Ledoit–Wolf Shrinkage Mahalanobis Distance (`detect_multivariate_shifts`)**: Uses shrunk covariance estimation across co-recorded daily metrics to surface multi-metric distributional shifts cleanly even when sample counts are modest.

## 4. Correlations & Lag Screening (`vitalis.analytics.correlations`)

- **Spearman Rank Correlation**: Assesses monotonic associations between paired metrics over overlapping calendar dates.
- **Bartlett Effective Sample Size ($N_{\text{eff}}$)**: Accounts for autocorrelation in both series before evaluating correlation significance; when $N_{\text{eff}} < 4$, the test conservatively returns `p_value = 1.0`.
- **Cross-Correlation Calendar-Day Lag Grid**: Evaluates shifted date alignments (`screen_pair`, `screen_matrix`) strictly as exploratory temporal patterns.

## 5. Period Comparisons & Data Quality (`vitalis.analytics.comparisons`, `quality`)

- **Hodges–Lehmann Shift, Mann–Whitney U, and Cliff's Delta**: Nonparametric location shift and stochastic dominance effect size comparing two date windows or adjacent segments.
- **Weekday Profiles**: Summarizes median/distribution patterns by day of week.
- **Data Quality Metrics**: Tracks observation days, window coverage ratio, longest contiguous missing-day gap, and active source systems per metric.
