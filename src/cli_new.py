"""
New CLI interface for AI Note Organizer (Refactored)

Uses IntelligentOrchestrator for smart note processing.
"""

import click
import logging
import json
import os
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.progress import Progress
from rich import print as rprint
from dotenv import load_dotenv

from .orchestrator import IntelligentOrchestrator
from .s3_client import S3Client
from .llm_client import LLMClient
from .vault_context import VaultContext
from .template_manager import TemplateManager
from .action_tracker import ActionTracker

# Load environment variables
load_dotenv()

console = Console()
logger = logging.getLogger(__name__)


def get_orchestrator(config_path: str = '/app/config/ai-config.yaml', logs_dir: str = '/app/logs'):
    """Initialize orchestrator with all dependencies."""

    # Initialize S3 client
    s3_client = S3Client(
        endpoint=os.getenv('S3_ENDPOINT'),
        access_key=os.getenv('S3_ACCESS_KEY'),
        secret_key=os.getenv('S3_SECRET_KEY'),
        bucket=os.getenv('S3_BUCKET')
    )

    # Initialize LLM client
    llm_client = LLMClient(
        endpoint=os.getenv('LLM_ENDPOINT', 'http://localhost:8080/v1'),
        model=os.getenv('LLM_MODEL', 'qwen2.5-coder'),
        temperature=0.3,
        max_tokens=4096,
        timeout=300  # 5 minutes timeout for slow LLMs
    )

    # Initialize vault context
    vault_context = VaultContext(
        db_path='/app/vault_context.db',
        s3_client=s3_client
    )

    # Initialize template manager
    template_manager = TemplateManager(
        s3_client=s3_client,
        local_template_dir='/app/templates'
    )

    # Initialize action tracker
    action_tracker = ActionTracker(
        logs_dir=logs_dir,
        action_log=f"{logs_dir}/actions.log",
        reasoning_log=f"{logs_dir}/reasoning.log",
        history_file=f"{logs_dir}/action-history.json",
        s3_client=s3_client,
        s3_sync=True
    )

    # Initialize orchestrator
    orchestrator = IntelligentOrchestrator(
        s3_client=s3_client,
        llm_client=llm_client,
        vault_context=vault_context,
        template_manager=template_manager,
        action_tracker=action_tracker
    )

    return orchestrator


@click.group()
@click.option('--config', default='/app/config/ai-config.yaml', help='Path to config file')
@click.option('--logs', default='/app/logs', help='Path to logs directory')
@click.pass_context
def cli(ctx, config, logs):
    """AI Note Organizer - Intelligent Knowledge Management System"""
    ctx.ensure_object(dict)
    ctx.obj['config'] = config
    ctx.obj['logs'] = logs


@cli.command()
@click.pass_context
def health(ctx):
    """Check system health"""
    console.print("[bold blue]Running health checks...[/bold blue]\n")

    try:
        orchestrator = get_orchestrator(ctx.obj['config'], ctx.obj['logs'])

        # Check S3
        s3_healthy = orchestrator.s3.check_health()

        # Check LLM
        llm_healthy = orchestrator.llm.check_health()

        # Check Vault Context
        vault_healthy = orchestrator.vault_context is not None

        # Display results
        table = Table(title="Health Check Results")
        table.add_column("Component", style="cyan")
        table.add_column("Status", style="magenta")

        table.add_row("S3", "[green]✓ PASS[/green]" if s3_healthy else "[red]✗ FAIL[/red]")
        table.add_row("LLM", "[green]✓ PASS[/green]" if llm_healthy else "[red]✗ FAIL[/red]")
        table.add_row("Vault Context", "[green]✓ PASS[/green]" if vault_healthy else "[red]✗ FAIL[/red]")

        overall = s3_healthy and llm_healthy and vault_healthy
        table.add_row("OVERALL", "[green]✓ PASS[/green]" if overall else "[red]✗ FAIL[/red]")

        console.print(table)

        if overall:
            console.print("\n[green]All systems operational![/green]")
        else:
            console.print("\n[red]System errors detected. Check logs for details.[/red]")
            exit(1)

    except Exception as e:
        console.print(f"[red]Health check failed: {e}[/red]")
        exit(1)


@cli.command(name='process-notes')
@click.option('--dry-run/--execute', default=True, help='Preview actions without executing')
@click.option('--force', is_flag=True, help='Skip confirmation prompts')
@click.pass_context
def process_notes(ctx, dry_run, force):
    """Process inbox notes with intelligent analysis"""

    if not dry_run and not force:
        if not click.confirm('This will process inbox files and modify your vault. Continue?'):
            console.print("[yellow]Aborted.[/yellow]")
            return

    mode = "[yellow]DRY RUN[/yellow]" if dry_run else "[green]EXECUTE[/green]"
    console.print(f"\n[bold]Processing inbox ({mode})...[/bold]\n")

    try:
        orchestrator = get_orchestrator(ctx.obj['config'], ctx.obj['logs'])

        # Process inbox
        results = orchestrator.process_inbox(dry_run=dry_run)

        # Display summary
        table = Table(title="Processing Results")
        table.add_column("Metric", style="cyan")
        table.add_column("Count", style="magenta")

        table.add_row("Total Files", str(results['total']))
        table.add_row("Processed", str(results['processed']))
        table.add_row("Failed", str(results['failed']))

        console.print(table)

        # Show sample results
        if results['results']:
            console.print("\n[bold]Sample Results:[/bold]\n")

            for result in results['results'][:5]:
                if result.get('success'):
                    file_path = result['file_path']
                    client = result.get('client', 'Unknown')
                    project = result.get('project', 'N/A')
                    content_type = result.get('content_type', 'unknown')

                    console.print(f"📄 {file_path}")
                    console.print(f"   Client: {client}")
                    console.print(f"   Project: {project}")
                    console.print(f"   Type: {content_type}")

                    if not dry_run:
                        console.print(f"   ✓ Moved to: {result.get('raw_destination', 'N/A')}")

                    console.print()

        if dry_run:
            console.print("\n[yellow]This was a dry run. Use --execute to apply changes.[/yellow]")

    except Exception as e:
        console.print(f"[red]Processing failed: {e}[/red]")
        logger.error(f"Processing failed: {e}", exc_info=True)
        exit(1)


@cli.command(name='inspect-content')
@click.argument('file_path')
@click.pass_context
def inspect_content(ctx, file_path):
    """Inspect content analysis for a file (debug tool)"""

    console.print(f"[bold blue]Inspecting: {file_path}[/bold blue]\n")

    try:
        orchestrator = get_orchestrator(ctx.obj['config'], ctx.obj['logs'])

        # Read file
        content = orchestrator.s3.read_file(file_path)

        console.print(f"File size: {len(content)} chars\n")

        # Analyze
        from pathlib import Path
        filename = Path(file_path).name

        analysis = orchestrator.intelligence.analyze_content(content, filename)

        # Display analysis
        console.print("[bold]Content Analysis:[/bold]\n")

        console.print(f"Type: {analysis.content_type}")
        console.print(f"Chunks Processed: {analysis.chunks_processed}")
        console.print(f"Confidence: {analysis.confidence:.0%}\n")

        if analysis.client:
            console.print(f"[bold]Client:[/bold]")
            console.print(f"  Detected: {analysis.client.detected_name}")
            console.print(f"  Matched: {analysis.client.matched_name or 'N/A'}")
            console.print(f"  Is New: {analysis.client.is_new}\n")

        if analysis.project:
            console.print(f"[bold]Project:[/bold]")
            console.print(f"  Detected: {analysis.project.detected_name}")
            console.print(f"  Is New: {analysis.project.is_new}\n")

        console.print(f"[bold]Entities Found:[/bold]")
        console.print(f"  Money: {len(analysis.entities.money)}")
        console.print(f"  Credentials: {len(analysis.entities.credentials)}")
        console.print(f"  Technical: {len(analysis.entities.technical)}")
        console.print(f"  Deadlines: {len(analysis.entities.deadlines)}\n")

        console.print(f"[bold]Reasoning:[/bold]")
        console.print(analysis.reasoning)

    except Exception as e:
        console.print(f"[red]Inspection failed: {e}[/red]")
        logger.error(f"Inspection failed: {e}", exc_info=True)
        exit(1)


@cli.command(name='analyze-money')
@click.argument('client_name')
@click.pass_context
def analyze_money(ctx, client_name):
    """Analyze complete money flow for a client"""

    console.print(f"[bold blue]Analyzing money flow for: {client_name}[/bold blue]\n")

    try:
        orchestrator = get_orchestrator(ctx.obj['config'], ctx.obj['logs'])

        # Analyze money flow
        money_flow = orchestrator.analyze_client_money(client_name)

        # Display results
        console.print("[bold]Money Flow Summary:[/bold]\n")

        console.print(f"Total Received: ${money_flow.total_received:,.2f}")
        console.print(f"Total Invoiced: ${money_flow.total_invoiced:,.2f}")
        console.print(f"Outstanding: ${money_flow.outstanding:,.2f}")

        if money_flow.hourly_rate:
            console.print(f"Hourly Rate: ${money_flow.hourly_rate:.2f}/hr\n")

        # Payment history
        if money_flow.payment_history:
            console.print(f"\n[bold]Payment History ({len(money_flow.payment_history)} payments):[/bold]\n")

            table = Table()
            table.add_column("Date", style="cyan")
            table.add_column("Amount", style="green")
            table.add_column("Description", style="white")

            for payment in money_flow.payment_history[:10]:  # Show first 10
                date = payment.date or 'N/A'
                amount = f"${payment.amount:,.2f}"
                description = payment.description[:50]

                table.add_row(date, amount, description)

            console.print(table)

            if len(money_flow.payment_history) > 10:
                console.print(f"\n... and {len(money_flow.payment_history) - 10} more payments")

        # Invoices
        if money_flow.invoices:
            console.print(f"\n[bold]Invoices ({len(money_flow.invoices)}):[/bold]\n")

            for invoice in money_flow.invoices[:5]:
                date = invoice.date or 'N/A'
                console.print(f"  - {date}: ${invoice.amount:,.2f} - {invoice.description[:50]}")

    except Exception as e:
        console.print(f"[red]Money analysis failed: {e}[/red]")
        logger.error(f"Money analysis failed: {e}", exc_info=True)
        exit(1)


@cli.command(name='rebuild-client')
@click.argument('client_name')
@click.pass_context
def rebuild_client(ctx, client_name):
    """Rebuild client overview from scratch"""

    console.print(f"[bold blue]Rebuilding client overview for: {client_name}[/bold blue]\n")

    try:
        orchestrator = get_orchestrator(ctx.obj['config'], ctx.obj['logs'])

        # Rebuild
        result = orchestrator.rebuild_client_overview(client_name)

        if result['success']:
            console.print(f"[green]✓ Client overview rebuilt successfully[/green]\n")
            console.print(f"Files scanned: {result['files_scanned']}")

            # Show summary
            info = result['aggregated_info']
            console.print(f"\nProjects: {len(info['projects'])}")
            console.print(f"Technical docs: {len(info['technical'])}")
            console.print(f"Conversations: {len(info['conversations'])}")

        else:
            console.print(f"[red]✗ Failed: {result['error']}[/red]")

    except Exception as e:
        console.print(f"[red]Rebuild failed: {e}[/red]")
        logger.error(f"Rebuild failed: {e}", exc_info=True)
        exit(1)


@cli.command()
@click.pass_context
def stats(ctx):
    """Show vault statistics"""

    console.print("[bold blue]Vault Statistics[/bold blue]\n")

    try:
        orchestrator = get_orchestrator(ctx.obj['config'], ctx.obj['logs'])

        # Get stats from vault context
        stats = orchestrator.vault_context.get_stats()

        # Display
        table = Table(title="Vault Statistics")
        table.add_column("Metric", style="cyan")
        table.add_column("Value", style="magenta")

        table.add_row("Total Files", str(stats.get('total_files', 0)))
        table.add_row("Total Clients", str(stats.get('total_clients', 0)))
        table.add_row("Total Projects", str(stats.get('total_projects', 0)))
        table.add_row("Total Tags", str(stats.get('total_tags', 0)))

        console.print(table)

    except Exception as e:
        console.print(f"[red]Stats failed: {e}[/red]")
        logger.error(f"Stats failed: {e}", exc_info=True)
        exit(1)


def main():
    """Entry point for CLI"""
    cli(obj={})


if __name__ == '__main__':
    main()
