"""
Repository cache module with local file system storage + SQLite metadata management.

This module provides a caching mechanism to store cloned repositories locally,
avoiding repeated cloning of the same repositories. It uses:
- File system: Store actual git repositories (fast git operations)
- SQLite: Store metadata (cache info, usage statistics)
"""

import os
import shutil
import hashlib
import subprocess
import sqlite3
from pathlib import Path
from typing import Tuple, Optional, List, Dict
from datetime import datetime
import logging

# Cache directory configuration
CACHE_DIR = Path(os.getenv("REPO_CACHE_DIR", os.path.expanduser("~/.repo_cache")))
CACHE_DIR.mkdir(parents=True, exist_ok=True)

# SQLite database for metadata
DB_PATH = CACHE_DIR / "cache_metadata.db"

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def init_database():
    """Initialize the SQLite database for cache metadata."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    # Create repositories table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS repositories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            repo_url TEXT UNIQUE NOT NULL,
            cache_key TEXT UNIQUE NOT NULL,
            first_cached_at TIMESTAMP NOT NULL,
            last_accessed_at TIMESTAMP NOT NULL,
            access_count INTEGER DEFAULT 1,
            cache_size_mb REAL DEFAULT 0
        )
    ''')

    # Create checkouts table to track commit checkouts
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS checkouts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            repo_id INTEGER NOT NULL,
            commit_hash TEXT NOT NULL,
            checked_out_at TIMESTAMP NOT NULL,
            FOREIGN KEY (repo_id) REFERENCES repositories (id)
        )
    ''')

    # Create index for faster lookups
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_repo_url ON repositories(repo_url)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_commit_hash ON checkouts(commit_hash)')

    conn.commit()
    conn.close()


# Initialize database on module import
init_database()


def get_repo_cache_key(repo_url: str) -> str:
    """
    Generate a unique cache key for a repository URL.

    Args:
        repo_url: Git repository URL

    Returns:
        A unique hash key for the repository
    """
    return hashlib.md5(repo_url.encode()).hexdigest()


def get_cached_repo_path(repo_url: str) -> Path:
    """
    Get the cached repository path for a given repo URL.

    Args:
        repo_url: Git repository URL

    Returns:
        Path to the cached repository
    """
    cache_key = get_repo_cache_key(repo_url)
    return CACHE_DIR / "repos" / cache_key


def is_repo_cached(repo_url: str) -> bool:
    """
    Check if a repository is already cached.

    Args:
        repo_url: Git repository URL

    Returns:
        True if the repository is cached, False otherwise
    """
    cached_path = get_cached_repo_path(repo_url)
    # Check for either bare repo (config in root) or full repo (.git/config)
    return cached_path.exists() and (
        (cached_path / "config").exists() or
        (cached_path / ".git" / "config").exists()
    )


def get_directory_size_mb(path: Path) -> float:
    """Calculate directory size in MB."""
    total_size = 0
    try:
        for entry in path.rglob("*"):
            if entry.is_file():
                total_size += entry.stat().st_size
    except Exception as e:
        logger.warning(f"Error calculating size for {path}: {e}")
    return round(total_size / (1024 * 1024), 2)


def update_repo_metadata(repo_url: str, is_new: bool = False):
    """
    Update repository metadata in the database.

    Args:
        repo_url: Git repository URL
        is_new: Whether this is a new repository being cached
    """
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    cache_key = get_repo_cache_key(repo_url)
    cached_path = get_cached_repo_path(repo_url)
    cache_size_mb = get_directory_size_mb(cached_path) if cached_path.exists() else 0
    now = datetime.now()

    if is_new:
        cursor.execute('''
            INSERT INTO repositories (repo_url, cache_key, first_cached_at, last_accessed_at, cache_size_mb)
            VALUES (?, ?, ?, ?, ?)
        ''', (repo_url, cache_key, now, now, cache_size_mb))
    else:
        cursor.execute('''
            UPDATE repositories
            SET last_accessed_at = ?, access_count = access_count + 1, cache_size_mb = ?
            WHERE repo_url = ?
        ''', (now, cache_size_mb, repo_url))

    conn.commit()
    conn.close()


def log_checkout(repo_url: str, commit_hash: str):
    """
    Log a commit checkout in the database.

    Args:
        repo_url: Git repository URL
        commit_hash: Commit hash that was checked out
    """
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    # Get repo_id
    cursor.execute('SELECT id FROM repositories WHERE repo_url = ?', (repo_url,))
    result = cursor.fetchone()

    if result:
        repo_id = result[0]
        cursor.execute('''
            INSERT INTO checkouts (repo_id, commit_hash, checked_out_at)
            VALUES (?, ?, ?)
        ''', (repo_id, commit_hash, datetime.now()))
        conn.commit()

    conn.close()


def clone_or_update_repo(repo_url: str) -> Path:
    """
    Clone a repository if not cached, or update it if already cached.

    Args:
        repo_url: Git repository URL

    Returns:
        Path to the cached repository
    """
    cached_path = get_cached_repo_path(repo_url)
    is_new = not is_repo_cached(repo_url)

    if is_repo_cached(repo_url):
        logger.info(f"✓ Repository found in cache: {cached_path}")
        logger.info("  Fetching latest changes...")

        try:
            # Fetch all branches and tags
            subprocess.run(
                ["git", "fetch", "--all", "--tags"],
                cwd=cached_path,
                check=True,
                capture_output=True,
                text=True
            )
            logger.info("  ✓ Repository updated successfully")
            update_repo_metadata(repo_url, is_new=False)
        except subprocess.CalledProcessError as e:
            logger.warning(f"  Failed to update repository: {e.stderr}")
            logger.info("  Continuing with cached version...")
    else:
        logger.info(f"Cloning repository to cache: {repo_url}")
        cached_path.parent.mkdir(parents=True, exist_ok=True)

        try:
            # Clone a full repository for worktree support
            # We need a working directory to create worktrees from
            subprocess.run(
                ["git", "clone", repo_url, str(cached_path)],
                check=True,
                capture_output=True,
                text=True
            )
            logger.info(f"✓ Repository cloned successfully to {cached_path}")
            update_repo_metadata(repo_url, is_new=True)
        except subprocess.CalledProcessError as e:
            logger.error(f"Failed to clone repository: {e.stderr}")
            raise

    return cached_path


def get_commit_worktree_path(repo_url: str, commit_hash: str) -> Path:
    """
    Get the worktree path for a specific commit.

    Args:
        repo_url: Git repository URL
        commit_hash: Git commit hash

    Returns:
        Path to the commit's worktree
    """
    cache_key = get_repo_cache_key(repo_url)
    return CACHE_DIR / "worktrees" / cache_key / commit_hash[:12]


def is_commit_cached(repo_url: str, commit_hash: str) -> bool:
    """
    Check if a specific commit is already checked out in cache.

    Args:
        repo_url: Git repository URL
        commit_hash: Git commit hash

    Returns:
        True if the commit is cached, False otherwise
    """
    worktree_path = get_commit_worktree_path(repo_url, commit_hash)
    return worktree_path.exists() and (worktree_path / ".git").exists()


def checkout_commit_from_cache(repo_url: str, commit_hash: str, target_dir: Path) -> None:
    """
    Checkout a specific commit from the cached repository to a target directory.

    DEPRECATED: This function creates a new clone each time.
    Use get_cached_commit_path() instead for better performance.

    Args:
        repo_url: Git repository URL
        commit_hash: Git commit hash to checkout
        target_dir: Directory to checkout the commit to
    """
    cached_path = clone_or_update_repo(repo_url)

    # Remove target directory if it exists
    if target_dir.exists():
        shutil.rmtree(target_dir)

    target_dir.mkdir(parents=True, exist_ok=True)

    logger.info(f"Checking out commit {commit_hash[:8]} to {target_dir}")

    try:
        # Clone from local cache (much faster than remote)
        subprocess.run(
            ["git", "clone", str(cached_path), str(target_dir)],
            check=True,
            capture_output=True,
            text=True
        )

        # Checkout the specific commit
        subprocess.run(
            ["git", "checkout", commit_hash],
            cwd=target_dir,
            check=True,
            capture_output=True,
            text=True
        )

        logger.info(f"✓ Checked out commit {commit_hash[:8]} successfully")
        log_checkout(repo_url, commit_hash)
    except subprocess.CalledProcessError as e:
        logger.error(f"Failed to checkout commit: {e.stderr}")
        raise


def get_cached_commit_path(repo_url: str, commit_hash: str) -> Path:
    """
    Get or create a cached checkout of a specific commit using git worktree.

    This is much more efficient than cloning - it reuses the cached repository
    and only checks out the specific commit once.

    Args:
        repo_url: Git repository URL
        commit_hash: Git commit hash to checkout

    Returns:
        Path to the checked out commit (read-only, should not be modified)
    """
    # Check if already cached
    if is_commit_cached(repo_url, commit_hash):
        worktree_path = get_commit_worktree_path(repo_url, commit_hash)
        logger.info(f"✓ Commit {commit_hash[:8]} found in cache: {worktree_path}")
        update_repo_metadata(repo_url, is_new=False)
        log_checkout(repo_url, commit_hash)
        return worktree_path

    # Ensure repository is cached
    cached_repo = clone_or_update_repo(repo_url)
    worktree_path = get_commit_worktree_path(repo_url, commit_hash)
    worktree_path.parent.mkdir(parents=True, exist_ok=True)

    logger.info(f"Creating worktree for commit {commit_hash[:8]} at {worktree_path}")

    try:
        # Create a worktree for this specific commit
        subprocess.run(
            ["git", "worktree", "add", "--detach", str(worktree_path), commit_hash],
            cwd=cached_repo,
            check=True,
            capture_output=True,
            text=True
        )

        logger.info(f"✓ Worktree created successfully for commit {commit_hash[:8]}")
        log_checkout(repo_url, commit_hash)
        return worktree_path

    except subprocess.CalledProcessError as e:
        logger.error(f"Failed to create worktree: {e.stderr}")
        # Clean up partial worktree if it exists
        if worktree_path.exists():
            shutil.rmtree(worktree_path)
        raise


def clear_worktrees(repo_url: Optional[str] = None) -> None:
    """
    Clear cached worktrees for a repository.

    Args:
        repo_url: If provided, only clear worktrees for this repository.
                  If None, clear all worktrees.
    """
    worktrees_dir = CACHE_DIR / "worktrees"

    if repo_url:
        cache_key = get_repo_cache_key(repo_url)
        repo_worktrees = worktrees_dir / cache_key

        if repo_worktrees.exists():
            logger.info(f"Clearing worktrees for repository: {repo_url}")
            # Clean up git worktrees properly
            cached_repo = get_cached_repo_path(repo_url)
            if cached_repo.exists():
                try:
                    subprocess.run(
                        ["git", "worktree", "prune"],
                        cwd=cached_repo,
                        capture_output=True,
                        text=True
                    )
                except subprocess.CalledProcessError:
                    pass

            shutil.rmtree(repo_worktrees)
            logger.info("✓ Worktrees cleared")
        else:
            logger.info("No worktrees found for this repository")
    else:
        if worktrees_dir.exists():
            logger.info(f"Clearing all worktrees: {worktrees_dir}")
            shutil.rmtree(worktrees_dir)
            worktrees_dir.mkdir(parents=True, exist_ok=True)
            logger.info("✓ All worktrees cleared")


def clear_cache(repo_url: Optional[str] = None) -> None:
    """
    Clear the repository cache.

    Args:
        repo_url: If provided, only clear cache for this repository.
                  If None, clear entire cache.
    """
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    if repo_url:
        # Clear worktrees first
        clear_worktrees(repo_url)

        cached_path = get_cached_repo_path(repo_url)
        if cached_path.exists():
            logger.info(f"Removing cached repository: {cached_path}")
            shutil.rmtree(cached_path)

            # Remove from database
            cursor.execute('DELETE FROM repositories WHERE repo_url = ?', (repo_url,))
            conn.commit()
            logger.info("✓ Cache cleared")
        else:
            logger.info("Repository not in cache")
    else:
        # Clear all worktrees
        clear_worktrees()

        repos_dir = CACHE_DIR / "repos"
        if repos_dir.exists():
            logger.info(f"Clearing entire cache directory: {repos_dir}")
            shutil.rmtree(repos_dir)
            repos_dir.mkdir(parents=True, exist_ok=True)

            # Clear database
            cursor.execute('DELETE FROM repositories')
            cursor.execute('DELETE FROM checkouts')
            conn.commit()
            logger.info("✓ Entire cache cleared")
        else:
            logger.info("Cache directory does not exist")

    conn.close()


def get_cache_info() -> Dict:
    """
    Get information about the current cache.

    Returns:
        Dictionary containing cache statistics
    """
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    # Get repository count and total size
    cursor.execute('SELECT COUNT(*), SUM(cache_size_mb) FROM repositories')
    count_result = cursor.fetchone()
    cached_repos = count_result[0] if count_result else 0
    total_size_mb = count_result[1] if count_result and count_result[1] else 0

    # Get total checkout count
    cursor.execute('SELECT COUNT(*) FROM checkouts')
    total_checkouts = cursor.fetchone()[0]

    # Get most accessed repositories
    cursor.execute('''
        SELECT repo_url, access_count, cache_size_mb, last_accessed_at
        FROM repositories
        ORDER BY access_count DESC
        LIMIT 5
    ''')
    top_repos = [
        {
            "url": row[0],
            "access_count": row[1],
            "size_mb": row[2],
            "last_accessed": row[3]
        }
        for row in cursor.fetchall()
    ]

    conn.close()

    return {
        "cache_dir": str(CACHE_DIR),
        "database": str(DB_PATH),
        "cached_repos": cached_repos,
        "total_size_mb": round(total_size_mb, 2),
        "total_checkouts": total_checkouts,
        "top_repositories": top_repos
    }


def list_cached_repos() -> List[Dict]:
    """
    List all cached repositories with their metadata.

    Returns:
        List of dictionaries containing repository information
    """
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    cursor.execute('''
        SELECT repo_url, cache_key, first_cached_at, last_accessed_at,
               access_count, cache_size_mb
        FROM repositories
        ORDER BY last_accessed_at DESC
    ''')

    repos = []
    for row in cursor.fetchall():
        repos.append({
            "url": row[0],
            "cache_key": row[1],
            "first_cached": row[2],
            "last_accessed": row[3],
            "access_count": row[4],
            "size_mb": row[5]
        })

    conn.close()
    return repos


if __name__ == "__main__":
    # CLI for cache management
    import sys
    import json

    if len(sys.argv) > 1:
        command = sys.argv[1]

        if command == "info":
            info = get_cache_info()
            print("\n" + "="*60)
            print("Repository Cache Information")
            print("="*60)
            print(f"Cache directory: {info['cache_dir']}")
            print(f"Database: {info['database']}")
            print(f"Cached repositories: {info['cached_repos']}")
            print(f"Total size: {info['total_size_mb']} MB")
            print(f"Total checkouts: {info['total_checkouts']}")

            if info['top_repositories']:
                print(f"\nTop {len(info['top_repositories'])} most accessed repositories:")
                for i, repo in enumerate(info['top_repositories'], 1):
                    print(f"  {i}. {repo['url']}")
                    print(f"     Access count: {repo['access_count']}")
                    print(f"     Size: {repo['size_mb']} MB")
                    print(f"     Last accessed: {repo['last_accessed']}")
            print("="*60 + "\n")

        elif command == "list":
            repos = list_cached_repos()
            print(f"\nCached Repositories ({len(repos)}):")
            print("="*60)
            for repo in repos:
                print(f"\nURL: {repo['url']}")
                print(f"  Cache key: {repo['cache_key']}")
                print(f"  First cached: {repo['first_cached']}")
                print(f"  Last accessed: {repo['last_accessed']}")
                print(f"  Access count: {repo['access_count']}")
                print(f"  Size: {repo['size_mb']} MB")
            print("="*60 + "\n")

        elif command == "clear":
            if len(sys.argv) > 2:
                repo_url = sys.argv[2]
                clear_cache(repo_url)
            else:
                confirm = input("Clear entire cache? (yes/no): ")
                if confirm.lower() == "yes":
                    clear_cache()
                else:
                    print("Cancelled")

        else:
            print("Usage: python repo_cache.py [info|list|clear [repo_url]]")
    else:
        print("Usage: python repo_cache.py [info|list|clear [repo_url]]")
