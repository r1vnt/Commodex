"""Illustrative agriculture characteristics. Contracts supply limits and methods."""

PROFILES = {
    "wheat": {
        "protein": "pct_wt",
        "moisture": "pct_wt",
        "test_weight": "kg/hL",
        "falling_number": "second",
    },
    "corn": {
        "moisture": "pct_wt",
        "damaged_kernels": "pct_wt",
        "foreign_material": "pct_wt",
    },
    "soybeans": {
        "protein": "pct_wt",
        "oil_content": "pct_wt",
        "moisture": "pct_wt",
        "damage": "pct_wt",
    },
    "rice": {
        "broken_grains": "pct_wt",
        "moisture": "pct_wt",
        "variety": "categorical",
    },
    "coffee": {
        "origin": "categorical",
        "defects": "count",
        "screen_size": "dimensionless",
        "grade": "categorical",
    },
    "cocoa": {
        "bean_count": "count",
        "moisture": "pct_wt",
        "fermentation": "categorical",
        "defects": "count",
    },
    "sugar": {
        "polarisation": "dimensionless",
        "icumsa_colour": "dimensionless",
        "moisture": "pct_wt",
    },
    "cotton": {
        "staple_length": "mm",
        "strength": "g/tex",
        "micronaire": "dimensionless",
    },
    "wool": {
        "fibre_diameter": "micrometer",
        "yield": "pct_wt",
        "staple_length": "mm",
    },
}
