"""Illustrative environmental characteristics. Contracts supply limits and methods."""

PROFILES = {
    "carbon_allowance": {
        "scheme": "categorical",
        "compliance_period": "categorical",
        "allowance_type": "categorical",
        "eligibility": "eligibility",
    },
    "carbon_offset": {
        "registry": "categorical",
        "vintage": "categorical",
        "project": "categorical",
        "methodology": "categorical",
        "eligibility": "eligibility",
    },
    "renewable_certificate": {
        "generation_technology": "categorical",
        "production_period": "categorical",
        "jurisdiction": "categorical",
        "eligibility": "eligibility",
    },
    "renewable_fuel_credit": {
        "programme": "categorical",
        "fuel_category": "categorical",
        "vintage": "categorical",
        "eligibility": "eligibility",
    },
    "sustainability_certificate": {
        "certification_scheme": "categorical",
        "methodology": "categorical",
        "applicable_commodity": "categorical",
        "eligibility": "eligibility",
    },
}
