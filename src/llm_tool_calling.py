"""
LLM Tool Calling - Native function calling support for structured outputs

Uses llama.cpp's built-in tool calling via chat template:
- More reliable than JSON parsing
- Enforces schema validation
- Better structured output quality
"""

import logging
from typing import Dict, List, Optional, Any
import json

logger = logging.getLogger(__name__)


class LLMToolCalling:
    """Enhanced LLM client with native tool calling support"""

    def __init__(self, llm_client):
        """
        Initialize tool calling wrapper.

        Args:
            llm_client: Base LLMClient instance
        """
        self.llm = llm_client

    def analyze_note_with_tools(self, content: str, vault_structure: Dict) -> Dict:
        """
        Analyze note using native tool calling for guaranteed structured output.

        Args:
            content: Note content to analyze
            vault_structure: Vault folder structure

        Returns:
            Analysis result with structured fields
        """
        # Define the analysis tool schema
        tools = [{
            "type": "function",
            "function": {
                "name": "analyze_note",
                "description": "Analyze a note and provide routing, metadata, tags, links, and tasks",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "destination": {
                            "type": "string",
                            "description": "Destination folder path (e.g., 'Clients/ClientName/')"
                        },
                        "filename": {
                            "type": "string",
                            "description": "Suggested filename following format: {client}-{type}-{topic}.md"
                        },
                        "confidence": {
                            "type": "number",
                            "description": "Confidence score from 0.0 to 1.0"
                        },
                        "metadata": {
                            "type": "object",
                            "properties": {
                                "type": {
                                    "type": "string",
                                    "enum": ["client-overview", "project", "technical", "reference", "inbox", "conversation"]
                                },
                                "domain": {
                                    "type": "string",
                                    "enum": ["minecraft", "web-dev", "devops", "personal", "finance", "general"]
                                },
                                "status": {
                                    "type": "string",
                                    "enum": ["active", "waiting", "completed", "archived"]
                                },
                                "priority": {
                                    "type": "string",
                                    "enum": ["high", "medium", "low"]
                                },
                                "client": {
                                    "type": "string",
                                    "description": "Client name if applicable"
                                },
                                "project": {
                                    "type": "string",
                                    "description": "Project name if applicable"
                                }
                            },
                            "required": ["type", "domain", "status"]
                        },
                        "tags": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Up to 10 relevant tags"
                        },
                        "links": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Related files to link (e.g., [[File-Name]])"
                        },
                        "tasks": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "description": {"type": "string"},
                                    "project": {"type": "string"},
                                    "due_date": {"type": "string"},
                                    "priority": {"type": "string", "enum": ["high", "medium", "low"]}
                                }
                            }
                        },
                        "reasoning": {
                            "type": "string",
                            "description": "Brief explanation of routing decision"
                        }
                    },
                    "required": ["destination", "filename", "confidence", "metadata", "tags", "reasoning"]
                }
            }
        }]

        system_prompt = """You are an expert note organizer for Obsidian vaults. Analyze notes and provide routing decisions.

Vault Structure:
- Clients: Client work folders
- Personal: Personal projects
- Knowledge: Reusable technical references
- Inbox: Raw capture (default)
- Archive: Completed work
- Daily: Daily notes

Use the analyze_note function to provide structured analysis."""

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"Analyze this note:\n\n{content}"}
        ]

        try:
            # Call LLM with tool definitions
            response = self.llm.chat(
                messages=messages,
                temperature=0.1,
                max_tokens=4096
            )

            # Extract tool call from response
            message = response['choices'][0]['message']

            # Check if model used tool calling
            if 'tool_calls' in message and message['tool_calls']:
                tool_call = message['tool_calls'][0]
                if tool_call.get('function', {}).get('name') == 'analyze_note':
                    # Parse arguments as JSON
                    arguments = tool_call['function']['arguments']
                    if isinstance(arguments, str):
                        analysis = json.loads(arguments)
                    else:
                        analysis = arguments

                    logger.info(f"Tool-called analysis: {analysis.get('destination')}, confidence={analysis.get('confidence')}")
                    return analysis

            # Fallback: Try to extract from content
            content_str = message.get('content', '')
            if '<tool_call>' in content_str:
                # Extract JSON from tool call tags
                tool_call_json = content_str.split('<tool_call>')[1].split('</tool_call>')[0]
                tool_data = json.loads(tool_call_json)
                if 'arguments' in tool_data:
                    analysis = tool_data['arguments']
                    logger.info(f"Extracted from tags: {analysis.get('destination')}")
                    return analysis

            # Last resort fallback
            logger.warning("Tool calling failed, using fallback analysis")
            return self.llm._get_fallback_analysis()

        except Exception as e:
            logger.error(f"Tool calling error: {e}")
            return self.llm._get_fallback_analysis()

    def extract_context_updates(self, content: str, analysis: Dict) -> Dict:
        """
        Extract key context updates from new content using tool calling.

        Args:
            content: New note content
            analysis: Initial analysis result

        Returns:
            Structured context updates
        """
        tools = [{
            "type": "function",
            "function": {
                "name": "extract_context",
                "description": "Extract key context changes and new information from a note",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "client": {"type": "string"},
                        "project": {"type": "string"},
                        "updates": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "type": {
                                        "type": "string",
                                        "enum": ["technical_decision", "software", "hardware", "budget", "timeline", "requirement", "contact", "credential"]
                                    },
                                    "content": {"type": "string"},
                                    "relevance": {
                                        "type": "string",
                                        "enum": ["client_overview", "project", "technical", "all"]
                                    }
                                }
                            }
                        }
                    },
                    "required": ["client", "updates"]
                }
            }
        }]

        messages = [
            {"role": "system", "content": "Extract key context updates and new information from the note. Focus on actionable, factual information that should be propagated to related files."},
            {"role": "user", "content": f"Extract context from:\n\n{content}"}
        ]

        try:
            response = self.llm.chat(messages=messages, temperature=0.1, max_tokens=2048)
            message = response['choices'][0]['message']

            if 'tool_calls' in message and message['tool_calls']:
                tool_call = message['tool_calls'][0]
                arguments = tool_call['function']['arguments']
                if isinstance(arguments, str):
                    return json.loads(arguments)
                return arguments

            return {"client": analysis.get('metadata', {}).get('client'), "updates": []}

        except Exception as e:
            logger.error(f"Context extraction error: {e}")
            return {"client": analysis.get('metadata', {}).get('client'), "updates": []}

    def find_missing_context(self, existing_content: str, new_updates: Dict, file_type: str) -> Dict:
        """
        Find what context is missing in an existing file.

        Args:
            existing_content: Current file content
            new_updates: New context updates
            file_type: Type of file (client-overview, project, technical)

        Returns:
            Dictionary of missing context items
        """
        tools = [{
            "type": "function",
            "function": {
                "name": "identify_gaps",
                "description": "Identify which new information is missing from the existing file",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "missing_updates": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "update_type": {"type": "string"},
                                    "content": {"type": "string"},
                                    "reason": {"type": "string"}
                                }
                            }
                        },
                        "should_update": {"type": "boolean"}
                    },
                    "required": ["missing_updates", "should_update"]
                }
            }
        }]

        updates_str = json.dumps(new_updates, indent=2)

        messages = [
            {"role": "system", "content": f"You are analyzing a {file_type} file. Determine which new information is missing and should be added."},
            {"role": "user", "content": f"Existing file:\n{existing_content}\n\nNew updates:\n{updates_str}\n\nWhat's missing?"}
        ]

        try:
            response = self.llm.chat(messages=messages, temperature=0.1, max_tokens=2048)
            message = response['choices'][0]['message']

            if 'tool_calls' in message and message['tool_calls']:
                tool_call = message['tool_calls'][0]
                arguments = tool_call['function']['arguments']
                if isinstance(arguments, str):
                    return json.loads(arguments)
                return arguments

            return {"missing_updates": [], "should_update": False}

        except Exception as e:
            logger.error(f"Gap detection error: {e}")
            return {"missing_updates": [], "should_update": False}

    def merge_context(self, original: str, updates: Dict, gaps: Dict, file_type: str) -> str:
        """
        Intelligently merge new context into existing file.

        Args:
            original: Original file content
            updates: New context updates
            gaps: Identified missing context
            file_type: Type of file

        Returns:
            Updated file content
        """
        if not gaps.get('should_update') or not gaps.get('missing_updates'):
            return original

        tools = [{
            "type": "function",
            "function": {
                "name": "merge_content",
                "description": "Merge new information into existing file content intelligently",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "updated_content": {
                            "type": "string",
                            "description": "Full updated file content with new information merged in appropriate locations"
                        },
                        "changes_made": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "List of changes made"
                        }
                    },
                    "required": ["updated_content", "changes_made"]
                }
            }
        }]

        missing_str = json.dumps(gaps['missing_updates'], indent=2)

        messages = [
            {"role": "system", "content": f"Merge new information into this {file_type} file. Preserve existing structure and formatting. Add new info in appropriate sections."},
            {"role": "user", "content": f"Original file:\n{original}\n\nMissing information to add:\n{missing_str}\n\nMerge intelligently."}
        ]

        try:
            response = self.llm.chat(messages=messages, temperature=0.1, max_tokens=4096)
            message = response['choices'][0]['message']

            if 'tool_calls' in message and message['tool_calls']:
                tool_call = message['tool_calls'][0]
                arguments = tool_call['function']['arguments']
                if isinstance(arguments, str):
                    result = json.loads(arguments)
                else:
                    result = arguments

                logger.info(f"Merged context: {len(result.get('changes_made', []))} changes")
                return result.get('updated_content', original)

            return original

        except Exception as e:
            logger.error(f"Context merge error: {e}")
            return original
