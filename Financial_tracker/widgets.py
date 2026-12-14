"""Animated controls, rebuilt for Streamlit (no React or extra packages needed).

HoldButton, FuseButton and CodeSlots are adapted from React Bits (https://reactbits.dev),
MIT + Commons Clause License, Copyright (c) David Haz.

The HTML, CSS and JavaScript below are fixed text written by us. Labels are set with
textContent, so nothing a user types can run as code.
"""

from __future__ import annotations

import streamlit as st
import streamlit.components.v2 as components

# ---------------------------------------------------------------- hold to delete
_HOLD_HTML = """<button type="button" class="hb">
  <span class="label"><span class="idle"></span><span class="done"></span></span>
  <span class="clip" aria-hidden="true"><span class="fill"><span class="label"><span class="idle"></span><span class="done"></span></span></span></span>
</button>"""

_HOLD_CSS = """
.hb { --p: 0; position: relative; display: inline-grid; place-items: center; height: 44px; padding: 0 22px; border: 0;
  border-radius: 14px; background: #27272a; color: #f5f5f5; font: 500 15px/1 inherit; font-family: inherit; cursor: pointer;
  user-select: none; -webkit-user-select: none; -webkit-touch-callout: none; touch-action: manipulation; margin: 4px;
  transition: transform .16s cubic-bezier(.23,1,.32,1), box-shadow .2s ease; }
.hb:focus-visible { outline: 2px solid #e5484d; outline-offset: 3px; }
.hb.holding { transform: scale(.97); box-shadow: 0 10px 32px -6px rgba(229,72,77,.7); transition: transform .16s, box-shadow 2s linear; }
.hb.finished { animation: pulse .6s cubic-bezier(.23,1,.32,1); }
@keyframes pulse { from { box-shadow: 0 0 0 0 rgba(229,72,77,.55); } to { box-shadow: 0 0 0 14px rgba(229,72,77,0); } }
.label { display: grid; place-items: center; }
.label > span { grid-area: 1 / 1; white-space: nowrap; transition: opacity .2s, filter .2s; }
.done, .hb.finished .idle { opacity: 0; filter: blur(2px); }
.hb.finished .done { opacity: 1; filter: blur(0); }
.clip { position: absolute; inset: 0; border-radius: 14px; overflow: hidden; pointer-events: none; }
.fill { position: absolute; inset: 0; display: grid; place-items: center; background: #e5484d; color: #fff;
  clip-path: inset(0 calc((1 - var(--p)) * 100%) 0 0); }
"""

_HOLD_JS = """export default ({ parentElement, data, setTriggerValue }) => {
  const b = parentElement.querySelector('button');
  b.querySelectorAll('.idle').forEach(e => e.textContent = data.label);
  b.querySelectorAll('.done').forEach(e => e.textContent = data.done);
  b.setAttribute('aria-label', data.label + '. Press and hold for 2 seconds to confirm');
  const s = b.state || (b.state = { p: 0, raf: 0, holding: false });
  const run = (to, ms) => {
    cancelAnimationFrame(s.raf);
    const from = s.p, start = performance.now();
    const step = now => {
      const t = Math.min(1, (now - start) / ms);
      s.p = from + (to - from) * t; b.style.setProperty('--p', s.p);
      if (t < 1) { s.raf = requestAnimationFrame(step); return; }
      if (to === 1 && s.holding) {
        s.holding = false; b.classList.remove('holding'); b.classList.add('finished');
        setTriggerValue('held', true);
        setTimeout(() => { b.classList.remove('finished'); run(0, 200); }, 1200);
      }
    };
    s.raf = requestAnimationFrame(step);
  };
  const begin = () => { if (s.holding || b.classList.contains('finished')) return; s.holding = true; b.classList.add('holding'); run(1, 2000); };
  const stop = () => { if (!s.holding) return; s.holding = false; b.classList.remove('holding'); run(0, 200); };
  b.onpointerdown = e => { if (e.button === 0) begin(); };
  b.onpointerup = b.onpointerleave = b.onpointercancel = b.onblur = stop;
  b.onkeydown = e => { if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); if (!e.repeat) begin(); } else if (e.key === 'Escape') stop(); };
  b.onkeyup = e => { if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); stop(); } };
  b.oncontextmenu = e => e.preventDefault();
}"""

# ---------------------------------------------------------------- fuse (undo) button
_FUSE_HTML = """<span class="fb">
  <button type="button" class="face idle"></button>
  <button type="button" class="face undo"></button>
  <svg class="rim" aria-hidden="true"><rect pathLength="1"></rect></svg>
  <span class="sr" role="status"></span>
</span>"""

_FUSE_CSS = """
.fb { position: relative; display: inline-grid; height: 44px; min-width: 170px; margin: 4px; border-radius: 22px;
  background: #27272a; color: #f5f5f5; font-size: 14px; font-weight: 500; overflow: hidden; }
.face { grid-area: 1 / 1; border: 0; background: none; color: inherit; font: inherit; padding: 0 20px; cursor: pointer;
  white-space: nowrap; border-radius: 22px; opacity: 0; visibility: hidden; filter: blur(2px);
  transition: opacity .2s, filter .2s, visibility 0s linear .2s; }
.face:focus-visible { outline: 2px solid #f5a524; outline-offset: -4px; }
.fb[data-phase=idle] .idle, .fb[data-phase=armed] .undo { opacity: 1; visibility: visible; filter: blur(0); transition-delay: 0s; }
.rim { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; opacity: 0; }
.fb[data-phase=armed] .rim { opacity: 1; }
.rim rect { x: 1px; y: 1px; width: calc(100% - 2px); height: calc(100% - 2px); rx: 21px; fill: none; stroke: #f5a524;
  stroke-width: 2px; stroke-dasharray: 1; }
.sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); }
"""

_FUSE_JS = """export default ({ parentElement, data, setTriggerValue }) => {
  const box = parentElement.querySelector('.fb'), idle = box.querySelector('.idle'), undo = box.querySelector('.undo');
  const rim = box.querySelector('rect'), status = box.querySelector('.sr');
  idle.textContent = '\\u{1F5C3} ' + data.label;
  undo.textContent = '\\u21BA Undo';
  if (!box.dataset.phase) box.dataset.phase = 'idle';
  const go = phase => { box.dataset.phase = phase; status.textContent = phase === 'armed' ? data.done + '. Undo is available.' : ''; };
  idle.onclick = () => {
    go('armed'); undo.focus();
    box.fuse = rim.animate([{ strokeDashoffset: 0 }, { strokeDashoffset: -1 }], { duration: 4000, fill: 'forwards' });
    box.fuse.onfinish = () => { go('idle'); setTriggerValue('commit', true); };
  };
  const back = () => { if (box.fuse) { box.fuse.onfinish = null; box.fuse.cancel(); } go('idle'); };
  undo.onclick = back;
  box.onkeydown = e => { if (e.key === 'Escape') back(); };
  box.onpointerenter = () => { if (box.dataset.phase === 'armed') box.fuse.pause(); };
  box.onpointerleave = () => { if (box.dataset.phase === 'armed') box.fuse.play(); };
  return () => { if (box.fuse && !box.isConnected) { box.fuse.onfinish = null; box.fuse.cancel(); } };
}"""

# ---------------------------------------------------------------- code slots
_CODE_HTML = """<div class="row">
  <input inputmode="numeric" autocomplete="off" maxlength="6" aria-label="Confirmation code">
  <span class="slot"><i></i><b></b></span><span class="slot"><i></i><b></b></span><span class="slot"><i></i><b></b></span>
  <span class="slot"><i></i><b></b></span><span class="slot"><i></i><b></b></span><span class="slot"><i></i><b></b></span>
  <span class="wash" aria-hidden="true">&#10003;</span>
</div>"""

_CODE_CSS = """
.row { position: relative; display: inline-flex; gap: 8px; margin: 4px; cursor: text; }
input { position: absolute; inset: 0; width: 100%; opacity: 0; z-index: 4; font-size: 16px; cursor: text; }
.slot { position: relative; width: 44px; height: 52px; border-radius: 12px; overflow: hidden; background: #e6efe1; }
.slot i { position: absolute; inset: 0; border-radius: inherit; background: #0b7a3b; transform: scale(0);
  transition: transform .3s cubic-bezier(.34,1.4,.64,1), background-color .2s; }
.slot b { position: absolute; inset: 0; display: grid; place-items: center; color: #fff; font-size: 22px; opacity: 0;
  transform: translateY(8px); transition: transform .3s, opacity .3s; }
.slot.full i { transform: scale(1); }
.slot.full b { opacity: 1; transform: translateY(0); }
input:focus ~ .slot.next { background: #cfe3c6; box-shadow: inset 0 0 0 2px #0b7a3b; }
.row.error { animation: shake .35s; }
.row.error .slot { background: rgba(255,59,48,.2); }
.row.error .slot i { background: #ff3b30; }
@keyframes shake { 25% { transform: translateX(-7px); } 75% { transform: translateX(7px); } }
.wash { position: absolute; inset: 0; z-index: 2; display: grid; place-items: center; background: #0b7a3b; color: #fff;
  font-size: 28px; border-radius: 12px; clip-path: inset(0 50% round 12px); transition: clip-path .3s cubic-bezier(.23,1,.32,1); }
.row.success .wash { clip-path: inset(0 0 round 12px); }
@media (prefers-reduced-motion: reduce) { .slot i, .slot b, .wash { transition: none; } .row.error { animation: none; } }
"""

_CODE_JS = """export default ({ parentElement, data, setTriggerValue }) => {
  const row = parentElement.querySelector('.row'), input = row.querySelector('input'), slots = [...row.querySelectorAll('.slot')];
  const paint = () => slots.forEach((s, i) => {
    const ch = input.value[i] || '';
    if (ch) s.querySelector('b').textContent = ch;
    s.style.transitionDelay = (i * 20) + 'ms';
    s.classList.toggle('full', !!ch);
    s.classList.toggle('next', i === Math.min(input.value.length, 5));
  });
  input.oninput = () => {
    row.classList.remove('error');
    input.value = input.value.replace(/\\D/g, '').slice(0, 6);
    paint();
    if (input.value.length === 6) { const code = input.value; setTimeout(() => setTriggerValue('code', code), 250); }
  };
  if (row.dataset.attempt !== String(data.attempt)) {   // a new result has arrived from the app
    row.dataset.attempt = String(data.attempt);
    if (data.status === 'error') { row.classList.add('error'); setTimeout(() => { input.value = ''; paint(); row.classList.remove('error'); }, 700); }
  }
  row.classList.toggle('success', data.status === 'success');
  paint();
}"""

# ---------------------------------------------------------------- Jari, the savings jar
_JAR_HTML = """<div class="box">
  <svg viewBox="0 0 240 270" role="img">
    <defs>
      <clipPath id="glass"><path d="M62 52 H178 V66 Q206 74 206 108 V232 Q206 254 184 254 H56 Q34 254 34 232 V108 Q34 74 62 66 Z"/></clipPath>
      <pattern id="coins" width="26" height="22" patternUnits="userSpaceOnUse">
        <rect width="26" height="22" fill="#f2b92f"/>
        <circle cx="7" cy="6" r="9" fill="#ffd24a" stroke="#c9971c" stroke-width="1.5"/>
        <circle cx="20" cy="17" r="9" fill="#ffd24a" stroke="#c9971c" stroke-width="1.5"/>
      </pattern>
    </defs>
    <ellipse cx="120" cy="261" rx="86" ry="7" fill="rgba(23,48,31,.14)"/>
    <g class="jar">
      <path d="M62 52 H178 V66 Q206 74 206 108 V232 Q206 254 184 254 H56 Q34 254 34 232 V108 Q34 74 62 66 Z" fill="#e3f2f7"/>
      <g clip-path="url(#glass)"><rect class="level" x="30" y="0" width="180" height="200" fill="url(#coins)"/></g>
      <path d="M62 52 H178 V66 Q206 74 206 108 V232 Q206 254 184 254 H56 Q34 254 34 232 V108 Q34 74 62 66 Z" fill="none" stroke="#4f7f8f" stroke-width="5" stroke-linejoin="round"/>
      <rect x="56" y="30" width="128" height="24" rx="8" fill="#0b7a3b"/>
      <g class="eyes">
        <circle cx="92" cy="128" r="13" fill="#fff" stroke="#17301f" stroke-width="3"/><circle class="pupil" cx="92" cy="128" r="6" fill="#17301f"/>
        <circle cx="148" cy="128" r="13" fill="#fff" stroke="#17301f" stroke-width="3"/><circle class="pupil" cx="148" cy="128" r="6" fill="#17301f"/>
      </g>
      <path class="mouth" fill="none" stroke="#17301f" stroke-width="4" stroke-linecap="round"/>
    </g>
  </svg>
  <div class="pct"></div>
  <div class="say" aria-live="polite"></div>
</div>"""

_JAR_CSS = """
.box { position: relative; text-align: center; overflow: hidden; border-radius: 22px; padding: 10px 10px 14px;
  background: linear-gradient(160deg, #eef7e8, #fdf8e8); color: #17301f; font-family: inherit; }
svg { width: 100%; max-width: 230px; cursor: pointer; }
.level { transform: translateY(254px); transition: transform 1.1s cubic-bezier(.34,1.3,.64,1); }
.jar { transform-origin: 120px 254px; }
.jar.wiggle { animation: wiggle .6s; }
@keyframes wiggle { 25% { transform: rotate(-5deg); } 50% { transform: rotate(4deg); } 75% { transform: rotate(-2deg); } }
.eyes { transform-origin: 120px 128px; animation: blink 5s infinite; }
@keyframes blink { 0%, 95%, 100% { transform: scaleY(1); } 97% { transform: scaleY(.1); } }
.pct { font-size: 26px; font-weight: 800; color: #0b7a3b; }
.say { font-weight: 600; min-height: 22px; }
.bit { position: absolute; width: 8px; height: 12px; left: 50%; top: 40%; pointer-events: none; }
@media (prefers-reduced-motion: reduce) { .level { transition: none; } .eyes, .jar.wiggle { animation: none; } .bit { display: none; } }
"""

_JAR_JS = """export default ({ parentElement, data }) => {
  const box = parentElement.querySelector('.box'), svg = box.querySelector('svg'), jar = box.querySelector('.jar');
  const pct = Math.max(0, Math.min(100, data.pct));
  const level = box.querySelector('.level');
  requestAnimationFrame(() => requestAnimationFrame(() => { level.style.transform = 'translateY(' + (254 - pct * 1.88) + 'px)'; }));
  box.querySelector('.pct').textContent = Math.floor(data.pct) + '%';
  box.querySelector('.say').textContent = data.say;
  svg.setAttribute('aria-label', 'Savings jar, ' + Math.floor(data.pct) + ' percent full');
  box.querySelector('.mouth').setAttribute('d', pct >= 100 ? 'M98 156 Q120 188 142 156 Z' : pct >= 50 ? 'M100 158 Q120 178 140 158' : 'M104 162 Q120 172 136 162');
  const wiggle = () => { jar.classList.remove('wiggle'); void jar.getBoundingClientRect(); jar.classList.add('wiggle'); };
  svg.onclick = wiggle;
  const party = () => {
    wiggle();
    const colours = ['#0b7a3b', '#ffd24a', '#e5484d', '#4a90d9', '#ff8fb1'];
    for (let i = 0; i < 70; i++) {
      const bit = document.createElement('i');
      bit.className = 'bit'; bit.style.background = colours[i % 5]; box.appendChild(bit);
      const x = (Math.random() - .5) * 280, y = -Math.random() * 150;
      bit.animate([{ transform: 'translate(0,0)', opacity: 1 },
                   { transform: `translate(${x * .7}px, ${y}px) rotate(200deg)`, opacity: 1, offset: .4 },
                   { transform: `translate(${x}px, ${y + 260}px) rotate(540deg)`, opacity: 0 }],
                  { duration: 1400 + Math.random() * 700, easing: 'ease-out' }).onfinish = () => bit.remove();
    }
  };
  if (data.party && box.dataset.party !== String(data.party)) { box.dataset.party = String(data.party); party(); }
  const look = e => box.querySelectorAll('.pupil').forEach(p => {
    const eye = p.previousElementSibling.getBoundingClientRect();
    const dx = e.clientX - eye.x - eye.width / 2, dy = e.clientY - eye.y - eye.height / 2, d = Math.hypot(dx, dy) || 1;
    p.style.transform = `translate(${dx / d * Math.min(5, d)}px, ${dy / d * Math.min(5, d)}px)`;
  });
  window.addEventListener('pointermove', look);
  return () => window.removeEventListener('pointermove', look);
}"""

# Each component is registered once, when this module is first imported.
_hold = components.component("banker_hold", html=_HOLD_HTML, css=_HOLD_CSS, js=_HOLD_JS)
_fuse = components.component("banker_fuse", html=_FUSE_HTML, css=_FUSE_CSS, js=_FUSE_JS)
_code = components.component("banker_code", html=_CODE_HTML, css=_CODE_CSS, js=_CODE_JS)
_jar = components.component("banker_jar", html=_JAR_HTML, css=_JAR_CSS, js=_JAR_JS)


def _nothing() -> None:
    pass


def hold_button(label: str, key: str, done: str = "Deleted") -> bool:
    """True on the run after the button has been held for two seconds."""
    return bool(_hold(key=key, data={"label": label, "done": done}, on_held_change=_nothing).held)


def fuse_button(label: str, key: str, done: str = "Removed") -> bool:
    """True once the four-second undo window has closed without an undo."""
    return bool(_fuse(key=key, data={"label": label, "done": done}, on_commit_change=_nothing).commit)


def code_slots(key: str, status: str = "idle", attempt: int = 0) -> str | None:
    """Six boxes for a code. Returns the code on the run after the last digit is typed."""
    return _code(key=key, data={"status": status, "attempt": attempt}, on_code_change=_nothing).code


def savings_jar(key: str, pct: float, say: str, party: int = 0) -> None:
    """Jari, filled to `pct` percent. A new non-zero `party` number sets off confetti."""
    _jar(key=key, data={"pct": pct, "say": say, "party": party})


# ---------------------------------------------------------------- sign-in card
# From Uiverse.io by Smit-Prajapati - https://uiverse.io/Smit-Prajapati/swift-liger-76
# MIT License, Copyright (c) Smit-Prajapati (Smit Prajapati)
# Applied to Streamlit's own form, so passwords are still handled by Streamlit.
_SIGN_IN_CSS = """<style>
.st-key-auth_card { max-width: 380px; margin: 20px auto; padding: 25px 35px; border-radius: 40px; border: 5px solid #fff;
  background: linear-gradient(0deg, rgb(255,255,255) 0%, rgb(242,249,239) 100%);
  box-shadow: rgba(11,122,59,.35) 0 30px 30px -20px; }
.st-key-auth_card .auth-heading { text-align: center; font-weight: 900; font-size: 30px; color: #0b7a3b; }
.st-key-auth_card [data-testid="stTextInputRootElement"] { background: #fff; border: none; border-inline: 2px solid transparent;
  border-radius: 20px; min-height: 50px; box-shadow: #d5ecd9 0 10px 10px -5px; }
.st-key-auth_card [data-testid="stTextInputRootElement"]:focus-within { border-inline: 2px solid #0b7a3b; }
.st-key-auth_card input { background: #fff; color: #1b2430; padding-left: 18px; }
.st-key-auth_card input::placeholder { color: rgb(170,170,170); }
.st-key-auth_card [data-testid="stFormSubmitButton"] button { width: 100%; min-height: 50px; border: none; border-radius: 20px;
  font-weight: bold; color: #fff; background: linear-gradient(45deg, #0b7a3b 0%, #16a34a 100%);
  box-shadow: rgba(11,122,59,.35) 0 20px 10px -15px; transition: all .2s ease-in-out; }
.st-key-auth_card [data-testid="stFormSubmitButton"] button:hover { transform: scale(1.03); color: #fff; }
.st-key-auth_card [data-testid="stFormSubmitButton"] button:active { transform: scale(.95); }
.st-key-auth_card [role="tab"][aria-selected="true"], .st-key-auth_card [role="tab"][aria-selected="true"] p,
.st-key-auth_card [role="tab"]:hover, .st-key-auth_card [role="tab"]:hover p { color: #0b7a3b; }
.st-key-auth_card .react-aria-SelectionIndicator { background: #0b7a3b !important; }
.st-key-auth_card label:has(input:checked) > div:not([data-testid]) { background-color: #0b7a3b; border-color: #0b7a3b; }
</style>"""


def sign_in_style() -> None:
    st.html(_SIGN_IN_CSS)


def sign_in_heading() -> None:
    st.html('<div class="auth-heading">Sign In</div>')