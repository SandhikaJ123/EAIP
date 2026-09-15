# EAIP Domain Knowledge Templates

This document outlines the types of domain-specific knowledge that should be in EAIP's knowledge base
for banking/financial services enterprises.

---

## 1. Product Knowledge

### Loan Products
For each loan product, include:
- **Product Name**: Official name and common names
- **Eligibility Criteria**: Age, income, employment, credit score
- **Interest Rates**: Current rates, how they're determined
- **Loan Amount**: Min/max limits
- **Tenure**: Available terms
- **Documentation**: Required documents with descriptions
- **Processing Fee**: Fee structure
- **Prepayment/Foreclosure**: Terms and charges
- **EMI Calculation**: Formula or examples

### Example Structure:
```yaml
product_name: "Home Loan"
aliases: ["Housing Loan", "Mortgage Loan", "Property Loan"]
category: "Retail Lending"
eligibility:
  age: "21-65 years"
  min_income: "Rs. 25,000/month (salaried), Rs. 3L/year (self-employed)"
  employment: "Min 2 years continuous employment"
  credit_score: "750+ preferred, 650 minimum"
interest_rate:
  current: "8.5% - 9.5% p.a."
  type: "Floating/Fixed available"
  benchmark: "MCLR/RLLR based"
loan_amount:
  min: "Rs. 5 Lakhs"
  max: "Rs. 5 Crores (up to 80% of property value)"
tenure: "5 to 30 years"
processing_fee: "0.5% of loan amount (min Rs. 10,000)"
documents_required:
  - "Identity Proof (Aadhaar/PAN/Passport)"
  - "Address Proof (Utility bills/Rental agreement)"
  - "Income Proof (Salary slips/ITR)"
  - "Property Documents"
  - "Bank Statements (6 months)"
```

---

## 2. Policy Knowledge

For each policy document, include:
- **Policy Name & ID**: Official reference
- **Effective Date**: When it became active
- **Supersedes**: What previous policy it replaces
- **Scope**: Who it applies to
- **Key Provisions**: Main rules/requirements
- **Exceptions**: Known exceptions or special cases
- **Approval Authority**: Who can approve exceptions
- **Related Policies**: Cross-references
- **Contact**: Who to reach for questions

### Example Structure:
```yaml
policy_id: "POL-2024-LENDING-001"
policy_name: "Retail Lending Policy"
effective_date: "2024-01-01"
supersedes: "POL-2022-LENDING-003"
scope: "All retail lending products and processes"
key_provisions:
  - "All loans above Rs. 50L require regional manager approval"
  - "Credit score below 650 requires exception approval"
  - "Income verification mandatory for all applicants"
exceptions:
  - "Government employees may get relaxed documentation"
  - "Existing customers with good track record may get rate benefits"
approval_matrix:
  - amount: "Up to Rs. 50L"
    authority: "Branch Manager"
  - amount: "Rs. 50L - 2Cr"
    authority: "Regional Manager"
  - amount: "Above Rs. 2Cr"
    authority: "Zonal Head"
related_policies:
  - "POL-2024-KYC-001"
  - "POL-2024-CREDIT-001"
contact: "lending.policy@bank.com"
```

---

## 3. Process Knowledge

For each process, include:
- **Process Name**: Clear identifier
- **Trigger**: What initiates the process
- **Steps**: Sequential steps with owner
- **SLA**: Time expectations
- **Documents**: Inputs/outputs at each stage
- **Decision Points**: Where branching occurs
- **Escalation**: When and how to escalate
- **Systems**: IT systems involved

### Example Structure:
```yaml
process_name: "Loan Application Processing"
trigger: "Customer submits loan application"
steps:
  - step: 1
    name: "Application Receipt"
    owner: "Branch Operations"
    sla: "Same day"
    action: "Log application, verify completeness"
    output: "Application ID generated"
  - step: 2
    name: "Document Verification"
    owner: "Credit Team"
    sla: "2 working days"
    action: "Verify all documents for authenticity"
    output: "Verification checklist"
  - step: 3
    name: "Credit Assessment"
    owner: "Credit Analyst"
    sla: "3 working days"
    action: "Evaluate creditworthiness, CIBIL check"
    output: "Credit score, risk rating"
  - step: 4
    name: "Approval"
    owner: "As per approval matrix"
    sla: "1-3 days based on amount"
    action: "Review and approve/reject/modify"
    output: "Sanction letter or rejection"
decision_points:
  - at_step: 3
    condition: "Credit score < 650"
    action: "Route to exception committee"
escalation:
  - condition: "SLA breach"
    action: "Auto-escalate to supervisor"
systems: ["LOS", "CIBIL", "Core Banking"]
```

---

## 4. Regulatory Knowledge

For regulatory requirements, include:
- **Regulation Name**: Official title
- **Regulator**: RBI/SEBI/etc.
- **Reference**: Circular number, date
- **Applicability**: What it applies to
- **Key Requirements**: Main compliance points
- **Deadlines**: Implementation dates
- **Penalties**: Non-compliance consequences
- **Internal Mapping**: How we comply

### Example Structure:
```yaml
regulation_name: "KYC Master Direction"
regulator: "RBI"
reference: "RBI/2016-17/12 dated 25-Feb-2016"
last_updated: "2024-01-15"
applicability: "All banks and regulated entities"
key_requirements:
  - "Customer identification - OVD (Officially Valid Documents)"
  - "Customer due diligence - risk categorization"
  - "Periodic updation of KYC"
  - "CKYC registry compliance"
deadlines:
  - "Low risk: KYC update every 10 years"
  - "Medium risk: KYC update every 8 years"
  - "High risk: KYC update every 2 years"
penalties:
  - "Monetary penalty up to Rs. 1 Crore per violation"
  - "Business restrictions"
internal_compliance:
  policy_ref: "POL-2024-KYC-001"
  system: "KYC Management System"
  process: "Customer Onboarding Process"
```

---

## 5. FAQ Knowledge

Structure FAQs to be easily searchable:
- **Question**: Multiple phrasings
- **Answer**: Clear, concise answer
- **Category**: For grouping
- **Related**: Links to related FAQs
- **Sources**: Where answer comes from

### Example Structure:
```yaml
faq_id: "FAQ-LOAN-001"
question_variations:
  - "What is the minimum credit score for a home loan?"
  - "Credit score requirement for housing loan"
  - "CIBIL score needed for home loan"
  - "What credit score do I need for mortgage?"
answer: |
  The minimum credit score for a home loan is 650. However, for best interest 
  rates and faster approval, a score of 750+ is recommended.
  
  Score-based treatment:
  - 750+: Best rates, fast-track approval
  - 700-749: Standard rates, normal processing
  - 650-699: Higher rates, additional documentation
  - Below 650: Requires exception approval, may need co-applicant
category: "Home Loan"
subcategory: "Eligibility"
related_faqs:
  - "FAQ-LOAN-002" # How to improve credit score
  - "FAQ-LOAN-015" # Documents required
source: "POL-2024-LENDING-001, Section 4.2"
```

---

## 6. Contact/Escalation Knowledge

```yaml
department: "Home Loans"
contacts:
  - role: "General Queries"
    channel: "homeloans@bank.com"
    phone: "1800-XXX-XXXX"
    hours: "9 AM - 6 PM, Mon-Sat"
  - role: "Complaints"
    channel: "complaints@bank.com"
    sla: "48 hours response"
  - role: "Status Check"
    channel: "SMS STATUS to 56789"
escalation_matrix:
  - level: 1
    contact: "Branch Manager"
    sla: "24 hours"
  - level: 2
    contact: "Regional Head"
    sla: "48 hours"
  - level: 3
    contact: "Customer Service Head"
    sla: "72 hours"
```

---

## Knowledge Base Maintenance

### Update Triggers
- New product launch
- Policy changes
- Regulatory updates
- Process modifications
- FAQ additions from common queries

### Quality Checks
- Accuracy verification quarterly
- Outdated content removal
- Cross-reference validation
- User feedback incorporation
