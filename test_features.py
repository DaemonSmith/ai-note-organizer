#!/usr/bin/env python3
"""
Test script for new features

Tests:
1. Template rendering
2. VaultContext operations
3. ConversationParser
4. FormulaParser
5. RelationshipGraph
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from src.config import Config
from src.s3_client import S3Client
from src.llm_client import LLMClient
from src.template_manager import TemplateManager
from src.vault_context import VaultContext
from src.conversation_parser import ConversationParser
from src.formula_parser import FormulaParser
from src.relationship_graph import RelationshipGraph

import logging

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)

logger = logging.getLogger(__name__)


def test_templates(s3_client):
    """Test template system"""
    logger.info("=" * 60)
    logger.info("Testing Template System")
    logger.info("=" * 60)

    template_mgr = TemplateManager(s3_client, local_template_dir="templates")

    # List templates
    templates = template_mgr.list_templates()
    logger.info(f"Available templates: {list(templates.keys())}")

    # Test rendering
    variables = {
        'client_name': 'Test Client',
        'client_name_lower': 'test-client',
        'domain': 'web-dev',
        'platform': 'upwork',
        'contact_info': 'test@example.com',
        'status': 'active',
        'project_name': 'Test Project',
    }

    rendered = template_mgr.render_template('client-overview', variables)
    if rendered:
        logger.info("✓ Template rendering successful")
        logger.info(f"  First 200 chars: {rendered[:200]}...")
    else:
        logger.error("✗ Template rendering failed")


def test_vault_context(s3_client):
    """Test VaultContext"""
    logger.info("=" * 60)
    logger.info("Testing VaultContext")
    logger.info("=" * 60)

    with VaultContext("test_vault.db", s3_client) as vault_context:
        # Get stats
        stats = vault_context.get_stats()
        logger.info(f"✓ Vault stats: {stats}")

        # Test fuzzy matching
        test_queries = ["Pete", "peter young", "harris"]
        for query in test_queries:
            result = vault_context.find_client(query, threshold=0.9)
            if result:
                logger.info(f"✓ Fuzzy match: '{query}' → '{result['name']}'")
            else:
                logger.info(f"  No match for '{query}' (threshold 90%)")


def test_conversation_parser(llm_client, vault_context):
    """Test ConversationParser"""
    logger.info("=" * 60)
    logger.info("Testing ConversationParser")
    logger.info("=" * 60)

    parser = ConversationParser(llm_client, vault_context)

    # Test conversation
    test_conversation = """
[2025-10-24 10:30] Peter: Hey, can we discuss the payment integration?
[2025-10-24 10:31] You: Sure! What do you need?
[2025-10-24 10:32] Peter: We need to integrate Stripe by tomorrow. It's urgent.
[2025-10-24 10:33] You: No problem. I'll use Django + Stripe Checkout.
[2025-10-24 10:34] Peter: Perfect! Let me know when it's done.
"""

    logger.info("Parsing test conversation...")
    try:
        parsed = parser.parse_conversation(test_conversation, "test-discord.txt")
        logger.info(f"✓ Parse successful")
        logger.info(f"  Client: {parsed.get('client')}")
        logger.info(f"  Platform: {parsed.get('platform')}")
        logger.info(f"  Action items: {len(parsed.get('action_items', []))}")
        logger.info(f"  Tech stack: {parsed.get('technical_details', {}).get('tech_stack', [])}")
    except Exception as e:
        logger.warning(f"✗ Parse failed (LLM may not be available): {e}")


def test_formula_parser():
    """Test FormulaParser"""
    logger.info("=" * 60)
    logger.info("Testing FormulaParser")
    logger.info("=" * 60)

    parser = FormulaParser()

    # Test formulas
    test_formulas = [
        ("SUM(100, 200, 300)", 600),
        ("AVERAGE(10, 20, 30)", 20.0),
        ("MAX(5, 15, 10)", 15),
        ("ROUND(3.14159, 2)", 3.14),
    ]

    for formula, expected in test_formulas:
        result = parser.evaluate(formula)
        if result == expected:
            logger.info(f"✓ {formula} = {result}")
        else:
            logger.error(f"✗ {formula} = {result} (expected {expected})")

    # Test note parsing
    test_note = """
# Financial Summary

Total Revenue: `=SUM(1200, 800, 1500)`
Average Payment: `=AVERAGE(1200, 800, 1500)`
"""

    parsed_note = parser.parse_note(test_note)
    logger.info("✓ Note parsing complete")
    logger.info(f"  Output: {parsed_note[:100]}...")


def test_relationship_graph(vault_context):
    """Test RelationshipGraph"""
    logger.info("=" * 60)
    logger.info("Testing RelationshipGraph")
    logger.info("=" * 60)

    graph = RelationshipGraph(vault_context)
    graph.build_graph()

    logger.info(f"✓ Graph built")

    # Find hubs
    hubs = graph.get_hub_files(min_connections=3)
    if hubs:
        logger.info(f"  Hub files: {len(hubs)}")
        for path, count in hubs[:3]:
            logger.info(f"    {path}: {count} connections")

    # Find orphans
    orphaned = graph.find_orphaned_files()
    logger.info(f"  Orphaned files: {len(orphaned)}")


def main():
    """Run all tests"""
    logger.info("Starting feature tests...")

    # Load config
    config_path = "/app/config/ai-config.yaml"
    if len(sys.argv) > 1:
        config_path = sys.argv[1]

    config = Config(config_path)
    storage = config.storage

    # Initialize clients
    s3_client = S3Client(
        endpoint=storage['endpoint'],
        access_key=storage['access_key'],
        secret_key=storage['secret_key'],
        bucket=storage['bucket']
    )

    llm_config = config.llm
    llm_client = LLMClient(
        endpoint=llm_config['endpoint'],
        model=llm_config['model']
    )

    # Run tests
    test_templates(s3_client)
    test_vault_context(s3_client)
    test_formula_parser()

    # Vault context for remaining tests
    with VaultContext("test_vault.db", s3_client) as vault_context:
        test_conversation_parser(llm_client, vault_context)
        test_relationship_graph(vault_context)

    logger.info("=" * 60)
    logger.info("All tests complete!")
    logger.info("=" * 60)


if __name__ == "__main__":
    main()
