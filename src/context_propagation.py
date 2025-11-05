"""
Context Propagation - Intelligent context updates across related files

When new information arrives (conversations, documents), this module:
1. Extracts key context updates
2. Uses relationship graph to find related files
3. Detects what's missing in each related file
4. Intelligently merges new context into appropriate files
"""

import logging
from typing import Dict, List, Optional
from pathlib import Path

logger = logging.getLogger(__name__)


class ContextPropagation:
    """Propagates context updates intelligently across the vault"""

    def __init__(self, s3_client, llm_tool_calling, vault_context, relationship_graph, action_tracker):
        """
        Initialize context propagation.

        Args:
            s3_client: S3Client for file operations
            llm_tool_calling: LLMToolCalling for intelligent analysis
            vault_context: VaultContext for file lookups
            relationship_graph: RelationshipGraph for finding related files
            action_tracker: ActionTracker for logging updates
        """
        self.s3 = s3_client
        self.llm_tools = llm_tool_calling
        self.vault_context = vault_context
        self.graph = relationship_graph
        self.tracker = action_tracker

        logger.info("Initialized ContextPropagation")

    def propagate_from_file(self, source_path: str, analysis: Dict, dry_run: bool = True) -> Dict:
        """
        Propagate context from a newly processed file to related files.

        Args:
            source_path: Path to the new file that was just processed
            analysis: LLM analysis of the new file
            dry_run: If True, only preview updates

        Returns:
            Dictionary with propagation results
        """
        logger.info(f"Starting context propagation from: {source_path}")

        results = {
            'source_file': source_path,
            'files_updated': 0,
            'updates': [],
            'skipped': []
        }

        # 1. Read the source file content
        try:
            source_content = self.s3.read_file(source_path)
        except Exception as e:
            logger.error(f"Cannot read source file {source_path}: {e}")
            return results

        # 2. Extract context updates from the source
        logger.info("Extracting context updates...")
        context_updates = self.llm_tools.extract_context_updates(source_content, analysis)

        if not context_updates.get('updates'):
            logger.info("No significant context updates found")
            return results

        logger.info(f"Found {len(context_updates['updates'])} context updates")

        # 3. Find related files using relationship graph
        client = analysis.get('metadata', {}).get('client')
        project = analysis.get('metadata', {}).get('project')

        if not client:
            logger.info("No client identified, skipping propagation")
            return results

        logger.info(f"Finding related files for client: {client}, project: {project}")
        related_files = self._find_related_files(client, project, analysis.get('metadata', {}).get('type'))

        logger.info(f"Found {len(related_files)} related files to check")

        # 4. For each related file, check and update
        for related_file in related_files:
            try:
                update_result = self._update_file_if_needed(
                    related_file,
                    context_updates,
                    dry_run
                )

                if update_result['updated']:
                    results['files_updated'] += 1
                    results['updates'].append(update_result)
                else:
                    results['skipped'].append({
                        'path': related_file['path'],
                        'reason': update_result.get('reason', 'No updates needed')
                    })

            except Exception as e:
                logger.error(f"Error updating {related_file['path']}: {e}")
                results['skipped'].append({
                    'path': related_file['path'],
                    'reason': f'Error: {str(e)}'
                })

        logger.info(f"Context propagation complete: {results['files_updated']} files updated")
        return results

    def _find_related_files(self, client: str, project: Optional[str], source_type: str) -> List[Dict]:
        """
        Find files related to the client/project that should be updated.

        Args:
            client: Client name
            project: Project name (optional)
            source_type: Type of source file

        Returns:
            List of related file dictionaries
        """
        related = []

        # Always check client overview
        client_files = self.vault_context.get_client_files(client)
        for file in client_files:
            file_type = file.get('type')

            # Add client overview (if source isn't already the overview)
            if file_type == 'client-overview' and source_type != 'client-overview':
                related.append({
                    'path': file['path'],
                    'type': 'client-overview',
                    'relevance': 'high'
                })

            # Add project files if project matches
            if project and file_type == 'project' and file.get('project') == project:
                related.append({
                    'path': file['path'],
                    'type': 'project',
                    'relevance': 'high'
                })

            # Add technical files if project matches
            if project and file_type == 'technical' and file.get('project') == project:
                related.append({
                    'path': file['path'],
                    'type': 'technical',
                    'relevance': 'medium'
                })

        return related

    def _update_file_if_needed(self, related_file: Dict, context_updates: Dict, dry_run: bool) -> Dict:
        """
        Update a file if it's missing context.

        Args:
            related_file: File to potentially update
            context_updates: New context to propagate
            dry_run: If True, only preview

        Returns:
            Update result dictionary
        """
        file_path = related_file['path']
        file_type = related_file['type']

        logger.info(f"Checking {file_path} ({file_type})...")

        # Read existing content
        try:
            existing_content = self.s3.read_file(file_path)
        except Exception as e:
            logger.error(f"Cannot read {file_path}: {e}")
            return {'updated': False, 'path': file_path, 'reason': f'Read error: {e}'}

        # Find what's missing
        logger.info(f"Detecting missing context in {file_path}...")
        gaps = self.llm_tools.find_missing_context(existing_content, context_updates, file_type)

        if not gaps.get('should_update'):
            logger.info(f"No updates needed for {file_path}")
            return {
                'updated': False,
                'path': file_path,
                'reason': 'Already has all relevant context'
            }

        missing_count = len(gaps.get('missing_updates', []))
        logger.info(f"Found {missing_count} missing context items in {file_path}")

        # Merge context
        logger.info(f"Merging context into {file_path}...")
        updated_content = self.llm_tools.merge_context(
            original=existing_content,
            updates=context_updates,
            gaps=gaps,
            file_type=file_type
        )

        # Check if content actually changed
        if updated_content == existing_content:
            logger.info(f"Content unchanged after merge for {file_path}")
            return {
                'updated': False,
                'path': file_path,
                'reason': 'Merge produced no changes'
            }

        # Apply update if not dry run
        if not dry_run:
            try:
                # Store original for undo
                original_content = existing_content

                # Write updated content
                self.s3.write_file(file_path, updated_content)

                # Update frontmatter timestamp
                self._update_timestamp(file_path, updated_content)

                # Log the update
                self.tracker.log_action('context_update', {
                    'file_path': file_path,
                    'file_type': file_type,
                    'missing_updates': gaps['missing_updates'],
                    'changes_count': missing_count,
                    'original_content': original_content  # For undo
                }, f"Propagated {missing_count} context updates to {file_path}")

                logger.info(f"Successfully updated {file_path}")

            except Exception as e:
                logger.error(f"Failed to write {file_path}: {e}")
                return {'updated': False, 'path': file_path, 'reason': f'Write error: {e}'}

        return {
            'updated': True,
            'path': file_path,
            'file_type': file_type,
            'changes': gaps['missing_updates'],
            'changes_count': missing_count,
            'dry_run': dry_run
        }

    def _update_timestamp(self, file_path: str, content: str):
        """
        Update the 'updated' field in frontmatter.

        Args:
            file_path: Path to file
            content: File content
        """
        from datetime import datetime
        import frontmatter

        try:
            post = frontmatter.loads(content)
            post['updated'] = datetime.now().strftime('%Y-%m-%d')

            updated_content = frontmatter.dumps(post)
            self.s3.write_file(file_path, updated_content)

        except Exception as e:
            logger.warning(f"Could not update timestamp for {file_path}: {e}")

    def preview_propagation(self, source_path: str, analysis: Dict) -> str:
        """
        Generate a preview of what would be updated.

        Args:
            source_path: Source file path
            analysis: Analysis of source file

        Returns:
            Human-readable preview string
        """
        results = self.propagate_from_file(source_path, analysis, dry_run=True)

        preview = f"# Context Propagation Preview\n\n"
        preview += f"**Source**: {source_path}\n\n"

        if results['files_updated'] == 0:
            preview += "**No files would be updated** (all files already have this context)\n"
            return preview

        preview += f"**Files to update**: {results['files_updated']}\n\n"

        for update in results['updates']:
            preview += f"## {update['path']}\n"
            preview += f"- **Type**: {update['file_type']}\n"
            preview += f"- **Changes**: {update['changes_count']} items\n"
            preview += f"- **Updates**:\n"
            for change in update['changes']:
                preview += f"  - {change.get('update_type', 'update')}: {change.get('content', '')[:100]}...\n"
            preview += "\n"

        if results['skipped']:
            preview += f"## Skipped Files ({len(results['skipped'])})\n\n"
            for skip in results['skipped']:
                preview += f"- {skip['path']}: {skip['reason']}\n"

        return preview
