"""
AI service for campaign generation using Anthropic Claude.
Implements three-stage workflow: Strategist -> Content Creator -> QA Reviewer.

Demo mode (no API key) generates ONE email from the entered campaign brief
using deterministic templates in utils/brief.py -- it is not a fixed sample.
"""

import os
import re
from typing import Dict, List, Optional
from anthropic import Anthropic
from dotenv import load_dotenv
from utils.brief import (
    build_demo_email, build_demo_sms, normalize_brief, snapshot_version,
    strategy_summary, subject_options, preview_text,
)
from utils.constants import CHANNELS

load_dotenv()


class CampaignAIService:
    """Three-stage campaign generation from a real campaign brief."""

    def __init__(self):
        self.api_key = os.getenv("ANTHROPIC_API_KEY")
        self.model = os.getenv("CLAUDE_MODEL", "claude-3-5-sonnet-20241022")
        self.demo_mode = os.getenv("DEMO_MODE", "false").lower() == "true"
        if self.api_key and self.api_key != "your_api_key_here":
            self.client = Anthropic(api_key=self.api_key)
        else:
            self.client = None
            self.demo_mode = True

    def generate_campaign(self, channel="Email", goal=None, audience=None,
                          cta=None, destination_url=None, custom_message=None,
                          brief: Optional[Dict] = None, variant: int = 0,
                          **brief_overrides) -> Dict:
        """Generate one campaign message from a brief.

        Old keyword arguments still work; richer brief fields (pain_point,
        offer, proof_point, tone, sender_name, exclusions, brand voice,
        personalization tokens, ...) can be passed via ``brief`` or kwargs.
        """
        brief = normalize_brief(
            brief, goal=goal, audience=audience, cta=cta,
            destination_url=destination_url, custom_message=custom_message,
            **brief_overrides)

        if self.demo_mode or not self.client:
            return self._demo_campaign(channel, brief, variant)

        try:
            strategy = self._run_strategist(channel, brief)
            content = self._run_content_creator(channel, brief, strategy)
            qa_review = self._run_qa_reviewer(channel, content, brief)
            return self._assemble(channel, brief, strategy, content,
                                  qa_review, variant, demo=False)
        except Exception as e:  # fall back to brief-driven demo, never fixed copy
            print(f"AI generation error: {e}")
            return self._demo_campaign(channel, brief, variant, error_message=str(e))

    # -- regeneration ------------------------------------------------------
    def regenerate_subjects(self, campaign: Dict) -> List[str]:
        """New subject options for the same brief/body."""
        brief = normalize_brief(campaign.get("brief"))
        variant = int(campaign.get("variant", 0)) + 1
        if self.demo_mode or not self.client or campaign.get("channel") != "Email":
            options = subject_options(brief, variant)
        else:
            try:
                options = self._ai_subjects(brief, campaign.get("body", ""))
            except Exception:
                options = subject_options(brief, variant)
        campaign["variant"] = variant
        campaign["subject_options"] = options
        campaign["subject"] = options[0] if options else campaign.get("subject")
        campaign["preview_text"] = preview_text(brief, variant)
        snapshot_version(campaign, "Regenerated subject options")
        return options

    def regenerate_body(self, campaign: Dict) -> str:
        """New body for the same brief, keeping the chosen subject."""
        brief = normalize_brief(campaign.get("brief"))
        variant = int(campaign.get("variant", 0)) + 1
        if self.demo_mode or not self.client:
            content = (build_demo_sms(brief, variant)
                       if campaign.get("channel") == "SMS"
                       else build_demo_email(brief, variant))
            body = content["body"]
        else:
            try:
                strategy = {"full_strategy": strategy_summary(brief)}
                body = self._run_content_creator(
                    campaign.get("channel", "Email"), brief, strategy)["body"]
            except Exception:
                body = build_demo_email(brief, variant)["body"]
        campaign["variant"] = variant
        campaign["body"] = body
        snapshot_version(campaign, "Regenerated body")
        return body

    # -- internals ---------------------------------------------------------
    def _assemble(self, channel, brief, strategy, content, qa_review,
                  variant, demo, error_message=None):
        campaign = {
            "channel": channel,
            "goal": brief["goal"],
            "audience": brief["audience_segment"],
            "cta": brief["cta"],
            "destination_url": brief["landing_page"],
            "brief": brief,
            "subject": content.get("subject"),
            "subject_options": content.get("subject_options") or (
                [content["subject"]] if content.get("subject") else []),
            "preview_text": content.get("preview_text", ""),
            "body": content.get("body"),
            "ai_stages": {"strategy": strategy, "content": content,
                          "qa_review": qa_review},
            "status": "draft",
            "variant": variant,
            "comments": [],
            "versions": [],
        }
        if demo:
            campaign["demo_mode"] = True
            campaign["error"] = error_message
        snapshot_version(campaign, "Generated from campaign brief")
        return campaign

    def _demo_campaign(self, channel, brief, variant=0, error_message=None):
        content = (build_demo_sms(brief, variant) if channel == "SMS"
                   else build_demo_email(brief, variant))
        strategy = {
            "positioning": strategy_summary(brief).split("\n")[0],
            "full_strategy": strategy_summary(brief),
        }
        qa_review = {
            "feedback": ("Demo mode: content was generated from your brief with "
                         "deterministic templates. Configure ANTHROPIC_API_KEY "
                         "for Claude generation; deterministic QA checks still run."),
            "reviewed": False,
        }
        return self._assemble(channel, brief, strategy, content, qa_review,
                              variant, demo=True, error_message=error_message)

    # Backwards-compatible alias (older code/tests may call this).
    def _get_demo_campaign(self, channel, goal, audience, cta,
                           destination_url, error_message=None):
        brief = normalize_brief(goal=goal, audience=audience, cta=cta,
                                destination_url=destination_url)
        return self._demo_campaign(channel, brief, 0, error_message)

    def _brief_block(self, brief):
        return "\n".join(f"- {k}: {v}" for k, v in brief.items() if v)

    def _run_strategist(self, channel, brief):
        prompt = f"""You are a marketing strategist. Create a brief strategy for ONE {channel} campaign.

CAMPAIGN BRIEF:
{self._brief_block(brief)}

Cover: audience/message fit, tone, value proposition, and who to exclude.
Keep it concise and actionable. Do not invent metrics or customer claims."""
        response = self.client.messages.create(
            model=self.model, max_tokens=500,
            messages=[{"role": "user", "content": prompt}])
        text = response.content[0].text
        return {"positioning": text.split("\n")[0] if text else "",
                "full_strategy": text}

    def _run_content_creator(self, channel, brief, strategy):
        if channel == "SMS":
            prompt = f"""Write ONE SMS (max 160 chars) from this brief. Include the exact CTA
"{brief['cta']}" and exact URL {brief['landing_page']}. No invented claims.

STRATEGY:\n{strategy['full_strategy']}\n\nBRIEF:\n{self._brief_block(brief)}

Format as:\nBODY:\n[SMS text]"""
            response = self.client.messages.create(
                model=self.model, max_tokens=300,
                messages=[{"role": "user", "content": prompt}])
            text = response.content[0].text
            body = text.split("BODY:")[1].strip() if "BODY:" in text else text.strip()
            return {"subject": None, "subject_options": [], "preview_text": "",
                    "body": body[:160]}

        limit = CHANNELS["Email"]["subject_max_length"]
        prompt = f"""You are a marketing copywriter. Write ONE email from this brief.

STRATEGY:\n{strategy['full_strategy']}\n\nBRIEF:\n{self._brief_block(brief)}

RULES:
1. Include the exact CTA phrase "{brief['cta']}" and exact URL {brief['landing_page']}.
2. Personalization tokens must include fallbacks, e.g. {{{{first_name|there}}}}.
3. End with an unsubscribe line containing {{{{unsubscribe_url}}}} and {{{{company_address}}}}.
4. Follow the brand voice do/don't. No invented metrics, customers, or guarantees.
5. Sign off as {brief['sender_name']}, {brief['sender_role']}.

Format exactly as:
SUBJECT_OPTIONS:
1. [option, max {limit} chars]
2. [option, max {limit} chars]
3. [option, max {limit} chars]
PREVIEW: [preview text, max 110 chars]
BODY:
[email body]"""
        response = self.client.messages.create(
            model=self.model, max_tokens=1000,
            messages=[{"role": "user", "content": prompt}])
        return self._parse_email(response.content[0].text, brief)

    def _parse_email(self, text, brief):
        options = []
        match = re.search(r"SUBJECT_OPTIONS:\s*(.*?)\nPREVIEW:", text, re.S)
        if match:
            for line in match.group(1).splitlines():
                cleaned = re.sub(r"^\s*\d+[.)]\s*", "", line).strip()
                if cleaned:
                    options.append(cleaned[:78])
        if not options and "SUBJECT:" in text:  # older/simple model output
            subject = text.split("SUBJECT:")[1].split("BODY:")[0].strip()
            options = [subject] if subject else []
        preview = ""
        match = re.search(r"PREVIEW:\s*(.*?)\nBODY:", text, re.S)
        if match:
            preview = match.group(1).strip()[:110]
        body = text.split("BODY:")[1].strip() if "BODY:" in text else text.strip()
        if not options:
            options = subject_options(brief)
        return {"subject": options[0], "subject_options": options[:3],
                "preview_text": preview or preview_text(brief), "body": body}

    def _ai_subjects(self, brief, body):
        prompt = (f"Write 3 email subject lines (max 78 chars each), one per line, "
                  f"for this brief and body. No hype or invented claims.\n\n"
                  f"BRIEF:\n{self._brief_block(brief)}\n\nBODY:\n{body}")
        response = self.client.messages.create(
            model=self.model, max_tokens=200,
            messages=[{"role": "user", "content": prompt}])
        options = [re.sub(r"^\s*\d+[.)]\s*", "", line).strip()[:78]
                   for line in response.content[0].text.splitlines() if line.strip()]
        return options[:3] or subject_options(brief)

    def _run_qa_reviewer(self, channel, content, brief):
        prompt = f"""You are a marketing QA reviewer. Review this ONE {channel} campaign
against the brief. Check audience/message fit, CTA clarity, brand voice
(do: {brief['brand_do']}; don't: {brief['brand_dont']}), and any invented claims.
Be concise (3-4 sentences).

Subject: {content.get('subject') or 'N/A'}
Preview: {content.get('preview_text') or 'N/A'}
Body: {content.get('body', '')}"""
        response = self.client.messages.create(
            model=self.model, max_tokens=300,
            messages=[{"role": "user", "content": prompt}])
        return {"feedback": response.content[0].text, "reviewed": True}


_ai_service = None

def get_ai_service() -> CampaignAIService:
    global _ai_service
    if _ai_service is None:
        _ai_service = CampaignAIService()
    return _ai_service
