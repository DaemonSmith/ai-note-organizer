#!/usr/bin/env python3
"""
Setup Script for AI Note Organizer

Initializes:
1. S3 bucket structure (System/Templates/, System/Logs/, System/Config/)
2. Default templates
3. Vault context database
4. Configuration validation
5. Initial vault scan
"""

import sys
import logging
from pathlib import Path

# Add src to path
sys.path.insert(0, str(Path(__file__).parent))

from src.config import Config
from src.s3_client import S3Client
from src.llm_client import LLMClient
from src.template_manager import TemplateManager
from src.vault_context import VaultContext
from src.relationship_graph import RelationshipGraph

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)

logger = logging.getLogger(__name__)


def setup_s3_structure(s3_client: S3Client):
    """Create S3 bucket folder structure"""
    logger.info("Setting up S3 bucket structure...")

    folders = [
        "System/",
        "System/Templates/",
        "System/Logs/",
        "System/Config/",
        "Clients/",
        "Personal/",
        "Knowledge/",
        "Inbox/",
        "Archive/",
        "Daily/",
    ]

    for folder in folders:
        # S3 doesn't have real folders, but we can create marker objects
        try:
            # Check if folder marker exists
            if not s3_client.file_exists(folder + ".folder"):
                # Create folder marker
                s3_client.write_file(folder + ".folder", "")
                logger.info(f"Created folder: {folder}")
            else:
                logger.info(f"Folder exists: {folder}")
        except Exception as e:
            logger.error(f"Error creating folder {folder}: {e}")

    logger.info("S3 structure setup complete")


def setup_templates(s3_client: S3Client):
    """Upload default templates to S3"""
    logger.info("Setting up templates...")

    template_manager = TemplateManager(s3_client, local_template_dir="templates")

    # Ensure templates are in S3
    uploaded = template_manager.ensure_s3_templates(dry_run=False)

    logger.info(f"Uploaded {uploaded} templates to S3")

    # List all available templates
    templates = template_manager.list_templates()
    logger.info(f"Available templates: {list(templates.keys())}")


def setup_vault_context(s3_client: S3Client):
    """Initialize vault context database and perform initial scan"""
    logger.info("Setting up vault context database...")

    db_path = "vault_context.db"

    with VaultContext(db_path=db_path, s3_client=s3_client) as vault_context:
        logger.info("Vault context database initialized")

        # Perform initial full scan
        logger.info("Performing initial vault scan...")
        stats = vault_context.scan_vault(incremental=False)

        logger.info(f"Initial scan complete: {stats}")

        # Get vault statistics
        vault_stats = vault_context.get_stats()
        logger.info(f"Vault statistics:")
        logger.info(f"  Total files: {vault_stats['total_files']}")
        logger.info(f"  Total clients: {vault_stats['total_clients']}")
        logger.info(f"  Total projects: {vault_stats['total_projects']}")
        logger.info(f"  Total tags: {vault_stats['total_tags']}")
        logger.info(f"  Files by type: {vault_stats.get('by_type', {})}")


def setup_relationship_graph(vault_context: VaultContext):
    """Build initial relationship graph"""
    logger.info("Building relationship graph...")

    graph = RelationshipGraph(vault_context)
    graph.build_graph()

    # Export graph for visualization
    graph.export_graph("relationship_graph.json")

    # Find hub files
    hubs = graph.get_hub_files(min_connections=3)
    if hubs:
        logger.info(f"Hub files (well-connected):")
        for path, count in hubs[:5]:
            logger.info(f"  {path}: {count} connections")

    # Find orphaned files
    orphaned = graph.find_orphaned_files()
    if orphaned:
        logger.info(f"Orphaned files (no links): {len(orphaned)}")
        for path in orphaned[:5]:
            logger.info(f"  {path}")

    logger.info("Relationship graph built")


def validate_config(config_path: str = "/app/config/ai-config.yaml"):
    """Validate configuration file"""
    logger.info(f"Validating configuration: {config_path}")

    try:
        config = Config(config_path)
        logger.info("Configuration valid")

        # Check LLM connectivity
        llm_config = config.llm
        llm_client = LLMClient(
            endpoint=llm_config['endpoint'],
            model=llm_config['model']
        )

        if llm_client.check_health():
            logger.info(f"LLM connection OK: {llm_config['endpoint']}")
        else:
            logger.warning(f"LLM connection failed: {llm_config['endpoint']}")

    except Exception as e:
        logger.error(f"Configuration validation failed: {e}")
        sys.exit(1)


def main():
    """Main setup routine"""
    logger.info("=" * 80)
    logger.info("AI Note Organizer - Setup Script")
    logger.info("=" * 80)

    config_path = "/app/config/ai-config.yaml"
    if len(sys.argv) > 1:
        config_path = sys.argv[1]

    # Step 1: Validate configuration
    validate_config(config_path)

    # Step 2: Initialize S3 client
    config = Config(config_path)
    storage = config.storage

    s3_client = S3Client(
        endpoint=storage['endpoint'],
        access_key=storage['access_key'],
        secret_key=storage['secret_key'],
        bucket=storage['bucket']
    )

    logger.info(f"Connected to S3: {storage['endpoint']}/{storage['bucket']}")

    # Step 3: Setup S3 structure
    setup_s3_structure(s3_client)

    # Step 4: Setup templates
    setup_templates(s3_client)

    # Step 5: Setup vault context
    setup_vault_context(s3_client)

    # Step 6: Build relationship graph
    db_path = "vault_context.db"
    with VaultContext(db_path=db_path, s3_client=s3_client) as vault_context:
        setup_relationship_graph(vault_context)

    logger.info("=" * 80)
    logger.info("Setup complete! System is ready to use.")
    logger.info("=" * 80)
    logger.info("")
    logger.info("Next steps:")
    logger.info("  1. Run: docker compose up -d")
    logger.info("  2. Run: docker exec obsidian-ai-organizer python -m src.cli health")
    logger.info("  3. Process inbox: docker exec obsidian-ai-organizer python -m src.cli process --dry-run")


if __name__ == "__main__":
    main()
