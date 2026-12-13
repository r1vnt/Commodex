"""Illustrative refined products characteristics. Contracts supply limits and methods."""

PROFILES = {
    "petrol": {
        "ron": "dimensionless",
        "mon": "dimensionless",
        "vapour_pressure": "kPa",
        "sulphur": "mg/kg",
        "oxygenate_content": "pct_vol",
    },
    "diesel": {
        "cetane_number": "dimensionless",
        "sulphur": "mg/kg",
        "density": "kg/m^3",
        "flash_point": "degC",
        "cold_flow_properties": "categorical",
        "cloud_point": "degC",
    },
    "jet_fuel": {
        "freeze_point": "degC",
        "flash_point": "degC",
        "density": "kg/m^3",
        "thermal_stability": "categorical",
    },
    "fuel_oil": {
        "viscosity": "cSt",
        "sulphur": "pct_wt",
        "density": "kg/m^3",
        "water": "pct_vol",
        "ash": "pct_wt",
        "sediment": "pct_wt",
    },
    "biofuels": {
        "feedstock": "categorical",
        "blend_ratio": "pct_vol",
        "sustainability_criteria": "eligibility",
        "chemical_properties": "categorical",
    },
}
