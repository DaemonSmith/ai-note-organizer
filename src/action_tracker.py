"""
Action tracking, logging, and undo system
Hybrid mode: Logs written to both local filesystem and S3 (System/Logs/)
"""

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Any, Optional
import uuid

logger = logging.getLogger(__name__)


class ActionTracker:
    """Track all file operations for logging and undo functionality"""

    def __init__(self, logs_dir: str, action_log: str, reasoning_log: str, history_file: str,
                 max_depth: int = 100, s3_client=None, s3_sync: bool = True):
        """
        Initialize action tracker

        Args:
            logs_dir: Directory for log files (local)
            action_log: Action log filename pattern
            reasoning_log: Reasoning log filename pattern
            history_file: Undo history JSON file
            max_depth: Maximum undo history depth
            s3_client: Optional S3Client for hybrid logging
            s3_sync: Enable S3 syncing (default: True)
        """
        self.logs_dir = Path(logs_dir)
        self.logs_dir.mkdir(parents=True, exist_ok=True)

        self.action_log_pattern = action_log
        self.reasoning_log_pattern = reasoning_log
        self.history_file = self.logs_dir / history_file
        self.max_depth = max_depth

        # S3 hybrid logging
        self.s3 = s3_client
        self.s3_sync = s3_sync and s3_client is not None
        self.s3_logs_prefix = "System/Logs/"

        self.actions = []  # Current session actions
        self._load_history()

        logger.info(f"Initialized action tracker: {logs_dir} (S3 sync: {self.s3_sync})")

    def _load_history(self):
        """Load action history from file"""
        if self.history_file.exists():
            try:
                with open(self.history_file, 'r') as f:
                    self.history = json.load(f)
            except json.JSONDecodeError:
                logger.warning(f"Corrupted history file, starting fresh")
                self.history = []
        else:
            self.history = []

    def _save_history(self):
        """Save action history to file"""
        # Keep only last max_depth actions
        if len(self.history) > self.max_depth:
            self.history = self.history[-self.max_depth:]

        with open(self.history_file, 'w') as f:
            json.dump(self.history, f, indent=2, default=str)

    def log_action(self, action_type: str, details: Dict[str, Any], reasoning: Optional[str] = None):
        """
        Log an action with details

        Args:
            action_type: Type of action (move, create, update, delete, tag, link)
            details: Action details dictionary
            reasoning: Optional reasoning for the action

        Returns:
            Action ID
        """
        action_id = str(uuid.uuid4())[:8]
        timestamp = datetime.now()

        action = {
            'id': action_id,
            'timestamp': timestamp.isoformat(),
            'type': action_type,
            'details': details,
            'reasoning': reasoning
        }

        # Add to current session
        self.actions.append(action)

        # Add to persistent history
        self.history.append(action)
        self._save_history()

        # Write to action log file
        self._write_action_log(action)

        # Write reasoning if provided
        if reasoning:
            self._write_reasoning_log(action)

        logger.info(f"Logged action {action_id}: {action_type}")
        return action_id

    def _write_action_log(self, action: Dict):
        """Write action to daily action log file (local + S3)"""
        date_str = datetime.now().strftime('%Y-%m-%d')
        log_file = self.logs_dir / self.action_log_pattern.format(date=date_str)

        timestamp = action['timestamp']
        action_type = action['type']
        action_id = action['id']
        details = action['details']

        # Build log entry
        log_entry = f"\n[{timestamp}] ACTION ID: {action_id}\n"
        log_entry += f"TYPE: {action_type}\n"

        for key, value in details.items():
            log_entry += f"{key.upper()}: {value}\n"

        if action.get('reasoning'):
            confidence = details.get('confidence', 'N/A')
            log_entry += f"CONFIDENCE: {confidence}\n"

        log_entry += "-" * 80 + "\n"

        # Write to local file
        with open(log_file, 'a') as f:
            f.write(log_entry)

        # Sync to S3 if enabled
        if self.s3_sync:
            self._sync_to_s3(log_file)

    def _write_reasoning_log(self, action: Dict):
        """Write reasoning to daily reasoning log file (local + S3)"""
        date_str = datetime.now().strftime('%Y-%m-%d')
        log_file = self.logs_dir / self.reasoning_log_pattern.format(date=date_str)

        timestamp = action['timestamp']
        action_id = action['id']
        reasoning = action.get('reasoning', '')
        details = action['details']

        # Build log entry
        log_entry = f"\n[{timestamp}] ACTION ID: {action_id}\n"
        log_entry += f"FILE: {details.get('source_path', details.get('file_path', 'N/A'))}\n"
        log_entry += f"\nREASONING:\n{reasoning}\n"
        log_entry += "-" * 80 + "\n"

        # Write to local file
        with open(log_file, 'a') as f:
            f.write(log_entry)

        # Sync to S3 if enabled
        if self.s3_sync:
            self._sync_to_s3(log_file)

    def _sync_to_s3(self, local_file: Path):
        """
        Sync a local log file to S3.

        Args:
            local_file: Path to local log file
        """
        if not self.s3:
            return

        try:
            # Read local file
            with open(local_file, 'r', encoding='utf-8') as f:
                content = f.read()

            # Write to S3 at System/Logs/{filename}
            s3_path = f"{self.s3_logs_prefix}{local_file.name}"
            self.s3.write_file(s3_path, content)
            logger.debug(f"Synced log to S3: {s3_path}")
        except Exception as e:
            logger.warning(f"Failed to sync log to S3: {e}")

    def get_actions(self, limit: Optional[int] = None) -> List[Dict]:
        """
        Get recent actions

        Args:
            limit: Maximum number of actions to return

        Returns:
            List of action dictionaries
        """
        if limit:
            return self.history[-limit:]
        return self.history

    def get_action(self, action_id: str) -> Optional[Dict]:
        """
        Get specific action by ID

        Args:
            action_id: Action ID

        Returns:
            Action dictionary or None
        """
        for action in reversed(self.history):
            if action['id'] == action_id:
                return action
        return None

    def undo_action(self, action_id: str, s3_client) -> bool:
        """
        Undo a specific action

        Args:
            action_id: Action ID to undo
            s3_client: S3Client instance for file operations

        Returns:
            True if undo successful
        """
        action = self.get_action(action_id)
        if not action:
            logger.error(f"Action {action_id} not found")
            return False

        action_type = action['type']
        details = action['details']

        try:
            if action_type == 'move':
                # Move file back to original location
                s3_client.move_file(details['dest_path'], details['source_path'])
                logger.info(f"Undid move: {details['dest_path']} -> {details['source_path']}")

            elif action_type == 'create':
                # Delete created file
                s3_client.delete_file(details['file_path'])
                logger.info(f"Undid create: deleted {details['file_path']}")

            elif action_type == 'update':
                # Restore original content
                if 'original_content' in details:
                    s3_client.write_file(details['file_path'], details['original_content'])
                    logger.info(f"Undid update: restored {details['file_path']}")
                else:
                    logger.warning(f"Cannot undo update: no original content stored")
                    return False

            elif action_type == 'delete':
                # Restore deleted file
                if 'original_content' in details:
                    s3_client.write_file(details['file_path'], details['original_content'])
                    logger.info(f"Undid delete: restored {details['file_path']}")
                else:
                    logger.warning(f"Cannot undo delete: no original content stored")
                    return False

            # Log undo action
            self.log_action('undo', {
                'undone_action_id': action_id,
                'undone_type': action_type
            }, f"Undid action {action_id}")

            return True

        except Exception as e:
            logger.error(f"Failed to undo action {action_id}: {e}")
            return False

    def clear_session(self):
        """Clear current session actions"""
        self.actions = []
        logger.info("Cleared session actions")


class SummaryGenerator:
    """Generate daily/weekly summaries of AI operations"""

    def __init__(self, logs_dir: str, action_tracker: ActionTracker, s3_client=None):
        """
        Initialize summary generator

        Args:
            logs_dir: Directory for log files
            action_tracker: ActionTracker instance
            s3_client: Optional S3Client for syncing summaries
        """
        self.logs_dir = Path(logs_dir)
        self.tracker = action_tracker
        self.s3 = s3_client
        self.s3_logs_prefix = "System/Logs/"
        logger.info("Initialized summary generator")

    def generate_daily_summary(self, date: Optional[datetime] = None) -> str:
        """
        Generate daily summary

        Args:
            date: Date for summary (default: today)

        Returns:
            Summary markdown content
        """
        if not date:
            date = datetime.now()

        date_str = date.strftime('%Y-%m-%d')
        actions = [a for a in self.tracker.history if a['timestamp'].startswith(date_str)]

        # Count action types
        action_counts = {}
        for action in actions:
            action_type = action['type']
            action_counts[action_type] = action_counts.get(action_type, 0) + 1

        # Build summary
        summary = f"# Daily Summary - {date_str}\n\n"
        summary += f"## Overview\n"
        summary += f"Total actions: {len(actions)}\n\n"

        if action_counts:
            summary += f"## Actions by Type\n"
            for action_type, count in sorted(action_counts.items()):
                summary += f"- {action_type.title()}: {count}\n"
            summary += "\n"

        # Add detailed breakdown
        moves = [a for a in actions if a['type'] == 'move']
        if moves:
            summary += f"## Files Moved ({len(moves)})\n"
            for action in moves[:10]:  # Limit to 10 most recent
                details = action['details']
                summary += f"- {details['source_path']} → {details['dest_path']}\n"
            if len(moves) > 10:
                summary += f"- ... and {len(moves) - 10} more\n"
            summary += "\n"

        # Tags added
        tag_actions = [a for a in actions if a['type'] == 'tag']
        if tag_actions:
            all_tags = []
            for action in tag_actions:
                all_tags.extend(action['details'].get('tags', []))
            unique_tags = set(all_tags)
            summary += f"## Tags Applied ({len(all_tags)} total, {len(unique_tags)} unique)\n"
            summary += f"{', '.join(sorted(unique_tags))}\n\n"

        # Links created
        link_actions = [a for a in actions if a['type'] == 'link']
        if link_actions:
            summary += f"## Links Created ({len(link_actions)})\n\n"

        # Tasks created
        task_actions = [a for a in actions if a['type'] == 'task']
        if task_actions:
            summary += f"## Tasks Created ({len(task_actions)})\n"
            for action in task_actions[:10]:
                details = action['details']
                summary += f"- {details.get('description', 'N/A')}\n"
            if len(task_actions) > 10:
                summary += f"- ... and {len(task_actions) - 10} more\n"
            summary += "\n"

        summary += f"\n---\n*Generated by AI Note Organizer*\n"

        # Write summary file locally
        summary_file = self.logs_dir / f"{date_str}-summary.md"
        with open(summary_file, 'w') as f:
            f.write(summary)

        # Sync to S3 if available
        if self.s3:
            try:
                s3_path = f"{self.s3_logs_prefix}{summary_file.name}"
                self.s3.write_file(s3_path, summary)
                logger.info(f"Generated and synced summary: {summary_file} -> {s3_path}")
            except Exception as e:
                logger.warning(f"Failed to sync summary to S3: {e}")
        else:
            logger.info(f"Generated daily summary: {summary_file}")

        return summary
