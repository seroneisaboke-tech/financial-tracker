"""Custom look for the Streamlit app: animated statement button and checkbox.

The CSS is scoped so it only touches the statement download button (key
"statement_dl") and Streamlit checkboxes. Colours of the page itself come from
.streamlit/config.toml.

Statement button
    From Uiverse.io by barisdogansutcu
    The original is a <button> with a ".docs" label and a sliding ".download"
    pane. Streamlit draws its own <button>, so the two layers are drawn with the
    button's ::before (label panel) and ::after (green pane with the arrow).

Checkbox
    From Uiverse.io by Gautammsharma - https://uiverse.io/Gautammsharma/massive-rabbit-40
    MIT License, Copyright (c) Gautammsharma (Gautam Sharma)
"""

from __future__ import annotations

import streamlit as st

STATEMENT_BUTTON_KEY = "statement_dl"

_ARROW = (
    "data:image/svg+xml,"
    "%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' width='24' height='24' "
    "stroke='white' stroke-width='2' fill='none' stroke-linecap='round' stroke-linejoin='round'%3E"
    "%3Cpath d='M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4'/%3E"
    "%3Cpolyline points='7 10 12 15 17 10'/%3E%3Cline x1='12' y1='15' x2='12' y2='3'/%3E%3C/svg%3E"
)

CSS = f"""
/* ---- Statement download button (Uiverse.io by barisdogansutcu) ---- */
.st-key-{STATEMENT_BUTTON_KEY} {{
  padding-bottom: 3rem; /* room for the pane that slides out below the button */
}}
.st-key-{STATEMENT_BUTTON_KEY} button {{
  position: relative;
  z-index: 1;
  border-width: 0 !important;
  background: transparent !important;
  color: white !important;
  font-size: 15px;
  font-weight: 600;
  cursor: pointer;
  border-radius: 4px;
  min-height: 40px;
  padding: 0 10px;
  box-shadow: none;
  transition: box-shadow 0.5s cubic-bezier(0.77, 0, 0.175, 1);
}}
.st-key-{STATEMENT_BUTTON_KEY} button p,
.st-key-{STATEMENT_BUTTON_KEY} button span {{
  color: white !important;
  font-weight: 600;
}}
/* the dark label panel (".docs") */
.st-key-{STATEMENT_BUTTON_KEY} button::before {{
  content: "";
  position: absolute;
  inset: 0;
  z-index: -1;
  border-radius: 4px;
  background-color: #242a35;
  border: solid 1px #e8e8e82d;
}}
/* the green pane with the arrow (".download") */
.st-key-{STATEMENT_BUTTON_KEY} button::after {{
  content: "";
  position: absolute;
  inset: 0;
  max-width: 90%;
  margin: 0 auto;
  z-index: -2;
  border-radius: 4px;
  transform: translateY(0%);
  background-color: #01e056;
  background-image: url("{_ARROW}");
  background-repeat: no-repeat;
  background-size: 24px 24px;
  background-position: center 50%;
  border: solid 1px #01e0572d;
  transition: all 0.5s cubic-bezier(0.77, 0, 0.175, 1);
  animation: statement-docs 1s infinite;
}}
.st-key-{STATEMENT_BUTTON_KEY} button:hover,
.st-key-{STATEMENT_BUTTON_KEY} button:focus,
.st-key-{STATEMENT_BUTTON_KEY} button:active {{
  background: transparent !important;
  color: white !important;
  border-width: 0 !important;
  box-shadow:
    rgba(0, 0, 0, 0.25) 0px 54px 55px,
    rgba(0, 0, 0, 0.12) 0px -12px 30px,
    rgba(0, 0, 0, 0.12) 0px 4px 6px,
    rgba(0, 0, 0, 0.17) 0px 12px 13px,
    rgba(0, 0, 0, 0.09) 0px -3px 5px;
}}
.st-key-{STATEMENT_BUTTON_KEY} button:hover::after {{
  transform: translateY(100%);
}}
@keyframes statement-docs {{
  0%   {{ background-position: center 50%; }}
  50%  {{ background-position: center calc(50% - 3px); }}
  100% {{ background-position: center 50%; }}
}}

/* ---- Checkbox (Uiverse.io by Gautammsharma) ---- */
[data-testid="stCheckbox"] label {{
  display: flex;
  align-items: center;
  font-size: 16px;
  color: #6a6a6a; /* slightly darker than #777 so it is easy to read */
  cursor: pointer;
}}
[data-testid="stCheckbox"] label p {{
  color: #6a6a6a;
  font-size: 16px;
}}
[data-testid="stCheckbox"] span:has(+ input[type="checkbox"]) {{
  position: relative;
  display: inline-block;
  box-sizing: content-box;
  width: 20px !important;
  height: 20px !important;
  margin-right: 12px;
  border: 2px solid #454B00 !important;
  border-radius: 4px !important;
  background: transparent !important;
  background-image: none !important;
  transition: all 0.3s;
}}
[data-testid="stCheckbox"] span:has(+ input[type="checkbox"]) > * {{
  display: none !important; /* hide Streamlit's own tick; ours is drawn below */
}}
[data-testid="stCheckbox"] label:has(input[type="checkbox"]:checked) span:has(+ input[type="checkbox"]) {{
  background-color: #2F3300 !important;
  border-color: #454B00 !important;
}}
[data-testid="stCheckbox"] label:has(input[type="checkbox"]:checked) span:has(+ input[type="checkbox"])::after {{
  content: "";
  position: absolute;
  top: 2px;
  left: 6px;
  width: 4px;
  height: 10px;
  border: solid white;
  border-width: 0 2px 2px 0;
  transform: rotate(45deg);
}}
[data-testid="stCheckbox"] label:has(input[type="checkbox"]:focus) span:has(+ input[type="checkbox"]) {{
  box-shadow: 0 0 0 2px #dfec5065;
}}
[data-testid="stCheckbox"] label:hover span:has(+ input[type="checkbox"]) {{
  border-color: #C3CF34 !important;
}}
[data-testid="stCheckbox"] label:has(input[type="checkbox"]:disabled) span:has(+ input[type="checkbox"]) {{
  opacity: 0.5;
  cursor: not-allowed;
}}
"""


# Polish that looks right on both light and dark themes (semi-transparent greys).
CSS_EXTRA = """
/* ---- metric cards ---- */
[data-testid="stMetric"] {
  padding: 14px 16px;
  border-radius: 12px;
  border: 1px solid rgba(127, 127, 127, 0.25);
  border-left: 4px solid #01e056;
  background: rgba(127, 127, 127, 0.07);
  min-height: 8.2rem; /* all four cards the same height, with or without the % tag */
  transition: transform 0.2s ease, box-shadow 0.2s ease;
}
[data-testid="stMetric"]:hover {
  transform: translateY(-3px);
  box-shadow: 0 10px 24px rgba(0, 0, 0, 0.14);
}

/* ---- buttons respond to hover and press ---- */
.stButton button,
[data-testid="stFormSubmitButton"] button {
  border-radius: 8px;
  transition: transform 0.15s ease, box-shadow 0.15s ease, background-color 0.2s ease;
}
.stButton button:hover,
[data-testid="stFormSubmitButton"] button:hover {
  transform: translateY(-1px);
  box-shadow: 0 6px 14px rgba(0, 0, 0, 0.16);
}
.stButton button:active,
[data-testid="stFormSubmitButton"] button:active {
  transform: translateY(0) scale(0.98);
  box-shadow: none;
}

/* ---- each tab fades in ---- */
[data-baseweb="tab-panel"] {
  animation: tab-fade-in 0.45s ease both;
}
@keyframes tab-fade-in {
  from { opacity: 0; transform: translateY(10px); }
  to   { opacity: 1; transform: translateY(0); }
}

/* ---- floating assistant, bottom right ---- */
.st-key-assistant_box {
  position: fixed;
  bottom: 1.25rem;
  right: 1.25rem;
  z-index: 1000;
  width: auto !important;
}
.st-key-assistant_box button {
  border-radius: 999px;
  padding: 0.6rem 1.1rem;
  font-weight: 600;
  box-shadow: 0 8px 22px rgba(0, 0, 0, 0.22);
  background: #0b7a3b;
  color: white;
  border: 0;
  transition: transform 0.15s ease, box-shadow 0.15s ease;
}
.st-key-assistant_box button:hover {
  transform: translateY(-2px);
  box-shadow: 0 12px 28px rgba(0, 0, 0, 0.28);
  color: white;
}
[data-testid="stPopoverBody"] {
  max-width: min(440px, 92vw);
  max-height: 70vh;
}

/* ---- tidier page ---- */
h1 { letter-spacing: -0.02em; }
.block-container { padding-top: 2.5rem; }

@media (prefers-reduced-motion: reduce) {
  * { animation: none !important; transition: none !important; }
}
"""


def apply() -> None:
    """Add the custom CSS to the page. Call once per script run."""
    st.html(f"<style>{CSS}{CSS_EXTRA}</style>")