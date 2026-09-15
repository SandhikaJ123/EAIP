"""
Compliance MCP Tools

Tools for KYC, AML, and regulatory compliance:
- KYC Guidelines (PMLA, RBI KYC Master Direction)
- AML Updates (Anti-Money Laundering)
- Compliance status checks
"""

from datetime import datetime
from typing import Optional
from dataclasses import dataclass, asdict
import structlog

logger = structlog.get_logger()


# ═══════════════════════════════════════════════════════════════════════════════
# DATA CLASSES
# ═══════════════════════════════════════════════════════════════════════════════


@dataclass
class KYCGuideline:
    """KYC Guideline/Requirement."""
    guideline_id: str
    title: str
    category: str  # "Customer Due Diligence", "Simplified Due Diligence", "Enhanced Due Diligence"
    description: str
    effective_date: str
    source: str
    url: str


@dataclass
class AMLUpdate:
    """AML (Anti-Money Laundering) update."""
    update_id: str
    title: str
    date: str
    authority: str  # "RBI", "FIU-IND", "SEBI"
    category: str
    summary: str
    url: str


@dataclass
class ComplianceItem:
    """Compliance checklist item."""
    item_id: str
    requirement: str
    regulation: str
    frequency: str  # "One-time", "Annual", "Ongoing", "Event-based"
    last_review: Optional[str]
    status: str  # "Compliant", "Non-Compliant", "Pending Review"
    notes: str


# ═══════════════════════════════════════════════════════════════════════════════
# KYC GUIDELINES
# ═══════════════════════════════════════════════════════════════════════════════


async def get_kyc_guidelines(
    category: Optional[str] = None,
    customer_type: Optional[str] = None,
) -> dict:
    """
    Get KYC (Know Your Customer) guidelines and requirements.
    
    Based on:
    - RBI Master Direction on KYC, 2016 (updated 2024)
    - Prevention of Money Laundering Act (PMLA), 2002
    - Prevention of Money Laundering Rules, 2005
    
    Args:
        category: Filter by CDD level:
            - "SDD" - Simplified Due Diligence (low-risk)
            - "CDD" - Customer Due Diligence (standard)
            - "EDD" - Enhanced Due Diligence (high-risk, PEPs)
        customer_type: Filter by customer type:
            - "Individual"
            - "Non-Individual" (Companies, Trusts, etc.)
            - "PEP" (Politically Exposed Person)
            - "NRI" (Non-Resident Indian)
            - "FII" (Foreign Institutional Investor)
    
    Returns:
        dict with KYC guidelines and document requirements
    """
    logger.info("fetching_kyc_guidelines", category=category, customer_type=customer_type)
    
    guidelines = [
        KYCGuideline(
            guideline_id="KYC-001",
            title="Customer Identification - OVDs (Officially Valid Documents)",
            category="CDD",
            description="Acceptable OVDs: Passport, Driving License, Voter ID, Aadhaar (subject to conditions), NREGA Job Card. One OVD with current address required.",
            effective_date="2016-02-25",
            source="RBI Master Direction on KYC",
            url="https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=11566",
        ),
        KYCGuideline(
            guideline_id="KYC-002",
            title="Video-based Customer Identification Process (V-CIP)",
            category="CDD",
            description="RE may undertake V-CIP for individual customers. Must be live, seamless, secure, real-time, consent-based. Random audit of 5% recordings.",
            effective_date="2020-01-09",
            source="RBI Master Direction on KYC - Amendment",
            url="https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=11566",
        ),
        KYCGuideline(
            guideline_id="KYC-003",
            title="Simplified Due Diligence (SDD) Accounts",
            category="SDD",
            description="For low-risk customers: Small accounts with balance ≤₹50,000 and monthly credits ≤₹1,00,000. Only self-certification of address needed if OVD shows different address.",
            effective_date="2016-02-25",
            source="RBI Master Direction on KYC",
            url="https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=11566",
        ),
        KYCGuideline(
            guideline_id="KYC-004",
            title="Enhanced Due Diligence (EDD) - PEPs",
            category="EDD",
            description="PEPs require: Senior management approval, source of funds verification, enhanced ongoing monitoring, beneficial ownership determination. Applies to family members and close associates of PEPs.",
            effective_date="2016-02-25",
            source="RBI Master Direction on KYC",
            url="https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=11566",
        ),
        KYCGuideline(
            guideline_id="KYC-005",
            title="Beneficial Owner Identification",
            category="CDD",
            description="For companies: Identify persons with >25% ownership or control. For trusts: Identify settlor, trustees, beneficiaries. For partnerships: Identify partners with >15% capital/profits.",
            effective_date="2016-02-25",
            source="RBI Master Direction on KYC & PMLA Rules",
            url="https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=11566",
        ),
        KYCGuideline(
            guideline_id="KYC-006",
            title="Periodic KYC Update",
            category="CDD",
            description="High risk: Annual. Medium risk: Once in 8 years. Low risk: Once in 10 years. Non-updation doesn't warrant account freeze for existing operational accounts.",
            effective_date="2023-04-01",
            source="RBI Circular DOR.AML.REC/23/14.01.001/2023-24",
            url="https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=12521",
        ),
        KYCGuideline(
            guideline_id="KYC-007",
            title="Central KYC (CKYC) Registration",
            category="CDD",
            description="Upload KYC records to CERSAI within 10 days of account opening. Generate 14-digit KYC Identifier (KIN). Accept existing KIN for inter-operable KYC.",
            effective_date="2017-04-01",
            source="PMLA Amendment Rules 2017",
            url="https://ckycindia.in/",
        ),
        KYCGuideline(
            guideline_id="KYC-008",
            title="Non-Individual KYC - Companies",
            category="CDD",
            description="Required: Certificate of Incorporation, MOA/AOA, Board Resolution, PAN, GST Registration, List of Directors with KYC, Beneficial Ownership Declaration.",
            effective_date="2016-02-25",
            source="RBI Master Direction on KYC",
            url="https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=11566",
        ),
    ]
    
    # Filter
    filtered = guidelines
    if category:
        filtered = [g for g in filtered if category.upper() == g.category.upper()]
    
    # Document requirements by customer type
    doc_requirements = _get_document_requirements(customer_type)
    
    return {
        "status": "success",
        "count": len(filtered),
        "guidelines": [asdict(g) for g in filtered],
        "document_requirements": doc_requirements,
        "key_thresholds": {
            "sdd_balance_limit": "₹50,000",
            "sdd_monthly_credit_limit": "₹1,00,000",
            "beneficial_owner_threshold_company": "25%",
            "beneficial_owner_threshold_partnership": "15%",
            "ctr_threshold": "₹10,00,000 (cash)",
            "str_threshold": "No threshold - suspicion based",
        },
        "regulatory_framework": [
            "Prevention of Money Laundering Act (PMLA), 2002",
            "Prevention of Money Laundering Rules, 2005",
            "RBI Master Direction on KYC, 2016",
            "FATF Recommendations",
        ],
    }


def _get_document_requirements(customer_type: str = None) -> dict:
    """Get document requirements by customer type."""
    requirements = {
        "Individual": {
            "identity_proof": ["Passport", "Voter ID", "Driving License", "Aadhaar", "NREGA Job Card"],
            "address_proof": ["Same as identity (if current address)", "Utility Bill (<2 months)", "Bank Statement"],
            "photograph": "Recent passport-size photograph",
            "pan": "PAN Card (mandatory for >₹50,000 transactions)",
        },
        "Non-Individual_Company": {
            "basic": ["Certificate of Incorporation", "MOA & AOA", "Board Resolution"],
            "tax": ["PAN Card", "GST Registration Certificate"],
            "directors": "KYC of all directors",
            "beneficial_owners": "KYC of persons with >25% ownership/control",
            "financial": "Latest Audited Financials (for credit decisions)",
        },
        "Non-Individual_Partnership": {
            "basic": ["Partnership Deed", "Registration Certificate (if registered)"],
            "partners": "KYC of all partners",
            "beneficial_owners": "KYC of partners with >15% share",
            "tax": "PAN Card, GST Registration",
        },
        "Non-Individual_Trust": {
            "basic": ["Trust Deed", "Registration Certificate"],
            "trustees": "KYC of all trustees",
            "beneficiaries": "KYC of identified beneficiaries",
            "settlor": "KYC of settlor",
        },
        "NRI": {
            "identity": ["Valid Passport", "Visa", "OCI Card (if applicable)"],
            "address": ["Overseas Address Proof", "Indian Address (if applicable)"],
            "tax": "PAN Card (if available)",
            "additional": "Employment proof / Business documents (for NRE/NRO accounts)",
        },
        "PEP": {
            "standard_kyc": "All standard CDD documents",
            "source_of_funds": "Declaration/Documentation of source of wealth",
            "additional_verification": "Enhanced background checks",
            "approval": "Senior management approval required",
        },
    }
    
    if customer_type:
        key = customer_type.replace(" ", "_")
        for k, v in requirements.items():
            if customer_type.lower() in k.lower():
                return {k: v}
    
    return requirements


# ═══════════════════════════════════════════════════════════════════════════════
# AML UPDATES
# ═══════════════════════════════════════════════════════════════════════════════


async def get_aml_updates(
    authority: Optional[str] = None,
    limit: int = 10,
) -> dict:
    """
    Get AML (Anti-Money Laundering) updates and alerts.
    
    Sources:
    - RBI circulars on AML/CFT
    - FIU-IND (Financial Intelligence Unit - India) updates
    - FATF updates relevant to India
    
    Args:
        authority: Filter by issuing authority ("RBI", "FIU-IND", "FATF", "SEBI")
        limit: Maximum results
    
    Returns:
        dict with AML updates and reporting requirements
    """
    logger.info("fetching_aml_updates", authority=authority)
    
    updates = [
        AMLUpdate(
            update_id="AML-2024-001",
            title="Enhanced Monitoring of High-Value Transactions",
            date="2024-05-20",
            authority="RBI",
            category="Transaction Monitoring",
            summary="Banks advised to enhance real-time monitoring for transactions above ₹10 lakh. AI/ML-based detection encouraged.",
            url="https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=12340",
        ),
        AMLUpdate(
            update_id="AML-2024-002",
            title="Updated List of High-Risk Jurisdictions",
            date="2024-05-15",
            authority="FATF",
            category="Jurisdiction Risk",
            summary="FATF updated list of jurisdictions with strategic AML/CFT deficiencies. Enhanced due diligence required for transactions.",
            url="https://www.fatf-gafi.org/en/publications/High-risk-and-other-monitored-jurisdictions.html",
        ),
        AMLUpdate(
            update_id="AML-2024-003",
            title="FIU-IND Reporting Format Changes",
            date="2024-04-01",
            authority="FIU-IND",
            category="Reporting",
            summary="New XML schema for CTR/STR submissions. FINnet 2.0 platform mandatory from July 2024.",
            url="https://fiuindia.gov.in/",
        ),
        AMLUpdate(
            update_id="AML-2024-004",
            title="Correspondent Banking Due Diligence",
            date="2024-03-15",
            authority="RBI",
            category="Correspondent Banking",
            summary="Enhanced due diligence for respondent banks in high-risk jurisdictions. Shell bank relationships prohibited.",
            url="https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=12320",
        ),
        AMLUpdate(
            update_id="AML-2024-005",
            title="Virtual Assets - AML Framework",
            date="2024-02-28",
            authority="RBI",
            category="Virtual Assets",
            summary="AML/CFT framework for virtual asset transactions. Travel rule compliance for VASPs.",
            url="https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=12310",
        ),
    ]
    
    # Filter
    filtered = updates
    if authority:
        filtered = [u for u in updates if authority.upper() in u.authority.upper()]
    
    return {
        "status": "success",
        "count": len(filtered[:limit]),
        "updates": [asdict(u) for u in filtered[:limit]],
        "reporting_requirements": {
            "CTR": {
                "name": "Cash Transaction Report",
                "threshold": "₹10,00,000 or above in cash",
                "deadline": "15 days from transaction date",
                "submit_to": "FIU-IND",
            },
            "STR": {
                "name": "Suspicious Transaction Report",
                "threshold": "No threshold - suspicion based",
                "deadline": "7 working days from determination",
                "submit_to": "FIU-IND",
            },
            "NTR": {
                "name": "Non-Profit Transaction Report",
                "threshold": "₹10,00,000 or above",
                "deadline": "15 days from transaction date",
                "submit_to": "FIU-IND",
            },
            "CCR": {
                "name": "Counterfeit Currency Report",
                "threshold": "Any counterfeit note detected",
                "deadline": "Immediate + Monthly consolidation",
                "submit_to": "RBI/Police",
            },
        },
        "key_obligations": [
            "Maintain transaction records for 5 years after transaction",
            "Maintain KYC records for 5 years after account closure",
            "Designate Principal Officer for FIU correspondence",
            "Train staff on AML/CFT annually",
            "Conduct independent AML audit annually",
        ],
    }


# ═══════════════════════════════════════════════════════════════════════════════
# COMPLIANCE STATUS
# ═══════════════════════════════════════════════════════════════════════════════


async def check_compliance_status(
    regulation: Optional[str] = None,
) -> dict:
    """
    Get compliance checklist and status tracker.
    
    Covers key regulatory compliance areas:
    - KYC/AML Compliance
    - RBI Prudential Norms
    - Data Protection (DPDP Act)
    - Cybersecurity Guidelines
    
    Args:
        regulation: Filter by specific regulation
    
    Returns:
        dict with compliance checklist items
    """
    logger.info("checking_compliance_status", regulation=regulation)
    
    checklist = [
        # KYC/AML
        ComplianceItem(
            item_id="COMP-001",
            requirement="KYC Policy approved by Board",
            regulation="RBI Master Direction on KYC",
            frequency="Annual Review",
            last_review=None,
            status="Pending Review",
            notes="Policy should cover CDD, EDD, ongoing monitoring, record keeping",
        ),
        ComplianceItem(
            item_id="COMP-002",
            requirement="Principal Officer designated for FIU",
            regulation="PMLA Rules",
            frequency="One-time (update on change)",
            last_review=None,
            status="Pending Review",
            notes="PO details to be registered on FINnet",
        ),
        ComplianceItem(
            item_id="COMP-003",
            requirement="AML/CFT Staff Training",
            regulation="RBI Master Direction on KYC",
            frequency="Annual",
            last_review=None,
            status="Pending Review",
            notes="Cover red flags, reporting procedures, recent typologies",
        ),
        ComplianceItem(
            item_id="COMP-004",
            requirement="Independent AML Audit",
            regulation="RBI Master Direction on KYC",
            frequency="Annual",
            last_review=None,
            status="Pending Review",
            notes="Internal/External audit of AML compliance",
        ),
        # Data Protection
        ComplianceItem(
            item_id="COMP-005",
            requirement="Data Protection Impact Assessment",
            regulation="DPDP Act, 2023",
            frequency="Before new processing",
            last_review=None,
            status="Pending Review",
            notes="Required for significant data fiduciaries",
        ),
        ComplianceItem(
            item_id="COMP-006",
            requirement="Consent Management System",
            regulation="DPDP Act, 2023",
            frequency="Ongoing",
            last_review=None,
            status="Pending Review",
            notes="Mechanism to obtain, record, withdraw consent",
        ),
        # Cybersecurity
        ComplianceItem(
            item_id="COMP-007",
            requirement="Cyber Security Policy",
            regulation="RBI Cyber Security Framework",
            frequency="Annual Review",
            last_review=None,
            status="Pending Review",
            notes="Board-approved, covers people, process, technology",
        ),
        ComplianceItem(
            item_id="COMP-008",
            requirement="Vulnerability Assessment & Penetration Testing",
            regulation="RBI Cyber Security Framework",
            frequency="Annual (VAPT), Quarterly (VA)",
            last_review=None,
            status="Pending Review",
            notes="CERT-In empaneled auditor for banks",
        ),
        # Prudential
        ComplianceItem(
            item_id="COMP-009",
            requirement="Capital Adequacy (CRAR)",
            regulation="Basel III",
            frequency="Quarterly",
            last_review=None,
            status="Pending Review",
            notes="Minimum 11.5% for SCBs (including CCB)",
        ),
        ComplianceItem(
            item_id="COMP-010",
            requirement="Liquidity Coverage Ratio (LCR)",
            regulation="Basel III",
            frequency="Daily monitoring, Monthly reporting",
            last_review=None,
            status="Pending Review",
            notes="Minimum 100%",
        ),
    ]
    
    # Filter
    filtered = checklist
    if regulation:
        filtered = [c for c in checklist if regulation.lower() in c.regulation.lower()]
    
    # Summary stats
    total = len(filtered)
    compliant = len([c for c in filtered if c.status == "Compliant"])
    pending = len([c for c in filtered if c.status == "Pending Review"])
    non_compliant = len([c for c in filtered if c.status == "Non-Compliant"])
    
    return {
        "status": "success",
        "summary": {
            "total_items": total,
            "compliant": compliant,
            "pending_review": pending,
            "non_compliant": non_compliant,
            "compliance_score": f"{(compliant / total * 100):.1f}%" if total > 0 else "N/A",
        },
        "checklist": [asdict(c) for c in filtered],
        "upcoming_deadlines": [
            {"item": "CTR Filing", "deadline": "15th of each month", "regulation": "PMLA"},
            {"item": "LCR Disclosure", "deadline": "Quarterly", "regulation": "Basel III"},
            {"item": "CRAR Returns", "deadline": "Quarterly", "regulation": "RBI Returns"},
        ],
        "regulatory_contacts": {
            "RBI_Helpdesk": "helpline@rbi.org.in",
            "FIU_IND": "director@fiuindia.gov.in",
            "CERSAI_CKYC": "support@cersai.org.in",
        },
    }
