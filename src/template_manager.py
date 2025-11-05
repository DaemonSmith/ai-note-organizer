"""
Template Manager for Obsidian AI Note Organizer

Handles loading, caching, and rendering of note templates.
Supports both default templates and user-created custom templates.
"""

import os
from pathlib import Path
from typing import Dict, Optional
import re
from datetime import datetime
import logging

logger = logging.getLogger(__name__)


class TemplateManager:
    """Manages note templates with auto-generation and user override support."""

    def __init__(self, s3_client, local_template_dir: str = "templates"):
        """
        Initialize the template manager.

        Args:
            s3_client: S3Client instance for reading templates from vault
            local_template_dir: Local directory containing default templates
        """
        self.s3 = s3_client
        self.local_template_dir = Path(local_template_dir)
        self.s3_template_prefix = "System/Templates/"
        self.template_cache: Dict[str, str] = {}
        self.user_templates: set = set()

        logger.info("Initializing TemplateManager")
        self._load_templates()

    def _load_templates(self):
        """Load templates from both local defaults and S3 user templates."""
        # Load default templates from local filesystem
        if self.local_template_dir.exists():
            for template_file in self.local_template_dir.glob("*.md"):
                template_name = template_file.stem
                try:
                    with open(template_file, 'r', encoding='utf-8') as f:
                        content = f.read()
                        self.template_cache[template_name] = content
                        logger.info(f"Loaded default template: {template_name}")
                except Exception as e:
                    logger.error(f"Error loading default template {template_name}: {e}")

        # Load user templates from S3 (they override defaults)
        try:
            s3_templates = self.s3.list_files(prefix=self.s3_template_prefix)
            for template_path in s3_templates:
                if template_path.endswith('.md'):
                    template_name = Path(template_path).stem
                    try:
                        content = self.s3.read_file(template_path)
                        if content:  # Only cache if content is not None/empty
                            self.template_cache[template_name] = content
                            self.user_templates.add(template_name)
                            logger.info(f"Loaded user template (override): {template_name}")
                    except Exception as e:
                        logger.error(f"Error loading user template {template_name}: {e}")
        except Exception as e:
            logger.debug(f"Could not load S3 templates (this is normal on first run): {e}")

    def get_template(self, template_type: str) -> Optional[str]:
        """
        Get a template by type.

        Args:
            template_type: Template type (e.g., 'client-overview', 'project', 'technical')

        Returns:
            Template content as string, or None if not found
        """
        return self.template_cache.get(template_type)

    def render_template(self, template_type: str, variables: Dict[str, str]) -> Optional[str]:
        """
        Render a template with the provided variables.

        Args:
            template_type: Template type
            variables: Dictionary of variable names to values

        Returns:
            Rendered template content, or None if template not found
        """
        template = self.get_template(template_type)
        if not template:
            logger.warning(f"Template not found: {template_type}")
            return None

        # Add default variables
        now = datetime.now()
        default_vars = {
            'created_date': now.strftime('%Y-%m-%d'),
            'updated_date': now.strftime('%Y-%m-%d'),
        }

        # Merge with provided variables (user vars take precedence)
        all_vars = {**default_vars, **variables}

        # Render template
        rendered = template
        for key, value in all_vars.items():
            placeholder = f"{{{{{key}}}}}"
            rendered = rendered.replace(placeholder, str(value))

        return rendered

    def ensure_s3_templates(self, dry_run: bool = False) -> int:
        """
        Upload default templates to S3 if they don't exist.
        Respects existing user templates (never overwrites).

        Args:
            dry_run: If True, only preview what would be uploaded

        Returns:
            Number of templates uploaded
        """
        uploaded = 0

        if not self.local_template_dir.exists():
            logger.warning(f"Local template directory not found: {self.local_template_dir}")
            return 0

        for template_file in self.local_template_dir.glob("*.md"):
            template_name = template_file.stem
            s3_path = f"{self.s3_template_prefix}{template_file.name}"

            # Skip if user has already created this template
            if template_name in self.user_templates:
                logger.info(f"Skipping {template_name} - user template exists")
                continue

            # Check if file exists in S3
            if not self.s3.file_exists(s3_path):
                try:
                    if not dry_run:
                        with open(template_file, 'r', encoding='utf-8') as f:
                            content = f.read()
                            self.s3.write_file(s3_path, content)
                        logger.info(f"Uploaded template to S3: {s3_path}")
                    else:
                        logger.info(f"[DRY RUN] Would upload: {s3_path}")
                    uploaded += 1
                except Exception as e:
                    logger.error(f"Error uploading template {template_name}: {e}")

        return uploaded

    def list_templates(self) -> Dict[str, str]:
        """
        List all available templates.

        Returns:
            Dictionary mapping template names to their source ('default' or 'user')
        """
        return {
            name: 'user' if name in self.user_templates else 'default'
            for name in self.template_cache.keys()
        }

    def reload_templates(self):
        """Reload all templates from disk and S3."""
        self.template_cache.clear()
        self.user_templates.clear()
        self._load_templates()

    def extract_variables_from_content(self, content: str, template_type: str) -> Dict[str, str]:
        """
        Extract variables from note content to fill a template.
        Uses LLM analysis results to populate template fields.

        Args:
            content: Raw note content
            template_type: Type of template to use

        Returns:
            Dictionary of extracted variables
        """
        variables = {}

        # Extract from frontmatter if present
        if content.startswith('---'):
            try:
                parts = content.split('---', 2)
                if len(parts) >= 3:
                    frontmatter = parts[1].strip()
                    for line in frontmatter.split('\n'):
                        if ':' in line:
                            key, value = line.split(':', 1)
                            variables[key.strip()] = value.strip()
            except Exception as e:
                logger.error(f"Error extracting frontmatter: {e}")

        return variables

    def get_template_variables(self, template_type: str) -> list:
        """
        Extract list of variables used in a template.

        Args:
            template_type: Template type

        Returns:
            List of variable names found in template
        """
        template = self.get_template(template_type)
        if not template:
            return []

        # Find all {{variable}} patterns
        pattern = r'\{\{([^}]+)\}\}'
        matches = re.findall(pattern, template)
        return list(set(matches))
