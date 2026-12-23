# -*- coding: utf-8 -*-
"""
ALFRA QUANT — Shared Design System (Fútbol · NBA/NCAAB · NFL/NCAAF)
Monochrome obsidian slate canvas, crisp tabular numerals, restrained semantic accents,
and responsive flexbox/grid components inspired by modern quant sports terminals.
"""

import html as _html
import re as _re
import streamlit as st


def render_html(html_str: str) -> None:
    """Safely render HTML in Streamlit without CommonMark indented-code-block quirks."""
    compact = "\n".join(line.strip() for line in html_str.strip().splitlines() if line.strip())
    st.markdown(compact, unsafe_allow_html=True)


def escape_txt(val: object) -> str:
    return _html.escape(str(val or ""), quote=True)


def popover_or_expander(label: str):
    """Return st.popover when supported (Streamlit >= 1.33), else st.expander."""
    if hasattr(st, "popover"):
        return st.popover(label, use_container_width=True)
    return st.expander(label, expanded=False)


def inject_alfra_theme(
    accent_hex: str = "#10b981",
    accent_rgb: str = "16, 185, 129",
    primary_text_hex: str = "#04120c",
) -> None:
    """Inject the unified ALFRA QUANT dark design system CSS."""
    css = f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=JetBrains+Mono:wght@500;600;700&display=swap');

:root {{
    --aq-bg: #090d16;
    --aq-surface: #0f1623;
    --aq-surface-2: #141d2e;
    --aq-surface-inset: #0a101b;
    --aq-border: rgba(148, 163, 184, 0.14);
    --aq-border-strong: rgba(148, 163, 184, 0.26);
    --aq-text: #f8fafc;
    --aq-text-2: #cbd5e1;
    --aq-muted: #94a3b8;
    --aq-dim: #64748b;
    --aq-emerald: #10b981;
    --aq-amber: #f59e0b;
    --aq-rose: #f43f5e;
    --aq-sky: #38bdf8;
    --aq-violet: #818cf8;
    --aq-accent: {accent_hex};
    --aq-accent-rgb: {accent_rgb};
    --aq-primary-fg: {primary_text_hex};
}}

/* Global Canvas & Typography */
html, body, .stApp, .main {{
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif !important;
    background: var(--aq-bg) !important;
    color: var(--aq-text) !important;
    -webkit-font-smoothing: antialiased;
}}

.block-container {{
    padding: 3.1rem 1.4rem 2.5rem 1.4rem !important;
    max-width: 1420px !important;
}}

header[data-testid="stHeader"] {{
    background: rgba(9, 13, 22, 0.82) !important;
    backdrop-filter: blur(10px) !important;
    border-bottom: 1px solid rgba(148, 163, 184, 0.08) !important;
}}

h1, h2, h3, h4 {{
    font-family: 'Inter', sans-serif !important;
    letter-spacing: -0.025em !important;
    color: var(--aq-text) !important;
}}
h2 {{ font-size: 1.25rem !important; font-weight: 700 !important; }}
h3 {{ font-size: 1.04rem !important; font-weight: 700 !important; margin-top: 0.6rem !important; }}
h4 {{ font-size: 0.94rem !important; font-weight: 600 !important; }}
p, li {{ color: var(--aq-text-2); }}

/* Compact vertical rhythm */
div[data-testid="stVerticalBlock"] > div {{
    gap: 0.65rem;
}}
hr {{
    border-color: var(--aq-border) !important;
    margin: 0.9rem 0 !important;
}}

/* Sidebar */
section[data-testid="stSidebar"] {{
    background: #070b13 !important;
    border-right: 1px solid var(--aq-border) !important;
}}

/* Masthead */
.aq-masthead {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 10px 16px;
    margin-bottom: 6px;
    background: var(--aq-surface);
    border: 1px solid var(--aq-border);
    border-radius: 12px;
}}
.aq-brand {{
    display: flex;
    align-items: center;
    gap: 10px;
    min-width: 0;
}}
.aq-brand-mark {{
    width: 28px;
    height: 28px;
    border-radius: 8px;
    background: rgba(var(--aq-accent-rgb), 0.14);
    border: 1px solid rgba(var(--aq-accent-rgb), 0.36);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    color: var(--aq-accent);
    font-family: 'JetBrains Mono', monospace;
    font-weight: 700;
    font-size: 0.85rem;
    flex-shrink: 0;
}}
.aq-brand-name {{
    font-size: 1.02rem;
    font-weight: 800;
    letter-spacing: -0.02em;
    color: var(--aq-text);
    white-space: nowrap;
}}
.aq-brand-sep {{
    color: var(--aq-dim);
    font-size: 0.85rem;
}}
.aq-brand-sub {{
    color: var(--aq-muted);
    font-size: 0.8rem;
    font-weight: 500;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
}}
.aq-status-pill {{
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 4px 10px;
    border-radius: 999px;
    background: rgba(16, 185, 129, 0.1);
    border: 1px solid rgba(16, 185, 129, 0.25);
    color: #6ee7b7;
    font-family: 'JetBrains Mono', monospace;
    font-size: 0.68rem;
    font-weight: 600;
    letter-spacing: 0.04em;
    white-space: nowrap;
    flex-shrink: 0;
}}
.aq-dot {{
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: #10b981;
    display: inline-block;
}}

/* Buttons & Popovers */
div[data-testid="stButton"] > button,
div[data-testid="stDownloadButton"] > button,
div[data-testid="stPopover"] > button {{
    min-height: 36px !important;
    height: 36px !important;
    padding: 0 12px !important;
    border-radius: 8px !important;
    font-size: 0.8rem !important;
    font-weight: 600 !important;
    letter-spacing: -0.005em !important;
    border: 1px solid var(--aq-border) !important;
    background: var(--aq-surface) !important;
    color: var(--aq-text-2) !important;
    transition: background 0.14s ease, border-color 0.14s ease, color 0.14s ease !important;
    white-space: nowrap !important;
    overflow: hidden !important;
    text-overflow: ellipsis !important;
}}
div[data-testid="stButton"] > button:hover,
div[data-testid="stDownloadButton"] > button:hover,
div[data-testid="stPopover"] > button:hover {{
    background: var(--aq-surface-2) !important;
    border-color: var(--aq-border-strong) !important;
    color: var(--aq-text) !important;
}}
div[data-testid="stButton"] > button[kind="primary"],
div[data-testid="stButton"] > button[data-testid="baseButton-primary"] {{
    background: var(--aq-accent) !important;
    border-color: var(--aq-accent) !important;
    color: var(--aq-primary-fg) !important;
    font-weight: 700 !important;
}}
div[data-testid="stButton"] > button[kind="primary"] p,
div[data-testid="stButton"] > button[data-testid="baseButton-primary"] p {{
    color: var(--aq-primary-fg) !important;
    font-weight: 700 !important;
}}
div[data-testid="stButton"] > button[kind="primary"]:hover,
div[data-testid="stButton"] > button[data-testid="baseButton-primary"]:hover {{
    filter: brightness(1.08);
}}

/* Inputs */
div[data-testid="stDateInput"] input,
div[data-testid="stNumberInput"] input,
div[data-testid="stTextInput"] input {{
    background: var(--aq-surface) !important;
    border: 1px solid var(--aq-border) !important;
    border-radius: 8px !important;
    color: var(--aq-text) !important;
    font-family: 'JetBrains Mono', 'Inter', monospace !important;
    font-size: 0.82rem !important;
    min-height: 36px !important;
    height: 36px !important;
}}
div[data-baseweb="select"] > div {{
    background: var(--aq-surface) !important;
    border: 1px solid var(--aq-border) !important;
    border-radius: 8px !important;
    color: var(--aq-text) !important;
}}

/* Segmented Horizontal Radio */
div[data-testid="stRadio"] > div[role="radiogroup"] {{
    display: inline-flex !important;
    flex-wrap: wrap !important;
    gap: 4px !important;
    background: var(--aq-surface) !important;
    border: 1px solid var(--aq-border) !important;
    border-radius: 9px !important;
    padding: 3px !important;
}}
div[data-testid="stRadio"] > div[role="radiogroup"] > label {{
    margin: 0 !important;
    padding: 4px 11px !important;
    border-radius: 6px !important;
    background: transparent !important;
    border: 1px solid transparent !important;
    cursor: pointer !important;
    transition: background 0.14s ease !important;
}}
div[data-testid="stRadio"] > div[role="radiogroup"] > label > div:first-child {{
    display: none !important;
}}
div[data-testid="stRadio"] > div[role="radiogroup"] > label p {{
    font-size: 0.78rem !important;
    font-weight: 600 !important;
    color: var(--aq-muted) !important;
    margin: 0 !important;
}}
div[data-testid="stRadio"] > div[role="radiogroup"] > label:has(input:checked) {{
    background: rgba(var(--aq-accent-rgb), 0.15) !important;
    border-color: rgba(var(--aq-accent-rgb), 0.38) !important;
}}
div[data-testid="stRadio"] > div[role="radiogroup"] > label:has(input:checked) p {{
    color: var(--aq-text) !important;
}}

/* Tabs — Sleek Underline + Pill Hybrid */
div[data-testid="stTabs"] [role="tablist"] {{
    gap: 4px !important;
    background: var(--aq-surface) !important;
    padding: 4px !important;
    border-radius: 10px !important;
    border: 1px solid var(--aq-border) !important;
    overflow-x: auto !important;
    flex-wrap: nowrap !important;
    scrollbar-width: thin !important;
}}
div[data-testid="stTabs"] button[role="tab"] {{
    border-radius: 7px !important;
    padding: 7px 13px !important;
    font-size: 0.8rem !important;
    font-weight: 600 !important;
    color: var(--aq-muted) !important;
    background: transparent !important;
    border: 1px solid transparent !important;
    white-space: nowrap !important;
    transition: all 0.14s ease !important;
    flex-shrink: 0 !important;
}}
div[data-testid="stTabs"] button[role="tab"]:hover {{
    color: var(--aq-text) !important;
    background: rgba(148, 163, 184, 0.07) !important;
}}
div[data-testid="stTabs"] button[role="tab"][aria-selected="true"] {{
    color: var(--aq-text) !important;
    background: rgba(var(--aq-accent-rgb), 0.14) !important;
    border: 1px solid rgba(var(--aq-accent-rgb), 0.38) !important;
}}
div[data-testid="stTabs"] [data-baseweb="tab-highlight"] {{
    display: none !important;
}}
div[data-testid="stTabs"] [data-baseweb="tab-border"] {{
    display: none !important;
}}

/* KPI Executive Strip */
.aq-kpi-grid {{
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 10px;
    margin: 4px 0 8px 0;
}}
.aq-kpi {{
    background: var(--aq-surface);
    border: 1px solid var(--aq-border);
    border-left: 3px solid var(--aq-border-strong);
    border-radius: 10px;
    padding: 12px 14px;
    display: flex;
    flex-direction: column;
    gap: 3px;
    min-width: 0;
}}
.aq-kpi--emerald {{ border-left-color: var(--aq-emerald); }}
.aq-kpi--amber {{ border-left-color: var(--aq-amber); }}
.aq-kpi--rose {{ border-left-color: var(--aq-rose); }}
.aq-kpi--sky {{ border-left-color: var(--aq-sky); }}
.aq-kpi--violet {{ border-left-color: var(--aq-violet); }}
.aq-kpi-label {{
    font-size: 0.68rem;
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: var(--aq-dim);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
}}
.aq-kpi-value {{
    font-family: 'JetBrains Mono', monospace;
    font-variant-numeric: tabular-nums;
    font-size: 1.28rem;
    font-weight: 700;
    line-height: 1.2;
    color: var(--aq-text);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
}}
.aq-kpi--emerald .aq-kpi-value {{ color: #6ee7b7; }}
.aq-kpi--amber .aq-kpi-value {{ color: #fcd34d; }}
.aq-kpi--rose .aq-kpi-value {{ color: #fda4af; }}
.aq-kpi--sky .aq-kpi-value {{ color: #7dd3fc; }}
.aq-kpi-sub {{
    font-size: 0.74rem;
    color: var(--aq-muted);
    line-height: 1.25;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
}}

/* Section Header */
.aq-section-hdr {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 8px;
    padding: 8px 0 6px 0;
    border-bottom: 1px solid var(--aq-border);
    margin: 4px 0 10px 0;
}}
.aq-section-title {{
    font-size: 0.98rem;
    font-weight: 700;
    color: var(--aq-text);
    letter-spacing: -0.015em;
}}
.aq-section-sub {{
    font-size: 0.76rem;
    color: var(--aq-muted);
    margin-top: 2px;
}}

/* Badges */
.aq-badge {{
    display: inline-flex;
    align-items: center;
    gap: 4px;
    padding: 2px 8px;
    border-radius: 6px;
    font-size: 0.67rem;
    font-weight: 700;
    letter-spacing: 0.03em;
    text-transform: uppercase;
    white-space: nowrap;
    border: 1px solid transparent;
    flex-shrink: 0;
}}
.aq-badge--emerald, .aq-badge--hit {{
    background: rgba(16, 185, 129, 0.13);
    color: #6ee7b7;
    border-color: rgba(16, 185, 129, 0.28);
}}
.aq-badge--rose, .aq-badge--miss {{
    background: rgba(244, 63, 94, 0.13);
    color: #fda4af;
    border-color: rgba(244, 63, 94, 0.28);
}}
.aq-badge--amber, .aq-badge--live {{
    background: rgba(245, 158, 11, 0.14);
    color: #fcd34d;
    border-color: rgba(245, 158, 11, 0.3);
}}
.aq-badge--sky, .aq-badge--pending {{
    background: rgba(56, 189, 248, 0.12);
    color: #7dd3fc;
    border-color: rgba(56, 189, 248, 0.24);
}}
.aq-badge--default, .aq-badge--void {{
    background: rgba(148, 163, 184, 0.12);
    color: #cbd5e1;
    border-color: rgba(148, 163, 184, 0.22);
}}

/* League Badges */
.aq-lg-soccer {{ background: rgba(16, 185, 129, 0.14); color: #6ee7b7; border-color: rgba(16, 185, 129, 0.25); }}
.aq-lg-nba, .badge-nba {{ background: rgba(249, 115, 22, 0.16); color: #fdba74; border: 1px solid rgba(249, 115, 22, 0.32); padding: 2px 7px; border-radius: 5px; font-size: 0.66rem; font-weight: 700; }}
.aq-lg-ncaab, .badge-ncaab {{ background: rgba(59, 130, 246, 0.16); color: #93c5fd; border: 1px solid rgba(59, 130, 246, 0.32); padding: 2px 7px; border-radius: 5px; font-size: 0.66rem; font-weight: 700; }}
.aq-lg-nfl, .badge-nfl {{ background: rgba(14, 165, 233, 0.16); color: #7dd3fc; border: 1px solid rgba(14, 165, 233, 0.32); padding: 2px 7px; border-radius: 5px; font-size: 0.66rem; font-weight: 700; }}
.aq-lg-ncaaf, .badge-ncaaf {{ background: rgba(139, 92, 246, 0.16); color: #c4b5fd; border: 1px solid rgba(139, 92, 246, 0.32); padding: 2px 7px; border-radius: 5px; font-size: 0.66rem; font-weight: 700; }}

/* Match Cards Grid */
.aq-cards-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(305px, 1fr));
    gap: 10px;
    margin: 6px 0 14px 0;
    align-items: stretch;
}}
.aq-cards-grid--4 {{
    grid-template-columns: repeat(4, minmax(0, 1fr));
}}
@media (max-width: 1100px) {{
    .aq-cards-grid--4 {{
        grid-template-columns: repeat(2, minmax(0, 1fr));
    }}
}}
.aq-card {{
    background: var(--aq-surface);
    border: 1px solid var(--aq-border);
    border-left: 3px solid var(--aq-dim);
    border-radius: 10px;
    padding: 12px 14px;
    display: flex;
    flex-direction: column;
    gap: 8px;
    height: 100%;
    transition: border-color 0.14s ease, transform 0.14s ease;
}}
.aq-card:hover {{
    border-color: var(--aq-border-strong);
}}
.aq-card--hit {{ border-left-color: var(--aq-emerald); }}
.aq-card--miss {{ border-left-color: var(--aq-rose); }}
.aq-card--live {{ border-left-color: var(--aq-amber); }}
.aq-card--pending {{ border-left-color: var(--aq-sky); }}
.aq-card--void {{ border-left-color: var(--aq-dim); }}

.aq-card-top {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
}}
.aq-card-left-meta {{
    display: flex;
    align-items: center;
    gap: 6px;
    flex: 1;
    min-width: 0;
    overflow: hidden;
}}
.aq-card-left-meta .aq-badge {{
    max-width: 145px;
    overflow: hidden;
    text-overflow: ellipsis;
    flex-shrink: 1;
}}
.aq-time {{
    font-family: 'JetBrains Mono', monospace;
    font-size: 0.7rem;
    color: var(--aq-muted);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    min-width: 0;
}}
.aq-card-title {{
    font-size: 0.92rem;
    font-weight: 700;
    color: var(--aq-text);
    line-height: 1.28;
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    gap: 8px;
}}
.aq-score {{
    font-family: 'JetBrains Mono', monospace;
    font-size: 0.84rem;
    font-weight: 700;
    color: var(--aq-text);
    white-space: nowrap;
}}
.aq-pick-box {{
    background: var(--aq-surface-inset);
    border: 1px solid rgba(148, 163, 184, 0.1);
    border-radius: 7px;
    padding: 8px 10px;
    display: flex;
    flex-direction: column;
    gap: 5px;
}}
.aq-pick-row {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
}}
.aq-pick-name {{
    font-size: 0.8rem;
    font-weight: 600;
    color: var(--aq-text);
    line-height: 1.25;
}}
.aq-odds-pill {{
    font-family: 'JetBrains Mono', monospace;
    font-size: 0.73rem;
    font-weight: 700;
    color: #fcd34d;
    background: rgba(245, 158, 11, 0.12);
    border: 1px solid rgba(245, 158, 11, 0.25);
    border-radius: 5px;
    padding: 1px 6px;
    white-space: nowrap;
    flex-shrink: 0;
}}
.aq-prob-row {{
    display: flex;
    align-items: center;
    gap: 8px;
}}
.aq-prob-track {{
    flex: 1;
    height: 4px;
    background: rgba(148, 163, 184, 0.14);
    border-radius: 999px;
    overflow: hidden;
}}
.aq-prob-fill {{
    height: 100%;
    border-radius: 999px;
    background: var(--aq-emerald);
}}
.aq-prob-fill--mid {{ background: var(--aq-sky); }}
.aq-prob-fill--low {{ background: var(--aq-amber); }}
.aq-prob-num {{
    font-family: 'JetBrains Mono', monospace;
    font-size: 0.72rem;
    font-weight: 700;
    color: var(--aq-text-2);
    white-space: nowrap;
}}
.aq-card-foot {{
    display: flex;
    flex-direction: column;
    gap: 2px;
    font-size: 0.72rem;
    color: var(--aq-muted);
    line-height: 1.3;
}}
.aq-card-stat {{
    color: var(--aq-text-2);
    font-family: 'Inter', sans-serif;
}}

/* Matchup Detail Header */
.aq-match-hdr {{
    background: var(--aq-surface);
    border: 1px solid var(--aq-border);
    border-left: 3px solid var(--aq-accent);
    border-radius: 10px;
    padding: 14px 16px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 10px;
    margin-bottom: 10px;
}}

/* Expanders & Alerts & Dataframes */
div[data-testid="stExpander"] {{
    background: var(--aq-surface) !important;
    border: 1px solid var(--aq-border) !important;
    border-radius: 10px !important;
    overflow: hidden !important;
}}
div[data-testid="stExpander"] summary {{
    font-size: 0.84rem !important;
    font-weight: 600 !important;
    color: var(--aq-text) !important;
    padding: 9px 14px !important;
}}
div[data-testid="stAlert"] {{
    background: var(--aq-surface) !important;
    border: 1px solid var(--aq-border) !important;
    border-radius: 9px !important;
    font-size: 0.82rem !important;
}}
div[data-testid="stMetric"] {{
    background: var(--aq-surface) !important;
    border: 1px solid var(--aq-border) !important;
    border-radius: 10px !important;
    padding: 10px 14px !important;
}}
div[data-testid="stMetric"] [data-testid="stMetricValue"] {{
    font-family: 'JetBrains Mono', monospace !important;
    font-variant-numeric: tabular-nums !important;
    font-size: 1.3rem !important;
}}
div[data-testid="stDataFrame"] {{
    border: 1px solid var(--aq-border) !important;
    border-radius: 10px !important;
    overflow: hidden !important;
}}

/* Legacy Class Normalization (keeps deep tabs clean & cohesive) */
.hero-banner {{
    background: var(--aq-surface) !important;
    border: 1px solid var(--aq-border) !important;
    border-left: 3px solid var(--aq-accent) !important;
    border-radius: 10px !important;
    padding: 14px 18px !important;
    margin-bottom: 10px !important;
}}
.metric-card {{
    background: var(--aq-surface) !important;
    border: 1px solid var(--aq-border) !important;
    border-radius: 10px !important;
    padding: 12px 14px !important;
    box-shadow: none !important;
    transition: border-color 0.14s ease !important;
}}
.metric-card:hover {{
    border-color: var(--aq-border-strong) !important;
}}
.prob-val {{ color: #6ee7b7; font-family: 'JetBrains Mono', monospace; font-weight: 700; }}
.odds-val {{ color: #fcd34d; font-family: 'JetBrains Mono', monospace; font-weight: 700; }}

/* Mobile Responsiveness */
@media (max-width: 960px) {{
    .aq-kpi-grid {{
        grid-template-columns: repeat(2, minmax(0, 1fr));
    }}
}}
@media (max-width: 640px) {{
    .block-container {{
        padding: 3.1rem 0.7rem 2rem 0.7rem !important;
    }}
    .aq-masthead {{
        padding: 8px 12px;
    }}
    .aq-brand-sep, .aq-brand-sub {{
        display: none;
    }}
    .aq-kpi-grid {{
        grid-template-columns: repeat(2, minmax(0, 1fr));
        gap: 8px;
    }}
    .aq-kpi {{
        padding: 10px 11px;
    }}
    .aq-kpi-value {{
        font-size: 1.08rem;
    }}
    .aq-cards-grid, .aq-cards-grid--4 {{
        grid-template-columns: 1fr;
    }}
}}
</style>
"""
    st.markdown(css, unsafe_allow_html=True)


def render_masthead(
    subtitle: str = "Terminal Cuantitativo Deportivo",
    status_pill: str = "AUTOAPRENDIZAJE ACTIVO · CDMX",
    mark: str = "AQ",
) -> None:
    render_html(f"""
<div class="aq-masthead">
    <div class="aq-brand">
        <span class="aq-brand-mark">{escape_txt(mark)}</span>
        <span class="aq-brand-name">ALFRA QUANT</span>
        <span class="aq-brand-sep">|</span>
        <span class="aq-brand-sub">{escape_txt(subtitle)}</span>
    </div>
    <span class="aq-status-pill"><span class="aq-dot"></span>{escape_txt(status_pill)}</span>
</div>
""")


def render_kpi_strip(cards: list) -> None:
    """
    Render a sleek responsive 4-KPI executive strip.
    Each card dict supports: label, value, sub, tone ('default'|'emerald'|'amber'|'rose'|'sky'|'violet').
    """
    cols = max(1, min(len(cards), 4))
    items = []
    for c in cards:
        tone = c.get("tone", "default")
        tone_cls = f" aq-kpi--{tone}" if tone in ("emerald", "amber", "rose", "sky", "violet") else ""
        items.append(f"""
<div class="aq-kpi{tone_cls}">
    <div class="aq-kpi-label">{escape_txt(c.get('label', ''))}</div>
    <div class="aq-kpi-value">{escape_txt(c.get('value', ''))}</div>
    <div class="aq-kpi-sub">{escape_txt(c.get('sub', ''))}</div>
</div>
""")
    grid_style = "" if len(cards) == 4 else f' style="grid-template-columns: repeat({cols}, minmax(0, 1fr));"'
    render_html(f'<div class="aq-kpi-grid"{grid_style}>{"".join(items)}</div>')


def render_section_header(
    title: str,
    subtitle: str = "",
    right_badge: str = "",
    right_tone: str = "default",
) -> None:
    right_html = ""
    if right_badge:
        t = right_tone if right_tone in ("emerald", "amber", "rose", "sky", "default") else "default"
        right_html = f'<span class="aq-badge aq-badge--{t}">{escape_txt(right_badge)}</span>'
    sub_html = f'<div class="aq-section-sub">{escape_txt(subtitle)}</div>' if subtitle else ""
    render_html(f"""
<div class="aq-section-hdr">
    <div>
        <div class="aq-section-title">{escape_txt(title)}</div>
        {sub_html}
    </div>
    {right_html}
</div>
""")


def render_match_card(
    league: str,
    time_cdmx: str,
    match_title: str,
    status_label: str,
    status_tone: str,
    pick_text: str,
    prob_pct: float,
    odds_text: str,
    meta_line: str = "",
    stat_line: str = "",
    score_text: str = "",
    league_class: str = "aq-lg-soccer",
) -> str:
    """Return compact HTML for one redesigned match card."""
    tone = status_tone if status_tone in ("hit", "miss", "live", "pending", "void") else "pending"
    p_clamped = max(0.0, min(100.0, float(prob_pct or 0.0)))
    fill_cls = "aq-prob-fill" if p_clamped >= 75 else ("aq-prob-fill aq-prob-fill--mid" if p_clamped >= 62 else "aq-prob-fill aq-prob-fill--low")
    score_html = f'<span class="aq-score">{escape_txt(score_text)}</span>' if score_text and score_text != "vs" else ""
    odds_html = f'<span class="aq-odds-pill">{escape_txt(odds_text)}</span>' if odds_text else ""
    meta_html = f'<div>{escape_txt(meta_line)}</div>' if meta_line else ""
    stat_html = f'<div class="aq-card-stat">{escape_txt(stat_line)}</div>' if stat_line else ""
    prob_bar_html = ""
    if p_clamped > 0:
        prob_bar_html = (
            f'<div class="aq-prob-row">'
            f'<div class="aq-prob-track"><div class="{fill_cls}" style="width: {p_clamped:.1f}%;"></div></div>'
            f'<span class="aq-prob-num">{p_clamped:.1f}%</span>'
            f'</div>'
        )
    html_block = f"""
<div class="aq-card aq-card--{tone}">
    <div class="aq-card-top">
        <div class="aq-card-left-meta">
            <span class="aq-badge {escape_txt(league_class)}">{escape_txt(league)}</span>
            <span class="aq-time">{escape_txt(time_cdmx)}</span>
        </div>
        <span class="aq-badge aq-badge--{tone}">{escape_txt(status_label)}</span>
    </div>
    <div class="aq-card-title">
        <span>{escape_txt(match_title)}</span>
        {score_html}
    </div>
    <div class="aq-pick-box">
        <div class="aq-pick-row">
            <span class="aq-pick-name">{escape_txt(pick_text)}</span>
            {odds_html}
        </div>
        {prob_bar_html}
    </div>
    <div class="aq-card-foot">
        {meta_html}
        {stat_html}
    </div>
</div>
"""
    return " ".join(line.strip() for line in html_block.strip().splitlines() if line.strip())


def render_cards_grid(cards_html: list, columns: int = 0) -> None:
    if not cards_html:
        return
    joined = "".join(c.strip() for c in cards_html if c)
    cls = "aq-cards-grid aq-cards-grid--4" if columns == 4 else "aq-cards-grid"
    render_html(f'<div class="{cls}">{joined}</div>')


def strip_html_tags(text: str) -> str:
    return _re.sub(r"<[^>]+>", "", str(text or "")).strip()
