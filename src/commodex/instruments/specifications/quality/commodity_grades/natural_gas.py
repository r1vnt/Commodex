"""Illustrative natural gas characteristics. Contracts supply limits and methods."""

PROFILES = {
    "natural_gas": {
        "gross_calorific_value": "MJ/m^3",
        "net_calorific_value": "MJ/m^3",
        "wobbe_index": "MJ/m^3",
        "methane": "mol_pct",
        "co2": "mol_pct",
        "h2s": "mg/m^3",
        "water_dew_point": "degC",
    },
    "hydrogen": {
        "purity": "mol_pct",
        "moisture": "ppm",
        "contaminants": "ppm",
        "production_certification": "documentary",
    },
}
