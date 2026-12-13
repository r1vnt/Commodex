"""Built-in sector -> commodity group -> commodity IDs. No pricing or grade rules."""

GROUPS = {
    "energy": {
        "crude_oil": ("crude_oil", "crude_oil_brent", "crude_oil_wti"),
        "refined_products": ("gasoline", "diesel", "jet_fuel", "fuel_oil", "naphtha"),
        "natural_gas": ("natural_gas", "natural_gas_henry_hub"),
        "lng": ("lng", "lng_cargo_standard"),
        "lpg": ("lpg", "propane", "butane"),
        "electricity": ("electricity",),
        "coal": ("coal", "thermal_coal", "thermal_coal_api2", "metallurgical_coal"),
        "hydrogen": ("hydrogen",),
        "biofuels": ("ethanol", "biodiesel", "renewable_diesel"),
    },
    "industrial_metals": {
        "copper": ("copper", "copper_grade_a"),
        "aluminium": ("aluminium",),
        "zinc": ("zinc",),
        "nickel": ("nickel",),
        "lead": ("lead",),
        "tin": ("tin",),
    },
    "precious_metals": {
        "gold": ("gold", "gold_bullion"),
        "silver": ("silver",),
        "platinum": ("platinum",),
        "palladium": ("palladium",),
        "rhodium": ("rhodium",),
    },
    "ferrous_metals": {
        "iron_ore": ("iron_ore", "iron_ore_62fe"),
        "steel": ("steel", "hot_rolled_coil", "rebar"),
        "scrap": ("steel_scrap",),
        "ferroalloys": ("ferrochrome", "ferromanganese", "ferrosilicon"),
    },
    "critical_minerals": {
        "lithium": ("lithium", "lithium_carbonate", "lithium_hydroxide"),
        "cobalt": ("cobalt",),
        "graphite": ("graphite",),
        "manganese": ("manganese",),
        "rare_earths": ("neodymium", "praseodymium", "dysprosium"),
    },
    "agriculture": {
        "grains": ("corn", "corn_no2_yellow", "wheat", "wheat_srw", "barley", "oats"),
        "oilseeds": ("soybeans", "soybeans_no2", "rapeseed", "sunflower_seed"),
        "pulses": ("peas", "lentils", "chickpeas"),
        "softs": ("coffee", "cocoa", "sugar", "raw_sugar_no11", "cotton"),
        "rice": ("rice",),
        "agricultural_processing": ("ethanol",),
    },
    "livestock": {
        "cattle": ("live_cattle", "feeder_cattle"),
        "hogs": ("lean_hogs",),
        "poultry": ("chicken", "turkey"),
        "related_products": ("beef", "pork", "eggs"),
    },
    "dairy": {
        "milk": ("milk",),
        "butter": ("butter",),
        "cheese": ("cheese",),
        "whey": ("whey",),
        "milk_powders": ("skim_milk_powder", "whole_milk_powder"),
    },
    "fertilisers": {
        "urea": ("urea",),
        "ammonia": ("ammonia",),
        "phosphates": ("diammonium_phosphate", "monoammonium_phosphate"),
        "potash": ("potash",),
        "nitrates": ("ammonium_nitrate", "calcium_ammonium_nitrate"),
    },
    "chemicals": {
        "petrochemicals": ("ethylene", "propylene", "benzene"),
        "polymers": ("polyethylene", "polypropylene"),
        "industrial_chemicals": ("ethanol", "methanol", "ammonia", "hydrogen"),
    },
    "environmental": {
        "allowances": ("emission_allowance", "eu_allowance"),
        "offsets": ("carbon_offset",),
        "renewable_certificates": ("renewable_energy_certificate",),
        "fuel_credits": ("renewable_fuel_credit",),
    },
    "nuclear": {
        "uranium": ("uranium", "uranium_concentrate"),
        "conversion_services": ("uranium_conversion",),
        "enrichment_services": ("uranium_enrichment",),
    },
    "forestry": {
        "timber": ("timber",),
        "lumber": ("lumber",),
        "pulp": ("wood_pulp",),
        "paper": ("paper",),
    },
    "freight": {
        "dry_bulk": ("dry_bulk_freight",),
        "tanker": ("tanker_freight",),
        "container": ("container_freight",),
        "lng_shipping": ("lng_freight",),
        "lpg_shipping": ("lpg_freight",),
    },
    "weather": {
        "temperature": ("temperature", "heating_degree_days", "cooling_degree_days"),
        "rainfall": ("rainfall",),
        "snowfall": ("snowfall",),
        "wind": ("wind_speed",),
        "solar_exposure": ("solar_irradiance",),
    },
    "water": {
        "physical_water": ("water",),
        "allocation_rights": ("water_allocation",),
        "entitlement_markets": ("water_entitlement",),
    },
    "other": {
        "seafood": ("salmon", "shrimp"),
        "wool": ("wool",),
        "gemstones": ("diamonds", "rubies", "sapphires"),
        "specialised_physical_commodities": ("natural_rubber",),
    },
}

SUBTYPES = {
    "crude_oil": (
        "light_sweet", "light_sour", "medium_sweet", "medium_sour", "heavy_sweet", "heavy_sour",
    ),
}
