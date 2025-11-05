"""
S3Client for interacting with MinIO storage
"""

import boto3
import logging
from botocore.exceptions import ClientError
from typing import List, Optional, Dict
from io import BytesIO

logger = logging.getLogger(__name__)


class S3Client:
    """Client for interacting with MinIO S3 storage"""

    def __init__(self, endpoint: str, access_key: str, secret_key: str, bucket: str):
        """
        Initialize S3 client

        Args:
            endpoint: MinIO endpoint URL
            access_key: MinIO access key
            secret_key: MinIO secret key
            bucket: S3 bucket name
        """
        self.endpoint = endpoint
        self.bucket = bucket

        self.client = boto3.client(
            's3',
            endpoint_url=endpoint,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            region_name='us-east-1'  # MinIO doesn't enforce regions
        )

        logger.info(f"Initialized S3 client for bucket: {bucket}")

    def list_files(self, prefix: str = "") -> List[str]:
        """
        List all files in bucket with optional prefix

        Args:
            prefix: Filter files by prefix (folder path)

        Returns:
            List of file paths
        """
        try:
            files = []
            paginator = self.client.get_paginator('list_objects_v2')

            for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
                if 'Contents' in page:
                    for obj in page['Contents']:
                        # Skip folders (keys ending with /)
                        if not obj['Key'].endswith('/'):
                            files.append(obj['Key'])

            logger.info(f"Listed {len(files)} files with prefix: {prefix}")
            return files

        except ClientError as e:
            logger.error(f"Error listing files: {e}")
            raise

    def read_file(self, file_path: str) -> str:
        """
        Read file content from S3

        Args:
            file_path: Path to file in S3

        Returns:
            File content as string
        """
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=file_path)
            content = response['Body'].read().decode('utf-8')
            logger.debug(f"Read file: {file_path} ({len(content)} bytes)")
            return content

        except ClientError as e:
            if e.response['Error']['Code'] == 'NoSuchKey':
                logger.error(f"File not found: {file_path}")
            else:
                logger.error(f"Error reading file {file_path}: {e}")
            raise

    def write_file(self, file_path: str, content: str) -> bool:
        """
        Write file content to S3

        Args:
            file_path: Destination path in S3
            content: File content as string

        Returns:
            True if successful
        """
        try:
            self.client.put_object(
                Bucket=self.bucket,
                Key=file_path,
                Body=content.encode('utf-8')
            )
            logger.info(f"Wrote file: {file_path} ({len(content)} bytes)")
            return True

        except ClientError as e:
            logger.error(f"Error writing file {file_path}: {e}")
            raise

    def move_file(self, source_path: str, dest_path: str) -> bool:
        """
        Move file from source to destination (copy + delete)

        Args:
            source_path: Current file path
            dest_path: New file path

        Returns:
            True if successful
        """
        try:
            # Copy file to new location
            self.client.copy_object(
                Bucket=self.bucket,
                CopySource={'Bucket': self.bucket, 'Key': source_path},
                Key=dest_path
            )

            # Delete original file
            self.client.delete_object(Bucket=self.bucket, Key=source_path)

            logger.info(f"Moved file: {source_path} -> {dest_path}")
            return True

        except ClientError as e:
            logger.error(f"Error moving file {source_path} to {dest_path}: {e}")
            raise

    def copy_file(self, source_path: str, dest_path: str) -> bool:
        """
        Copy file without deleting source

        Args:
            source_path: Source file path
            dest_path: Destination file path

        Returns:
            True if successful
        """
        try:
            self.client.copy_object(
                Bucket=self.bucket,
                CopySource={'Bucket': self.bucket, 'Key': source_path},
                Key=dest_path
            )

            logger.info(f"Copied file: {source_path} -> {dest_path}")
            return True

        except ClientError as e:
            logger.error(f"Error copying file {source_path} to {dest_path}: {e}")
            raise

    def delete_file(self, file_path: str) -> bool:
        """
        Delete file from S3

        Args:
            file_path: Path to file to delete

        Returns:
            True if successful
        """
        try:
            self.client.delete_object(Bucket=self.bucket, Key=file_path)
            logger.info(f"Deleted file: {file_path}")
            return True

        except ClientError as e:
            logger.error(f"Error deleting file {file_path}: {e}")
            raise

    def file_exists(self, file_path: str) -> bool:
        """
        Check if file exists in S3

        Args:
            file_path: Path to check

        Returns:
            True if file exists
        """
        try:
            self.client.head_object(Bucket=self.bucket, Key=file_path)
            return True
        except ClientError as e:
            if e.response['Error']['Code'] == '404':
                return False
            raise

    def get_file_metadata(self, file_path: str) -> Optional[Dict]:
        """
        Get file metadata (size, last modified, etc.)

        Args:
            file_path: Path to file

        Returns:
            Dictionary with metadata or None if file doesn't exist
        """
        try:
            response = self.client.head_object(Bucket=self.bucket, Key=file_path)
            return {
                'size': response['ContentLength'],
                'last_modified': response['LastModified'],
                'content_type': response.get('ContentType', 'unknown')
            }
        except ClientError as e:
            if e.response['Error']['Code'] == '404':
                return None
            raise

    def check_health(self) -> bool:
        """
        Check if S3 connection is healthy.

        Returns:
            True if S3 is accessible, False otherwise
        """
        try:
            # Try to list bucket (minimal operation)
            self.client.head_bucket(Bucket=self.bucket)
            logger.info("S3 health check passed")
            return True
        except Exception as e:
            logger.error(f"S3 health check failed: {e}")
            return False
