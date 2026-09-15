"""
EAIP MCP Tools

Model Context Protocol tools for connecting to:
- RBI (Reserve Bank of India) - Circulars, rates, regulations
- Banking regulatory updates
- FEMA guidelines
- KYC/AML compliance
"""

from .rbi_tools import (
    get_rbi_circulars,
    get_bank_rates,
    search_master_directions,
    get_fema_updates,
)

from .compliance_tools import (
    get_kyc_guidelines,
    get_aml_updates,
    check_compliance_status,
)

from .bank_tools import (
    get_bank_holidays,
    get_ifsc_details,
    get_bank_branches,
)

__all__ = [
    # RBI Tools
    "get_rbi_circulars",
    "get_bank_rates",
    "search_master_directions",
    "get_fema_updates",
    # Compliance Tools
    "get_kyc_guidelines",
    "get_aml_updates",
    "check_compliance_status",
    # Bank Tools
    "get_bank_holidays",
    "get_ifsc_details",
    "get_bank_branches",
]
