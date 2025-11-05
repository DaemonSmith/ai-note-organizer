"""
CLI interface for AI Note Organizer
"""

import click
import logging
import json
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich import print as rprint
from dotenv import load_dotenv

from .organizer import AIOrganizer

# Load environment variables
load_dotenv()

console = Console()


@click.group()
@click.option('--config', default='/app/config/ai-config.yaml', help='Path to config file')
@click.option('--logs', default='/app/logs', help='Path to logs directory')
@click.pass_context
def cli(ctx, config, logs):
    """AI Note Organizer - LLM-powered Obsidian vault organization"""
    ctx.ensure_object(dict)
    ctx.obj['config'] = config
    ctx.obj['logs'] = logs


@cli.command()
@click.pass_context
def health(ctx):
    """Check system health"""
    console.print("[bold blue]Running health checks...[/bold blue]")

    organizer = AIOrganizer(ctx.obj['config'], ctx.obj['logs'])
    status = organizer.health_check()

    table = Table(title="Health Check Results")
    table.add_column("Component", style="cyan")
    table.add_column("Status", style="magenta")

    for component, healthy in status.items():
        status_text = "[green]✓ PASS[/green]" if healthy else "[red]✗ FAIL[/red]"
        table.add_row(component.upper(), status_text)

    console.print(table)

    if status['overall']:
        console.print("\n[green]All systems operational![/green]")
    else:
        console.print("\n[red]System errors detected. Check logs for details.[/red]")
        exit(1)


@cli.command()
@click.option('--dry-run/--execute', default=True, help='Preview actions without executing')
@click.option('--force', is_flag=True, help='Skip confirmation prompts')
@click.pass_context
def process(ctx, dry_run, force):
    """Process inbox files"""
    organizer = AIOrganizer(ctx.obj['config'], ctx.obj['logs'])

    if not dry_run and not force:
        if not click.confirm('This will modify files in your vault. Continue?'):
            console.print("[yellow]Aborted.[/yellow]")
            return

    mode = "[yellow]DRY RUN[/yellow]" if dry_run else "[green]EXECUTE[/green]"
    console.print(f"\n[bold]Processing inbox ({mode})...[/bold]\n")

    results = organizer.process_inbox(dry_run=dry_run)

    # Display results
    table = Table(title="Processing Results")
    table.add_column("Metric", style="cyan")
    table.add_column("Count", style="magenta")

    table.add_row("Total Files", str(results['total']))
    table.add_row("Processed", str(results['processed']))
    table.add_row("Moved", str(results['moved']))
    table.add_row("Manual Review", str(results['manual_review']))
    table.add_row("Failed", str(results['failed']))

    console.print(table)

    if dry_run:
        console.print("\n[yellow]This was a dry run. Use --execute to apply changes.[/yellow]")

    # Show sample actions
    if results['actions']:
        console.print("\n[bold]Sample Actions:[/bold]")
        for action in results['actions'][:5]:
            source = action['source_path']
            analysis = action['analysis']
            confidence = analysis.get('confidence', 0)

            console.print(f"\n📄 {source}")
            console.print(f"   → {analysis['destination']}{analysis['filename']}")
            console.print(f"   Confidence: {confidence:.0%}")
            console.print(f"   Tags: {', '.join(analysis.get('tags', [])[:5])}")


@cli.command()
@click.argument('action_id', required=False)
@click.option('--last', is_flag=True, help='Undo last action')
@click.option('--dry-run/--execute', default=True, help='Preview undo without executing')
@click.pass_context
def undo(ctx, action_id, last, dry_run):
    """Undo a specific action or last action"""
    organizer = AIOrganizer(ctx.obj['config'], ctx.obj['logs'])

    if dry_run:
        console.print("[yellow]DRY RUN: Showing what would be undone[/yellow]\n")

        if action_id:
            action = organizer.tracker.get_action(action_id)
        else:
            actions = organizer.tracker.get_actions(limit=1)
            action = actions[0] if actions else None

        if action:
            console.print(Panel(json.dumps(action, indent=2), title=f"Action {action['id']}"))
        else:
            console.print("[red]No action found[/red]")
        return

    if not click.confirm('Are you sure you want to undo this action?'):
        console.print("[yellow]Aborted.[/yellow]")
        return

    if organizer.undo(action_id):
        console.print("[green]✓ Action undone successfully[/green]")
    else:
        console.print("[red]✗ Failed to undo action[/red]")


@cli.command()
@click.option('--limit', default=10, help='Number of recent actions to show')
@click.pass_context
def history(ctx, limit):
    """Show recent action history"""
    organizer = AIOrganizer(ctx.obj['config'], ctx.obj['logs'])
    actions = organizer.get_recent_actions(limit=limit)

    if not actions:
        console.print("[yellow]No actions in history[/yellow]")
        return

    table = Table(title=f"Recent Actions (last {limit})")
    table.add_column("ID", style="cyan")
    table.add_column("Timestamp", style="magenta")
    table.add_column("Type", style="green")
    table.add_column("Details", style="white")

    for action in reversed(actions):  # Show most recent first
        action_id = action['id']
        timestamp = action['timestamp'][:19]  # Trim milliseconds
        action_type = action['type']

        # Format details based on action type
        details = action.get('details', {})
        if action_type == 'move':
            detail_str = f"{details.get('source_path', 'N/A')} → {details.get('dest_path', 'N/A')}"
        else:
            detail_str = str(details.get('file_path', details))[:50]

        table.add_row(action_id, timestamp, action_type, detail_str)

    console.print(table)


@cli.command()
@click.pass_context
def stats(ctx):
    """Show system statistics"""
    organizer = AIOrganizer(ctx.obj['config'], ctx.obj['logs'])
    stats = organizer.get_stats()

    table = Table(title="System Statistics")
    table.add_column("Metric", style="cyan")
    table.add_column("Value", style="magenta")

    table.add_row("Total Actions", str(stats['total_actions']))
    table.add_row("Files in Inbox", str(stats['files_in_inbox']))

    console.print(table)

    if stats['by_type']:
        console.print("\n[bold]Actions by Type:[/bold]")
        type_table = Table()
        type_table.add_column("Type", style="cyan")
        type_table.add_column("Count", style="magenta")

        for action_type, count in sorted(stats['by_type'].items()):
            type_table.add_row(action_type.title(), str(count))

        console.print(type_table)


@cli.command()
@click.pass_context
def duplicates(ctx):
    """Find potential duplicate notes"""
    console.print("[bold blue]Searching for duplicates...[/bold blue]\n")

    organizer = AIOrganizer(ctx.obj['config'], ctx.obj['logs'])
    duplicates = organizer.find_duplicates()

    if not duplicates:
        console.print("[green]No duplicates found![/green]")
        return

    table = Table(title=f"Potential Duplicates ({len(duplicates)} found)")
    table.add_column("File 1", style="cyan")
    table.add_column("File 2", style="magenta")
    table.add_column("Similarity", style="yellow")

    for file1, file2, similarity in duplicates:
        table.add_row(file1, file2, f"{similarity:.0%}")

    console.print(table)


@cli.command()
@click.option('--date', help='Date for summary (YYYY-MM-DD, default: today)')
@click.pass_context
def summary(ctx, date):
    """Generate daily summary"""
    from datetime import datetime

    organizer = AIOrganizer(ctx.obj['config'], ctx.obj['logs'])

    date_obj = None
    if date:
        try:
            date_obj = datetime.strptime(date, '%Y-%m-%d')
        except ValueError:
            console.print("[red]Invalid date format. Use YYYY-MM-DD[/red]")
            return

    summary_content = organizer.generate_summary(date_obj)
    console.print(Panel(summary_content, title="Daily Summary"))


def main():
    """Entry point for CLI"""
    cli(obj={})


if __name__ == '__main__':
    main()
