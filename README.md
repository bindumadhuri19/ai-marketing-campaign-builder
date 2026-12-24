# AI Marketing Campaign Builder & QA System

**Live demo:** https://ai-marketing-campaign-builder-zgqpxr26vzqcasmptacpcg.streamlit.app/

A portfolio project that turns a real campaign brief into **one email** —
3 subject options, preview text, body, and CTA — with deterministic QA
checks and human approval before anything is used.

> **Simulation only.** This app never sends email and never connects to
> HubSpot. The HubSpot export is a draft payload for review/import.
>
> **Scope:** this project creates and reviews campaign *messages*. Checking
> contact lists, duplicates, suppression, and UTM integrity is a separate
> data-integrity project — intentionally not duplicated here.

## What it does

1. **Campaign brief** — goal, audience segment, pain point, offer, proof
   point, tone, sender name/role, CTA, landing page, planned send date,
   exclusions, brand-voice do/don't, and personalization tokens with
   fallbacks (e.g. `first_name|there, company|your team`).
2. **Three AI stages** — Strategist (audience/message fit) → Content Creator
   (one email) → QA Reviewer (feedback). With no API key, demo mode generates
   the email from your entered brief with deterministic templates — it is
   **not** a fixed sample, so changing the brief changes the email.
3. **Subject choice + previews** — pick 1 of 3 subject lines, see preview
   text, and preview the email at desktop and mobile widths with
   personalization tokens rendered as a recipient would see them.
4. **Regenerate separately** — new subject options without touching the body,
   or a new body keeping the chosen subject.
5. **Deterministic QA checks** — CTA presence, URL format, UTM parameters,
   placeholder detection, subject ≤78 / SMS ≤160, link in body, plus
   preview text, compliance footer (`{{unsubscribe_url}}` /
   `{{company_address}}` placeholders), personalization-token fallbacks,
   spam-trigger wording, and brand-voice don'ts.
6. **Human review** — edit subject/preview/body, add reviewer comments,
   version history snapshots on generation/regeneration/decision, then
   approve, save as draft, or reject. Approval is blocked while QA errors exist.
7. **Exports** — campaign JSON, readable text, QA report, and a
   HubSpot-ready **draft** payload JSON (simulation only).

SMS is still supported as a secondary channel (160-character limit).

## Architecture

```
Streamlit UI (app.py) — brief form, previews, review, export
        │
        ├── services/ai_service.py   3 stages (Claude) or brief-driven demo
        ├── services/qa_engine.py    deterministic Python checks
        ├── services/storage.py      JSON persistence (campaigns/)
        └── utils/brief.py           brief model, demo generation, tokens,
                                     comments/versions, HubSpot draft payload
            utils/validators.py      URL / UTM / placeholder helpers
            utils/export.py          text / JSON / QA / HubSpot formatting
            utils/constants.py       channel + tone configuration
```

**Stack:** Python, Streamlit, Anthropic Claude API (optional), pytest, JSON.

## Run it

```bash
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py            # demo mode works with no API key
```

Optional Claude generation: copy `.env.example` to `.env` and set
`ANTHROPIC_API_KEY` (and optionally `CLAUDE_MODEL`). Set `DEMO_MODE=true`
to force brief-driven demo generation.

## Tests

```bash
python -m pytest -q
```

The suite covers the brief model, brief-driven demo generation, separate
subject/body regeneration, production QA checks, comments/version history,
HubSpot draft export, storage, validators, and the original AI-service
behaviour (mocked API, demo fallback).

## How to demo it (2 minutes)

1. Open the app — no API key needed. Point out demo mode still uses *your*
   brief, not canned copy.
2. Change the pain point and offer, click **Generate Campaign**, and show the
   email change to match.
3. Pick a different subject option; flip between desktop and mobile preview.
4. Click **Regenerate body only** — subject stays, body changes, version
   history grows.
5. Show QA: token fallbacks, compliance footer, spam/brand-voice checks.
   Break something (delete a token fallback) to show approval blocking.
6. Add a reviewer comment, approve, and download the HubSpot draft payload —
   emphasising it is a simulation draft, nothing is sent.

## Design decisions

- **AI for drafting, Python for rules.** Creative stages can use Claude;
  pass/fail checks are deterministic so results are explainable and testable.
- **Human-in-the-loop.** Nothing is "sent"; a person edits, comments, and
  approves, with version snapshots for accountability.
- **No invented claims.** Prompts and demo templates use only the brief's
  offer/proof point; QA flags hype and brand-voice don'ts.
- **Unique scope.** Message creation/review only — list and data-integrity
  checking lives in a separate project.

## Author

Bindu Madhuri Chalasani — Business / Data / BI Analyst, marketing automation.
Portfolio: https://bindu-portfolio-nu.vercel.app ·
GitHub: https://github.com/bindumadhuri19
