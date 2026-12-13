"""Layout overrides for the centered budgeting workflow."""

LAYOUT = """
<style>
.block-container { max-width: 1100px; padding-top: 2.1rem; }
.cb-heading, .cb-hero { text-align: center; margin: 1rem auto 2rem; }
.cb-heading h1, .cb-hero h1, .cb-heading p, .cb-hero p { margin-inline: auto; }
.cb-heading p:empty { display: none; }
.cb-section:has(+ div) { margin-block: .5rem; }
.cb-workflow-brand, .cb-sample { text-align: center; color: var(--cb-muted); font-size: .85rem; }
.cb-workflow-brand { color: var(--cb-teal); font-weight: 750; letter-spacing: .06em; }
.cb-step { display: block; text-align: center; color: var(--cb-muted); padding: .55rem .15rem;
           border-bottom: 1px solid var(--cb-border); }
.cb-step-current { color: var(--cb-text); font-weight: 700; border-color: var(--cb-teal); }
[data-testid="stMetric"] { text-align: center; padding: .5rem .15rem; }
[data-testid="stMetricLabel"], [data-testid="stMetricValue"] { justify-content: center; }
[data-testid="stTabs"] [role="tablist"] { justify-content: center; }
[data-testid="stMain"] [data-testid="stProgress"] p { text-align: center; }
[data-testid="stMain"] [data-testid="stDataFrame"] { margin-bottom: .35rem; }
@media (max-width: 640px) {
  .cb-step { font-size: .82rem; }
  [data-testid="stMetricValue"] { font-size: 1.8rem; }
  [data-testid="stTabs"] [role="tablist"] { justify-content: flex-start; }
}
</style>
"""
