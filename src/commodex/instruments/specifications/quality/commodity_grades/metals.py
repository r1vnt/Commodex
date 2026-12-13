"""Illustrative metals characteristics. Contracts supply limits and methods."""

PROFILES = {
    "copper": {
        "purity": "pct_wt",
        "grade": "categorical",
        "shape": "categorical",
        "approved_brand": "eligibility",
    },
    "aluminium": {
        "purity": "pct_wt",
        "alloy_composition": "composition",
        "form": "categorical",
    },
    "nickel": {
        "purity": "pct_wt",
        "form": "categorical",
        "brand": "categorical",
    },
    "zinc": {
        "purity": "pct_wt",
        "alloy_classification": "categorical",
    },
    "gold": {
        "fineness": "mass_fraction",
        "bar_weight": "troy_ounce",
        "refiner_eligibility": "eligibility",
    },
    "silver": {
        "purity": "pct_wt",
        "weight": "troy_ounce",
        "refiner_eligibility": "eligibility",
    },
    "iron_ore": {
        "iron_content": "pct_wt",
        "silica": "pct_wt",
        "alumina": "pct_wt",
        "phosphorus": "pct_wt",
        "moisture": "pct_wt",
    },
    "steel": {
        "grade": "categorical",
        "dimensions": "mm",
        "mechanical_properties": "categorical",
        "tensile_strength": "MPa",
        "chemical_composition": "composition",
    },
    "scrap": {
        "classification": "categorical",
        "contamination": "pct_wt",
        "dimensions": "mm",
        "material_composition": "composition",
    },
    "lithium": {
        "chemical_form": "categorical",
        "purity": "pct_wt",
        "contaminants": "mg/kg",
    },
}
