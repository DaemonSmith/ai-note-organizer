"""
RelationshipGraph - Build and query intelligent file relationship graphs

Analyzes vault relationships:
- Client → Project relationships
- Project → Technical files
- Conversation → Action items
- Cross-references and backlinks
- Smart link suggestions
"""

import logging
from typing import Dict, List, Optional, Set, Tuple
from collections import defaultdict
import json

logger = logging.getLogger(__name__)


class RelationshipGraph:
    """Build and query relationship graphs for intelligent linking"""

    def __init__(self, vault_context):
        """
        Initialize relationship graph.

        Args:
            vault_context: VaultContext instance for querying vault data
        """
        self.context = vault_context
        self.graph = defaultdict(set)  # adjacency list
        self.reverse_graph = defaultdict(set)  # backlinks
        self.node_metadata = {}  # store metadata for each node
        logger.info("Initialized RelationshipGraph")

    def build_graph(self):
        """Build complete relationship graph from vault context"""
        logger.info("Building relationship graph...")

        # Get all files from vault context
        cursor = self.context.conn.cursor()
        cursor.execute("SELECT * FROM files")
        files = [dict(row) for row in cursor.fetchall()]

        # Build nodes
        for file_data in files:
            self._add_node(file_data['path'], file_data)

        # Build edges from links
        cursor.execute("SELECT * FROM links")
        links = cursor.fetchall()

        for link in links:
            source_id = link['source_file_id']
            target_path = link['target_path']

            # Get source path
            cursor.execute("SELECT path FROM files WHERE id = ?", (source_id,))
            source_row = cursor.fetchone()
            if source_row:
                source_path = source_row['path']
                self._add_edge(source_path, target_path, 'link')

        # Build implicit relationships
        self._build_client_project_relationships()
        self._build_type_relationships()

        logger.info(f"Graph built: {len(self.node_metadata)} nodes, {sum(len(edges) for edges in self.graph.values())} edges")

    def _add_node(self, node_id: str, metadata: Dict):
        """Add a node to the graph"""
        self.node_metadata[node_id] = metadata

    def _add_edge(self, source: str, target: str, edge_type: str = 'link'):
        """Add an edge to the graph"""
        self.graph[source].add((target, edge_type))
        self.reverse_graph[target].add((source, edge_type))

    def _build_client_project_relationships(self):
        """Build implicit client → project relationships"""
        cursor = self.context.conn.cursor()

        # Get all client-overview files
        cursor.execute("SELECT path, client FROM files WHERE type = 'client-overview'")
        client_files = cursor.fetchall()

        for client_file in client_files:
            client_path = client_file['path']
            client_name = client_file['client']

            # Find all projects for this client
            cursor.execute("SELECT path FROM files WHERE client = ? AND type = 'project'",
                          (client_name,))
            project_files = cursor.fetchall()

            for project_file in project_files:
                project_path = project_file['path']
                # Add bidirectional relationship
                self._add_edge(client_path, project_path, 'has_project')
                self._add_edge(project_path, client_path, 'belongs_to_client')

    def _build_type_relationships(self):
        """Build relationships between files of related types"""
        cursor = self.context.conn.cursor()

        # Group files by client
        cursor.execute("SELECT client, path, type FROM files WHERE client IS NOT NULL")
        files = cursor.fetchall()

        client_files = defaultdict(lambda: defaultdict(list))
        for file_data in files:
            client = file_data['client']
            file_type = file_data['type']
            path = file_data['path']
            client_files[client][file_type].append(path)

        # Create type-based relationships for each client
        for client, types in client_files.items():
            # Project → Technical files
            for project_path in types.get('project', []):
                for tech_path in types.get('technical', []):
                    self._add_edge(project_path, tech_path, 'has_technical')

            # Project → Conversations
            for project_path in types.get('project', []):
                for conv_path in types.get('conversation', []):
                    self._add_edge(project_path, conv_path, 'has_conversation')

            # Client-overview → Money files
            for client_path in types.get('client-overview', []):
                for money_path in types.get('money', []):
                    self._add_edge(client_path, money_path, 'has_financial')

            # Client-overview → Credentials
            for client_path in types.get('client-overview', []):
                for creds_path in types.get('credentials', []):
                    self._add_edge(client_path, creds_path, 'has_credentials')

    def get_related_files(self, file_path: str, max_depth: int = 2) -> List[Dict]:
        """
        Get all files related to a given file.

        Args:
            file_path: Path to file
            max_depth: Maximum graph traversal depth

        Returns:
            List of related files with relationship info
        """
        if file_path not in self.node_metadata:
            return []

        related = []
        visited = set()
        queue = [(file_path, 0, None)]  # (path, depth, relationship_type)

        while queue:
            current_path, depth, rel_type = queue.pop(0)

            if current_path in visited or depth > max_depth:
                continue

            visited.add(current_path)

            # Skip self
            if current_path == file_path:
                # Add neighbors to queue
                if current_path in self.graph:
                    for neighbor, edge_type in self.graph[current_path]:
                        queue.append((neighbor, depth + 1, edge_type))
                continue

            # Add to results
            if current_path in self.node_metadata:
                related.append({
                    'path': current_path,
                    'relationship': rel_type,
                    'depth': depth,
                    'metadata': self.node_metadata[current_path]
                })

            # Add neighbors to queue
            if current_path in self.graph and depth < max_depth:
                for neighbor, edge_type in self.graph[current_path]:
                    queue.append((neighbor, depth + 1, edge_type))

        return related

    def suggest_links(self, file_path: str, limit: int = 5) -> List[Dict]:
        """
        Suggest relevant links for a file.

        Args:
            file_path: Path to file
            limit: Maximum number of suggestions

        Returns:
            List of suggested links with confidence scores
        """
        if file_path not in self.node_metadata:
            return []

        file_metadata = self.node_metadata[file_path]
        file_type = file_metadata.get('type')
        client = file_metadata.get('client')
        project = file_metadata.get('project')
        domain = file_metadata.get('domain')

        suggestions = []

        # Get existing links to avoid duplicates
        existing_links = set()
        if file_path in self.graph:
            existing_links = {target for target, _ in self.graph[file_path]}

        # Type-specific suggestions
        if file_type == 'project':
            # Suggest client overview
            suggestions.extend(self._suggest_client_overview(client, existing_links))
            # Suggest related technical files
            suggestions.extend(self._suggest_technical_files(client, project, existing_links))

        elif file_type == 'technical':
            # Suggest related project
            suggestions.extend(self._suggest_projects(client, domain, existing_links))

        elif file_type == 'conversation':
            # Suggest client and project
            suggestions.extend(self._suggest_client_overview(client, existing_links))
            suggestions.extend(self._suggest_projects(client, project, existing_links))

        # Sort by confidence and limit
        suggestions.sort(key=lambda x: x['confidence'], reverse=True)
        return suggestions[:limit]

    def _suggest_client_overview(self, client: str, existing_links: Set) -> List[Dict]:
        """Suggest client overview file"""
        if not client:
            return []

        cursor = self.context.conn.cursor()
        cursor.execute("SELECT path FROM files WHERE client = ? AND type = 'client-overview'",
                      (client,))
        row = cursor.fetchone()

        if row and row['path'] not in existing_links:
            return [{
                'path': row['path'],
                'filename': row['path'].split('/')[-1],
                'reason': f"Client overview for {client}",
                'confidence': 0.95
            }]

        return []

    def _suggest_technical_files(self, client: str, project: str, existing_links: Set) -> List[Dict]:
        """Suggest technical documentation files"""
        if not client:
            return []

        cursor = self.context.conn.cursor()

        # Prefer files from same project
        if project:
            cursor.execute("""
            SELECT path FROM files
            WHERE client = ? AND project = ? AND type = 'technical'
            """, (client, project))
        else:
            cursor.execute("""
            SELECT path FROM files
            WHERE client = ? AND type = 'technical'
            """, (client,))

        suggestions = []
        for row in cursor.fetchall():
            if row['path'] not in existing_links:
                confidence = 0.85 if project else 0.70
                suggestions.append({
                    'path': row['path'],
                    'filename': row['path'].split('/')[-1],
                    'reason': "Related technical documentation",
                    'confidence': confidence
                })

        return suggestions

    def _suggest_projects(self, client: str, project: str, existing_links: Set) -> List[Dict]:
        """Suggest project files"""
        if not client:
            return []

        cursor = self.context.conn.cursor()

        if project:
            cursor.execute("""
            SELECT path FROM files
            WHERE client = ? AND project = ? AND type = 'project'
            """, (client, project))
        else:
            cursor.execute("""
            SELECT path FROM files
            WHERE client = ? AND type = 'project'
            """, (client,))

        suggestions = []
        for row in cursor.fetchall():
            if row['path'] not in existing_links:
                suggestions.append({
                    'path': row['path'],
                    'filename': row['path'].split('/')[-1],
                    'reason': f"Related project for {client}",
                    'confidence': 0.90
                })

        return suggestions

    def get_backlinks(self, file_path: str) -> List[Dict]:
        """
        Get all files that link to a given file.

        Args:
            file_path: Path to file

        Returns:
            List of files with backlinks
        """
        backlinks = []

        if file_path in self.reverse_graph:
            for source_path, edge_type in self.reverse_graph[file_path]:
                if source_path in self.node_metadata:
                    backlinks.append({
                        'path': source_path,
                        'relationship': edge_type,
                        'metadata': self.node_metadata[source_path]
                    })

        return backlinks

    def find_orphaned_files(self) -> List[str]:
        """
        Find files with no incoming or outgoing links.

        Returns:
            List of orphaned file paths
        """
        orphaned = []

        for node_path in self.node_metadata.keys():
            has_outgoing = node_path in self.graph and len(self.graph[node_path]) > 0
            has_incoming = node_path in self.reverse_graph and len(self.reverse_graph[node_path]) > 0

            if not has_outgoing and not has_incoming:
                orphaned.append(node_path)

        return orphaned

    def get_hub_files(self, min_connections: int = 5) -> List[Tuple[str, int]]:
        """
        Find hub files with many connections.

        Args:
            min_connections: Minimum number of connections

        Returns:
            List of (path, connection_count) tuples
        """
        hubs = []

        for node_path in self.node_metadata.keys():
            outgoing = len(self.graph.get(node_path, []))
            incoming = len(self.reverse_graph.get(node_path, []))
            total = outgoing + incoming

            if total >= min_connections:
                hubs.append((node_path, total))

        # Sort by connection count descending
        hubs.sort(key=lambda x: x[1], reverse=True)
        return hubs

    def export_graph(self, output_path: str = "relationship_graph.json"):
        """
        Export graph to JSON format for visualization.

        Args:
            output_path: Path to output JSON file
        """
        export_data = {
            'nodes': [],
            'edges': []
        }

        # Export nodes
        for node_id, metadata in self.node_metadata.items():
            export_data['nodes'].append({
                'id': node_id,
                'label': metadata.get('filename', node_id),
                'type': metadata.get('type'),
                'client': metadata.get('client'),
                'project': metadata.get('project')
            })

        # Export edges
        edge_id = 0
        for source, targets in self.graph.items():
            for target, edge_type in targets:
                export_data['edges'].append({
                    'id': edge_id,
                    'source': source,
                    'target': target,
                    'type': edge_type
                })
                edge_id += 1

        with open(output_path, 'w') as f:
            json.dump(export_data, f, indent=2)

        logger.info(f"Graph exported to {output_path}")
