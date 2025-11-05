"""
ConversationParser - LLM-powered conversation log processing

Supports multiple formats:
- Discord chat logs
- WhatsApp exports
- Slack exports
- Upwork messages
- Generic text logs
- Plain text with timestamps

Uses LLM to intelligently parse and extract:
- Client identification (with fuzzy matching)
- Project associations
- Action items and deadlines
- Key decisions and technical details
"""

import re
import logging
from typing import Dict, List, Optional, Tuple
from datetime import datetime, timedelta
import json

logger = logging.getLogger(__name__)


class ConversationParser:
    """LLM-powered conversation parser for multiple formats"""

    def __init__(self, llm_client, vault_context=None):
        """
        Initialize conversation parser.

        Args:
            llm_client: LLMClient instance for intelligent parsing
            vault_context: Optional VaultContext for client/project matching
        """
        self.llm = llm_client
        self.context = vault_context
        logger.info("Initialized ConversationParser")

    def parse_conversation(self, content: str, filename: str = "") -> Dict:
        """
        Parse a conversation log using LLM.

        Args:
            content: Raw conversation content
            filename: Original filename (helps with context)

        Returns:
            Parsed conversation data with metadata
        """
        # Detect format first
        detected_format = self._detect_format(content, filename)

        # Use LLM to parse conversation
        prompt = self._build_parse_prompt(content, detected_format, filename)

        try:
            # Call LLM with specialized parsing prompt
            response = self.llm._call_api(
                system_prompt=self._get_system_prompt(),
                user_prompt=prompt,
                max_tokens=2048
            )

            # Parse JSON response
            parsed = json.loads(response)

            # Enrich with fuzzy matching if vault context available
            if self.context and parsed.get('client'):
                matched_client = self.context.find_client(parsed['client'], threshold=0.9)
                if matched_client:
                    parsed['client_matched'] = matched_client['name']
                    parsed['client_confidence'] = 0.9
                else:
                    parsed['client_matched'] = parsed['client']
                    parsed['client_confidence'] = 0.5  # Low confidence, no match

            # Extract deadlines with natural language processing
            if parsed.get('action_items'):
                parsed['action_items'] = self._extract_deadlines(parsed['action_items'])

            return parsed

        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse LLM response: {e}")
            return self._fallback_parse(content, filename)
        except Exception as e:
            logger.error(f"Error parsing conversation: {e}")
            return self._fallback_parse(content, filename)

    def _detect_format(self, content: str, filename: str) -> str:
        """
        Detect conversation format based on content patterns.

        Args:
            content: Raw content
            filename: Filename

        Returns:
            Format name (discord, whatsapp, slack, upwork, generic)
        """
        content_lower = content.lower()
        first_lines = content[:500]

        # Discord format: [DD/MM/YYYY HH:MM] Username
        if re.search(r'\[\d{2}/\d{2}/\d{4} \d{2}:\d{2}\]', first_lines):
            return 'discord'

        # WhatsApp format: DD/MM/YY, HH:MM - Contact:
        if re.search(r'\d{2}/\d{2}/\d{2}, \d{2}:\d{2} - ', first_lines):
            return 'whatsapp'

        # Slack format (JSON or text)
        if '"client_msg_id"' in first_lines or '"type":"message"' in first_lines:
            return 'slack_json'

        # Upwork messages
        if 'upwork' in filename.lower() or 'sent you a message' in content_lower:
            return 'upwork'

        # Generic timestamp patterns
        if re.search(r'\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}', first_lines):
            return 'generic_iso'

        return 'generic_text'

    def _get_system_prompt(self) -> str:
        """Get system prompt for conversation parsing"""
        return """You are a conversation parser and analyzer. Your task is to:

1. Identify the client/person involved in the conversation
2. Identify the project or topic being discussed
3. Extract action items, tasks, and deadlines
4. Identify key decisions and technical details
5. Summarize the main points

Return ONLY valid JSON with this structure:
{
  "client": "client name or null",
  "project": "project name or null",
  "platform": "platform name (discord, whatsapp, upwork, etc)",
  "date": "conversation date in YYYY-MM-DD format",
  "participants": ["person1", "person2"],
  "summary": "brief summary of conversation",
  "key_points": ["point 1", "point 2"],
  "action_items": [
    {
      "description": "task description",
      "assignee": "person responsible or null",
      "deadline": "deadline in natural language (e.g., 'tomorrow', '2024-12-25', 'next week')",
      "priority": "high|medium|low"
    }
  ],
  "technical_details": {
    "tech_stack": ["technology1", "technology2"],
    "decisions": ["decision 1", "decision 2"]
  },
  "domain": "domain category (web-dev, minecraft, devops, etc)"
}"""

    def _build_parse_prompt(self, content: str, format_type: str, filename: str) -> str:
        """Build parsing prompt with content"""
        # Truncate very long conversations
        max_length = 8000
        if len(content) > max_length:
            content = content[:max_length] + "\n\n[... conversation truncated ...]"

        prompt = f"""Parse this conversation log and extract structured information.

Format detected: {format_type}
Filename: {filename}

Conversation content:
---
{content}
---

Return ONLY valid JSON with the specified structure."""

        return prompt

    def _extract_deadlines(self, action_items: List[Dict]) -> List[Dict]:
        """
        Extract and normalize deadlines from natural language.

        Args:
            action_items: List of action item dictionaries

        Returns:
            Action items with normalized deadline dates
        """
        today = datetime.now()

        for item in action_items:
            deadline_text = item.get('deadline', '').lower()

            if not deadline_text or deadline_text == 'null':
                item['deadline_date'] = None
                continue

            # Try to parse specific date
            if re.match(r'\d{4}-\d{2}-\d{2}', deadline_text):
                item['deadline_date'] = deadline_text
                continue

            # Natural language parsing
            deadline_date = None

            if 'today' in deadline_text:
                deadline_date = today
            elif 'tomorrow' in deadline_text:
                deadline_date = today + timedelta(days=1)
            elif 'next week' in deadline_text:
                deadline_date = today + timedelta(days=7)
            elif 'this week' in deadline_text:
                # End of current week (Sunday)
                days_until_sunday = 6 - today.weekday()
                deadline_date = today + timedelta(days=days_until_sunday)
            elif 'monday' in deadline_text:
                days_ahead = 0 - today.weekday()
                if days_ahead <= 0:
                    days_ahead += 7
                deadline_date = today + timedelta(days=days_ahead)
            elif 'friday' in deadline_text:
                days_ahead = 4 - today.weekday()
                if days_ahead <= 0:
                    days_ahead += 7
                deadline_date = today + timedelta(days=days_ahead)
            elif 'end of month' in deadline_text:
                # Last day of current month
                if today.month == 12:
                    deadline_date = datetime(today.year + 1, 1, 1) - timedelta(days=1)
                else:
                    deadline_date = datetime(today.year, today.month + 1, 1) - timedelta(days=1)
            elif re.search(r'(\d+)\s*(day|hour|week)', deadline_text):
                # "in 24 hours", "in 3 days", "in 2 weeks"
                match = re.search(r'(\d+)\s*(day|hour|week)', deadline_text)
                value = int(match.group(1))
                unit = match.group(2)

                if 'hour' in unit:
                    deadline_date = today + timedelta(hours=value)
                elif 'day' in unit:
                    deadline_date = today + timedelta(days=value)
                elif 'week' in unit:
                    deadline_date = today + timedelta(weeks=value)

            if deadline_date:
                item['deadline_date'] = deadline_date.strftime('%Y-%m-%d')
            else:
                item['deadline_date'] = None
                item['deadline_raw'] = deadline_text  # Keep original

        return action_items

    def _fallback_parse(self, content: str, filename: str) -> Dict:
        """
        Fallback parser when LLM fails.

        Args:
            content: Raw content
            filename: Filename

        Returns:
            Basic parsed data
        """
        logger.warning("Using fallback parser")

        # Extract basic info
        lines = content.split('\n')
        non_empty_lines = [l for l in lines if l.strip()]

        return {
            'client': None,
            'project': None,
            'platform': 'unknown',
            'date': datetime.now().strftime('%Y-%m-%d'),
            'participants': [],
            'summary': f"Raw conversation log with {len(non_empty_lines)} lines",
            'key_points': [],
            'action_items': [],
            'technical_details': {},
            'domain': 'general',
            'confidence': 0.3,
            'fallback': True
        }

    def extract_client_from_filename(self, filename: str) -> Optional[str]:
        """
        Extract client name from filename using common patterns.

        Args:
            filename: Filename

        Returns:
            Extracted client name or None
        """
        # Pattern: ClientName-Conv-*.md or ClientName-conversation-*.md
        match = re.match(r'^([A-Z][a-zA-Z]+)-(?:Conv|conversation|chat)', filename)
        if match:
            return match.group(1)

        # Pattern: conv-with-ClientName.md
        match = re.search(r'(?:conv|chat|conversation)[_-](?:with[_-])?([a-zA-Z]+)', filename, re.IGNORECASE)
        if match:
            return match.group(1).title()

        return None

    def format_as_note(self, parsed_data: Dict, template_manager=None) -> str:
        """
        Format parsed conversation data as an Obsidian note.

        Args:
            parsed_data: Parsed conversation data
            template_manager: Optional TemplateManager for using templates

        Returns:
            Formatted markdown content
        """
        # Try to use template if available
        if template_manager:
            template_vars = {
                'client_name': parsed_data.get('client', 'Unknown'),
                'client_name_lower': (parsed_data.get('client') or 'unknown').lower(),
                'conversation_date': parsed_data.get('date', datetime.now().strftime('%Y-%m-%d')),
                'platform': parsed_data.get('platform', 'unknown'),
                'participants': ', '.join(parsed_data.get('participants', [])),
                'project_name': parsed_data.get('project', 'General'),
                'summary': parsed_data.get('summary', ''),
                'key_points': '\n'.join(f"- {point}" for point in parsed_data.get('key_points', [])),
                'action_items': self._format_action_items(parsed_data.get('action_items', [])),
                'conversation_content': '(Original conversation content)',
                'follow_up': '',
                'domain': parsed_data.get('domain', 'general'),
                'status': 'active'
            }

            rendered = template_manager.render_template('conversation', template_vars)
            if rendered:
                return rendered

        # Fallback to manual formatting
        client = parsed_data.get('client', 'Unknown')
        date = parsed_data.get('date', datetime.now().strftime('%Y-%m-%d'))
        platform = parsed_data.get('platform', 'unknown')

        content = f"""---
type: conversation
domain: {parsed_data.get('domain', 'general')}
status: active
tags: [conversation, {client.lower()}, {date}]
created: {date}
updated: {date}
client: {client}
conversation_date: {date}
platform: {platform}
---

# Conversation - {client} - {date}

## Metadata
- **Date**: {date}
- **Platform**: {platform}
- **Participants**: {', '.join(parsed_data.get('participants', []))}

## Summary
{parsed_data.get('summary', '')}

## Key Points
{chr(10).join(f"- {point}" for point in parsed_data.get('key_points', []))}

## Action Items
{self._format_action_items(parsed_data.get('action_items', []))}

## Technical Details
{self._format_technical_details(parsed_data.get('technical_details', {}))}

## Conversation Log
(Original conversation content would be here)
"""

        return content

    def _format_action_items(self, action_items: List[Dict]) -> str:
        """Format action items as markdown"""
        if not action_items:
            return "No action items identified."

        formatted = []
        for item in action_items:
            priority_emoji = {
                'high': '⏫',
                'medium': '🔼',
                'low': '🔽'
            }.get(item.get('priority', 'medium'), '')

            deadline = item.get('deadline_date') or item.get('deadline', '')
            assignee = item.get('assignee', '')

            formatted.append(
                f"- {priority_emoji} {item['description']}"
                + (f" (Due: {deadline})" if deadline else "")
                + (f" [@{assignee}]" if assignee else "")
            )

        return '\n'.join(formatted)

    def _format_technical_details(self, tech_details: Dict) -> str:
        """Format technical details as markdown"""
        if not tech_details:
            return "No technical details identified."

        parts = []

        if tech_details.get('tech_stack'):
            parts.append("**Tech Stack**: " + ", ".join(tech_details['tech_stack']))

        if tech_details.get('decisions'):
            parts.append("\n**Key Decisions**:")
            for decision in tech_details['decisions']:
                parts.append(f"- {decision}")

        return '\n'.join(parts) if parts else "No technical details identified."
