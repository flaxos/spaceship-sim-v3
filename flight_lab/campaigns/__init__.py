"""Campaign definitions and branching progression metadata."""
from .campaign_loader import (
    is_valid_campaign,
    list_all_campaigns,
    load_campaign,
    resolve_campaign_ending,
    resolve_next_campaign_node,
    stock_iron_in_the_dust_manifest,
)
from .iron_in_the_dust import CAMPAIGN_ID, CAMPAIGN_MISSIONS, CAMPAIGN_TITLE, get_mission, next_mission_id

__all__ = [
    "CAMPAIGN_ID",
    "CAMPAIGN_MISSIONS",
    "CAMPAIGN_TITLE",
    "get_mission",
    "is_valid_campaign",
    "list_all_campaigns",
    "load_campaign",
    "next_mission_id",
    "resolve_campaign_ending",
    "resolve_next_campaign_node",
    "stock_iron_in_the_dust_manifest",
]
