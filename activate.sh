#!/bin/bash
# Activation helper for AI Note Organizer venv

cd /home/ubuntu/obsidian-sync/ai-note-organizer
source venv/bin/activate

echo "Virtual environment activated!"
echo ""
echo "Available commands:"
echo "  python setup.py               - Run setup script"
echo "  python test_features.py       - Run feature tests"
echo "  python -m src.cli health      - Health check"
echo "  python -m src.cli process     - Process inbox"
echo ""
