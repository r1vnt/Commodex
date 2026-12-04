"""Experimental empirical correlations and calibration-dependent unit interfaces.

Interfaces in this module are functional and tested, but their empirical
calibration tables or convention signatures may evolve across minor releases.
"""
from __future__ import annotations

from commodex.core.units.conversions import ASTM_D2161_SFS_LINEAR_FACTOR, ASTM_D2161_SUS_LINEAR_FACTOR, ASTM_D2161_SUS_TEMP_COEFF, convert_viscosity, cst_to_sfs, cst_to_sus, sfs_to_cst, sus_to_cst
from commodex.core.units.heat_content import DGE_SPECS, EmpiricalHeatCorrelation, EnergySpec, GGE_SPECS, GallonEquivalent, dge_to_energy, energy_to_dge, energy_to_gge, gge_to_energy, resolve_energy_spec

INTERFACE_LEVEL = 'experimental'

__all__ = ('ASTM_D2161_SFS_LINEAR_FACTOR', 'ASTM_D2161_SUS_LINEAR_FACTOR', 'ASTM_D2161_SUS_TEMP_COEFF', 'DGE_SPECS', 'EmpiricalHeatCorrelation', 'EnergySpec', 'GGE_SPECS', 'GallonEquivalent', 'convert_viscosity', 'cst_to_sfs', 'cst_to_sus', 'dge_to_energy', 'energy_to_dge', 'energy_to_gge', 'gge_to_energy', 'resolve_energy_spec', 'sfs_to_cst', 'sus_to_cst')
