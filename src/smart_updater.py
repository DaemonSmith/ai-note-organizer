"""
Smart Updater

Intelligently updates existing files vs. creating new ones.
Merges new information into existing content using LLM.
Preserves user manual edits.
"""

import re
import logging
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass
from datetime import datetime
import frontmatter
import yaml

logger = logging.getLogger(__name__)


@dataclass
class UpdateDecision:
    """Decision on whether to update or create"""
    action: str  # "update" or "create"
    reason: str
    confidence: float
    target_file: Optional[str] = None


@dataclass
class UpdateResult:
    """Result of update operation"""
    success: bool
    file_path: str
    action: str  # "updated", "created", "skipped"
    changes_made: List[str]
    error: Optional[str] = None


class SmartUpdater:
    """
    Intelligently updates existing files when new information arrives.
    Uses LLM to merge content without losing existing information.
    """

    def __init__(self, s3_client, llm_client, template_manager):
        """
        Initialize smart updater.

        Args:
            s3_client: S3 client for file operations
            llm_client: LLM client for intelligent merging
            template_manager: Template manager for new files
        """
        self.s3 = s3_client
        self.llm = llm_client
        self.template_manager = template_manager
        logger.info("SmartUpdater initialized")

    def should_update_or_create(self, file_path: str, new_info: Dict) -> UpdateDecision:
        """
        Decide whether to update existing file or create new one.

        Update if:
        - Same client + same project + complementary info
        - New conversation about existing project
        - Money mention for existing client

        Create if:
        - Different project
        - Completely different topic
        - Standalone technical document

        Args:
            file_path: Existing file path (if any)
            new_info: New information to add

        Returns:
            UpdateDecision
        """
        # If file doesn't exist, create
        if not self.s3.file_exists(file_path):
            return UpdateDecision(
                action="create",
                reason="File does not exist",
                confidence=1.0,
                target_file=file_path
            )

        # Read existing file
        try:
            existing_content = self.s3.read_file(file_path)
            existing_meta = self._parse_frontmatter(existing_content)

            # Check if same client and project
            existing_client = existing_meta.get('client', '')
            existing_project = existing_meta.get('project', '')
            new_client = new_info.get('client', '')
            new_project = new_info.get('project', '')

            # Same client + same project = UPDATE
            if existing_client == new_client and existing_project == new_project:
                return UpdateDecision(
                    action="update",
                    reason="Same client and project - merging information",
                    confidence=0.95,
                    target_file=file_path
                )

            # Same client, different project = CREATE
            if existing_client == new_client and existing_project != new_project:
                return UpdateDecision(
                    action="create",
                    reason="Different project for same client",
                    confidence=0.90,
                    target_file=None
                )

            # Different client = CREATE
            return UpdateDecision(
                action="create",
                reason="Different client",
                confidence=1.0,
                target_file=None
            )

        except Exception as e:
            logger.error(f"Error analyzing file for update decision: {e}")
            return UpdateDecision(
                action="create",
                reason=f"Error reading existing file: {e}",
                confidence=0.5,
                target_file=None
            )

    def update_client_overview(self, client_name: str, client_structure, new_info: Dict) -> UpdateResult:
        """
        Update client overview file with new information.

        Merges new information into existing overview using LLM.
        Preserves user manual edits (tracked in frontmatter).

        Args:
            client_name: Client name
            client_structure: ClientStructure with file paths
            new_info: New information from content analysis

        Returns:
            UpdateResult
        """
        logger.info(f"Updating client overview: {client_name}")

        overview_path = client_structure.overview_path

        try:
            # Read existing overview
            existing_content = self.s3.read_file(overview_path)
            existing_fm = frontmatter.loads(existing_content)

            # Extract sections
            existing_body = existing_fm.content
            existing_meta = existing_fm.metadata

            # Build new information summary
            new_summary = self._build_info_summary(new_info)

            # Use LLM to merge
            merged_body = self._llm_merge_content(
                existing_body,
                new_summary,
                file_type="client-overview"
            )

            # Update metadata
            updated_meta = self._merge_metadata(existing_meta, new_info)
            updated_meta['updated'] = datetime.now().strftime('%Y-%m-%d')

            # Rebuild file
            updated_fm = frontmatter.Post(merged_body, **updated_meta)
            updated_content = frontmatter.dumps(updated_fm)

            # Write back
            self.s3.write_file(overview_path, updated_content)

            logger.info(f"Updated client overview: {overview_path}")

            return UpdateResult(
                success=True,
                file_path=overview_path,
                action="updated",
                changes_made=["Merged new information", "Updated metadata"]
            )

        except Exception as e:
            logger.error(f"Failed to update client overview: {e}")
            return UpdateResult(
                success=False,
                file_path=overview_path,
                action="failed",
                changes_made=[],
                error=str(e)
            )

    def update_project_file(self, project_path: str, new_info: Dict) -> UpdateResult:
        """
        Update project file with new information.

        When new chat logs or project updates arrive:
        1. Read existing project file
        2. Extract existing summary
        3. Use LLM to merge new info into summary
        4. Append conversation links
        5. Update metadata

        Args:
            project_path: Project file path
            new_info: New information to add

        Returns:
            UpdateResult
        """
        logger.info(f"Updating project file: {project_path}")

        try:
            # Read existing project file
            existing_content = self.s3.read_file(project_path)
            existing_fm = frontmatter.loads(existing_content)

            existing_body = existing_fm.content
            existing_meta = existing_fm.metadata

            # Extract new information
            new_summary = self._build_info_summary(new_info)

            # Use LLM to update project summary
            merged_body = self._llm_merge_content(
                existing_body,
                new_summary,
                file_type="project"
            )

            # Add conversation link if applicable
            if new_info.get('raw_file_path'):
                raw_file = new_info['raw_file_path']
                conversation_link = f"- [[{raw_file}]] - {datetime.now().strftime('%Y-%m-%d')}"

                # Add to conversations section
                merged_body = self._append_to_section(
                    merged_body,
                    "## Conversations",
                    conversation_link
                )

            # Update metadata
            updated_meta = self._merge_metadata(existing_meta, new_info)
            updated_meta['updated'] = datetime.now().strftime('%Y-%m-%d')

            # Rebuild file
            updated_fm = frontmatter.Post(merged_body, **updated_meta)
            updated_content = frontmatter.dumps(updated_fm)

            # Write back
            self.s3.write_file(project_path, updated_content)

            logger.info(f"Updated project file: {project_path}")

            return UpdateResult(
                success=True,
                file_path=project_path,
                action="updated",
                changes_made=["Updated summary", "Added conversation link", "Updated metadata"]
            )

        except Exception as e:
            logger.error(f"Failed to update project file: {e}")
            return UpdateResult(
                success=False,
                file_path=project_path,
                action="failed",
                changes_made=[],
                error=str(e)
            )

    def update_credentials(self, credentials_path: str, new_credentials: List) -> UpdateResult:
        """
        Update credentials file with new credentials found.

        Args:
            credentials_path: Path to credentials file
            new_credentials: List of CredentialMention objects

        Returns:
            UpdateResult
        """
        logger.info(f"Updating credentials: {credentials_path}")

        if not new_credentials:
            return UpdateResult(
                success=True,
                file_path=credentials_path,
                action="skipped",
                changes_made=[]
            )

        try:
            # Read existing credentials
            existing_content = self.s3.read_file(credentials_path)
            existing_fm = frontmatter.loads(existing_content)

            existing_body = existing_fm.content
            existing_meta = existing_fm.metadata

            # Parse existing credentials
            existing_creds = self._parse_existing_credentials(existing_body)

            # Add new credentials (avoid duplicates)
            changes = []
            for cred in new_credentials:
                if not self._is_duplicate_credential(cred, existing_creds):
                    # Add to appropriate section
                    section_name = self._get_credential_section(cred.type)
                    credential_entry = self._format_credential(cred)

                    existing_body = self._append_to_section(
                        existing_body,
                        f"## {section_name}",
                        credential_entry
                    )

                    changes.append(f"Added {cred.type}: {cred.service or 'N/A'}")

            # Update metadata
            existing_meta['updated'] = datetime.now().strftime('%Y-%m-%d')

            # Rebuild file
            updated_fm = frontmatter.Post(existing_body, **existing_meta)
            updated_content = frontmatter.dumps(updated_fm)

            # Write back
            self.s3.write_file(credentials_path, updated_content)

            logger.info(f"Updated credentials: {credentials_path} ({len(changes)} new)")

            return UpdateResult(
                success=True,
                file_path=credentials_path,
                action="updated",
                changes_made=changes
            )

        except Exception as e:
            logger.error(f"Failed to update credentials: {e}")
            return UpdateResult(
                success=False,
                file_path=credentials_path,
                action="failed",
                changes_made=[],
                error=str(e)
            )

    def _llm_merge_content(self, existing_content: str, new_information: str, file_type: str) -> str:
        """
        Use LLM to intelligently merge new information into existing content.

        Args:
            existing_content: Current file content
            new_information: New information to merge
            file_type: Type of file (client-overview, project, etc.)

        Returns:
            Merged content
        """
        system_prompt = f"""You are updating a {file_type} file in an Obsidian vault.

Your task:
1. Read the existing content
2. Read the new information
3. Merge the new information into the existing content
4. Preserve all existing information
5. Update sections that have new details
6. Keep the markdown structure intact
7. Do NOT remove any user-written content

IMPORTANT: Return the COMPLETE updated markdown content, not just the changes."""

        user_prompt = f"""Existing Content:
```markdown
{existing_content}
```

New Information to Merge:
```
{new_information}
```

Please provide the complete updated markdown content."""

        try:
            response = self.llm._call_api(system_prompt, user_prompt, temperature=0.2, max_tokens=4096)

            # Clean response (remove markdown code blocks if LLM added them)
            if '```markdown' in response:
                response = response.split('```markdown')[1].split('```')[0].strip()
            elif '```' in response:
                response = response.split('```')[1].split('```')[0].strip()

            return response

        except Exception as e:
            logger.error(f"LLM merge failed: {e}")
            # Fallback: append new information to existing
            return existing_content + "\n\n## New Information\n\n" + new_information

    def _build_info_summary(self, info: Dict) -> str:
        """
        Build a summary of new information for merging.

        Args:
            info: Information dictionary from content analysis

        Returns:
            Formatted summary
        """
        summary_parts = []

        # Project info
        if info.get('project'):
            summary_parts.append(f"**Project**: {info['project']}")

        # Technical details
        if info.get('technical_mentions'):
            tech_list = [t.technology for t in info['technical_mentions'][:5]]
            summary_parts.append(f"**Technologies**: {', '.join(tech_list)}")

        # Money mentions
        if info.get('money_mentions'):
            money_count = len(info['money_mentions'])
            summary_parts.append(f"**Financial Activity**: {money_count} payment mentions")

        # Deadlines
        if info.get('deadline_mentions'):
            deadline_count = len(info['deadline_mentions'])
            summary_parts.append(f"**Deadlines**: {deadline_count} upcoming")

        # Key points from analysis
        if info.get('key_points'):
            summary_parts.append("\n**Key Points**:")
            for point in info['key_points'][:5]:
                summary_parts.append(f"- {point}")

        return "\n".join(summary_parts)

    def _merge_metadata(self, existing: Dict, new_info: Dict) -> Dict:
        """
        Merge metadata from new info into existing.

        Args:
            existing: Existing metadata dict
            new_info: New information dict

        Returns:
            Merged metadata
        """
        merged = existing.copy()

        # Update tags (merge, no duplicates)
        if new_info.get('tags'):
            existing_tags = set(existing.get('tags', []))
            new_tags = set(new_info['tags'])
            merged['tags'] = list(existing_tags | new_tags)

        # Update domain if more specific
        if new_info.get('domain') and new_info['domain'] != 'general':
            merged['domain'] = new_info['domain']

        # Update status if changed
        if new_info.get('status'):
            merged['status'] = new_info['status']

        # Update priority if higher
        priority_order = {'low': 1, 'medium': 2, 'high': 3}
        existing_priority = existing.get('priority', 'medium')
        new_priority = new_info.get('priority', 'medium')

        if priority_order.get(new_priority, 2) > priority_order.get(existing_priority, 2):
            merged['priority'] = new_priority

        return merged

    def _append_to_section(self, content: str, section_header: str, new_content: str) -> str:
        """
        Append content to a specific section.

        Args:
            content: Full markdown content
            section_header: Section header (e.g., "## Conversations")
            new_content: Content to append

        Returns:
            Updated content
        """
        # Find section
        pattern = re.escape(section_header) + r'.*?(?=\n##|\Z)'
        match = re.search(pattern, content, re.DOTALL)

        if match:
            # Section exists - append to it
            section_start = match.start()
            section_end = match.end()

            before = content[:section_end]
            after = content[section_end:]

            return before + "\n" + new_content + after

        else:
            # Section doesn't exist - create it
            return content + f"\n\n{section_header}\n{new_content}\n"

    def _parse_frontmatter(self, content: str) -> Dict:
        """
        Parse YAML frontmatter from content.

        Args:
            content: File content with frontmatter

        Returns:
            Metadata dictionary
        """
        try:
            fm = frontmatter.loads(content)
            return fm.metadata
        except:
            return {}

    def _parse_existing_credentials(self, content: str) -> List[Dict]:
        """
        Parse existing credentials from content.

        Args:
            content: Credentials file content

        Returns:
            List of credential dicts
        """
        # Simple parsing - look for credential entries
        # Format: **Service**: value
        credentials = []

        pattern = r'\*\*(.+?)\*\*:\s*(.+)'
        matches = re.finditer(pattern, content)

        for match in matches:
            credentials.append({
                'service': match.group(1),
                'value': match.group(2)
            })

        return credentials

    def _is_duplicate_credential(self, new_cred, existing_creds: List[Dict]) -> bool:
        """
        Check if credential already exists.

        Args:
            new_cred: New credential mention
            existing_creds: List of existing credentials

        Returns:
            True if duplicate
        """
        for existing in existing_creds:
            if existing['service'] == new_cred.service or existing['value'] == new_cred.value:
                return True
        return False

    def _get_credential_section(self, cred_type: str) -> str:
        """
        Get section name for credential type.

        Args:
            cred_type: Credential type

        Returns:
            Section name
        """
        sections = {
            'password': 'Passwords',
            'api_key': 'API Keys',
            'webhook': 'Webhooks',
            'ssh_key': 'SSH Keys',
            'username': 'Usernames',
        }

        return sections.get(cred_type, 'Other Credentials')

    def _format_credential(self, cred) -> str:
        """
        Format credential for file.

        Args:
            cred: CredentialMention

        Returns:
            Formatted credential entry
        """
        service = cred.service or 'Unknown Service'
        value = cred.value
        context = cred.context[:100] if cred.context else ''

        return f"- **{service}**: `{value}`\n  - Context: {context}"
