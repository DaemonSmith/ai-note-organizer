"""
Inbox processor - core intelligence for note organization
"""

import frontmatter
import logging
import re
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple
from pathlib import Path

logger = logging.getLogger(__name__)


class NoteProcessor:
    """Process and organize notes using LLM intelligence"""

    def __init__(self, s3_client, llm_client, config, action_tracker,
                 context_propagation=None, enable_propagation=True):
        """
        Initialize note processor

        Args:
            s3_client: S3Client instance
            llm_client: LLMClient instance
            config: Config instance
            action_tracker: ActionTracker instance
            context_propagation: Optional ContextPropagation instance
            enable_propagation: Enable intelligent context propagation (default: True)
        """
        self.s3 = s3_client
        self.llm = llm_client
        self.config = config
        self.tracker = action_tracker
        self.context_propagation = context_propagation
        self.enable_propagation = enable_propagation

        logger.info(f"Initialized note processor (context propagation: {enable_propagation})")

    def process_inbox(self, dry_run: bool = True) -> Dict[str, any]:
        """
        Process all files in inbox folder

        Args:
            dry_run: If True, only preview actions without executing

        Returns:
            Processing results dictionary
        """
        inbox_folder = self.config.vault_structure.get('inbox', 'Inbox')
        inbox_files = self.s3.list_files(prefix=f"{inbox_folder}/")

        results = {
            'total': len(inbox_files),
            'processed': 0,
            'moved': 0,
            'failed': 0,
            'manual_review': 0,
            'actions': []
        }

        logger.info(f"Processing {len(inbox_files)} inbox files (dry_run={dry_run})")

        for file_path in inbox_files:
            # Skip folder markers and excluded files
            if file_path.endswith('.folder') or file_path.endswith('/'):
                logger.debug(f"Skipping folder marker: {file_path}")
                continue

            if self.config.is_excluded(file_path):
                logger.info(f"Skipping excluded file: {file_path}")
                continue

            try:
                result = self.process_file(file_path, dry_run=dry_run)
                results['actions'].append(result)
                results['processed'] += 1

                if result['action'] == 'move':
                    results['moved'] += 1
                elif result['action'] == 'manual_review':
                    results['manual_review'] += 1

            except Exception as e:
                logger.error(f"Failed to process {file_path}: {e}")
                results['failed'] += 1

        logger.info(f"Inbox processing complete: {results['processed']}/{results['total']} files")
        return results

    def process_file(self, file_path: str, dry_run: bool = True) -> Dict:
        """
        Process a single file

        Args:
            file_path: Path to file in S3
            dry_run: If True, only preview actions

        Returns:
            Processing result dictionary
        """
        logger.info(f"Processing file: {file_path}")

        # Read file content
        content = self.s3.read_file(file_path)

        # Analyze with LLM
        analysis = self.llm.analyze_note(content, self.config.vault_structure)

        confidence = analysis.get('confidence', 0.0)
        threshold = self.config.inbox_processing.get('confidence_threshold', 0.75)

        result = {
            'source_path': file_path,
            'analysis': analysis,
            'action': None,
            'dry_run': dry_run
        }

        # Check confidence threshold
        if confidence < threshold:
            logger.warning(f"Low confidence ({confidence}) for {file_path}, sending to manual review")
            result['action'] = 'manual_review'

            if not dry_run:
                review_folder = self.config.inbox_processing.get('manual_review_folder', 'Inbox/Review')
                new_path = f"{review_folder}/{Path(file_path).name}"
                self.s3.move_file(file_path, new_path)
                self.tracker.log_action('move', {
                    'source_path': file_path,
                    'dest_path': new_path,
                    'confidence': confidence,
                    'reason': 'manual_review'
                }, analysis.get('reasoning', ''))

            return result

        # Execute file organization
        result['action'] = 'move'

        if not dry_run:
            # Move/rename file
            dest_path = analysis['destination'] + analysis['filename']
            self.s3.move_file(file_path, dest_path)

            # Update file with metadata
            self._update_file_metadata(dest_path, content, analysis)

            # Create links
            if self.config.linking.get('enabled', True):
                self._add_links(dest_path, analysis.get('links', []))

            # Extract tasks
            if self.config.ticktick.get('enabled', True):
                self._extract_tasks(dest_path, content, analysis.get('tasks', []))

            # Log action
            self.tracker.log_action('move', {
                'source_path': file_path,
                'dest_path': dest_path,
                'confidence': confidence,
                'tags': analysis.get('tags', []),
                'links': analysis.get('links', []),
                'tasks': len(analysis.get('tasks', []))
            }, analysis.get('reasoning', ''))

            # CONTEXT PROPAGATION: Update related files with new context
            if self.enable_propagation and self.context_propagation:
                logger.info(f"Propagating context from {dest_path}...")
                try:
                    propagation_result = self.context_propagation.propagate_from_file(
                        dest_path,
                        analysis,
                        dry_run=False
                    )

                    if propagation_result['files_updated'] > 0:
                        logger.info(f"Context propagated to {propagation_result['files_updated']} files")
                        result['context_propagation'] = propagation_result
                    else:
                        logger.info("No context propagation needed")

                except Exception as e:
                    logger.error(f"Context propagation failed: {e}")

        return result

    def _update_file_metadata(self, file_path: str, original_content: str, analysis: Dict):
        """
        Update file with YAML frontmatter and metadata

        Args:
            file_path: Path to file
            original_content: Original file content
            analysis: LLM analysis result
        """
        # Parse existing frontmatter if any
        try:
            post = frontmatter.loads(original_content)
        except:
            post = frontmatter.Post(original_content)

        # Update metadata
        metadata = analysis.get('metadata', {})
        for key, value in metadata.items():
            post.metadata[key] = value

        # Add/update timestamps
        if 'created' not in post.metadata:
            post.metadata['created'] = datetime.now().strftime('%Y-%m-%d')
        post.metadata['updated'] = datetime.now().strftime('%Y-%m-%d')

        # Add tags
        tags = analysis.get('tags', [])
        if tags:
            existing_tags = set(post.metadata.get('tags', []))
            existing_tags.update(tags)
            post.metadata['tags'] = sorted(list(existing_tags))

            # Log tag action
            self.tracker.log_action('tag', {
                'file_path': file_path,
                'tags': tags
            })

        # Write updated content
        updated_content = frontmatter.dumps(post)
        self.s3.write_file(file_path, updated_content)

        logger.info(f"Updated metadata for {file_path}")

    def _add_links(self, file_path: str, links: List[str]):
        """
        Add internal links to file

        Args:
            file_path: Path to file
            links: List of links to add
        """
        if not links:
            return

        content = self.s3.read_file(file_path)

        # Check which links already exist
        new_links = [link for link in links if link not in content]

        if not new_links:
            return

        # Add links section if not exists
        if "\n## Related" not in content and "\n## Links" not in content:
            content += "\n\n## Related\n"

        # Add new links
        for link in new_links:
            content += f"- {link}\n"

        self.s3.write_file(file_path, content)

        # Log link action
        self.tracker.log_action('link', {
            'file_path': file_path,
            'links': new_links
        })

        logger.info(f"Added {len(new_links)} links to {file_path}")

    def _extract_tasks(self, file_path: str, content: str, tasks: List[Dict]):
        """
        Extract and format tasks for TickTick

        Args:
            file_path: Path to source file
            content: File content
            tasks: List of task dictionaries from LLM
        """
        if not tasks:
            return

        file_content = self.s3.read_file(file_path)

        # Check if tasks section exists
        if "\n## Tasks" not in file_content:
            file_content += "\n\n## Tasks\n"

        # Add tasks in TickTick format
        for task in tasks:
            task_line = self._format_ticktick_task(task)

            # Avoid duplicates
            if task_line not in file_content:
                file_content += f"{task_line}\n"

                # Log task action
                self.tracker.log_action('task', {
                    'file_path': file_path,
                    'description': task.get('description', ''),
                    'project': task.get('project', ''),
                    'priority': task.get('priority', 'medium')
                })

        self.s3.write_file(file_path, file_content)
        logger.info(f"Added {len(tasks)} tasks to {file_path}")

    def _format_ticktick_task(self, task: Dict) -> str:
        """
        Format task in TickTick syntax

        Args:
            task: Task dictionary

        Returns:
            Formatted task string
        """
        description = task.get('description', '')
        project = task.get('project', '')
        due_date = task.get('due_date', '')
        priority = task.get('priority', 'medium')

        # Priority emoji mapping
        priority_emoji = {
            'high': '⏫',
            'medium': '🔼',
            'low': '🔽'
        }

        task_str = f"- [ ] {description} #ticktick"

        if project:
            task_str += f" #{project}"

        if due_date:
            task_str += f" 📅 {due_date}"

        task_str += f" {priority_emoji.get(priority, '🔼')}"

        return task_str

    def find_duplicates(self) -> List[Tuple[str, str, float]]:
        """
        Find potential duplicate notes

        Returns:
            List of (file1, file2, similarity) tuples
        """
        if not self.config.duplicate_detection.get('enabled', True):
            return []

        folders = self.config.duplicate_detection.get('check_folders', [])
        threshold = self.config.duplicate_detection.get('similarity_threshold', 0.8)

        all_files = []
        for folder in folders:
            files = self.s3.list_files(prefix=f"{folder}/")
            all_files.extend(files)

        duplicates = []

        # Simple title-based similarity check
        for i, file1 in enumerate(all_files):
            for file2 in all_files[i+1:]:
                similarity = self._calculate_similarity(file1, file2)

                if similarity >= threshold:
                    duplicates.append((file1, file2, similarity))

        logger.info(f"Found {len(duplicates)} potential duplicates")
        return duplicates

    def _calculate_similarity(self, file1: str, file2: str) -> float:
        """
        Calculate filename similarity

        Args:
            file1: First file path
            file2: Second file path

        Returns:
            Similarity score (0.0-1.0)
        """
        name1 = Path(file1).stem.lower()
        name2 = Path(file2).stem.lower()

        # Simple word overlap similarity
        words1 = set(re.findall(r'\w+', name1))
        words2 = set(re.findall(r'\w+', name2))

        if not words1 or not words2:
            return 0.0

        intersection = len(words1 & words2)
        union = len(words1 | words2)

        return intersection / union if union > 0 else 0.0
