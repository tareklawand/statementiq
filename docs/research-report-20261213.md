# Research report presentation — 13 December 2026

The PDF download now opens with a company cover using the existing production
StatementIQ i/Q logo. The remaining sections flow continuously rather than
starting a separate page for every section. Tables repeat their column headings
when they continue onto another page. Headers and total page counts identify
the company throughout the document.

If a company's closing note would be stranded on a nearly empty final page,
the renderer automatically tries tighter table padding, with at most two extra
passes. It preserves the type size, source figures and all report content.

## Scope and financial integrity

- Only the PDF renderer and its download endpoint change. No frontend, branding
  assets, financial formulas, model weights, data providers, database, secrets,
  dependencies or deployment configuration change.
- The endpoint makes one existing server-side stock-data fetch and passes the
  website's existing analysis payload to the report. It skips the separate
  annual-filing text scan. Client-supplied financial results remain forbidden.
- Health and valuation are separate. Withheld results, source warnings, sector
  restrictions, timestamps and missing inputs remain visible. Missing values
  are not replaced with zero or estimates.
- The report includes executive commentary, component coverage, calculation
  inputs, historical charts, selected annual statements, common-size tables,
  ratio formulas and supplied scoring contributions, valuation bridge, advanced
  diagnostics, industry context, sources and methodology identifiers.
- Personal DCF assumptions and research notes retain their existing separate
  downloads. The report does not convert them into reported financial facts.

## Verification before release

- 150 offline Python tests passed, including calculation, failure-recovery,
  PDF, export and download-endpoint checks; six live-provider tests excluded.
- 65 browser/edge regression tests passed.
- New checks cover safe text escaping, zero versus N/A/N/M, withheld specialist
  scores, long-text pagination, source-data immutability, period order, the
  existing logo, bounded last-page compaction and rejection of client financial
  values.
- A real public AAPL analysis response was rendered into a 13-page sample.
  Every page was visually inspected. No clipping, overlapping score labels or
  nearly empty research-body pages remained. The cover is intentionally separate.
- Local PDF formatting took approximately 0.26 seconds for AAPL and 0.36 seconds
  for JPM, including its compaction pass. This excludes source
  retrieval and server wake-up time and is not an end-to-end latency claim.

The change is prepared from published source revision
`8571f3544823b115e4d6eaf1c1e8e17143fe6991` in a clean release checkout so unrelated
local analytics work and unpublished commits are not included. A production
release must be verified through the public download endpoint after deployment.
