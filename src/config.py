"""
Configuration parser for AI Note Organizer
"""

import yaml
import os
import logging
from typing import Dict, Any
from pathlib import Path

logger = logging.getLogger(__name__)


class Config:
    """Configuration manager for AI Note Organizer"""

    def __init__(self, config_path: str):
        """
        Load configuration from YAML file

        Args:
            config_path: Path to config YAML file
        """
        self.config_path = config_path
        self.config = self._load_config()
        self._validate_config()
        logger.info(f"Loaded configuration from {config_path}")

    def _load_config(self) -> Dict[str, Any]:
        """Load YAML configuration file"""
        try:
            with open(self.config_path, 'r') as f:
                config = yaml.safe_load(f)
            return config
        except FileNotFoundError:
            logger.error(f"Config file not found: {self.config_path}")
            raise
        except yaml.YAMLError as e:
            logger.error(f"Invalid YAML in config file: {e}")
            raise

    def _validate_config(self):
        """Validate required configuration fields"""
        required_sections = ['llm', 'storage', 'vault_structure']

        for section in required_sections:
            if section not in self.config:
                raise ValueError(f"Missing required config section: {section}")

    def get_nested(self, *keys, default=None):
        """
        Get nested config value with fallback.

        Args:
            *keys: Nested keys to traverse
            default: Default value if key not found

        Returns:
            Config value or default
        """
        value = self.config
        for key in keys:
            if isinstance(value, dict) and key in value:
                value = value[key]
            else:
                return default
        return value

        # Validate LLM config
        llm = self.config['llm']
        if 'endpoint' not in llm or 'model' not in llm:
            raise ValueError("LLM config must include 'endpoint' and 'model'")

        # Validate storage config
        storage = self.config['storage']
        if 'bucket' not in storage:
            raise ValueError("Storage config must include 'bucket'")

    @property
    def llm(self) -> Dict[str, Any]:
        """Get LLM configuration"""
        return self.config['llm']

    @property
    def storage(self) -> Dict[str, Any]:
        """Get storage configuration"""
        storage = self.config['storage'].copy()

        # Load credentials from environment
        storage['access_key'] = os.getenv('MINIO_ACCESS_KEY')
        storage['secret_key'] = os.getenv('MINIO_SECRET_KEY')

        # Override endpoint from environment if set
        if os.getenv('MINIO_ENDPOINT'):
            storage['endpoint'] = os.getenv('MINIO_ENDPOINT')

        return storage

    @property
    def vault_structure(self) -> Dict[str, str]:
        """Get vault folder structure"""
        return self.config['vault_structure']

    @property
    def naming_conventions(self) -> Dict[str, Any]:
        """Get file naming conventions"""
        return self.config.get('naming_conventions', {})

    @property
    def required_metadata(self) -> list:
        """Get required metadata fields"""
        return self.config.get('required_metadata', [])

    @property
    def metadata_options(self) -> Dict[str, list]:
        """Get valid metadata options"""
        return self.config.get('metadata_options', {})

    @property
    def ticktick(self) -> Dict[str, Any]:
        """Get TickTick configuration"""
        return self.config.get('ticktick', {})

    @property
    def inbox_processing(self) -> Dict[str, Any]:
        """Get inbox processing configuration"""
        return self.config.get('inbox_processing', {})

    @property
    def tagging(self) -> Dict[str, Any]:
        """Get tagging configuration"""
        return self.config.get('tagging', {})

    @property
    def linking(self) -> Dict[str, Any]:
        """Get linking configuration"""
        return self.config.get('linking', {})

    @property
    def duplicate_detection(self) -> Dict[str, Any]:
        """Get duplicate detection configuration"""
        return self.config.get('duplicate_detection', {})

    @property
    def logging_config(self) -> Dict[str, Any]:
        """Get logging configuration"""
        return self.config.get('logging', {})

    @property
    def safety(self) -> Dict[str, Any]:
        """Get safety configuration"""
        return self.config.get('safety', {})

    @property
    def undo(self) -> Dict[str, Any]:
        """Get undo configuration"""
        return self.config.get('undo', {})

    @property
    def summary(self) -> Dict[str, Any]:
        """Get summary configuration"""
        return self.config.get('summary', {})

    def get(self, key: str, default: Any = None) -> Any:
        """
        Get configuration value by key (supports dot notation)

        Args:
            key: Configuration key (e.g., 'llm.temperature')
            default: Default value if key not found

        Returns:
            Configuration value or default
        """
        keys = key.split('.')
        value = self.config

        for k in keys:
            if isinstance(value, dict) and k in value:
                value = value[k]
            else:
                return default

        return value

    def is_excluded(self, file_path: str) -> bool:
        """
        Check if file path matches any exclusion pattern

        Args:
            file_path: File path to check

        Returns:
            True if file should be excluded from processing
        """
        exclude_patterns = self.safety.get('exclude_patterns', [])

        from fnmatch import fnmatch

        for pattern in exclude_patterns:
            if fnmatch(file_path, pattern):
                return True

        return False
