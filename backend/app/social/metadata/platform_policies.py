"""Versioned platform policy configuration and verified documentation references.

All rules distinguish between:
- technical_requirement: hard character/count/format limits enforced by the platform or API.
- published_policy: documented platform community/spam/branded-content policy.
- advisory_best_practice: documented platform creator guidance (non-blocking).
- internal_heuristic: conservative internal ZezEdit safety/accuracy check.
"""

from dataclasses import dataclass
from typing import Dict, Literal

RuleSourceType = Literal[
    "technical_requirement",
    "published_policy",
    "advisory_best_practice",
    "internal_heuristic",
]

POLICY_CONFIG_VERSION = "2026-11-25.1"


@dataclass(frozen=True)
class PlatformPolicyRule:
    rule_id: str
    platform: str  # youtube | instagram | facebook | all
    rule_type: RuleSourceType
    source_url: str
    verified_date: str
    summary: str
    remediation: str


YOUTUBE_HELP_SPAM_URL = "https://support.google.com/youtube/answer/2801973"
INSTAGRAM_GUIDELINES_URL = "https://help.instagram.com/477434105621119"
INSTAGRAM_BRANDED_URL = "https://help.instagram.com/116947042301556"
FACEBOOK_STANDARDS_URL = "https://transparency.meta.com/policies/community-standards/"
FACEBOOK_MONETIZATION_URL = "https://www.facebook.com/help/publisher/monetization-policies"

PLATFORM_POLICY_RULES: Dict[str, PlatformPolicyRule] = {
    "YT_TITLE_REQUIRED": PlatformPolicyRule(
        rule_id="YT_TITLE_REQUIRED",
        platform="youtube",
        rule_type="technical_requirement",
        source_url=YOUTUBE_HELP_SPAM_URL,
        verified_date="2026-11-25",
        summary="YouTube Shorts requires a non-empty title.",
        remediation="Enter a concise, accurate title describing what happens in the clip.",
    ),
    "YT_TITLE_MAX_LENGTH": PlatformPolicyRule(
        rule_id="YT_TITLE_MAX_LENGTH",
        platform="youtube",
        rule_type="technical_requirement",
        source_url=YOUTUBE_HELP_SPAM_URL,
        verified_date="2026-11-25",
        summary="YouTube titles cannot exceed 100 characters.",
        remediation="Shorten the title to 100 characters or fewer.",
    ),
    "YT_TITLE_MOBILE_FOLD": PlatformPolicyRule(
        rule_id="YT_TITLE_MOBILE_FOLD",
        platform="youtube",
        rule_type="advisory_best_practice",
        source_url=YOUTUBE_HELP_SPAM_URL,
        verified_date="2026-11-25",
        summary="Titles over 70 characters may truncate in mobile Shorts feeds.",
        remediation="Keep the core hook within the first 70 characters.",
    ),
    "YT_DESCRIPTION_MAX_LENGTH": PlatformPolicyRule(
        rule_id="YT_DESCRIPTION_MAX_LENGTH",
        platform="youtube",
        rule_type="technical_requirement",
        source_url=YOUTUBE_HELP_SPAM_URL,
        verified_date="2026-11-25",
        summary="YouTube descriptions cannot exceed 5,000 characters.",
        remediation="Trim the description to 5,000 characters or fewer.",
    ),
    "YT_HASHTAG_OVER_TAGGING": PlatformPolicyRule(
        rule_id="YT_HASHTAG_OVER_TAGGING",
        platform="youtube",
        rule_type="published_policy",
        source_url=YOUTUBE_HELP_SPAM_URL,
        verified_date="2026-11-25",
        summary="YouTube's spam & deceptive practices policy warns that excessive or irrelevant hashtags may cause all hashtags to be ignored or trigger spam penalties.",
        remediation="Use 3–5 specific hashtags that directly match the clip.",
    ),
    "YT_MISLEADING_METADATA": PlatformPolicyRule(
        rule_id="YT_MISLEADING_METADATA",
        platform="youtube",
        rule_type="published_policy",
        source_url=YOUTUBE_HELP_SPAM_URL,
        verified_date="2026-11-25",
        summary="YouTube prohibits misleading metadata, clickbait promises, or keyword stuffing unrelated to the video.",
        remediation="Ensure the title and description accurately reflect what viewers see in the clip.",
    ),
    "IG_CAPTION_REQUIRED": PlatformPolicyRule(
        rule_id="IG_CAPTION_REQUIRED",
        platform="instagram",
        rule_type="technical_requirement",
        source_url=INSTAGRAM_GUIDELINES_URL,
        verified_date="2026-11-25",
        summary="Instagram Reels requires a non-empty caption.",
        remediation="Write a brief caption describing the clip.",
    ),
    "IG_CAPTION_MAX_LENGTH": PlatformPolicyRule(
        rule_id="IG_CAPTION_MAX_LENGTH",
        platform="instagram",
        rule_type="technical_requirement",
        source_url=INSTAGRAM_GUIDELINES_URL,
        verified_date="2026-11-25",
        summary="Instagram captions cannot exceed 2,200 characters.",
        remediation="Shorten the caption to 2,200 characters or fewer.",
    ),
    "IG_CAPTION_FOLD_ADVISORY": PlatformPolicyRule(
        rule_id="IG_CAPTION_FOLD_ADVISORY",
        platform="instagram",
        rule_type="advisory_best_practice",
        source_url=INSTAGRAM_GUIDELINES_URL,
        verified_date="2026-11-25",
        summary="Instagram truncates captions after ~125 characters behind '...more' in mobile feeds.",
        remediation="Place the most important context in the first 125 characters.",
    ),
    "IG_HASHTAG_RECOMMENDATION": PlatformPolicyRule(
        rule_id="IG_HASHTAG_RECOMMENDATION",
        platform="instagram",
        rule_type="advisory_best_practice",
        source_url=INSTAGRAM_GUIDELINES_URL,
        verified_date="2026-11-25",
        summary="Instagram recommends 3–5 targeted hashtags rather than generic hashtag blocks.",
        remediation="Keep only the most relevant topic hashtags (up to 5).",
    ),
    "IG_BRANDED_CONTENT_DISCLOSURE": PlatformPolicyRule(
        rule_id="IG_BRANDED_CONTENT_DISCLOSURE",
        platform="instagram",
        rule_type="published_policy",
        source_url=INSTAGRAM_BRANDED_URL,
        verified_date="2026-11-25",
        summary="Instagram requires Paid Partnership disclosure for sponsored or commercial brand relationships.",
        remediation="If this clip is sponsored, enable Instagram's Paid Partnership label when posting and remove unverified claims if not.",
    ),
    "FB_DESCRIPTION_REQUIRED": PlatformPolicyRule(
        rule_id="FB_DESCRIPTION_REQUIRED",
        platform="facebook",
        rule_type="technical_requirement",
        source_url=FACEBOOK_STANDARDS_URL,
        verified_date="2026-11-25",
        summary="Facebook Reels requires a non-empty description.",
        remediation="Provide a clear description for your Facebook Reel.",
    ),
    "FB_DESCRIPTION_MAX_LENGTH": PlatformPolicyRule(
        rule_id="FB_DESCRIPTION_MAX_LENGTH",
        platform="facebook",
        rule_type="technical_requirement",
        source_url=FACEBOOK_STANDARDS_URL,
        verified_date="2026-11-25",
        summary="Facebook descriptions cannot exceed 63,206 characters.",
        remediation="Trim the description below 63,206 characters.",
    ),
    "FB_DESCRIPTION_FOLD_ADVISORY": PlatformPolicyRule(
        rule_id="FB_DESCRIPTION_FOLD_ADVISORY",
        platform="facebook",
        rule_type="advisory_best_practice",
        source_url=FACEBOOK_STANDARDS_URL,
        verified_date="2026-11-25",
        summary="Facebook descriptions over ~480 characters collapse behind 'See more'.",
        remediation="Lead with a concise summary in the first 480 characters.",
    ),
    "FB_UNORIGINAL_CONTENT_SIGNAL": PlatformPolicyRule(
        rule_id="FB_UNORIGINAL_CONTENT_SIGNAL",
        platform="facebook",
        rule_type="published_policy",
        source_url=FACEBOOK_MONETIZATION_URL,
        verified_date="2026-11-25",
        summary="Meta's Originality policies demote re-uploaded, watermarked, or minimally modified third-party clips.",
        remediation="Confirm this clip is original or adds substantial commentary/creative transformation.",
    ),
}


def get_policy_rule(rule_id: str) -> PlatformPolicyRule | None:
    return PLATFORM_POLICY_RULES.get(rule_id)
