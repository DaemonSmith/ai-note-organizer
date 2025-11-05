---
type: money
domain: finance
status: {{status}}
tags: [finance, {{client_name_lower}}, payments]
created: {{created_date}}
updated: {{updated_date}}
client: {{client_name}}
---

# {{client_name}} - Financial Records

## Client
[[{{client_name}}-Client-Overview]]

## Payment History
| Date | Amount | Type | Status | Notes |
|------|--------|------|--------|-------|
{{payment_rows}}

## Invoices
{{invoices}}

## Rates & Pricing
- **Hourly Rate**: {{hourly_rate}}
- **Project Rate**: {{project_rate}}
- **Payment Terms**: {{payment_terms}}

## Outstanding
{{outstanding_payments}}

## Total Revenue
**Total**: {{total_revenue}}
