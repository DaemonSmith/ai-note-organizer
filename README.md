# AI Note Organizer for Obsidian

**Transform messy notes into an organized knowledge base automatically.**

AI Note Organizer uses a local LLM to intelligently process your raw notes, creating complete client/project structures, extracting financial information, and keeping everything organized—all while preserving your original files.

## ✨ What It Does

### Before
```
Inbox/
├── discord-chat-peter.txt (messy conversation log)
├── payment-info.txt (random payment mention)
└── project-notes.txt (unstructured ideas)
```

### After
```
Clients/
└── Peter-Minecraft/
    ├── Peter-Client-Overview.md (✨ auto-generated with info)
    ├── Peter-Project-MinecraftServer.md (✨ project summary)
    ├── Peter-Money.md (✨ complete payment history)
    ├── Peter-Credentials.md (✨ extracted credentials)
    └── Raw/
        ├── 2025-10-25-conversation-discord-chat-peter.txt
        ├── 2025-10-25-conversation-payment-info.txt
        └── 2025-10-25-conversation-project-notes.txt
```

All files are:
- 📝 Generated from templates
- 🔗 Properly linked together
- 🏷️ Tagged appropriately
- 📊 Filled with extracted information

## 🎯 Key Features

### 1. Intelligent Content Analysis
- **Detects** content type (conversation, project plan, email, meeting notes)
- **Extracts** client and project names automatically
- **Handles** large files (50KB+) with smart chunking (no context loss!)
- **Understands** context across multiple conversations

### 2. Fuzzy Client Matching
- **Matches** variations: "Pete" → "Peter Young" (95% confidence)
- **Avoids** duplicate client folders
- **Works** with typos and abbreviations

### 3. Complete Structure Creation
One raw chat log creates:
- ✅ Client folder with standard file structure
- ✅ Overview file with extracted information
- ✅ Project files with summaries
- ✅ Money tracking file
- ✅ Credentials file
- ✅ Raw folder for originals

### 4. Smart Updates (No Duplicates!)
- **Updates** existing files when new info arrives
- **Merges** content intelligently using LLM
- **Preserves** user manual edits
- **Decides** automatically: update vs. create new

### 5. Money Flow Tracking
- **Greps** all client files for payment mentions
- **Extracts**: "$1200", "paid $500", "invoice #123"
- **Builds** complete payment history
- **Calculates**: total received, invoiced, outstanding
- **Generates** Money.md with formulas

### 6. Entity Extraction
Automatically finds and extracts:
- 💰 **Money**: Amounts, dates, payment types
- 🔑 **Credentials**: Passwords, API keys, webhooks
- ⚙️ **Tech Stack**: Languages, frameworks, tools
- 📅 **Deadlines**: Natural language dates

## 🚀 Quick Start

### Prerequisites
- Docker & Docker Compose
- MinIO (S3-compatible storage)
- Local LLM server (llama.cpp with OpenAI-compatible API)

### Installation

1. **Clone the repository**
   ```bash
   git clone <your-repo>
   cd ai-note-organizer
   ```

2. **Configure environment**
   ```bash
   cp .env.example .env
   nano .env
   ```

   Set your credentials:
   ```bash
   S3_ENDPOINT=http://your-minio:9000
   S3_ACCESS_KEY=your_key
   S3_SECRET_KEY=your_secret
   S3_BUCKET=obsidian-vault
   LLM_ENDPOINT=http://localhost:8080/v1
   ```

3. **Start the container**
   ```bash
   docker compose up -d
   ```

4. **Verify health**
   ```bash
   docker exec obsidian-ai-organizer python -m src.cli_new health
   ```

   Expected output:
   ```
   ┏━━━━━━━━━━━━━━━┳━━━━━━━━┓
   ┃ Component     ┃ Status ┃
   ┡━━━━━━━━━━━━━━━╇━━━━━━━━┩
   │ S3            │ ✓ PASS │
   │ LLM           │ ✓ PASS │
   │ Vault Context │ ✓ PASS │
   │ OVERALL       │ ✓ PASS │
   └───────────────┴────────┘
   ```

## 📖 Usage

### Process Inbox Notes

**Preview mode (safe - doesn't modify anything):**
```bash
docker exec obsidian-ai-organizer python -m src.cli_new process-notes --dry-run
```

**Execute (processes and organizes):**
```bash
docker exec obsidian-ai-organizer python -m src.cli_new process-notes --execute
```

### Inspect a File

See detailed analysis before processing:
```bash
docker exec obsidian-ai-organizer python -m src.cli_new inspect-content Inbox/your-file.txt
```

Output shows:
- Content type detected
- Client matched (with confidence score)
- Project detected
- Entities found (money, credentials, tech, deadlines)
- LLM reasoning

### Analyze Money Flow

Get complete financial overview for a client:
```bash
docker exec obsidian-ai-organizer python -m src.cli_new analyze-money "Client Name"
```

Shows:
- Total received
- Total invoiced
- Outstanding amount
- Payment history table
- Hourly rate (if found)

### Rebuild Client Overview

Regenerate client overview from all their files:
```bash
docker exec obsidian-ai-organizer python -m src.cli_new rebuild-client "Client Name"
```

### Check Statistics

```bash
docker exec obsidian-ai-organizer python -m src.cli_new stats
```

## 🏗️ Architecture

```
┌─────────────┐
│  Obsidian   │ ← User edits notes
│  (Desktop)  │
└──────┬──────┘
       │ sync
       ▼
┌─────────────┐
│  MinIO S3   │ ← Storage (private Tailscale network)
└──────┬──────┘
       │ read/write
       ▼
┌─────────────┐
│ AI          │ ← Docker container (Python)
│ Organizer   │
└──────┬──────┘
       │
       ├────────► Local LLM (llama.cpp)
       │          Analysis & merging
       │
       └────────► SQLite Database
                  Client/project index
```

## 📁 Vault Structure

The system organizes your vault like this:

```
obsidian-vault/
├── Clients/                    # Client work
│   ├── Peter-Minecraft/
│   │   ├── Peter-Client-Overview.md
│   │   ├── Peter-Project-MinecraftServer.md
│   │   ├── Peter-Project-CoinSystem.md
│   │   ├── Peter-Money.md
│   │   ├── Peter-Credentials.md
│   │   └── Raw/                # Original files (never modified)
│   │       ├── 2025-10-25-conversation-discord.txt
│   │       └── 2025-10-26-project-plan.txt
│   └── Sarah-WebDev/
│       └── ...
│
├── Inbox/                      # Drop raw notes here
│   ├── new-chat-log.txt       # Will be processed
│   └── meeting-notes.txt      # Will be processed
│
├── Knowledge/                  # Technical references
├── Personal/                   # Personal projects
└── System/                     # AI infrastructure
    ├── Templates/              # Note templates
    └── Logs/                   # Processing logs
```

## 🛡️ Safety Features

- **Dry-run mode**: Preview everything before executing
- **Raw file preservation**: Originals never modified, always moved to Raw/
- **Fuzzy matching**: Avoids duplicate clients (90% similarity threshold)
- **Smart merging**: LLM preserves user edits when updating
- **Comprehensive logging**: Full audit trail of all actions
- **Undo capability**: All actions can be rolled back

## ⚙️ Configuration

### File: `.env`
```bash
# MinIO/S3 Configuration
S3_ENDPOINT=http://your-minio:9000
S3_ACCESS_KEY=your_access_key
S3_SECRET_KEY=your_secret_key
S3_BUCKET=obsidian-vault

# LLM Configuration
LLM_ENDPOINT=http://localhost:8080/v1
LLM_MODEL=qwen2.5-coder
```

### Timeout Adjustment

For slower LLMs (ARM CPUs, large models), increase timeout in `src/cli_new.py`:
```python
llm_client = LLMClient(
    endpoint=os.getenv('LLM_ENDPOINT'),
    model=os.getenv('LLM_MODEL'),
    timeout=300  # 5 minutes (increase if needed)
)
```

## 🔧 Troubleshooting

### LLM Takes Too Long / Timeout Errors

**Cause:** LLM processing time exceeds timeout

**Solution:** Increase timeout in `src/cli_new.py` (see Configuration above)

**Note:** ARM CPUs with large models (14B parameters) can take 1-2 minutes per file. This is normal.

### Database Column Missing

**Error:** `table clients has no column named folder_path`

**Solution:** Restart container. Automatic migration will fix it:
```bash
docker compose down && docker compose up -d
```

### S3 Connection Failed

**Solutions:**
1. Check MinIO running: `systemctl status minio`
2. Verify endpoint accessible: `curl http://your-minio:9000`
3. Check credentials in `.env`

### Template Not Found

**Solution:** Ensure templates directory exists and is copied during build:
```bash
docker compose build --no-cache
```

## 📊 Performance

**Processing Speed:**
- Small file (<10KB): ~2-5 seconds
- Large file (50KB): ~10-30 seconds (depending on LLM speed)
- Batch (10 files): ~1-3 minutes

**LLM Calls per File:**
- Content analysis: 1-2 calls
- Chunking (large files): +1 per chunk
- Content merging: 1 call per update
- **Total**: 3-5 calls average

**Resource Usage:**
- Memory: ~1-2GB RAM
- Database: ~10-50MB (1000 files)
- Logs: ~10MB/month

## 📝 Example Workflow

1. **Paste raw notes** into `Inbox/` via Obsidian or S3
   - Discord chat logs
   - Email threads
   - Meeting notes
   - Project plans

2. **Process inbox**
   ```bash
   docker exec obsidian-ai-organizer python -m src.cli_new process-notes --execute
   ```

3. **System automatically:**
   - Analyzes each file
   - Matches/creates clients
   - Extracts all entities
   - Generates structured files
   - Moves originals to Raw/

4. **Open Obsidian** and see:
   - Clean, organized client folders
   - Generated overviews
   - Money tracking
   - Everything linked

## 🤝 Contributing

Contributions welcome! Please:
1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Submit a pull request

## 📜 License

MIT License

## 🙏 Acknowledgments

- Built with [llama.cpp](https://github.com/ggerganov/llama.cpp) for local LLM inference
- Uses [MinIO](https://min.io/) for S3-compatible storage
- Designed for [Obsidian](https://obsidian.md/) vault management

---

**Version:** 2.0.0
**Status:** Production Ready
**Last Updated:** 2025-10-25
