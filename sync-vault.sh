#!/bin/bash
#
# AI Note Organizer - Automated Sync Script
# Starts LLM server, processes vault, then stops to save resources
#

set -e

# Directories
LLM_DIR="/home/ubuntu/ai/oracle-arm-llm"
ORGANIZER_DIR="/home/ubuntu/obsidian-sync/ai-note-organizer"
LOG_DIR="$ORGANIZER_DIR/logs"
SYNC_LOG="$LOG_DIR/sync-$(date +%Y-%m-%d).log"

# Containers
LLM_CONTAINER="ampere-llama-server"
ORGANIZER_CONTAINER="obsidian-ai-organizer"

# Logging function
log() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] $1" | tee -a "$SYNC_LOG"
}

# Error handler
error_exit() {
    log "ERROR: $1"
    log "Stopping containers..."
    cd "$LLM_DIR" && docker compose down || true
    cd "$ORGANIZER_DIR" && docker compose down || true
    exit 1
}

trap 'error_exit "Script interrupted"' INT TERM

log "=========================================="
log "Starting AI Note Organizer Sync"
log "=========================================="

# 1. Start LLM server
log "Starting LLM server..."
cd "$LLM_DIR"
docker compose up -d || error_exit "Failed to start LLM server"

# Wait for LLM to be ready
log "Waiting for LLM server to initialize..."
MAX_WAIT=120
WAITED=0
while [ $WAITED -lt $MAX_WAIT ]; do
    if docker exec $LLM_CONTAINER curl -sf http://localhost:8080/v1/models > /dev/null 2>&1; then
        log "LLM server ready!"
        break
    fi
    sleep 2
    WAITED=$((WAITED + 2))
done

if [ $WAITED -ge $MAX_WAIT ]; then
    error_exit "LLM server failed to start within ${MAX_WAIT}s"
fi

# 2. Start organizer container
log "Starting AI organizer..."
cd "$ORGANIZER_DIR"
docker compose up -d || error_exit "Failed to start organizer"

# Wait for organizer to be ready
sleep 5

# 3. Run health check
log "Running health check..."
if ! docker exec $ORGANIZER_CONTAINER python -m src.cli health > /dev/null 2>&1; then
    error_exit "Health check failed"
fi
log "Health check passed"

# 4. Process vault
log "Processing vault..."
START_TIME=$(date +%s)

docker exec $ORGANIZER_CONTAINER python -m src.cli process --execute --force 2>&1 | tee -a "$SYNC_LOG"
PROCESS_EXIT=${PIPESTATUS[0]}

END_TIME=$(date +%s)
DURATION=$((END_TIME - START_TIME))
DURATION_MIN=$((DURATION / 60))
DURATION_SEC=$((DURATION % 60))

if [ $PROCESS_EXIT -ne 0 ]; then
    error_exit "Processing failed with exit code $PROCESS_EXIT"
fi

log "Processing complete in ${DURATION_MIN}m ${DURATION_SEC}s"

# 5. Stop containers
log "Stopping containers..."
cd "$ORGANIZER_DIR" && docker compose down
cd "$LLM_DIR" && docker compose down

log "=========================================="
log "Sync complete!"
log "=========================================="

exit 0
