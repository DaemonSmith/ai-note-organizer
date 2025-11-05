"""
Entity Manager

Manages client and project entities.
Creates and validates folder structures.
Handles fuzzy matching for existing entities.
"""

import re
import logging
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)


@dataclass
class ClientStructure:
    """Complete client folder structure"""
    client_name: str
    folder_name: str  # e.g., "Peter-Minecraft"
    folder_path: str  # e.g., "Clients/Peter-Minecraft/"
    overview_path: str
    money_path: str
    credentials_path: str
    raw_folder_path: str
    exists: bool = False
    created: bool = False


@dataclass
class ProjectFile:
    """Project file information"""
    project_name: str
    file_name: str  # e.g., "Peter-Project-CoinSystem.md"
    file_path: str  # Full path
    client_name: str
    exists: bool = False
    created: bool = False


class EntityManager:
    """
    Manages client and project entities.
    Creates complete folder structures.
    Handles fuzzy matching for existing entities.
    """

    def __init__(self, s3_client, vault_context, template_manager):
        """
        Initialize entity manager.

        Args:
            s3_client: S3 client for file operations
            vault_context: Vault context for fuzzy matching
            template_manager: Template manager for file creation
        """
        self.s3 = s3_client
        self.vault_context = vault_context
        self.template_manager = template_manager
        logger.info("EntityManager initialized")

    def get_or_create_client(self, detected_name: str, context: str = "") -> ClientStructure:
        """
        Get existing client or create new one with complete structure.

        Uses fuzzy matching (90% threshold) to find existing clients.
        If no match, creates new client structure.

        Args:
            detected_name: Client name detected from content
            context: Additional context about client

        Returns:
            ClientStructure with all paths
        """
        logger.info(f"Getting or creating client: {detected_name}")

        # Fuzzy match against existing clients
        match_result = self.vault_context.find_client(detected_name, threshold=0.9)

        if match_result:
            # Existing client found
            client_name = match_result['name']
            logger.info(f"Client matched: '{detected_name}' -> '{client_name}' ({match_result.get('confidence', 0):.0%})")

            # Get existing structure
            structure = self._get_existing_client_structure(client_name)
            structure.exists = True
            return structure

        else:
            # New client - create structure
            logger.info(f"New client detected: {detected_name}")
            client_name = self._normalize_client_name(detected_name)

            structure = self.ensure_client_structure(client_name, context)
            structure.created = True
            return structure

    def ensure_client_structure(self, client_name: str, context: str = "") -> ClientStructure:
        """
        Ensure complete client folder structure exists.

        Creates:
        - Clients/{Client-Name}/
        - Clients/{Client-Name}/{Client}-Client-Overview.md
        - Clients/{Client-Name}/{Client}-Money.md
        - Clients/{Client-Name}/{Client}-Credentials.md
        - Clients/{Client-Name}/Raw/

        Args:
            client_name: Client name (normalized)
            context: Context for template variables

        Returns:
            ClientStructure with all paths
        """
        logger.info(f"Ensuring client structure for: {client_name}")

        # Generate folder name
        folder_name = self.get_client_folder_name(client_name, context)
        folder_path = f"Clients/{folder_name}/"

        # Define all paths
        prefix = self._get_file_prefix(client_name)
        overview_path = f"{folder_path}{prefix}-Client-Overview.md"
        money_path = f"{folder_path}{prefix}-Money.md"
        credentials_path = f"{folder_path}{prefix}-Credentials.md"
        raw_folder_path = f"{folder_path}Raw/"

        # Create folder structure in S3
        self._ensure_folder(folder_path)
        self._ensure_folder(raw_folder_path)

        # Create files from templates if they don't exist
        template_vars = {
            'client_name': client_name,
            'client_name_lower': client_name.lower().replace(' ', '-'),
            'created_date': datetime.now().strftime('%Y-%m-%d'),
            'updated_date': datetime.now().strftime('%Y-%m-%d'),
            'domain': self._infer_domain(context),
            'platform': self._infer_platform(context),
            'status': 'active',
            'contact_info': '',
        }

        # Create overview
        if not self.s3.file_exists(overview_path):
            overview_content = self.template_manager.render_template('client-overview', template_vars)
            self.s3.write_file(overview_path, overview_content)
            logger.info(f"Created client overview: {overview_path}")

        # Create money file
        if not self.s3.file_exists(money_path):
            money_content = self.template_manager.render_template('money', template_vars)
            self.s3.write_file(money_path, money_content)
            logger.info(f"Created money file: {money_path}")

        # Create credentials file
        if not self.s3.file_exists(credentials_path):
            creds_content = self.template_manager.render_template('credentials', template_vars)
            self.s3.write_file(credentials_path, creds_content)
            logger.info(f"Created credentials file: {credentials_path}")

        structure = ClientStructure(
            client_name=client_name,
            folder_name=folder_name,
            folder_path=folder_path,
            overview_path=overview_path,
            money_path=money_path,
            credentials_path=credentials_path,
            raw_folder_path=raw_folder_path,
            exists=False,
            created=True
        )

        # Register client in vault context
        self._register_client_in_vault(client_name, folder_path)

        logger.info(f"Client structure created: {folder_path}")
        return structure

    def ensure_project_file(self, client_name: str, project_name: str, context: str = "") -> ProjectFile:
        """
        Ensure project file exists for client.

        Creates or returns path to:
        Clients/{Client-Name}/{Client}-Project-{ProjectName}.md

        Args:
            client_name: Client name
            project_name: Project name
            context: Context for template variables

        Returns:
            ProjectFile with path information
        """
        logger.info(f"Ensuring project file: {client_name} / {project_name}")

        # Get client structure
        client_structure = self._get_existing_client_structure(client_name)
        if not client_structure:
            # Client doesn't exist, create it first
            client_structure = self.ensure_client_structure(client_name, context)

        # Generate project file name
        prefix = self._get_file_prefix(client_name)
        project_slug = self._slugify(project_name)
        file_name = f"{prefix}-Project-{project_slug}.md"
        file_path = f"{client_structure.folder_path}{file_name}"

        # Check if project file exists
        exists = self.s3.file_exists(file_path)

        # Create from template if doesn't exist
        if not exists:
            template_vars = {
                'client_name': client_name,
                'project_name': project_name,
                'created_date': datetime.now().strftime('%Y-%m-%d'),
                'updated_date': datetime.now().strftime('%Y-%m-%d'),
                'domain': self._infer_domain(context),
                'status': 'active',
                'priority': 'medium',
            }

            project_content = self.template_manager.render_template('project', template_vars)
            self.s3.write_file(file_path, project_content)
            logger.info(f"Created project file: {file_path}")

        project_file = ProjectFile(
            project_name=project_name,
            file_name=file_name,
            file_path=file_path,
            client_name=client_name,
            exists=exists,
            created=not exists
        )

        return project_file

    def get_client_folder_name(self, client_name: str, context: str = "") -> str:
        """
        Generate client folder name.

        Format: {ClientName}-{Descriptor}
        Examples:
        - "Peter Young" + "Minecraft" context -> "Peter-Minecraft"
        - "Sarah" + "Django" context -> "Sarah-Django"
        - "Acme Corp" + "Web Dev" context -> "AcmeCorp-WebDev"

        Args:
            client_name: Client name
            context: Context to infer descriptor

        Returns:
            Folder name (e.g., "Peter-Minecraft")
        """
        # Normalize client name (remove special chars, title case)
        clean_name = self._normalize_client_name(client_name)

        # Infer descriptor from context
        descriptor = self._infer_descriptor(context)

        if descriptor:
            folder_name = f"{clean_name}-{descriptor}"
        else:
            folder_name = clean_name

        logger.debug(f"Client folder name: {client_name} -> {folder_name}")
        return folder_name

    def _get_existing_client_structure(self, client_name: str) -> Optional[ClientStructure]:
        """
        Get structure for existing client.

        Args:
            client_name: Client name

        Returns:
            ClientStructure if found, None otherwise
        """
        # Query vault context for client
        client_data = self.vault_context.get_client(client_name)

        if not client_data:
            return None

        # Extract paths from client data
        folder_path = client_data.get('folder_path', '')

        if not folder_path:
            return None

        # Build structure from existing client
        prefix = self._get_file_prefix(client_name)
        folder_name = folder_path.replace('Clients/', '').rstrip('/')

        structure = ClientStructure(
            client_name=client_name,
            folder_name=folder_name,
            folder_path=folder_path,
            overview_path=f"{folder_path}{prefix}-Client-Overview.md",
            money_path=f"{folder_path}{prefix}-Money.md",
            credentials_path=f"{folder_path}{prefix}-Credentials.md",
            raw_folder_path=f"{folder_path}Raw/",
            exists=True,
            created=False
        )

        return structure

    def _ensure_folder(self, folder_path: str):
        """
        Ensure folder exists in S3 (create .gitkeep if needed).

        Args:
            folder_path: Folder path (must end with /)
        """
        if not folder_path.endswith('/'):
            folder_path += '/'

        # Check if folder exists (has any files)
        files = self.s3.list_files(folder_path)

        if not files:
            # Create .gitkeep to ensure folder exists
            gitkeep_path = f"{folder_path}.gitkeep"
            self.s3.write_file(gitkeep_path, "")
            logger.debug(f"Created folder: {folder_path}")

    def _normalize_client_name(self, name: str) -> str:
        """
        Normalize client name for consistency.

        Args:
            name: Raw client name

        Returns:
            Normalized name (Title Case, no special chars)
        """
        # Remove special characters
        clean = re.sub(r'[^\w\s-]', '', name)

        # Title case
        clean = clean.strip().title()

        # Replace multiple spaces
        clean = re.sub(r'\s+', ' ', clean)

        return clean

    def _get_file_prefix(self, client_name: str) -> str:
        """
        Get file prefix from client name.

        Examples:
        - "Peter Young" -> "Peter"
        - "Acme Corp" -> "AcmeCorp"
        - "Sarah" -> "Sarah"

        Args:
            client_name: Client name

        Returns:
            File prefix
        """
        # Use first word for simple names, or remove spaces for multi-word
        words = client_name.split()

        if len(words) == 1:
            return words[0]
        elif len(words) == 2:
            # Use first name for people, or combine for companies
            return words[0]
        else:
            # Combine all words
            return ''.join(words)

    def _slugify(self, text: str) -> str:
        """
        Convert text to slug (CamelCase, no spaces).

        Args:
            text: Text to slugify

        Returns:
            Slugified text
        """
        # Title case each word, remove spaces
        words = text.split()
        slug = ''.join(word.capitalize() for word in words)

        # Remove special characters
        slug = re.sub(r'[^\w]', '', slug)

        return slug

    def _infer_domain(self, context: str) -> str:
        """
        Infer domain from context.

        Args:
            context: Context text

        Returns:
            Domain (minecraft, web-dev, devops, etc.)
        """
        context_lower = context.lower()

        # Domain keywords
        domains = {
            'minecraft': ['minecraft', 'mc', 'spigot', 'bukkit'],
            'web-dev': ['web', 'website', 'react', 'vue', 'angular', 'frontend', 'backend'],
            'devops': ['devops', 'docker', 'kubernetes', 'deployment', 'infrastructure'],
            'mobile': ['mobile', 'ios', 'android', 'app'],
            'data': ['data', 'analytics', 'ml', 'ai', 'machine learning'],
            'finance': ['finance', 'payment', 'stripe', 'paypal', 'accounting'],
        }

        for domain, keywords in domains.items():
            if any(keyword in context_lower for keyword in keywords):
                return domain

        return 'general'

    def _infer_platform(self, context: str) -> str:
        """
        Infer platform from context.

        Args:
            context: Context text

        Returns:
            Platform (upwork, discord, email, etc.)
        """
        context_lower = context.lower()

        if 'upwork' in context_lower:
            return 'upwork'
        elif 'discord' in context_lower:
            return 'discord'
        elif 'slack' in context_lower:
            return 'slack'
        elif 'whatsapp' in context_lower:
            return 'whatsapp'
        elif 'email' in context_lower or '@' in context:
            return 'email'
        else:
            return 'other'

    def _infer_descriptor(self, context: str) -> str:
        """
        Infer folder descriptor from context.

        Looks for key technology or project type.

        Args:
            context: Context text

        Returns:
            Descriptor (e.g., "Minecraft", "Django", "WebDev")
        """
        context_lower = context.lower()

        # Tech-specific descriptors
        descriptors = {
            'Minecraft': ['minecraft', 'mc', 'spigot'],
            'Django': ['django'],
            'React': ['react'],
            'Vue': ['vue'],
            'Angular': ['angular'],
            'Node': ['node', 'nodejs'],
            'Python': ['python'],
            'Java': ['java'],
            'WebDev': ['web dev', 'website', 'web app'],
            'DevOps': ['devops', 'infrastructure'],
            'Mobile': ['mobile', 'ios', 'android'],
        }

        for descriptor, keywords in descriptors.items():
            if any(keyword in context_lower for keyword in keywords):
                return descriptor

        return ''

    def _register_client_in_vault(self, client_name: str, folder_path: str):
        """
        Register new client in vault context.

        Args:
            client_name: Client name
            folder_path: Client folder path
        """
        try:
            # Add client to vault context database
            self.vault_context.add_client(
                name=client_name,
                folder_path=folder_path,
                metadata={
                    'created_at': datetime.now().isoformat(),
                    'source': 'entity_manager'
                }
            )
            logger.info(f"Registered client in vault: {client_name}")

        except Exception as e:
            logger.error(f"Failed to register client in vault: {e}")
