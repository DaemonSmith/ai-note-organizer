"""
Money Flow Analyzer

Extracts and tracks all money mentions across client files.
Builds complete payment history and financial overview.
Generates Money.md files with formulas and calculations.
"""

import re
import logging
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass
from datetime import datetime
from collections import defaultdict
import frontmatter

logger = logging.getLogger(__name__)


@dataclass
class PaymentRecord:
    """Single payment record"""
    amount: float
    currency: str
    date: Optional[str] = None
    type: str = "unknown"  # payment_received, invoice_sent, rate_agreed, etc.
    source_file: str = ""
    context: str = ""
    description: str = ""


@dataclass
class MoneyFlow:
    """Complete money flow for a client"""
    client_name: str
    total_received: float = 0.0
    total_invoiced: float = 0.0
    outstanding: float = 0.0
    hourly_rate: Optional[float] = None
    payment_history: List[PaymentRecord] = None
    invoices: List[PaymentRecord] = None
    rates: List[PaymentRecord] = None

    def __post_init__(self):
        if self.payment_history is None:
            self.payment_history = []
        if self.invoices is None:
            self.invoices = []
        if self.rates is None:
            self.rates = []


class MoneyFlowAnalyzer:
    """
    Analyzes money flow across all client files.
    Extracts payments, invoices, rates from conversations and notes.
    """

    # Money keywords for grepping
    MONEY_KEYWORDS = [
        '$', 'USD', 'usd', 'dollars', 'payment', 'paid', 'pay',
        'invoice', 'bill', 'charge', 'fee', 'rate', 'hourly',
        'received', 'sent', 'transfer', 'cost', 'price'
    ]

    # Money patterns (more comprehensive)
    MONEY_PATTERNS = [
        r'\$\s*[\d,]+\.?\d*',  # $1,200.00 or $ 1200
        r'[\d,]+\.?\d*\s*(?:USD|usd|dollars?)',  # 1200 USD
        r'(?:paid|received|got|sent)\s+\$?[\d,]+\.?\d*',  # paid $500
        r'(?:invoice|bill)\s+(?:of|for|#)?\s*\$?[\d,]+\.?\d*',  # invoice #1234 for $500
        r'(?:rate|hourly)\s*:?\s*\$?[\d,]+\.?\d*\s*(?:/hr|per hour|/hour)?',  # rate: $45/hr
        r'\$?[\d,]+\.?\d*\s*(?:per hour|/hr|hourly)',  # $45 per hour
    ]

    def __init__(self, llm_client, s3_client, vault_context, template_manager):
        """
        Initialize money flow analyzer.

        Args:
            llm_client: LLM client for extraction
            s3_client: S3 client for reading files
            vault_context: Vault context for file lookups
            template_manager: Template manager for money files
        """
        self.llm = llm_client
        self.s3 = s3_client
        self.vault_context = vault_context
        self.template_manager = template_manager
        logger.info("MoneyFlowAnalyzer initialized")

    def analyze_client_money_flow(self, client_name: str) -> MoneyFlow:
        """
        Analyze complete money flow for a client.

        Strategy:
        1. Get all client files from vault context
        2. Grep each file for money keywords
        3. Extract money mentions using regex + LLM
        4. Classify mentions (payment, invoice, rate)
        5. Build payment history
        6. Calculate totals

        Args:
            client_name: Client name

        Returns:
            MoneyFlow with complete analysis
        """
        logger.info(f"Analyzing money flow for client: {client_name}")

        money_flow = MoneyFlow(client_name=client_name)

        # Get all client files
        client_files = self.vault_context.get_client_files(client_name)

        if not client_files:
            logger.warning(f"No files found for client: {client_name}")
            return money_flow

        logger.info(f"Scanning {len(client_files)} files for money mentions")

        # Scan each file for money mentions
        all_mentions = []

        for file_info in client_files:
            file_path = file_info['path']

            # Skip money file itself to avoid circular extraction
            if 'Money' in file_path:
                continue

            # Read file content
            try:
                content = self.s3.read_file(file_path)

                # Quick grep check before expensive LLM call
                if self._contains_money_keywords(content):
                    # Extract money mentions
                    mentions = self.extract_money_from_text(content, file_path)
                    all_mentions.extend(mentions)
                    logger.debug(f"Found {len(mentions)} money mentions in {file_path}")

            except Exception as e:
                logger.error(f"Error reading file {file_path}: {e}")
                continue

        logger.info(f"Total money mentions found: {len(all_mentions)}")

        # Classify mentions
        for mention in all_mentions:
            if mention.type == 'payment_received':
                money_flow.payment_history.append(mention)
                money_flow.total_received += mention.amount

            elif mention.type == 'invoice_sent':
                money_flow.invoices.append(mention)
                money_flow.total_invoiced += mention.amount

            elif mention.type == 'rate_agreed':
                money_flow.rates.append(mention)
                if 'hourly' in mention.context.lower() or '/hr' in mention.context.lower():
                    money_flow.hourly_rate = mention.amount

        # Calculate outstanding
        money_flow.outstanding = money_flow.total_invoiced - money_flow.total_received

        # Sort payment history by date
        money_flow.payment_history.sort(key=lambda x: x.date or '9999-99-99', reverse=True)
        money_flow.invoices.sort(key=lambda x: x.date or '9999-99-99', reverse=True)

        logger.info(f"Money flow analysis complete: received=${money_flow.total_received}, invoiced=${money_flow.total_invoiced}")

        return money_flow

    def extract_money_from_text(self, text: str, source_file: str = "") -> List[PaymentRecord]:
        """
        Extract money mentions from text using regex + LLM.

        Args:
            text: Text to analyze
            source_file: Source file path for reference

        Returns:
            List of PaymentRecord objects
        """
        payment_records = []

        # First pass: Regex extraction
        for pattern in self.MONEY_PATTERNS:
            matches = re.finditer(pattern, text, re.IGNORECASE)

            for match in matches:
                # Extract amount
                amount_text = match.group()
                amount = self._parse_amount(amount_text)

                if amount <= 0:
                    continue

                # Get context (100 chars before and after)
                start = max(0, match.start() - 100)
                end = min(len(text), match.end() + 100)
                context = text[start:end].strip()

                # Classify type from context
                payment_type = self._classify_money_type(context)

                # Extract date from context
                date = self._extract_date_from_context(context)

                # Generate description
                description = self._generate_description(context, payment_type, amount)

                payment_records.append(PaymentRecord(
                    amount=amount,
                    currency='USD',
                    date=date,
                    type=payment_type,
                    source_file=source_file,
                    context=context,
                    description=description
                ))

        # Second pass: LLM refinement (if we found candidates)
        if payment_records:
            payment_records = self._llm_refine_payments(text, payment_records)

        # Deduplicate (same amount + same date + same type)
        payment_records = self._deduplicate_payments(payment_records)

        return payment_records

    def update_money_file(self, client_name: str, client_structure, money_flow: MoneyFlow) -> str:
        """
        Update or create money file with complete payment history.

        Args:
            client_name: Client name
            client_structure: ClientStructure with file paths
            money_flow: MoneyFlow analysis result

        Returns:
            Path to updated money file
        """
        logger.info(f"Updating money file for {client_name}")

        money_path = client_structure.money_path

        # Generate money file content
        content = self.generate_money_file(client_name, money_flow)

        # Write to S3
        self.s3.write_file(money_path, content)

        logger.info(f"Money file updated: {money_path}")

        return money_path

    def generate_money_file(self, client_name: str, money_flow: MoneyFlow) -> str:
        """
        Generate complete money file content.

        Includes:
        - Summary with totals
        - Payment history table
        - Invoice tracking
        - Rate information
        - Formulas for calculations

        Args:
            client_name: Client name
            money_flow: MoneyFlow analysis

        Returns:
            Complete markdown content
        """
        # Build frontmatter
        metadata = {
            'type': 'money',
            'client': client_name,
            'status': 'active',
            'created': datetime.now().strftime('%Y-%m-%d'),
            'updated': datetime.now().strftime('%Y-%m-%d'),
            'tags': ['money', 'finance', client_name.lower().replace(' ', '-')],
        }

        # Build content sections
        sections = []

        # Title
        sections.append(f"# {client_name} - Financial Overview\n")

        # Summary
        sections.append("## Summary\n")
        sections.append(f"- **Total Received**: ${money_flow.total_received:,.2f}")
        sections.append(f"- **Total Invoiced**: ${money_flow.total_invoiced:,.2f}")
        sections.append(f"- **Outstanding**: ${money_flow.outstanding:,.2f}")

        if money_flow.hourly_rate:
            sections.append(f"- **Hourly Rate**: ${money_flow.hourly_rate:.2f}/hr")

        sections.append("")

        # Payment History Table
        if money_flow.payment_history:
            sections.append("## Payment History\n")
            sections.append("| Date | Amount | Description | Source |")
            sections.append("|------|--------|-------------|--------|")

            for payment in money_flow.payment_history:
                date = payment.date or 'N/A'
                amount = f"${payment.amount:,.2f}"
                description = payment.description[:50]
                source = payment.source_file.split('/')[-1]

                sections.append(f"| {date} | {amount} | {description} | [[{source}]] |")

            sections.append("")

            # Add total formula
            amounts = [p.amount for p in money_flow.payment_history]
            amounts_str = ', '.join(str(a) for a in amounts)
            sections.append(f"**Total**: `=SUM({amounts_str})` → **${sum(amounts):,.2f}**\n")

        # Invoices
        if money_flow.invoices:
            sections.append("## Invoices\n")
            sections.append("| Date | Amount | Status | Description | Source |")
            sections.append("|------|--------|--------|-------------|--------|")

            for invoice in money_flow.invoices:
                date = invoice.date or 'N/A'
                amount = f"${invoice.amount:,.2f}"
                status = "Paid" if invoice in money_flow.payment_history else "Pending"
                description = invoice.description[:50]
                source = invoice.source_file.split('/')[-1]

                sections.append(f"| {date} | {amount} | {status} | {description} | [[{source}]] |")

            sections.append("")

        # Rate Information
        if money_flow.rates:
            sections.append("## Rate Information\n")

            for rate in money_flow.rates:
                rate_type = "Hourly" if 'hourly' in rate.context.lower() else "Project"
                sections.append(f"- **{rate_type} Rate**: ${rate.amount:,.2f}")
                sections.append(f"  - Source: [[{rate.source_file.split('/')[-1]}]]")
                sections.append(f"  - Context: {rate.context[:100]}")

            sections.append("")

        # Calculations
        if money_flow.hourly_rate and money_flow.total_received > 0:
            sections.append("## Calculations\n")
            hours_worked = money_flow.total_received / money_flow.hourly_rate
            sections.append(f"- **Estimated Hours Worked**: `=ROUND({money_flow.total_received}/{money_flow.hourly_rate}, 2)` → **{hours_worked:.2f} hours**")
            sections.append("")

        # Notes
        sections.append("## Notes\n")
        sections.append("<!-- Add any additional financial notes here -->\n")

        # Combine
        body = "\n".join(sections)

        # Create frontmatter post
        fm = frontmatter.Post(body, **metadata)
        content = frontmatter.dumps(fm)

        return content

    def _contains_money_keywords(self, text: str) -> bool:
        """Quick check if text contains money keywords."""
        text_lower = text.lower()
        return any(keyword in text_lower for keyword in self.MONEY_KEYWORDS)

    def _parse_amount(self, text: str) -> float:
        """Parse amount from text."""
        # Remove currency symbols and text
        clean = re.sub(r'[^\d,.]', '', text)
        clean = clean.replace(',', '')

        try:
            return float(clean)
        except:
            return 0.0

    def _classify_money_type(self, context: str) -> str:
        """Classify type of money mention from context."""
        context_lower = context.lower()

        if any(word in context_lower for word in ['paid', 'received', 'got', 'transfer']):
            return 'payment_received'
        elif any(word in context_lower for word in ['invoice', 'bill', 'charge', 'sent']):
            return 'invoice_sent'
        elif any(word in context_lower for word in ['rate', 'hourly', 'per hour', '/hr']):
            return 'rate_agreed'
        elif any(word in context_lower for word in ['cost', 'price', 'fee']):
            return 'cost'
        else:
            return 'unknown'

    def _extract_date_from_context(self, context: str) -> Optional[str]:
        """Extract date from context using regex."""
        # Look for ISO date format
        iso_pattern = r'\d{4}-\d{2}-\d{2}'
        match = re.search(iso_pattern, context)

        if match:
            return match.group()

        # Look for other date formats and convert
        # TODO: Add more date pattern support

        return None

    def _generate_description(self, context: str, payment_type: str, amount: float) -> str:
        """Generate payment description from context."""
        # Extract sentence containing the amount
        sentences = context.split('.')

        for sentence in sentences:
            if str(int(amount)) in sentence or f"${amount}" in sentence:
                return sentence.strip()[:100]

        # Fallback
        return f"{payment_type.replace('_', ' ').title()} - ${amount:,.2f}"

    def _llm_refine_payments(self, text: str, payment_records: List[PaymentRecord]) -> List[PaymentRecord]:
        """
        Use LLM to refine payment extraction.

        Args:
            text: Original text
            payment_records: Initial regex-extracted payments

        Returns:
            Refined payment records
        """
        # For performance, only use LLM if < 10 candidates
        if len(payment_records) > 10:
            return payment_records

        # Build summary of candidates
        candidates_summary = "\n".join([
            f"- ${p.amount} ({p.type}) - {p.context[:100]}"
            for p in payment_records
        ])

        system_prompt = """You are refining money extraction from text.

Review the candidate money mentions and improve:
1. Payment type classification
2. Date extraction
3. Description generation

Return JSON array:
[
  {
    "amount": 1200.00,
    "type": "payment_received|invoice_sent|rate_agreed",
    "date": "YYYY-MM-DD" (if found),
    "description": "Brief description"
  }
]"""

        user_prompt = f"""Original Text:
{text[:2000]}

Candidate Payments:
{candidates_summary}

Refine these payments and return JSON."""

        try:
            import json
            response = self.llm._call_api(system_prompt, user_prompt, temperature=0.1, max_tokens=1024)

            refined = json.loads(response)

            # Update payment records with LLM refinements
            for i, record in enumerate(payment_records):
                if i < len(refined):
                    refinement = refined[i]
                    record.type = refinement.get('type', record.type)
                    record.date = refinement.get('date', record.date)
                    record.description = refinement.get('description', record.description)

        except Exception as e:
            logger.warning(f"LLM refinement failed, using regex results: {e}")

        return payment_records

    def _deduplicate_payments(self, payments: List[PaymentRecord]) -> List[PaymentRecord]:
        """Remove duplicate payments."""
        seen = set()
        unique = []

        for payment in payments:
            # Create signature
            sig = (payment.amount, payment.date, payment.type)

            if sig not in seen:
                seen.add(sig)
                unique.append(payment)

        if len(unique) < len(payments):
            logger.debug(f"Removed {len(payments) - len(unique)} duplicate payments")

        return unique

    def build_payment_history(self, payments: List[PaymentRecord]) -> List[Dict]:
        """
        Build payment history sorted by date.

        Args:
            payments: List of payment records

        Returns:
            Sorted payment history
        """
        # Sort by date (most recent first)
        sorted_payments = sorted(
            payments,
            key=lambda x: x.date or '9999-99-99',
            reverse=True
        )

        # Format for display
        history = []
        running_total = 0.0

        for payment in sorted_payments:
            running_total += payment.amount

            history.append({
                'date': payment.date or 'N/A',
                'amount': payment.amount,
                'description': payment.description,
                'type': payment.type,
                'source': payment.source_file,
                'running_total': running_total
            })

        return history
