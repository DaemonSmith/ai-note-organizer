"""
Intelligent Orchestrator

Main workflow coordinator that replaces the old organizer.py.
Processes raw notes through the complete intelligence pipeline:
1. Analyze content (with chunking if needed)
2. Match/create client and project
3. Extract entities (money, credentials, tech, deadlines)
4. Update or create files intelligently
5. Move raw file to Raw/ folder
6. Build links between files
7. Log all actions
"""

import logging
from typing import Dict, List, Optional
from datetime import datetime
from pathlib import Path

from .content_intelligence import ContentIntelligence, ContentAnalysis
from .entity_manager import EntityManager, ClientStructure, ProjectFile
from .smart_updater import SmartUpdater, UpdateResult
from .money_flow_analyzer import MoneyFlowAnalyzer, MoneyFlow
from .s3_client import S3Client
from .llm_client import LLMClient
from .vault_context import VaultContext
from .template_manager import TemplateManager
from .action_tracker import ActionTracker

logger = logging.getLogger(__name__)


class IntelligentOrchestrator:
    """
    Intelligent orchestrator for note processing.

    Workflow:
    1. Scan inbox for raw notes
    2. Classify content (ContentIntelligence)
    3. Detect/match client and project (EntityManager)
    4. Extract entities (money, creds, tech, deadlines)
    5. Create or update files (SmartUpdater)
    6. Move raw file to Client/Raw/ folder
    7. Generate/update overview files
    8. Build links between files
    9. Log everything
    """

    def __init__(
        self,
        s3_client: S3Client,
        llm_client: LLMClient,
        vault_context: VaultContext,
        template_manager: TemplateManager,
        action_tracker: ActionTracker
    ):
        """
        Initialize orchestrator with all dependencies.

        Args:
            s3_client: S3 client for file operations
            llm_client: LLM client for analysis
            vault_context: Vault context for lookups
            template_manager: Template manager for file creation
            action_tracker: Action tracker for logging
        """
        self.s3 = s3_client
        self.llm = llm_client
        self.vault_context = vault_context
        self.template_manager = template_manager
        self.tracker = action_tracker

        # Initialize components
        self.intelligence = ContentIntelligence(llm_client, vault_context)
        self.entity_manager = EntityManager(s3_client, vault_context, template_manager)
        self.updater = SmartUpdater(s3_client, llm_client, template_manager)
        self.money_analyzer = MoneyFlowAnalyzer(llm_client, s3_client, vault_context, template_manager)

        logger.info("IntelligentOrchestrator initialized")

    def process_inbox(self, dry_run: bool = False) -> Dict:
        """
        Process all files in Inbox/ folder.

        Args:
            dry_run: If True, preview actions without executing

        Returns:
            Processing statistics
        """
        logger.info(f"Processing inbox (dry_run={dry_run})")

        # List inbox files
        inbox_files = self.s3.list_files('Inbox/')

        if not inbox_files:
            logger.info("No files in inbox")
            return {
                'total': 0,
                'processed': 0,
                'failed': 0,
                'results': []
            }

        logger.info(f"Found {len(inbox_files)} files in inbox")

        results = []
        processed = 0
        failed = 0

        for file_path in inbox_files:
            # Skip directories
            if file_path.endswith('/') or file_path.endswith('.gitkeep'):
                continue

            try:
                logger.info(f"Processing: {file_path}")

                # Process note
                result = self.process_raw_note(file_path, dry_run=dry_run)

                results.append(result)
                processed += 1

            except Exception as e:
                logger.error(f"Failed to process {file_path}: {e}")
                failed += 1
                results.append({
                    'file_path': file_path,
                    'success': False,
                    'error': str(e)
                })

        logger.info(f"Inbox processing complete: {processed} processed, {failed} failed")

        return {
            'total': len(inbox_files),
            'processed': processed,
            'failed': failed,
            'results': results
        }

    def process_raw_note(self, file_path: str, dry_run: bool = False) -> Dict:
        """
        Process a single raw note through the complete pipeline.

        Pipeline:
        1. Read content
        2. Analyze content (handles chunking if large)
        3. Get/create client structure
        4. Get/create project file (if project detected)
        5. Update client overview
        6. Update project file
        7. Update money file (if money mentions)
        8. Update credentials (if credentials found)
        9. Move raw file to Client/Raw/
        10. Build links
        11. Log actions

        Args:
            file_path: Path to raw note in inbox
            dry_run: If True, preview without executing

        Returns:
            Processing result dictionary
        """
        logger.info(f"Processing raw note: {file_path}")

        try:
            # Step 1: Read content
            content = self.s3.read_file(file_path)
            filename = Path(file_path).name

            logger.info(f"Read {len(content)} chars from {filename}")

            # Step 2: Analyze content (handles chunking automatically)
            analysis = self.intelligence.analyze_content(content, filename)

            logger.info(f"Analysis complete: type={analysis.content_type}, "
                       f"client={analysis.client.detected_name if analysis.client else 'None'}, "
                       f"chunks={analysis.chunks_processed}")

            if not analysis.client:
                logger.warning(f"No client detected in {file_path}")
                return {
                    'file_path': file_path,
                    'success': False,
                    'error': 'No client detected',
                    'analysis': analysis
                }

            # Step 3: Get/create client structure
            client_structure = self.entity_manager.get_or_create_client(
                analysis.client.detected_name,
                context=content[:500]
            )

            client_name = client_structure.client_name

            logger.info(f"Client: {client_name} (exists={client_structure.exists})")

            if dry_run:
                return self._build_dry_run_result(file_path, analysis, client_structure)

            # Step 4: Get/create project file (if project detected)
            project_file = None
            if analysis.project:
                project_file = self.entity_manager.ensure_project_file(
                    client_name,
                    analysis.project.detected_name,
                    context=content[:500]
                )

                logger.info(f"Project: {analysis.project.detected_name} (exists={project_file.exists})")

            # Step 5: Update client overview
            overview_result = self.updater.update_client_overview(
                client_name,
                client_structure,
                self._build_update_info(analysis, file_path)
            )

            logger.info(f"Client overview: {overview_result.action}")

            # Step 6: Update project file (if applicable)
            project_result = None
            if project_file:
                project_result = self.updater.update_project_file(
                    project_file.file_path,
                    self._build_update_info(analysis, file_path)
                )

                logger.info(f"Project file: {project_result.action}")

            # Step 7: Update money file (if money mentions)
            money_result = None
            if analysis.entities.money:
                logger.info(f"Found {len(analysis.entities.money)} money mentions")

                # Run full money flow analysis for client
                money_flow = self.money_analyzer.analyze_client_money_flow(client_name)

                # Update money file
                money_path = self.money_analyzer.update_money_file(
                    client_name,
                    client_structure,
                    money_flow
                )

                money_result = f"Updated {money_path} with {len(analysis.entities.money)} mentions"
                logger.info(money_result)

            # Step 8: Update credentials (if found)
            creds_result = None
            if analysis.entities.credentials:
                logger.info(f"Found {len(analysis.entities.credentials)} credential mentions")

                creds_result = self.updater.update_credentials(
                    client_structure.credentials_path,
                    analysis.entities.credentials
                )

                logger.info(f"Credentials: {creds_result.action}")

            # Step 9: Move raw file to Client/Raw/ folder
            raw_filename = self._generate_raw_filename(filename, analysis)
            raw_destination = f"{client_structure.raw_folder_path}{raw_filename}"

            self.s3.move_file(file_path, raw_destination)

            logger.info(f"Moved raw file: {file_path} -> {raw_destination}")

            # Step 10: Build links (TODO: Implement link building)
            # self._build_links(client_structure, project_file, raw_destination)

            # Step 11: Log actions
            self.tracker.log_action(
                action_type='process_note',
                details={
                    'source': file_path,
                    'destination': raw_destination,
                    'client': client_name,
                    'project': analysis.project.detected_name if analysis.project else None,
                    'content_type': analysis.content_type,
                    'chunks_processed': analysis.chunks_processed,
                    'entities_found': {
                        'money': len(analysis.entities.money),
                        'credentials': len(analysis.entities.credentials),
                        'technical': len(analysis.entities.technical),
                        'deadlines': len(analysis.entities.deadlines)
                    },
                    'files_updated': {
                        'overview': overview_result.action if overview_result else None,
                        'project': project_result.action if project_result else None,
                        'money': bool(money_result),
                        'credentials': creds_result.action if creds_result else None
                    }
                },
                reasoning=analysis.reasoning
            )

            # Build result
            result = {
                'file_path': file_path,
                'success': True,
                'client': client_name,
                'project': analysis.project.detected_name if analysis.project else None,
                'content_type': analysis.content_type,
                'raw_destination': raw_destination,
                'files_updated': {
                    'overview': overview_result.file_path if overview_result else None,
                    'project': project_file.file_path if project_file else None,
                    'money': client_structure.money_path if money_result else None,
                    'credentials': client_structure.credentials_path if creds_result else None
                },
                'entities_extracted': {
                    'money': len(analysis.entities.money),
                    'credentials': len(analysis.entities.credentials),
                    'technical': len(analysis.entities.technical),
                    'deadlines': len(analysis.entities.deadlines)
                }
            }

            logger.info(f"Processing complete: {file_path}")

            return result

        except Exception as e:
            logger.error(f"Failed to process {file_path}: {e}", exc_info=True)

            return {
                'file_path': file_path,
                'success': False,
                'error': str(e)
            }

    def rebuild_client_overview(self, client_name: str) -> Dict:
        """
        Rebuild client overview from scratch by scanning all client files.

        Useful for regenerating overview after many updates.

        Args:
            client_name: Client name

        Returns:
            Rebuild result
        """
        logger.info(f"Rebuilding client overview for: {client_name}")

        try:
            # Get all client files
            client_files = self.vault_context.get_client_files(client_name)

            if not client_files:
                logger.warning(f"No files found for client: {client_name}")
                return {
                    'success': False,
                    'error': 'No files found for client'
                }

            logger.info(f"Found {len(client_files)} files for {client_name}")

            # Get client structure
            client_structure = self.entity_manager._get_existing_client_structure(client_name)

            if not client_structure:
                logger.error(f"Client structure not found: {client_name}")
                return {
                    'success': False,
                    'error': 'Client structure not found'
                }

            # Aggregate information from all files
            aggregated_info = {
                'projects': [],
                'technical': [],
                'money': [],
                'conversations': []
            }

            for file_info in client_files:
                file_type = file_info.get('type', '')
                file_path = file_info.get('path', '')

                if file_type == 'project':
                    aggregated_info['projects'].append(file_path)
                elif file_type == 'technical':
                    aggregated_info['technical'].append(file_path)
                elif file_type == 'conversation':
                    aggregated_info['conversations'].append(file_path)

            # Run money flow analysis
            money_flow = self.money_analyzer.analyze_client_money_flow(client_name)
            aggregated_info['money'] = money_flow

            # Regenerate overview using template
            # TODO: Implement overview regeneration from aggregated info

            logger.info(f"Client overview rebuilt: {client_name}")

            return {
                'success': True,
                'client': client_name,
                'files_scanned': len(client_files),
                'aggregated_info': aggregated_info
            }

        except Exception as e:
            logger.error(f"Failed to rebuild client overview: {e}")
            return {
                'success': False,
                'error': str(e)
            }

    def analyze_client_money(self, client_name: str) -> MoneyFlow:
        """
        Analyze complete money flow for a client.

        Args:
            client_name: Client name

        Returns:
            MoneyFlow analysis
        """
        logger.info(f"Analyzing money flow for: {client_name}")
        return self.money_analyzer.analyze_client_money_flow(client_name)

    def _build_update_info(self, analysis: ContentAnalysis, source_file: str) -> Dict:
        """
        Build update info dictionary from content analysis.

        Args:
            analysis: ContentAnalysis result
            source_file: Source file path

        Returns:
            Update info dictionary
        """
        return {
            'content_type': analysis.content_type,
            'project': analysis.project.detected_name if analysis.project else None,
            'technical_mentions': analysis.entities.technical,
            'money_mentions': analysis.entities.money,
            'deadline_mentions': analysis.entities.deadlines,
            'raw_file_path': source_file,
            'tags': [],  # Extract from analysis if available
            'key_points': [analysis.reasoning],  # Use reasoning as key point
        }

    def _build_dry_run_result(self, file_path: str, analysis: ContentAnalysis, client_structure: ClientStructure) -> Dict:
        """Build dry run result for preview."""
        return {
            'file_path': file_path,
            'dry_run': True,
            'client': client_structure.client_name,
            'client_exists': client_structure.exists,
            'project': analysis.project.detected_name if analysis.project else None,
            'content_type': analysis.content_type,
            'would_create': [] if client_structure.exists else ['client_structure'],
            'would_update': [
                'client_overview',
                'project_file' if analysis.project else None,
                'money_file' if analysis.entities.money else None,
                'credentials' if analysis.entities.credentials else None
            ],
            'entities_found': {
                'money': len(analysis.entities.money),
                'credentials': len(analysis.entities.credentials),
                'technical': len(analysis.entities.technical),
                'deadlines': len(analysis.entities.deadlines)
            },
            'confidence': analysis.confidence,
            'reasoning': analysis.reasoning
        }

    def _generate_raw_filename(self, original_filename: str, analysis: ContentAnalysis) -> str:
        """
        Generate filename for raw file in Raw/ folder.

        Format: YYYY-MM-DD-{type}-{original_name}

        Args:
            original_filename: Original filename
            analysis: Content analysis

        Returns:
            New filename
        """
        date = datetime.now().strftime('%Y-%m-%d')
        content_type = analysis.content_type

        # Clean original filename
        clean_name = original_filename.replace(' ', '-')

        return f"{date}-{content_type}-{clean_name}"
