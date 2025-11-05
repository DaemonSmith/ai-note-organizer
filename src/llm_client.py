"""
LLM Client for interacting with llama.cpp server
"""

import httpx
import logging
import json
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)


class LLMClient:
    """Client for interacting with llama.cpp server (OpenAI-compatible API)"""

    def __init__(self, endpoint: str, model: str, temperature: float = 0.3, max_tokens: int = 2048, timeout: int = 120):
        """
        Initialize LLM client

        Args:
            endpoint: LLM server endpoint (e.g., http://localhost:8080/v1)
            model: Model name/identifier
            temperature: Sampling temperature (0.0-1.0)
            max_tokens: Maximum tokens in response
            timeout: Request timeout in seconds
        """
        self.endpoint = endpoint.rstrip('/')
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = timeout

        self.client = httpx.Client(timeout=timeout)
        logger.info(f"Initialized LLM client: {endpoint}")

    def chat(self, messages: List[Dict[str, str]], temperature: Optional[float] = None, max_tokens: Optional[int] = None) -> Dict:
        """
        Send chat completion request to LLM

        Args:
            messages: List of message dicts with 'role' and 'content'
            temperature: Override default temperature
            max_tokens: Override default max_tokens

        Returns:
            Response dictionary from LLM
        """
        url = f"{self.endpoint}/chat/completions"

        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature or self.temperature,
            "max_tokens": max_tokens or self.max_tokens
        }

        try:
            response = self.client.post(url, json=payload)
            response.raise_for_status()

            result = response.json()
            logger.debug(f"LLM response: {result['choices'][0]['message']['content'][:100]}...")
            return result

        except httpx.HTTPStatusError as e:
            logger.error(f"HTTP error from LLM: {e.response.status_code} - {e.response.text}")
            raise
        except httpx.RequestError as e:
            logger.error(f"Request error to LLM: {e}")
            raise
        except Exception as e:
            logger.error(f"Unexpected error in LLM request: {e}")
            raise

    def analyze_note(self, content: str, vault_structure: Dict) -> Dict:
        """
        Analyze note content and determine routing, tags, links, tasks
        Uses structured JSON output for reliable parsing.

        Args:
            content: Note content to analyze
            vault_structure: Vault folder structure from config

        Returns:
            Analysis result with destination, metadata, tags, links, tasks
        """
        system_prompt = """You are an expert note organizer for Obsidian vaults. Analyze notes and provide routing decisions.

Vault Structure:
- Clients: Client work folders
- Personal: Personal projects
- Knowledge: Reusable technical references
- Inbox: Raw capture (default)
- Archive: Completed work
- Daily: Daily notes

Your task:
1. Determine destination folder
2. Suggest appropriate filename following format: {client}-{type}-{topic}.md
3. Extract metadata (type, domain, status, priority, client, project)
4. Suggest up to 10 relevant tags
5. Identify related files to link
6. Extract actionable tasks with deadlines

Respond ONLY with valid JSON matching this schema:
{
  "destination": "folder/path/",
  "filename": "suggested-name.md",
  "confidence": 0.95,
  "metadata": {
    "type": "client-overview|project|technical|reference|inbox|conversation",
    "domain": "minecraft|web-dev|devops|personal|finance|general",
    "status": "active|waiting|completed|archived",
    "priority": "high|medium|low",
    "client": "ClientName" (if applicable),
    "project": "ProjectName" (if applicable)
  },
  "tags": ["tag1", "tag2", "tag3"],
  "links": ["[[Related-File]]", "[[Another-File]]"],
  "tasks": [
    {
      "description": "Task description",
      "project": "ProjectName",
      "due_date": "YYYY-MM-DD" (if found),
      "priority": "high|medium|low"
    }
  ],
  "reasoning": "Brief explanation of routing decision"
}

IMPORTANT: Return ONLY valid JSON, no explanations or markdown formatting."""

        user_prompt = f"Analyze this note:\n\n{content}"

        try:
            # Use structured API call helper
            response_content = self._call_api(system_prompt, user_prompt, max_tokens=2048)

            # Parse JSON response
            analysis = json.loads(response_content)
            logger.info(f"Analyzed note: destination={analysis['destination']}, confidence={analysis['confidence']}")
            return analysis

        except (json.JSONDecodeError, KeyError) as e:
            logger.error(f"Failed to parse LLM response: {e}")
            return self._get_fallback_analysis()

    def _get_fallback_analysis(self) -> Dict:
        """Get fallback analysis when LLM fails"""
        return {
            "destination": "Inbox/Review/",
            "filename": "needs-review.md",
            "confidence": 0.0,
            "metadata": {
                "type": "inbox",
                "domain": "general",
                "status": "active",
                "priority": "medium"
            },
            "tags": [],
            "links": [],
            "tasks": [],
            "reasoning": "Failed to analyze - needs manual review"
        }

    def suggest_tags(self, content: str, max_tags: int = 10) -> List[str]:
        """
        Suggest tags for note content

        Args:
            content: Note content
            max_tags: Maximum number of tags to suggest

        Returns:
            List of suggested tags
        """
        messages = [
            {
                "role": "system",
                "content": f"Suggest up to {max_tags} relevant tags for this note. Return ONLY a JSON array of tags."
            },
            {
                "role": "user",
                "content": content
            }
        ]

        try:
            response = self.chat(messages, max_tokens=256)
            content = response['choices'][0]['message']['content']

            # Extract JSON array
            if '```' in content:
                content = content.split('```')[1].split('```')[0].strip()
                if content.startswith('json'):
                    content = content[4:].strip()

            tags = json.loads(content)
            return tags[:max_tags]

        except Exception as e:
            logger.error(f"Failed to suggest tags: {e}")
            return []

    def find_similar_notes(self, content: str, note_titles: List[str], threshold: float = 0.8) -> List[str]:
        """
        Find similar notes based on content

        Args:
            content: Current note content
            note_titles: List of existing note titles
            threshold: Similarity threshold

        Returns:
            List of similar note titles
        """
        messages = [
            {
                "role": "system",
                "content": f"Given a note and a list of existing notes, identify which are similar (>{threshold*100}% similar). Return ONLY a JSON array of similar note titles."
            },
            {
                "role": "user",
                "content": f"Current note:\n{content}\n\nExisting notes:\n{json.dumps(note_titles)}"
            }
        ]

        try:
            response = self.chat(messages, max_tokens=512)
            content = response['choices'][0]['message']['content']

            if '```' in content:
                content = content.split('```')[1].split('```')[0].strip()
                if content.startswith('json'):
                    content = content[4:].strip()

            similar = json.loads(content)
            return similar

        except Exception as e:
            logger.error(f"Failed to find similar notes: {e}")
            return []

    def _call_api(self, system_prompt: str, user_prompt: str,
                  temperature: Optional[float] = None, max_tokens: Optional[int] = None) -> str:
        """
        Generic API call helper for LLM.

        Args:
            system_prompt: System message
            user_prompt: User message
            temperature: Override temperature
            max_tokens: Override max tokens

        Returns:
            Response content as string
        """
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ]

        response = self.chat(messages, temperature=temperature, max_tokens=max_tokens)
        content = response['choices'][0]['message']['content']

        # Extract from markdown code blocks if present
        if '```json' in content:
            content = content.split('```json')[1].split('```')[0].strip()
        elif '```' in content:
            content = content.split('```')[1].split('```')[0].strip()

        return content

    def check_health(self) -> bool:
        """
        Check if LLM server is healthy

        Returns:
            True if server is responsive
        """
        try:
            url = f"{self.endpoint}/models"
            response = self.client.get(url)
            response.raise_for_status()
            logger.info("LLM health check passed")
            return True
        except Exception as e:
            logger.error(f"LLM health check failed: {e}")
            return False

    def __del__(self):
        """Close HTTP client on cleanup"""
        try:
            self.client.close()
        except:
            pass
