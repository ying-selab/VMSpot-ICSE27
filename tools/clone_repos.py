#!/usr/bin/env python3
"""
Clone all unique repositories from dataset.csv to the repo/ folder.
"""

import csv
import os
import re
import subprocess
from pathlib import Path
from urllib.parse import urlparse


def extract_repo_url(commit_url):
    """
    Extract repo URL from a commit URL.

    Args:
        commit_url: GitHub commit URL (e.g., https://github.com/owner/repo/commit/hash)

    Returns:
        str: Git clone URL (e.g., https://github.com/owner/repo.git)
    """
    # Parse URL and extract path
    parsed = urlparse(commit_url)
    path = parsed.path

    # Extract owner/repo from path (e.g., /keycloak/keycloak/commit/hash -> keycloak/keycloak)
    match = re.match(r'/([^/]+)/([^/]+)/', path)
    if match:
        owner, repo = match.groups()
        return f"https://github.com/{owner}/{repo}.git"

    return None


def main():
    # Create repo directory
    repo_dir = Path(os.getenv("CODEX_REPO_DIR", "repo"))
    repo_dir.mkdir(exist_ok=True)
    print(f"Created/verified repo directory: {repo_dir.absolute()}")

    # Read dataset.csv and extract unique repo URLs
    repo_urls = set()

    with open(os.getenv("DATASET_CSV", "data/dataset.csv"), "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            commit_link = row.get("github_commit_links", "").strip()
            if commit_link:
                repo_url = extract_repo_url(commit_link)
                if repo_url:
                    repo_urls.add(repo_url)

    print(f"\nFound {len(repo_urls)} unique repositories to clone:")
    for i, url in enumerate(sorted(repo_urls), 1):
        # Extract repo name from URL
        repo_name = url.split("/")[-1].replace(".git", "")
        print(f"  {i}. {repo_name} ({url})")

    # Clone each repository
    print("\nStarting clone process...\n")
    success_count = 0
    skip_count = 0
    error_count = 0

    for repo_url in sorted(repo_urls):
        # Extract repo name from URL
        repo_name = repo_url.split("/")[-1].replace(".git", "")
        clone_path = repo_dir / repo_name

        # Check if repo already exists
        if clone_path.exists():
            print(f"⊘ Skipping {repo_name} (already exists)")
            skip_count += 1
            continue

        print(f"Cloning {repo_name}...")

        try:
            # Clone full repository (not shallow) to access all commits
            result = subprocess.run(
                ["git", "clone", repo_url, str(clone_path)],
                capture_output=True,
                text=True,
                timeout=600  # 10 minutes timeout per repo (full repo takes longer)
            )

            if result.returncode == 0:
                print(f"  ✓ Successfully cloned {repo_name}")
                success_count += 1
            else:
                print(f"  ✗ Failed to clone {repo_name}")
                print(f"    Error: {result.stderr}")
                error_count += 1

        except subprocess.TimeoutExpired:
            print(f"  ✗ Timeout while cloning {repo_name}")
            error_count += 1
        except Exception as e:
            print(f"  ✗ Error cloning {repo_name}: {e}")
            error_count += 1

    # Print summary
    print("\n" + "="*60)
    print("Clone Summary:")
    print(f"  Successfully cloned: {success_count}")
    print(f"  Skipped (already exist): {skip_count}")
    print(f"  Failed: {error_count}")
    print(f"  Total unique repos: {len(repo_urls)}")
    print("="*60)

    if error_count > 0:
        print("\nSome repositories failed to clone. You can:")
        print("  1. Re-run this script (it will skip existing repos)")
        print("  2. Manually clone failed repos")
        print("  3. Check your internet connection")


if __name__ == "__main__":
    main()
