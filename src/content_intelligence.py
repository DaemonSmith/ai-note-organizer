"""
Content Intelligence Engine

Analyzes raw notes to extract:
- Content type (conversation, project_plan, email, meeting_notes)
- Client name mentions
- Project name mentions
- Key entities (money, credentials, technical details, deadlines)
- Required files (overview, project, money, etc.)
"""

import re
import logging
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass, field
from datetime import datetime
import hashlib

logger = logging.getLogger(__name__)


@dataclass
class ClientInfo:
    """Detected client information"""
    detected_name: str
    matched_name: Optional[str] = None
    confidence: float = 0.0
    is_new: bool = True
    context: str = ""


@dataclass
class ProjectInfo:
    """Detected project information"""
    detected_name: str
    matched_name: Optional[str] = None
    confidence: float = 0.0
    is_new: bool = True
    context: str = ""


@dataclass
class MoneyMention:
    """Money mention in content"""
    amount: float
    currency: str
    date: Optional[str] = None
    context: str = ""
    type: str = "unknown"  # payment_received, invoice_sent, rate_agreed, etc.


@dataclass
class CredentialMention:
    """Credential mention in content"""
    type: str  # password, api_key, webhook, ssh_key, etc.
    value: str
    service: Optional[str] = None
    username: Optional[str] = None
    context: str = ""


@dataclass
class TechnicalMention:
    """Technical detail mention"""
    technology: str
    category: str  # language, framework, tool, platform, etc.
    context: str = ""


@dataclass
class DeadlineMention:
    """Deadline mention"""
    description: str
    deadline_text: str
    deadline_date: Optional[str] = None
    priority: str = "medium"  # high, medium, low


@dataclass
class ExtractedEntities:
    """All entities extracted from content"""
    money: List[MoneyMention] = field(default_factory=list)
    credentials: List[CredentialMention] = field(default_factory=list)
    technical: List[TechnicalMention] = field(default_factory=list)
    deadlines: List[DeadlineMention] = field(default_factory=list)


@dataclass
class ContentAnalysis:
    """Complete content analysis result"""
    content_type: str  # conversation, project_plan, meeting_notes, email, technical_doc
    client: Optional[ClientInfo] = None
    project: Optional[ProjectInfo] = None
    entities: ExtractedEntities = field(default_factory=ExtractedEntities)
    needs_files: List[str] = field(default_factory=list)  # overview, project, money, technical, credentials
    confidence: float = 0.0
    reasoning: str = ""
    chunks_processed: int = 1


class ContentIntelligence:
    """
    Analyzes raw notes to extract structured information.
    Handles large files with intelligent chunking.
    """

    # Content size thresholds (in characters)
    SMALL_FILE_THRESHOLD = 10000  # 10KB - process whole
    CHUNK_SIZE = 8000  # ~2000 tokens
    CHUNK_OVERLAP = 800  # 200 tokens overlap
    BEGINNING_SIZE = 8000  # First 2000 tokens
    END_SIZE = 4000  # Last 1000 tokens

    # Money detection patterns
    MONEY_PATTERNS = [
        r'\$[\d,]+\.?\d*',  # $1,200.00
        r'[\d,]+\.?\d*\s*(?:USD|usd|dollars?|bucks)',  # 1200 USD
        r'(?:paid|received|invoiced?|charged|rate|cost|price|fee)\s+\$?[\d,]+\.?\d*',
        r'(?:payment|invoice)\s+(?:of|for)?\s*\$?[\d,]+\.?\d*',
    ]

    # Credential patterns
    CREDENTIAL_PATTERNS = [
        r'(?:password|passwd|pwd)[\s:]+\S+',
        r'(?:api[_\s]?key|token)[\s:]+[\w\-]+',
        r'(?:webhook)[\s:]+https?://\S+',
        r'(?:ssh[_\s]?key)[\s:]+\S+',
        r'(?:username|user)[\s:]+\S+',
    ]

    # Technical stack patterns
    TECH_KEYWORDS = [
        'python', 'django', 'flask', 'fastapi',
        'javascript', 'typescript', 'react', 'vue', 'angular', 'node',
        'java', 'spring', 'kotlin',
        'go', 'golang',
        'rust',
        'docker', 'kubernetes', 'k8s',
        'aws', 'azure', 'gcp', 'cloud',
        'postgres', 'mysql', 'mongodb', 'redis',
        'stripe', 'paypal', 'payment',
        'git', 'github', 'gitlab',
    ]

    def __init__(self, llm_client, vault_context=None):
        """
        Initialize content intelligence engine.

        Args:
            llm_client: LLM client for analysis
            vault_context: Vault context for fuzzy matching (optional)
        """
        self.llm = llm_client
        self.vault_context = vault_context
        logger.info("ContentIntelligence initialized")

    def analyze_content(self, content: str, filename: str) -> ContentAnalysis:
        """
        Analyze content and extract structured information.
        Automatically handles chunking for large files.

        Args:
            content: Raw content to analyze
            filename: Original filename for context

        Returns:
            ContentAnalysis with all extracted information
        """
        logger.info(f"Analyzing content: {filename} ({len(content)} chars)")

        # Determine if chunking is needed
        if len(content) <= self.SMALL_FILE_THRESHOLD:
            # Small file - process whole
            return self._analyze_whole_content(content, filename)
        else:
            # Large file - use chunking strategy
            return self._analyze_with_chunking(content, filename)

    def _analyze_whole_content(self, content: str, filename: str) -> ContentAnalysis:
        """
        Analyze entire content in one pass (for small files).

        Args:
            content: Content to analyze
            filename: Filename for context

        Returns:
            ContentAnalysis
        """
        logger.info(f"Analyzing whole content: {filename}")

        # Use LLM to analyze
        analysis_result = self._llm_analyze(content, filename, is_full_content=True)

        # Extract entities using regex + LLM
        entities = self._extract_entities(content)

        # Build final analysis
        analysis = ContentAnalysis(
            content_type=analysis_result.get('content_type', 'unknown'),
            client=self._build_client_info(analysis_result.get('client', {})),
            project=self._build_project_info(analysis_result.get('project', {})),
            entities=entities,
            needs_files=analysis_result.get('needs_files', []),
            confidence=analysis_result.get('confidence', 0.0),
            reasoning=analysis_result.get('reasoning', ''),
            chunks_processed=1
        )

        logger.info(f"Analysis complete: type={analysis.content_type}, client={analysis.client.detected_name if analysis.client else 'None'}")
        return analysis

    def _analyze_with_chunking(self, content: str, filename: str) -> ContentAnalysis:
        """
        Analyze large content using intelligent chunking.

        Strategy:
        1. Extract beginning + end for initial context
        2. Get client, project, topic from initial analysis
        3. Process middle chunks with context preservation
        4. Aggregate findings without topic collision

        Args:
            content: Large content to analyze
            filename: Filename for context

        Returns:
            ContentAnalysis with aggregated results
        """
        logger.info(f"Analyzing large content with chunking: {filename} ({len(content)} chars)")

        # Step 1: Extract beginning and end
        beginning = content[:self.BEGINNING_SIZE]
        end = content[-self.END_SIZE:] if len(content) > self.END_SIZE else ""

        # Step 2: Initial analysis from beginning + end
        initial_content = beginning
        if end:
            initial_content += f"\n\n[... middle content ...]\n\n{end}"

        initial_analysis = self._llm_analyze(
            initial_content,
            filename,
            is_full_content=False,
            is_initial_analysis=True
        )

        # Extract initial context
        initial_context = {
            'client': initial_analysis.get('client', {}).get('detected_name', 'Unknown'),
            'project': initial_analysis.get('project', {}).get('detected_name', 'Unknown'),
            'content_type': initial_analysis.get('content_type', 'unknown'),
            'topic': initial_analysis.get('reasoning', '')[:200]
        }

        logger.info(f"Initial context: client={initial_context['client']}, project={initial_context['project']}")

        # Step 3: Process middle chunks with context
        middle_content = content[self.BEGINNING_SIZE:-self.END_SIZE] if end else content[self.BEGINNING_SIZE:]
        chunks = self._create_chunks(middle_content)

        # Extract entities from all chunks
        all_entities = self._extract_entities(beginning)  # Start with beginning

        for i, chunk in enumerate(chunks):
            logger.debug(f"Processing chunk {i+1}/{len(chunks)}")

            # Extract entities from this chunk
            chunk_entities = self._extract_entities(chunk)

            # Merge entities
            all_entities.money.extend(chunk_entities.money)
            all_entities.credentials.extend(chunk_entities.credentials)
            all_entities.technical.extend(chunk_entities.technical)
            all_entities.deadlines.extend(chunk_entities.deadlines)

        # Extract entities from end
        if end:
            end_entities = self._extract_entities(end)
            all_entities.money.extend(end_entities.money)
            all_entities.credentials.extend(end_entities.credentials)
            all_entities.technical.extend(end_entities.technical)
            all_entities.deadlines.extend(end_entities.deadlines)

        # Step 4: Final synthesis - use LLM to aggregate findings
        synthesis_prompt = f"""
Based on analysis of a large document ({len(content)} chars, {len(chunks) + 2} chunks):

Initial Context:
- Client: {initial_context['client']}
- Project: {initial_context['project']}
- Type: {initial_context['content_type']}
- Topic: {initial_context['topic']}

Entities Found:
- Money mentions: {len(all_entities.money)}
- Credentials: {len(all_entities.credentials)}
- Technical mentions: {len(all_entities.technical)}
- Deadlines: {len(all_entities.deadlines)}

Synthesize the final analysis confirming the client, project, and determining what files are needed.
"""

        final_analysis = self._llm_synthesize(synthesis_prompt, initial_analysis)

        # Build final result
        analysis = ContentAnalysis(
            content_type=final_analysis.get('content_type', initial_analysis.get('content_type', 'unknown')),
            client=self._build_client_info(final_analysis.get('client', initial_analysis.get('client', {}))),
            project=self._build_project_info(final_analysis.get('project', initial_analysis.get('project', {}))),
            entities=all_entities,
            needs_files=final_analysis.get('needs_files', initial_analysis.get('needs_files', [])),
            confidence=final_analysis.get('confidence', initial_analysis.get('confidence', 0.0)),
            reasoning=final_analysis.get('reasoning', initial_analysis.get('reasoning', '')),
            chunks_processed=len(chunks) + 2  # beginning + chunks + end
        )

        logger.info(f"Chunked analysis complete: {analysis.chunks_processed} chunks, type={analysis.content_type}")
        return analysis

    def _create_chunks(self, content: str) -> List[str]:
        """
        Create overlapping chunks from content.

        Args:
            content: Content to chunk

        Returns:
            List of overlapping chunks
        """
        chunks = []
        start = 0

        while start < len(content):
            end = start + self.CHUNK_SIZE
            chunk = content[start:end]
            chunks.append(chunk)
            start += (self.CHUNK_SIZE - self.CHUNK_OVERLAP)

        logger.debug(f"Created {len(chunks)} chunks from {len(content)} chars")
        return chunks

    def _llm_analyze(self, content: str, filename: str, is_full_content: bool = True, is_initial_analysis: bool = False) -> Dict:
        """
        Use LLM to analyze content.

        Args:
            content: Content to analyze
            filename: Filename for context
            is_full_content: Whether this is the full content or partial
            is_initial_analysis: Whether this is initial analysis of large file

        Returns:
            Analysis dictionary
        """
        system_prompt = """You are an expert at analyzing notes and extracting structured information.

Analyze the content and extract:
1. Content type (conversation, project_plan, meeting_notes, email, technical_doc)
2. Client name (person or company mentioned)
3. Project name (if applicable)
4. What files are needed (overview, project, money, technical, credentials)

Respond with JSON:
{
  "content_type": "conversation|project_plan|meeting_notes|email|technical_doc",
  "client": {
    "detected_name": "Name found in content",
    "context": "How the name appears"
  },
  "project": {
    "detected_name": "Project name",
    "context": "Project description"
  },
  "needs_files": ["overview", "project", "money", "technical", "credentials"],
  "confidence": 0.95,
  "reasoning": "Brief explanation"
}

IMPORTANT: Extract actual names from the content. Look for people, companies, platforms."""

        if is_initial_analysis:
            system_prompt += "\n\nNOTE: This is a large file. You're seeing beginning + end only. Extract the main client, project, and topic."

        user_prompt = f"Filename: {filename}\n\nContent:\n{content[:4000]}"  # Limit for LLM context

        try:
            response = self.llm._call_api(system_prompt, user_prompt, temperature=0.1, max_tokens=1024)

            # Parse JSON
            import json
            result = json.loads(response)

            return result

        except Exception as e:
            logger.error(f"LLM analysis failed: {e}")
            # Return fallback
            return {
                'content_type': 'unknown',
                'client': {},
                'project': {},
                'needs_files': ['overview'],
                'confidence': 0.0,
                'reasoning': f'Analysis failed: {e}'
            }

    def _llm_synthesize(self, synthesis_prompt: str, initial_analysis: Dict) -> Dict:
        """
        Use LLM to synthesize final analysis from chunked processing.

        Args:
            synthesis_prompt: Prompt with aggregated findings
            initial_analysis: Initial analysis to use as baseline

        Returns:
            Final synthesis dictionary
        """
        system_prompt = """You are synthesizing analysis from a large document that was processed in chunks.

Review the initial context and entity counts, then confirm or adjust the analysis.

Respond with JSON:
{
  "content_type": "conversation|project_plan|meeting_notes|email|technical_doc",
  "client": {
    "detected_name": "Name",
    "context": "Context"
  },
  "project": {
    "detected_name": "Project",
    "context": "Context"
  },
  "needs_files": ["overview", "project", "money"],
  "confidence": 0.95,
  "reasoning": "Synthesis explanation"
}"""

        try:
            response = self.llm._call_api(system_prompt, synthesis_prompt, temperature=0.1, max_tokens=512)

            import json
            result = json.loads(response)

            return result

        except Exception as e:
            logger.error(f"LLM synthesis failed: {e}")
            # Return initial analysis as fallback
            return initial_analysis

    def _extract_entities(self, content: str) -> ExtractedEntities:
        """
        Extract entities from content using regex + LLM.

        Args:
            content: Content to extract from

        Returns:
            ExtractedEntities with all findings
        """
        entities = ExtractedEntities()

        # Extract money mentions
        entities.money = self._extract_money(content)

        # Extract credentials
        entities.credentials = self._extract_credentials(content)

        # Extract technical mentions
        entities.technical = self._extract_technical(content)

        # Extract deadlines (use LLM for this)
        entities.deadlines = self._extract_deadlines(content)

        return entities

    def _extract_money(self, content: str) -> List[MoneyMention]:
        """Extract money mentions using regex."""
        money_mentions = []

        for pattern in self.MONEY_PATTERNS:
            matches = re.finditer(pattern, content, re.IGNORECASE)
            for match in matches:
                # Extract amount
                amount_text = match.group()
                amount = self._parse_amount(amount_text)

                if amount > 0:
                    # Get context (50 chars before and after)
                    start = max(0, match.start() - 50)
                    end = min(len(content), match.end() + 50)
                    context = content[start:end].strip()

                    money_mentions.append(MoneyMention(
                        amount=amount,
                        currency='USD',
                        context=context,
                        type=self._classify_money_type(context)
                    ))

        logger.debug(f"Extracted {len(money_mentions)} money mentions")
        return money_mentions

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

        if any(word in context_lower for word in ['paid', 'received', 'got']):
            return 'payment_received'
        elif any(word in context_lower for word in ['invoice', 'bill', 'charge']):
            return 'invoice_sent'
        elif any(word in context_lower for word in ['rate', 'hourly', 'per hour', '/hr']):
            return 'rate_agreed'
        elif any(word in context_lower for word in ['cost', 'price', 'fee']):
            return 'cost'
        else:
            return 'unknown'

    def _extract_credentials(self, content: str) -> List[CredentialMention]:
        """Extract credential mentions using regex."""
        credentials = []

        for pattern in self.CREDENTIAL_PATTERNS:
            matches = re.finditer(pattern, content, re.IGNORECASE)
            for match in matches:
                text = match.group()

                # Determine type
                cred_type = 'unknown'
                if 'password' in text.lower() or 'pwd' in text.lower():
                    cred_type = 'password'
                elif 'api' in text.lower() or 'token' in text.lower():
                    cred_type = 'api_key'
                elif 'webhook' in text.lower():
                    cred_type = 'webhook'
                elif 'ssh' in text.lower():
                    cred_type = 'ssh_key'
                elif 'username' in text.lower() or 'user' in text.lower():
                    cred_type = 'username'

                # Get context
                start = max(0, match.start() - 50)
                end = min(len(content), match.end() + 50)
                context = content[start:end].strip()

                credentials.append(CredentialMention(
                    type=cred_type,
                    value=text,
                    context=context
                ))

        logger.debug(f"Extracted {len(credentials)} credential mentions")
        return credentials

    def _extract_technical(self, content: str) -> List[TechnicalMention]:
        """Extract technical stack mentions."""
        technical = []
        content_lower = content.lower()

        for tech in self.TECH_KEYWORDS:
            if tech in content_lower:
                # Find occurrences
                pattern = re.compile(r'\b' + re.escape(tech) + r'\b', re.IGNORECASE)
                matches = pattern.finditer(content)

                for match in matches:
                    # Get context
                    start = max(0, match.start() - 50)
                    end = min(len(content), match.end() + 50)
                    context = content[start:end].strip()

                    technical.append(TechnicalMention(
                        technology=tech,
                        category=self._classify_tech(tech),
                        context=context
                    ))
                    break  # Only add once per keyword

        logger.debug(f"Extracted {len(technical)} technical mentions")
        return technical

    def _classify_tech(self, tech: str) -> str:
        """Classify technology type."""
        languages = ['python', 'javascript', 'typescript', 'java', 'kotlin', 'go', 'golang', 'rust']
        frameworks = ['django', 'flask', 'fastapi', 'react', 'vue', 'angular', 'spring']
        tools = ['docker', 'kubernetes', 'k8s', 'git', 'github', 'gitlab']
        platforms = ['aws', 'azure', 'gcp', 'cloud']
        databases = ['postgres', 'mysql', 'mongodb', 'redis']

        if tech in languages:
            return 'language'
        elif tech in frameworks:
            return 'framework'
        elif tech in tools:
            return 'tool'
        elif tech in platforms:
            return 'platform'
        elif tech in databases:
            return 'database'
        else:
            return 'other'

    def _extract_deadlines(self, content: str) -> List[DeadlineMention]:
        """Extract deadlines using LLM (complex temporal reasoning)."""
        # For now, use simple pattern matching
        # TODO: Enhance with LLM for better deadline extraction

        deadline_patterns = [
            r'(?:deadline|due|by)\s+(?:tomorrow|today|next week|friday|monday)',
            r'(?:deadline|due|by)\s+\d{4}-\d{2}-\d{2}',
            r'(?:in|within)\s+\d+\s+(?:hours?|days?|weeks?)',
        ]

        deadlines = []

        for pattern in deadline_patterns:
            matches = re.finditer(pattern, content, re.IGNORECASE)
            for match in matches:
                text = match.group()

                # Get context
                start = max(0, match.start() - 100)
                end = min(len(content), match.end() + 50)
                context = content[start:end].strip()

                # Extract description from context
                description = context.split('.')[0] if '.' in context else context[:100]

                deadlines.append(DeadlineMention(
                    description=description,
                    deadline_text=text,
                    priority='medium'
                ))

        logger.debug(f"Extracted {len(deadlines)} deadline mentions")
        return deadlines

    def _build_client_info(self, client_dict: Dict) -> Optional[ClientInfo]:
        """Build ClientInfo from dictionary."""
        if not client_dict or not client_dict.get('detected_name'):
            return None

        detected_name = client_dict.get('detected_name', '')

        # Fuzzy match if vault context available
        matched_name = None
        confidence = 0.0
        is_new = True

        if self.vault_context and detected_name:
            match_result = self.vault_context.find_client(detected_name, threshold=0.9)
            if match_result:
                matched_name = match_result['name']
                confidence = match_result.get('confidence', 0.95)
                is_new = False
                logger.info(f"Client matched: '{detected_name}' -> '{matched_name}' ({confidence:.0%})")

        return ClientInfo(
            detected_name=detected_name,
            matched_name=matched_name,
            confidence=confidence,
            is_new=is_new,
            context=client_dict.get('context', '')
        )

    def _build_project_info(self, project_dict: Dict) -> Optional[ProjectInfo]:
        """Build ProjectInfo from dictionary."""
        if not project_dict or not project_dict.get('detected_name'):
            return None

        detected_name = project_dict.get('detected_name', '')

        # TODO: Add project fuzzy matching using vault context
        # For now, treat as new project

        return ProjectInfo(
            detected_name=detected_name,
            matched_name=None,
            confidence=0.0,
            is_new=True,
            context=project_dict.get('context', '')
        )
