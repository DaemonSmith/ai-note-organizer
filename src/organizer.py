"""
Main AI Note Organizer orchestrator
"""

import logging
import os
from pathlib import Path

from .config import Config
from .s3_client import S3Client
from .llm_client import LLMClient
from .action_tracker import ActionTracker, SummaryGenerator
from .processor import NoteProcessor
from .llm_tool_calling import LLMToolCalling
from .vault_context import VaultContext
from .relationship_graph import RelationshipGraph
from .context_propagation import ContextPropagation

logger = logging.getLogger(__name__)


class AIOrganizer:
    """Main orchestrator for AI Note Organization system"""

    def __init__(self, config_path: str = "/app/config/ai-config.yaml", logs_dir: str = "/app/logs"):
        """
        Initialize AI Organizer

        Args:
            config_path: Path to configuration file
            logs_dir: Directory for logs
        """
        logger.info("Initializing AI Note Organizer...")

        # Load configuration
        self.config = Config(config_path)

        # Initialize logs directory
        self.logs_dir = Path(logs_dir)
        self.logs_dir.mkdir(parents=True, exist_ok=True)

        # Setup logging
        self._setup_logging()

        # Initialize S3 client
        storage = self.config.storage
        self.s3 = S3Client(
            endpoint=storage['endpoint'],
            access_key=storage['access_key'],
            secret_key=storage['secret_key'],
            bucket=storage['bucket']
        )

        # Initialize LLM client
        llm_config = self.config.llm
        self.llm = LLMClient(
            endpoint=llm_config['endpoint'],
            model=llm_config['model'],
            temperature=llm_config.get('temperature', 0.3),
            max_tokens=llm_config.get('max_tokens', 2048),
            timeout=llm_config.get('timeout', 120)
        )

        # Initialize action tracker with S3 sync
        log_config = self.config.logging_config
        undo_config = self.config.undo
        self.tracker = ActionTracker(
            logs_dir=str(self.logs_dir),
            action_log=log_config.get('action_log', '{date}-actions.log'),
            reasoning_log=log_config.get('reasoning_log', '{date}-reasoning.log'),
            history_file=undo_config.get('history_file', 'action-history.json'),
            max_depth=undo_config.get('max_depth', 100),
            s3_client=self.s3,
            s3_sync=True
        )

        # Initialize summary generator with S3 sync
        self.summary = SummaryGenerator(
            logs_dir=str(self.logs_dir),
            action_tracker=self.tracker,
            s3_client=self.s3
        )

        # Initialize vault context (SQLite cache)
        self.vault_context = VaultContext(
            db_path="vault_context.db",
            s3_client=self.s3
        )

        # Initialize relationship graph
        self.graph = RelationshipGraph(self.vault_context)

        # Initialize LLM tool calling
        self.llm_tools = LLMToolCalling(self.llm)

        # Initialize context propagation
        self.context_propagation = ContextPropagation(
            s3_client=self.s3,
            llm_tool_calling=self.llm_tools,
            vault_context=self.vault_context,
            relationship_graph=self.graph,
            action_tracker=self.tracker
        )

        # Initialize note processor with context propagation
        enable_propagation = self.config.get_nested('context_propagation', 'enabled', default=True)
        self.processor = NoteProcessor(
            s3_client=self.s3,
            llm_client=self.llm,
            config=self.config,
            action_tracker=self.tracker,
            context_propagation=self.context_propagation,
            enable_propagation=enable_propagation
        )

        logger.info(f"AI Note Organizer initialized successfully (context propagation: {enable_propagation})")

    def _setup_logging(self):
        """Setup logging configuration"""
        log_config = self.config.logging_config
        level_str = log_config.get('level', 'INFO')
        level = getattr(logging, level_str)

        # Configure root logger
        logging.basicConfig(
            level=level,
            format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
            handlers=[
                logging.FileHandler(self.logs_dir / log_config.get('error_log', 'errors.log')),
                logging.StreamHandler()
            ]
        )

    def health_check(self) -> dict:
        """
        Perform health check on all systems

        Returns:
            Health status dictionary
        """
        status = {
            's3': False,
            'llm': False,
            'overall': False
        }

        try:
            # Check S3 connection
            self.s3.file_exists('health-check-test')
            status['s3'] = True
            logger.info("S3 health check: PASS")
        except Exception as e:
            logger.error(f"S3 health check: FAIL - {e}")

        try:
            # Check LLM connection
            status['llm'] = self.llm.check_health()
            if status['llm']:
                logger.info("LLM health check: PASS")
            else:
                logger.error("LLM health check: FAIL")
        except Exception as e:
            logger.error(f"LLM health check: FAIL - {e}")

        status['overall'] = status['s3'] and status['llm']
        return status

    def process_inbox(self, dry_run: bool = None) -> dict:
        """
        Process inbox files

        Args:
            dry_run: Override config dry_run setting

        Returns:
            Processing results
        """
        if dry_run is None:
            dry_run = self.config.safety.get('dry_run_default', True)

        logger.info(f"Starting inbox processing (dry_run={dry_run})...")

        results = self.processor.process_inbox(dry_run=dry_run)

        logger.info(f"Inbox processing complete: {results}")

        # Generate summary if enabled and not dry run
        if not dry_run and self.config.summary.get('generate_daily', True):
            self.summary.generate_daily_summary()

        return results

    def undo(self, action_id: str = None) -> bool:
        """
        Undo an action

        Args:
            action_id: Specific action ID to undo (default: last action)

        Returns:
            True if successful
        """
        if not self.config.undo.get('enabled', True):
            logger.error("Undo is disabled in configuration")
            return False

        if action_id is None:
            # Undo last action
            actions = self.tracker.get_actions(limit=1)
            if not actions:
                logger.error("No actions to undo")
                return False
            action_id = actions[0]['id']

        logger.info(f"Undoing action: {action_id}")
        return self.tracker.undo_action(action_id, self.s3)

    def find_duplicates(self) -> list:
        """
        Find duplicate notes

        Returns:
            List of potential duplicates
        """
        logger.info("Searching for duplicates...")
        duplicates = self.processor.find_duplicates()
        logger.info(f"Found {len(duplicates)} potential duplicates")
        return duplicates

    def generate_summary(self, date=None) -> str:
        """
        Generate daily summary

        Args:
            date: Date for summary (default: today)

        Returns:
            Summary markdown content
        """
        logger.info("Generating summary...")
        return self.summary.generate_daily_summary(date)

    def get_recent_actions(self, limit: int = 10) -> list:
        """
        Get recent actions

        Args:
            limit: Number of actions to return

        Returns:
            List of recent actions
        """
        return self.tracker.get_actions(limit=limit)

    def get_stats(self) -> dict:
        """
        Get system statistics

        Returns:
            Statistics dictionary
        """
        all_actions = self.tracker.get_actions()

        stats = {
            'total_actions': len(all_actions),
            'by_type': {},
            'files_in_inbox': 0
        }

        # Count by action type
        for action in all_actions:
            action_type = action['type']
            stats['by_type'][action_type] = stats['by_type'].get(action_type, 0) + 1

        # Count inbox files
        try:
            inbox_folder = self.config.vault_structure.get('inbox', 'Inbox')
            inbox_files = self.s3.list_files(prefix=f"{inbox_folder}/")
            stats['files_in_inbox'] = len(inbox_files)
        except Exception as e:
            logger.error(f"Failed to count inbox files: {e}")

        return stats
