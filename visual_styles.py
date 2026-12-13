"""CampusBudget interface stylesheet."""

STYLE = """
<style>
:root { --cb-text: #E8EDF2; --cb-teal: #46B8A5; --cb-muted: #9CAABA;
        --cb-border: #2B3642; --cb-surface: #19212B; }
.block-container { max-width: 1510px; padding-top: 2.4rem; padding-inline: clamp(1rem, 3vw, 2.7rem); }
[data-testid="stMain"] { overflow-anchor: none; }
[data-testid="stSidebar"] { border-right: 1px solid var(--cb-border); }
[data-testid="stSidebar"] [data-testid="stSidebarContent"] { padding-top: .55rem; }
[data-testid="stSidebar"] button { text-align: left; justify-content: flex-start; min-height: 2.35rem; }
[data-testid="stSidebar"] button[kind="secondary"] { background: transparent; border-color: transparent; }
[data-testid="stSidebar"] button[kind="secondary"]:hover { background: #232f3b; color: var(--cb-text); }
[data-testid="stSidebar"] button[kind="primary"] { background: #213c3d; border-color: #345657; color: #a5ddd4; }
[data-testid="stMain"] :is(button[kind="primary"], button[kind="secondary"], [data-testid="stPopoverButton"]) {
    min-height: 42px; padding-inline: 1rem; border-radius: 10px;
    transition: background-color 240ms ease, border-color 240ms ease, box-shadow 240ms ease, transform 200ms ease;
}
[data-testid="stMain"] button[kind="primary"] { min-height: 50px; padding-inline: 1.25rem; }
button[kind="primary"] { color: #0F141B; font-weight: 690; }
button[kind="primary"]:hover { color: #0F141B; }
[data-testid="stMain"] button:is([kind="primary"], [kind="secondary"]):not(:disabled):active { transform: translateY(1px); }
[data-testid="stMain"] :is([data-baseweb="input"], [data-baseweb="select"] > div),
[data-testid="stPopoverBody"] :is([data-baseweb="input"], [data-baseweb="select"] > div) {
    min-height: 50px; border-radius: 10px;
    transition: border-color 240ms ease, box-shadow 240ms ease;
}
:is([data-baseweb="input"], [data-baseweb="select"] > div):focus-within {
    border-color: var(--cb-teal); box-shadow: 0 0 0 2px #46b8a530;
}
[data-testid="stWidgetLabel"] p { font-size: .96rem; font-weight: 550; }
[data-testid="stCaptionContainer"] p { font-size: .86rem; }
[data-testid="stPopoverBody"] { animation: cb-popover-in 240ms ease-out; }
@keyframes cb-popover-in { from { opacity: .88; translate: 0 4px; } to { opacity: 1; translate: 0; } }
[data-testid="stMain"] :is(h2, h3) { font-size: clamp(1.5rem, 2vw, 1.75rem); }
[data-testid="stMetricLabel"] p { white-space: normal; overflow: visible; text-overflow: clip; color: var(--cb-muted); }
[data-testid="stMetricValue"] { font-size: clamp(2rem, 3vw, 2.5rem); font-weight: 680; color: var(--cb-text); }
[data-testid="stNumberInput"]:has(input[step="50"]) button[data-testid^="stNumberInputStep"] {
    width: 1.75rem; min-width: 1.75rem; padding-inline: .35rem; }
[data-testid="stNumberInput"]:has(input[step="50"]) button[data-testid^="stNumberInputStep"] svg { display: none; }
[data-testid="stNumberInput"]:has(input[step="50"]) button[data-testid^="stNumberInputStep"]::after {
    content: ""; display: block; width: .42rem; height: .42rem; border: solid currentColor;
    border-width: 0 .12rem .12rem 0; transform: translateY(-.12rem) rotate(45deg); }
[data-testid="stNumberInput"]:has(input[step="50"]) button[data-testid="stNumberInputStepUp"]::after {
    transform: translateY(.12rem) rotate(225deg); }
[class*="st-key-category_picker_"] [data-baseweb="select"] > div { border-color: #416164; }
[role="listbox"] [role="option"][aria-selected="true"] { background-color: #213c3d; color: #c8eee8; }
[data-testid="stForm"] { border: 0; padding: 0; }
.cb-brand { display: flex; align-items: center; gap: .65rem; color: var(--cb-text);
    font-size: 1.15rem; font-weight: 750; margin: .4rem 0 .9rem; }
.cb-brand span { display: grid; place-items: center; color: #0F141B; background: var(--cb-teal);
    width: 1.9rem; height: 1.9rem; border-radius: 7px; font-size: .82rem; }
.cb-heading { margin-bottom: .3rem; }
.cb-heading h1, .cb-hero h1 { margin: 0; padding: 0; letter-spacing: -.04em; line-height: 1.12; }
.cb-heading h1 { font-size: clamp(1.9rem, 3.6vw, 2.75rem); }
.cb-heading p, .cb-hero p { margin: .45rem 0 0; color: var(--cb-muted); max-width: 68ch; }
.cb-kicker { color: var(--cb-teal); font-size: .8rem; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; }
.cb-hero { padding: clamp(1.25rem, 3vw, 2.5rem) 0 .9rem; }
.cb-hero h1 { font-size: clamp(2.15rem, 4.8vw, 4rem); max-width: 24ch; }
.cb-stage { border-top: 1px solid var(--cb-border); padding-top: .65rem; }
.cb-stage h2, .cb-section h2 { padding: 0; font-size: 1.26rem; color: var(--cb-text); }
.cb-stage p, .cb-section p { color: var(--cb-muted); margin: .25rem 0 .35rem; }
.cb-insight { background: var(--cb-surface); border-left: 3px solid var(--cb-teal);
    color: var(--cb-text); padding: .65rem .85rem; border-radius: 5px; }
.cb-rank { display: flex; align-items: center; gap: .55rem; min-height: 2.2rem;
    font-weight: 600; overflow-wrap: anywhere; }
.cb-rank b { flex: 0 0 1.6rem; height: 1.6rem; display: grid; place-items: center;
    border-radius: 5px; background: var(--cb-surface); color: var(--cb-muted); font-size: .8rem; }
.cb-legend { display: flex; justify-content: space-between; gap: .65rem; flex-wrap: wrap;
    color: var(--cb-muted); font-size: .9rem; margin: .45rem 0 .12rem; }
.cb-dot { display: inline-block; width: .68rem; height: .68rem; border-radius: 50%; margin-right: .3rem; }
@media (max-width: 680px) { .block-container { padding-top: 2rem; } }
@media (prefers-reduced-motion: reduce) {
    [data-testid="stMain"] button, [data-testid="stMain"] [data-baseweb],
    [data-testid="stPopoverBody"] [data-baseweb] { transition: none !important; }
    [data-testid="stPopoverBody"] { animation: none !important; }
    [data-testid="stMain"] button:active { transform: none !important; }
}
</style>
"""
