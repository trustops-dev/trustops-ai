"""Synthetic supplier rows used by the accepted Increment 2A scenarios."""

from types import MappingProxyType

from .workflow import SupplierResult

SCENARIO_SUPPLIERS = MappingProxyType(
    {
        "SUP-088": SupplierResult("FOUND", "SUP-088", "APPROVED", "SUP-088-v1"),
        "SUP-099": SupplierResult("FOUND", "SUP-099", "SUSPENDED", "SUP-099-v1"),
    }
)
