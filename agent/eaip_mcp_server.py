#!/usr/bin/env python3
"""EAIP MCP Server — Enterprise AI Platform for RBI & Banking Regulatory Tools.

Exposes tools to any MCP-compatible client (Claude Desktop, Cursor, OpenClaw):
- RBI Circulars and Notifications
- Bank Rates (Repo, CRR, SLR, etc.)
- Master Directions search
- FEMA Updates
- KYC/AML Guidelines
- IFSC Lookup
- Bank Holidays

Usage:
    python eaip_mcp_server.py                    # stdio transport (default)
    python eaip_mcp_server.py --transport sse    # SSE transport for web clients

Claude Desktop config (claude_desktop_config.json):
    {
      "mcpServers": {
        "eaip": {
          "command": "python",
          "args": ["/path/to/agent/eaip_mcp_server.py"]
        }
      }
    }

Cursor config (.cursor/mcp.json):
    {
      "mcpServers": {
        "eaip": {
          "command": "python",
          "args": ["./agent/eaip_mcp_server.py"]
        }
      }
    }
"""

from __future__ import annotations

import json
import logging
import os
import sys
from pathlib import Path
from typing import Optional

# Ensure agent/ is on sys.path
AGENT_DIR = Path(__file__).resolve().parent
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))

from fastmcp import Context, FastMCP

mcp = FastMCP("EAIP-Banking")

logger = logging.getLogger(__name__)


def _json_ok(**payload) -> str:
    """Return a standard MCP JSON success envelope."""
    return json.dumps({"status": "ok", **payload}, ensure_ascii=False, indent=2)


def _json_error(error: str) -> str:
    """Return a standard MCP JSON error envelope."""
    return json.dumps({"status": "error", "error": error}, ensure_ascii=False, indent=2)


# ═══════════════════════════════════════════════════════════════════════════════
# RBI TOOLS
# ═══════════════════════════════════════════════════════════════════════════════


@mcp.tool()
async def get_rbi_circulars(
    ctx: Context,
    department: Optional[str] = None,
    category: Optional[str] = None,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    limit: int = 20,
) -> str:
    """
    Fetch latest RBI circulars and notifications.
    
    Get regulatory updates from Reserve Bank of India including master circulars,
    notifications, and press releases.
    
    Args:
        department: Filter by RBI department:
            - "DOR" (Department of Regulation)
            - "DPSS" (Payment Systems)
            - "FMRD" (Financial Markets)
            - "IDMD" (Internal Debt Management)
        category: Filter by type: "Master Circular", "Notification", "Press Release"
        from_date: Start date (YYYY-MM-DD)
        to_date: End date (YYYY-MM-DD)
        limit: Maximum results (default 20)
    
    Returns:
        JSON with circulars list including circular number, date, subject, and URL
    """
    from src.eaip.mcp.rbi_tools import get_rbi_circulars as _get_circulars
    
    try:
        result = await _get_circulars(
            department=department,
            category=category,
            from_date=from_date,
            to_date=to_date,
            limit=limit,
        )
        return json.dumps(result, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.exception("get_rbi_circulars failed")
        return _json_error(str(e))


@mcp.tool()
async def get_bank_rates(ctx: Context) -> str:
    """
    Get current RBI policy rates.
    
    Returns current monetary policy rates set by RBI:
    - Repo Rate: Rate at which RBI lends to banks (key policy rate)
    - Reverse Repo Rate: Rate at which RBI borrows from banks
    - Bank Rate: Standard rate for long-term lending
    - CRR: Cash Reserve Ratio (% of deposits banks must keep with RBI)
    - SLR: Statutory Liquidity Ratio (% of deposits in liquid assets)
    - MSF Rate: Marginal Standing Facility rate
    
    Also includes:
    - Next MPC meeting date
    - Recent rate change history
    
    Returns:
        JSON with current rates and historical changes
    """
    from src.eaip.mcp.rbi_tools import get_bank_rates as _get_rates
    
    try:
        result = await _get_rates()
        return json.dumps(result, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.exception("get_bank_rates failed")
        return _json_error(str(e))


@mcp.tool()
async def search_master_directions(
    ctx: Context,
    query: str,
    category: Optional[str] = None,
    limit: int = 10,
) -> str:
    """
    Search RBI Master Directions.
    
    Master Directions are consolidated regulatory instructions for banks and NBFCs.
    Search for specific regulations like KYC, Digital Lending, NBFC norms, etc.
    
    Args:
        query: Search term (e.g., "KYC", "NBFC", "Digital Lending", "Basel III")
        category: Filter by:
            - "Banking Regulation"
            - "Non-Banking Regulation"
            - "Payment Systems"
            - "Foreign Exchange"
        limit: Maximum results (default 10)
    
    Returns:
        JSON with matching master directions including title, date, and URL
    """
    from src.eaip.mcp.rbi_tools import search_master_directions as _search_md
    
    try:
        result = await _search_md(query=query, category=category, limit=limit)
        return json.dumps(result, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.exception("search_master_directions failed")
        return _json_error(str(e))


@mcp.tool()
async def get_fema_updates(
    ctx: Context,
    category: Optional[str] = None,
    limit: int = 10,
) -> str:
    """
    Get FEMA (Foreign Exchange Management Act) updates.
    
    Latest notifications on foreign exchange regulations for:
    - Current Account transactions (trade)
    - Capital Account transactions (investments)
    - External Commercial Borrowings (ECB)
    - Foreign Direct Investment (FDI)
    - Overseas Direct Investment (ODI)
    - Liberalised Remittance Scheme (LRS)
    
    Args:
        category: Filter by: "Current Account", "Capital Account", "ECB", "FDI", "ODI", "LRS"
        limit: Maximum results (default 10)
    
    Returns:
        JSON with FEMA notifications and current limits/thresholds
    """
    from src.eaip.mcp.rbi_tools import get_fema_updates as _get_fema
    
    try:
        result = await _get_fema(category=category, limit=limit)
        return json.dumps(result, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.exception("get_fema_updates failed")
        return _json_error(str(e))


# ═══════════════════════════════════════════════════════════════════════════════
# COMPLIANCE TOOLS
# ═══════════════════════════════════════════════════════════════════════════════


@mcp.tool()
async def get_kyc_guidelines(
    ctx: Context,
    category: Optional[str] = None,
    customer_type: Optional[str] = None,
) -> str:
    """
    Get KYC (Know Your Customer) guidelines and requirements.
    
    Based on RBI Master Direction on KYC 2016 and PMLA rules.
    Includes Customer Due Diligence (CDD) requirements by risk level.
    
    Args:
        category: Filter by CDD level:
            - "SDD" (Simplified Due Diligence - low risk)
            - "CDD" (Customer Due Diligence - standard)
            - "EDD" (Enhanced Due Diligence - high risk/PEPs)
        customer_type: Filter by customer:
            - "Individual"
            - "Non-Individual" (Companies, Trusts)
            - "PEP" (Politically Exposed Person)
            - "NRI" (Non-Resident Indian)
    
    Returns:
        JSON with KYC guidelines, document requirements, and thresholds
    """
    from src.eaip.mcp.compliance_tools import get_kyc_guidelines as _get_kyc
    
    try:
        result = await _get_kyc(category=category, customer_type=customer_type)
        return json.dumps(result, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.exception("get_kyc_guidelines failed")
        return _json_error(str(e))


@mcp.tool()
async def get_aml_updates(
    ctx: Context,
    authority: Optional[str] = None,
    limit: int = 10,
) -> str:
    """
    Get AML (Anti-Money Laundering) updates and alerts.
    
    Latest updates from regulators on AML/CFT compliance including
    reporting requirements and typologies.
    
    Args:
        authority: Filter by issuing authority:
            - "RBI" (Reserve Bank of India)
            - "FIU-IND" (Financial Intelligence Unit)
            - "FATF" (Financial Action Task Force)
            - "SEBI" (Securities Exchange Board)
        limit: Maximum results (default 10)
    
    Returns:
        JSON with AML updates, reporting requirements (CTR, STR), and obligations
    """
    from src.eaip.mcp.compliance_tools import get_aml_updates as _get_aml
    
    try:
        result = await _get_aml(authority=authority, limit=limit)
        return json.dumps(result, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.exception("get_aml_updates failed")
        return _json_error(str(e))


@mcp.tool()
async def check_compliance_status(
    ctx: Context,
    regulation: Optional[str] = None,
) -> str:
    """
    Get compliance checklist and status tracker.
    
    Comprehensive checklist covering:
    - KYC/AML Compliance
    - RBI Prudential Norms (CRAR, LCR)
    - Data Protection (DPDP Act)
    - Cybersecurity Guidelines
    
    Args:
        regulation: Filter by specific regulation (e.g., "KYC", "Basel", "DPDP")
    
    Returns:
        JSON with compliance checklist, status summary, and upcoming deadlines
    """
    from src.eaip.mcp.compliance_tools import check_compliance_status as _check_status
    
    try:
        result = await _check_status(regulation=regulation)
        return json.dumps(result, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.exception("check_compliance_status failed")
        return _json_error(str(e))


# ═══════════════════════════════════════════════════════════════════════════════
# BANK INFORMATION TOOLS
# ═══════════════════════════════════════════════════════════════════════════════


@mcp.tool()
async def get_ifsc_details(ctx: Context, ifsc_code: str) -> str:
    """
    Get bank branch details by IFSC code.
    
    Look up any Indian bank branch using its 11-character IFSC code.
    Uses Razorpay's reliable IFSC API for up-to-date information.
    
    Args:
        ifsc_code: 11-character IFSC code (e.g., "SBIN0001234", "HDFC0000001")
    
    Returns:
        JSON with bank name, branch, address, MICR code, and payment capabilities
        (NEFT, RTGS, IMPS, UPI availability)
    """
    from src.eaip.mcp.bank_tools import get_ifsc_details as _get_ifsc
    
    try:
        result = await _get_ifsc(ifsc_code=ifsc_code)
        return json.dumps(result, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.exception("get_ifsc_details failed")
        return _json_error(str(e))


@mcp.tool()
async def get_bank_branches(
    ctx: Context,
    bank_name: str,
    city: Optional[str] = None,
    state: Optional[str] = None,
    limit: int = 20,
) -> str:
    """
    Search for bank branches.
    
    Find branches of any Indian bank with optional city/state filters.
    Supports common abbreviations (SBI, HDFC, ICICI, PNB, etc.)
    
    Args:
        bank_name: Bank name or abbreviation (e.g., "SBI", "HDFC Bank")
        city: Filter by city (e.g., "Mumbai", "Delhi")
        state: Filter by state (e.g., "Maharashtra", "Karnataka")
        limit: Maximum results (default 20)
    
    Returns:
        JSON with matching branches including IFSC, address, and contact
    """
    from src.eaip.mcp.bank_tools import get_bank_branches as _get_branches
    
    try:
        result = await _get_branches(
            bank_name=bank_name,
            city=city,
            state=state,
            limit=limit,
        )
        return json.dumps(result, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.exception("get_bank_branches failed")
        return _json_error(str(e))


@mcp.tool()
async def get_bank_holidays(
    ctx: Context,
    year: Optional[int] = None,
    state: Optional[str] = None,
    month: Optional[int] = None,
) -> str:
    """
    Get bank holidays as per RBI.
    
    Complete list of bank holidays including:
    - National holidays (Republic Day, Independence Day, etc.)
    - Religious holidays (Diwali, Eid, Christmas, etc.)
    - Regional holidays (state-specific)
    - 2nd and 4th Saturdays (bank off days)
    
    Args:
        year: Year (default: current year)
        state: Filter by state (e.g., "Maharashtra", "Karnataka", "Tamil Nadu")
        month: Filter by month (1-12)
    
    Returns:
        JSON with holidays list and 2nd/4th Saturday dates
    """
    from src.eaip.mcp.bank_tools import get_bank_holidays as _get_holidays
    
    try:
        result = await _get_holidays(year=year, state=state, month=month)
        return json.dumps(result, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.exception("get_bank_holidays failed")
        return _json_error(str(e))


# ═══════════════════════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════════════════════


def main():
    """Run the EAIP MCP server."""
    import argparse
    
    parser = argparse.ArgumentParser(description="EAIP MCP Server for Banking & RBI Tools")
    parser.add_argument(
        "--transport",
        choices=["stdio", "sse"],
        default="stdio",
        help="Transport type (default: stdio)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8080,
        help="Port for SSE transport (default: 8080)",
    )
    args = parser.parse_args()
    
    # Configure logging
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )
    
    if args.transport == "stdio":
        mcp.run(transport="stdio")
    else:
        mcp.run(transport="sse", sse_port=args.port)


if __name__ == "__main__":
    main()
