"""
VaultContext - SQLite-based vault indexing and context cache

Provides fast lookups for:
- Client information and metadata
- Project relationships
- File locations and types
- Tag relationships
- Link graphs
- Incremental vault scanning (only changed files)
"""

import sqlite3
import logging
import hashlib
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Any
from datetime import datetime
import json
import frontmatter

logger = logging.getLogger(__name__)


class VaultContext:
    """SQLite-based vault context cache for fast lookups and intelligent matching"""

    def __init__(self, db_path: str = "vault_context.db", s3_client=None):
        """
        Initialize vault context manager.

        Args:
            db_path: Path to SQLite database file
            s3_client: S3Client instance for reading vault files
        """
        self.db_path = Path(db_path)
        self.s3 = s3_client
        self.conn = None
        self._init_database()
        logger.info(f"Initialized VaultContext: {db_path}")

    def _init_database(self):
        """Initialize SQLite database with schema"""
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.row_factory = sqlite3.Row  # Enable column access by name

        cursor = self.conn.cursor()

        # Run migrations first (for existing databases)
        self._run_migrations(cursor)

        # Files table - tracks all vault files
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS files (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            path TEXT UNIQUE NOT NULL,
            filename TEXT NOT NULL,
            type TEXT,                -- client-overview, project, technical, conversation, etc.
            domain TEXT,              -- minecraft, web-dev, devops, etc.
            status TEXT,              -- active, waiting, completed, archived
            priority TEXT,            -- high, medium, low
            client TEXT,              -- client name
            project TEXT,             -- project name
            created_date TEXT,
            updated_date TEXT,
            content_hash TEXT,        -- MD5 hash for change detection
            last_scanned TEXT,        -- ISO timestamp
            metadata_json TEXT,       -- Full YAML frontmatter as JSON
            UNIQUE(path)
        )
        """)

        # Create indexes for fast lookups
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_files_client ON files(client)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_files_type ON files(type)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_files_project ON files(project)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_files_hash ON files(content_hash)")

        # Tags table - many-to-many relationship
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS tags (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tag TEXT UNIQUE NOT NULL
        )
        """)

        cursor.execute("""
        CREATE TABLE IF NOT EXISTS file_tags (
            file_id INTEGER,
            tag_id INTEGER,
            FOREIGN KEY (file_id) REFERENCES files(id) ON DELETE CASCADE,
            FOREIGN KEY (tag_id) REFERENCES tags(id) ON DELETE CASCADE,
            PRIMARY KEY (file_id, tag_id)
        )
        """)

        # Links table - tracks relationships between files
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS links (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_file_id INTEGER NOT NULL,
            target_path TEXT NOT NULL,      -- May not exist in vault yet
            link_type TEXT,                 -- internal, backlink, etc.
            FOREIGN KEY (source_file_id) REFERENCES files(id) ON DELETE CASCADE
        )
        """)

        cursor.execute("CREATE INDEX IF NOT EXISTS idx_links_source ON links(source_file_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_links_target ON links(target_path)")

        # Clients table - aggregated client information
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS clients (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            normalized_name TEXT NOT NULL,  -- lowercase, for fuzzy matching
            folder_path TEXT,               -- Path to client folder (e.g., Clients/Peter-Minecraft/)
            platform TEXT,                  -- upwork, direct, etc.
            contact_info TEXT,
            status TEXT,                    -- active, inactive, archived
            domain TEXT,                    -- primary domain/expertise
            total_projects INTEGER DEFAULT 0,
            last_conversation_date TEXT,
            last_updated TEXT,              -- ISO timestamp
            metadata_json TEXT              -- Additional metadata
        )
        """)

        cursor.execute("CREATE INDEX IF NOT EXISTS idx_clients_normalized ON clients(normalized_name)")

        # Projects table - aggregated project information
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS projects (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            normalized_name TEXT NOT NULL,
            client_id INTEGER,
            domain TEXT,
            status TEXT,
            priority TEXT,
            start_date TEXT,
            deadline TEXT,
            tech_stack TEXT,                -- Comma-separated or JSON
            metadata_json TEXT,
            FOREIGN KEY (client_id) REFERENCES clients(id) ON DELETE SET NULL
        )
        """)

        cursor.execute("CREATE INDEX IF NOT EXISTS idx_projects_client ON projects(client_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_projects_normalized ON projects(normalized_name)")

        # Vault metadata - tracks last scan times, statistics
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS vault_metadata (
            key TEXT PRIMARY KEY,
            value TEXT,
            updated_at TEXT
        )
        """)

        self.conn.commit()
        logger.info("Database schema initialized")

    def _run_migrations(self, cursor):
        """Run database migrations for schema updates"""
        try:
            # Migration 1: Add folder_path and last_updated to clients table
            # Check if column exists
            cursor.execute("PRAGMA table_info(clients)")
            columns = [col[1] for col in cursor.fetchall()]

            if 'folder_path' not in columns:
                logger.info("Running migration: Adding folder_path to clients table")
                cursor.execute("ALTER TABLE clients ADD COLUMN folder_path TEXT")

            if 'last_updated' not in columns:
                logger.info("Running migration: Adding last_updated to clients table")
                cursor.execute("ALTER TABLE clients ADD COLUMN last_updated TEXT")

            self.conn.commit()
            logger.info("Migrations completed successfully")

        except Exception as e:
            logger.error(f"Migration failed: {e}")
            # Don't fail on migration errors for now
            pass

    def calculate_hash(self, content: str) -> str:
        """Calculate MD5 hash of content for change detection"""
        return hashlib.md5(content.encode('utf-8')).hexdigest()

    def needs_update(self, file_path: str, current_hash: str) -> bool:
        """
        Check if a file needs to be re-indexed.

        Args:
            file_path: Path to file in vault
            current_hash: Current content hash

        Returns:
            True if file needs update (new or changed)
        """
        cursor = self.conn.cursor()
        cursor.execute("SELECT content_hash FROM files WHERE path = ?", (file_path,))
        row = cursor.fetchone()

        if not row:
            return True  # New file

        return row['content_hash'] != current_hash  # Changed file

    def index_file(self, file_path: str, content: str, metadata: Dict[str, Any]):
        """
        Index a single file in the database.

        Args:
            file_path: Path to file in vault
            content: File content
            metadata: Parsed metadata (frontmatter + LLM analysis)
        """
        content_hash = self.calculate_hash(content)

        # Skip if not changed
        if not self.needs_update(file_path, content_hash):
            logger.debug(f"Skipping unchanged file: {file_path}")
            return

        cursor = self.conn.cursor()
        now = datetime.now().isoformat()

        # Extract key fields
        filename = Path(file_path).name
        file_type = metadata.get('type')
        domain = metadata.get('domain')
        status = metadata.get('status')
        priority = metadata.get('priority')
        client = metadata.get('client')
        project = metadata.get('project')
        created = metadata.get('created', now)
        updated = metadata.get('updated', now)
        tags = metadata.get('tags', [])
        links = metadata.get('links', [])

        # Upsert file record
        cursor.execute("""
        INSERT INTO files (path, filename, type, domain, status, priority, client, project,
                          created_date, updated_date, content_hash, last_scanned, metadata_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(path) DO UPDATE SET
            filename = excluded.filename,
            type = excluded.type,
            domain = excluded.domain,
            status = excluded.status,
            priority = excluded.priority,
            client = excluded.client,
            project = excluded.project,
            created_date = excluded.created_date,
            updated_date = excluded.updated_date,
            content_hash = excluded.content_hash,
            last_scanned = excluded.last_scanned,
            metadata_json = excluded.metadata_json
        """, (file_path, filename, file_type, domain, status, priority, client, project,
              created, updated, content_hash, now, json.dumps(metadata)))

        file_id = cursor.lastrowid
        if file_id == 0:  # Update case
            cursor.execute("SELECT id FROM files WHERE path = ?", (file_path,))
            file_id = cursor.fetchone()[0]

        # Index tags
        self._index_tags(file_id, tags)

        # Index links
        self._index_links(file_id, links)

        # Update client/project aggregates
        if client:
            self._update_client(client, metadata)
        if project and client:
            self._update_project(project, client, metadata)

        self.conn.commit()
        logger.info(f"Indexed file: {file_path}")

    def _index_tags(self, file_id: int, tags: List[str]):
        """Index tags for a file"""
        cursor = self.conn.cursor()

        # Remove old tags
        cursor.execute("DELETE FROM file_tags WHERE file_id = ?", (file_id,))

        # Add new tags
        for tag in tags:
            if isinstance(tag, list):  # Handle nested lists
                tag = ','.join(tag)
            tag = str(tag).strip()

            # Insert tag if not exists
            cursor.execute("INSERT OR IGNORE INTO tags (tag) VALUES (?)", (tag,))
            cursor.execute("SELECT id FROM tags WHERE tag = ?", (tag,))
            tag_id = cursor.fetchone()[0]

            # Link tag to file
            cursor.execute("INSERT OR IGNORE INTO file_tags (file_id, tag_id) VALUES (?, ?)",
                          (file_id, tag_id))

    def _index_links(self, file_id: int, links: List[str]):
        """Index links from a file"""
        cursor = self.conn.cursor()

        # Remove old links
        cursor.execute("DELETE FROM links WHERE source_file_id = ?", (file_id,))

        # Add new links
        for link in links:
            # Extract link target from [[target]] format
            if link.startswith('[[') and link.endswith(']]'):
                target = link[2:-2]
            else:
                target = link

            cursor.execute("""
            INSERT INTO links (source_file_id, target_path, link_type)
            VALUES (?, ?, 'internal')
            """, (file_id, target))

    def _update_client(self, client_name: str, metadata: Dict):
        """Update client aggregate information"""
        cursor = self.conn.cursor()
        normalized = client_name.lower().strip()

        cursor.execute("""
        INSERT INTO clients (name, normalized_name, platform, status, domain, metadata_json)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(name) DO UPDATE SET
            platform = COALESCE(excluded.platform, platform),
            status = COALESCE(excluded.status, status),
            domain = COALESCE(excluded.domain, domain),
            metadata_json = excluded.metadata_json
        """, (
            client_name,
            normalized,
            metadata.get('platform'),
            metadata.get('status', 'active'),
            metadata.get('domain'),
            json.dumps(metadata)
        ))

    def _update_project(self, project_name: str, client_name: str, metadata: Dict):
        """Update project aggregate information"""
        cursor = self.conn.cursor()
        normalized = project_name.lower().strip()

        # Get client ID
        cursor.execute("SELECT id FROM clients WHERE name = ?", (client_name,))
        row = cursor.fetchone()
        client_id = row[0] if row else None

        cursor.execute("""
        INSERT INTO projects (name, normalized_name, client_id, domain, status, priority,
                            start_date, deadline, tech_stack, metadata_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(name) DO UPDATE SET
            client_id = COALESCE(excluded.client_id, client_id),
            domain = COALESCE(excluded.domain, domain),
            status = COALESCE(excluded.status, status),
            priority = COALESCE(excluded.priority, priority),
            start_date = COALESCE(excluded.start_date, start_date),
            deadline = COALESCE(excluded.deadline, deadline),
            tech_stack = COALESCE(excluded.tech_stack, tech_stack),
            metadata_json = excluded.metadata_json
        """, (
            project_name,
            normalized,
            client_id,
            metadata.get('domain'),
            metadata.get('status'),
            metadata.get('priority'),
            metadata.get('start_date'),
            metadata.get('deadline'),
            metadata.get('tech_stack'),
            json.dumps(metadata)
        ))

    def scan_vault(self, incremental: bool = True) -> Dict[str, int]:
        """
        Scan entire vault and index all files.

        Args:
            incremental: If True, only scan changed files

        Returns:
            Statistics dictionary
        """
        if not self.s3:
            logger.warning("No S3 client available for vault scanning")
            return {}

        stats = {
            'scanned': 0,
            'indexed': 0,
            'skipped': 0,
            'errors': 0
        }

        try:
            # Get all markdown files from vault
            all_files = self.s3.list_files()
            md_files = [f for f in all_files if f.endswith('.md')]

            for file_path in md_files:
                stats['scanned'] += 1

                try:
                    # Read file
                    content = self.s3.read_file(file_path)
                    content_hash = self.calculate_hash(content)

                    # Skip if incremental and unchanged
                    if incremental and not self.needs_update(file_path, content_hash):
                        stats['skipped'] += 1
                        continue

                    # Parse frontmatter
                    try:
                        post = frontmatter.loads(content)
                        metadata = dict(post.metadata)
                    except Exception:
                        metadata = {}

                    # Index file
                    self.index_file(file_path, content, metadata)
                    stats['indexed'] += 1

                except Exception as e:
                    logger.error(f"Error indexing {file_path}: {e}")
                    stats['errors'] += 1

            # Update last scan time
            self._set_metadata('last_full_scan', datetime.now().isoformat())

            logger.info(f"Vault scan complete: {stats}")
            return stats

        except Exception as e:
            logger.error(f"Error during vault scan: {e}")
            return stats

    def find_client(self, query: str, threshold: float = 0.9) -> Optional[Dict]:
        """
        Find client by fuzzy name matching.

        Args:
            query: Client name or partial name
            threshold: Similarity threshold (0.9 = 90%)

        Returns:
            Client dictionary or None
        """
        from difflib import SequenceMatcher

        cursor = self.conn.cursor()
        cursor.execute("SELECT * FROM clients")

        query_lower = query.lower().strip()
        best_match = None
        best_ratio = 0.0

        for row in cursor.fetchall():
            ratio = SequenceMatcher(None, query_lower, row['normalized_name']).ratio()
            if ratio > best_ratio and ratio >= threshold:
                best_ratio = ratio
                best_match = dict(row)

        return best_match

    def get_client_files(self, client_name: str) -> List[Dict]:
        """Get all files for a specific client"""
        cursor = self.conn.cursor()
        cursor.execute("SELECT * FROM files WHERE client = ? ORDER BY type, updated_date DESC",
                      (client_name,))
        return [dict(row) for row in cursor.fetchall()]

    def get_project_files(self, project_name: str) -> List[Dict]:
        """Get all files for a specific project"""
        cursor = self.conn.cursor()
        cursor.execute("SELECT * FROM files WHERE project = ? ORDER BY type, updated_date DESC",
                      (project_name,))
        return [dict(row) for row in cursor.fetchall()]

    def get_files_by_tag(self, tag: str) -> List[Dict]:
        """Get all files with a specific tag"""
        cursor = self.conn.cursor()
        cursor.execute("""
        SELECT f.* FROM files f
        JOIN file_tags ft ON f.id = ft.file_id
        JOIN tags t ON ft.tag_id = t.id
        WHERE t.tag = ?
        """, (tag,))
        return [dict(row) for row in cursor.fetchall()]

    def get_linked_files(self, file_path: str) -> List[Dict]:
        """Get all files linked from a specific file"""
        cursor = self.conn.cursor()

        # Get file ID
        cursor.execute("SELECT id FROM files WHERE path = ?", (file_path,))
        row = cursor.fetchone()
        if not row:
            return []

        file_id = row[0]

        # Get links
        cursor.execute("""
        SELECT l.target_path, f.* FROM links l
        LEFT JOIN files f ON l.target_path = f.path OR l.target_path = f.filename
        WHERE l.source_file_id = ?
        """, (file_id,))

        return [dict(row) for row in cursor.fetchall()]

    def get_backlinks(self, file_path: str) -> List[Dict]:
        """Get all files that link to a specific file"""
        cursor = self.conn.cursor()
        filename = Path(file_path).name

        cursor.execute("""
        SELECT f.* FROM files f
        JOIN links l ON f.id = l.source_file_id
        WHERE l.target_path = ? OR l.target_path = ?
        """, (file_path, filename))

        return [dict(row) for row in cursor.fetchall()]

    def _set_metadata(self, key: str, value: str):
        """Set vault metadata key-value pair"""
        cursor = self.conn.cursor()
        now = datetime.now().isoformat()
        cursor.execute("""
        INSERT INTO vault_metadata (key, value, updated_at)
        VALUES (?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """, (key, value, now))
        self.conn.commit()

    def get_stats(self) -> Dict[str, Any]:
        """Get vault statistics"""
        cursor = self.conn.cursor()

        stats = {}

        # Total files
        cursor.execute("SELECT COUNT(*) as count FROM files")
        stats['total_files'] = cursor.fetchone()[0]

        # Files by type
        cursor.execute("SELECT type, COUNT(*) as count FROM files GROUP BY type")
        stats['by_type'] = {row['type']: row['count'] for row in cursor.fetchall()}

        # Total clients
        cursor.execute("SELECT COUNT(*) as count FROM clients")
        stats['total_clients'] = cursor.fetchone()[0]

        # Total projects
        cursor.execute("SELECT COUNT(*) as count FROM projects")
        stats['total_projects'] = cursor.fetchone()[0]

        # Total tags
        cursor.execute("SELECT COUNT(*) as count FROM tags")
        stats['total_tags'] = cursor.fetchone()[0]

        # Last scan
        cursor.execute("SELECT value FROM vault_metadata WHERE key = 'last_full_scan'")
        row = cursor.fetchone()
        stats['last_scan'] = row[0] if row else None

        return stats

    def get_client(self, client_name: str) -> Optional[Dict]:
        """
        Get client by exact name.

        Args:
            client_name: Exact client name

        Returns:
            Client dictionary or None
        """
        cursor = self.conn.cursor()
        cursor.execute("SELECT * FROM clients WHERE name = ?", (client_name,))
        row = cursor.fetchone()

        if row:
            return dict(row)
        return None

    def add_client(self, name: str, folder_path: str, metadata: Dict = None):
        """
        Add new client to vault context.

        Args:
            name: Client name
            folder_path: Client folder path
            metadata: Additional metadata
        """
        cursor = self.conn.cursor()

        normalized_name = name.lower().strip()
        metadata_json = json.dumps(metadata or {})

        cursor.execute("""
        INSERT OR REPLACE INTO clients (name, normalized_name, folder_path, metadata_json, last_updated)
        VALUES (?, ?, ?, ?, ?)
        """, (name, normalized_name, folder_path, metadata_json, datetime.now().isoformat()))

        self.conn.commit()
        logger.info(f"Added client to vault: {name}")

    def get_all_clients(self) -> List[Dict]:
        """
        Get all clients from vault.

        Returns:
            List of client dictionaries
        """
        cursor = self.conn.cursor()
        cursor.execute("SELECT * FROM clients ORDER BY name")
        return [dict(row) for row in cursor.fetchall()]

    def close(self):
        """Close database connection"""
        if self.conn:
            self.conn.close()
            logger.info("VaultContext closed")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
