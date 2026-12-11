"""'Iron in the Dust' — 14-mission hard-sci-fi Belt story campaign across Acts I–V."""

CAMPAIGN_ID = "iron_in_the_dust"
CAMPAIGN_TITLE = "Iron in the Dust"

CAMPAIGN_MISSIONS = (
    {
        "mission_num": 1,
        "act": 1,
        "act_title": "Margin of Error",
        "scenario_id": "campaign_m01",
        "title": "Shakedown on Three Thrusters",
        "default_hull": "lab_courier",
        "coop": False,
        "brief": "Cold launch around Ceres and haul the drifting prospect barge to Ceres Berth.",
    },
    {
        "mission_num": 2,
        "act": 1,
        "act_title": "Margin of Error",
        "scenario_id": "campaign_m02",
        "title": "Blackout at Tycho Dock",
        "default_hull": "lab_courier",
        "coop": False,
        "brief": "Survive an EMP-induced HUD blackout and degraded reactor bank via ShipOS & Engineering triage.",
    },
    {
        "mission_num": 3,
        "act": 1,
        "act_title": "Margin of Error",
        "scenario_id": "campaign_m03",
        "title": "The Ice Hauler's Debt",
        "default_hull": "heavy_tug",
        "coop": False,
        "brief": "Mass-coupled cryo-tanker tow near Ceres gravity well before thermal runaway.",
    },
    {
        "mission_num": 4,
        "act": 2,
        "act_title": "False Flags",
        "scenario_id": "campaign_m04",
        "title": "Silent Freight",
        "default_hull": "kestrel_recon",
        "coop": False,
        "brief": "Spoof civilian MERCHANT transponder and glide through asteroid shadows past Syndicate pickets.",
    },
    {
        "mission_num": 5,
        "act": 2,
        "act_title": "False Flags",
        "scenario_id": "campaign_m05",
        "title": "Ash on Pallas",
        "default_hull": "corvette_escort",
        "coop": False,
        "brief": "Break a Syndicate inspection trap over Pallas via bluff, defiance, or G-Juice escape burn.",
    },
    {
        "mission_num": 6,
        "act": 2,
        "act_title": "False Flags",
        "scenario_id": "campaign_m06",
        "title": "Long Shot at Dawn",
        "default_hull": "corvette_escort",
        "coop": False,
        "brief": "Hunt an occluded railgun sniper behind Vesta while balancing active LIDAR pings vs counter-battery.",
    },
    {
        "mission_num": 7,
        "act": 3,
        "act_title": "Fracture",
        "scenario_id": "campaign_m07",
        "title": "Two Hulls, One Wire",
        "default_hull": "corvette_escort",
        "coop": True,
        "brief": "Escort screens under PDC fire while Tug pumps propellant across the umbilical to rescue Courier Halcyon.",
    },
    {
        "mission_num": 8,
        "act": 3,
        "act_title": "Fracture",
        "scenario_id": "campaign_m08",
        "title": "Ring Siege",
        "default_hull": "corvette_escort",
        "coop": True,
        "brief": "Two-ship squadron defends Ceres Ring Station against Syndicate raiders and chooses Belt alignment.",
    },
    {
        "mission_num": 9,
        "act": 4,
        "act_title": "Escalation",
        "scenario_id": "campaign_m09",
        "title": "Dead Channel",
        "default_hull": "corvette_escort",
        "coop": False,
        "brief": "Relay sabotage enforcing comms light-delay tactical coordination across asteroid sectors.",
    },
    {
        "mission_num": 10,
        "act": 4,
        "act_title": "Escalation",
        "scenario_id": "campaign_m10",
        "title": "Salvage Rights",
        "default_hull": "corvette_escort",
        "coop": True,
        "brief": "Mid-skirmish black-box extraction off gunship hulk before Coalition scrappers arrive.",
    },
    {
        "mission_num": 11,
        "act": 4,
        "act_title": "Escalation",
        "scenario_id": "campaign_m11",
        "title": "Cold Knife",
        "default_hull": "kestrel_recon",
        "coop": False,
        "brief": "Asymmetric EM jamming and stealth orbital strike around Ganymede station lanes.",
    },
    {
        "mission_num": 12,
        "act": 5,
        "act_title": "Perihelion",
        "scenario_id": "campaign_m12",
        "title": "The Longest Burn",
        "default_hull": "corvette_escort",
        "coop": False,
        "brief": "Endurance crisis across 180 km on 22% reserve fuel with degraded reactor Bank B.",
    },
    {
        "mission_num": 13,
        "act": 5,
        "act_title": "Perihelion",
        "scenario_id": "campaign_m13",
        "title": "Convoy Under Fire",
        "default_hull": "corvette_escort",
        "coop": True,
        "brief": "Three-ship squadron escort and underway tender resupply through staggered torpedo ambushes.",
    },
    {
        "mission_num": 14,
        "act": 5,
        "act_title": "Perihelion",
        "scenario_id": "campaign_m14",
        "title": "Perihelion Fracture",
        "default_hull": "corvette_escort",
        "coop": True,
        "brief": "Multi-phase orbital fleet climax against flagship Iron Crown determining the fate of the Belt.",
    },
)

_BY_ID = {m["scenario_id"]: m for m in CAMPAIGN_MISSIONS}


def get_mission(scenario_id):
    return _BY_ID.get(str(scenario_id))


def next_mission_id(scenario_id):
    m = _BY_ID.get(str(scenario_id))
    if m is None:
        return None
    nxt = int(m["mission_num"]) + 1
    for item in CAMPAIGN_MISSIONS:
        if item["mission_num"] == nxt:
            return item["scenario_id"]
    return None
