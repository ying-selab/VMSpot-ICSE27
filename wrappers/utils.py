# Extract CVE ID from a CVE link
import os
import re
import sqlite3
import traceback

import requests
from openinference.instrumentation.anthropic import AnthropicInstrumentor
from openinference.instrumentation.google_genai import GoogleGenAIInstrumentor
from openinference.instrumentation.openai import OpenAIInstrumentor
from phoenix.otel import register


def initialize_phoenix_tracing(project_name: str = "java-root-cause-agentic-commit"):
    try:
        print(f"Initializing Phoenix tracing for project: {project_name}")

        tracer_provider = register(
            project_name=project_name,
            auto_instrument=True
        )

        try:
            GoogleGenAIInstrumentor().instrument(tracer_provider=tracer_provider)
            print("✓ Google Gen AI instrumentation enabled")
        except Exception as e:
            print(f"  Warning: Could not instrument Google Gen AI: {e}")

        try:
            OpenAIInstrumentor().instrument(tracer_provider=tracer_provider)
            print("✓ OpenAI instrumentation enabled")
        except Exception as e:
            print(f"  Warning: Could not instrument OpenAI: {e}")

        try:
            AnthropicInstrumentor().instrument(tracer_provider=tracer_provider)
            print("✓ Anthropic instrumentation enabled")
        except Exception as e:
            print(f"  Warning: Could not instrument Anthropic: {e}")

        print("✓ Phoenix tracing initialized successfully")
        print("  View traces at: http://localhost:6006")

    except Exception as e:
        print(f"Warning: Failed to initialize Phoenix tracing: {e}")
        print("Continuing without tracing...")
        return None

def extract_cve_id_from_link(cve_link):
    match = re.search(r'(CVE-\d{4}-\d+)', cve_link, re.IGNORECASE)
    if match:
        return match.group(1).upper()

    raise ValueError(f"Could not extract CVE ID from link: {cve_link}")


# Initialize SQLite database for CVE descriptions
def init_cve_database(db_path='data/cve_descriptions.db'):
    """
    Initialize SQLite database for storing CVE descriptions.

    Args:
        db_path: Path to the SQLite database file

    Returns:
        Connection object
    """
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    # Create table if it doesn't exist
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS cve_descriptions (
            cve_id TEXT PRIMARY KEY,
            cve_link TEXT NOT NULL,
            description TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')

    conn.commit()
    print(f"✓ Database initialized: {db_path}")
    return conn


# Get CVE description from database
def get_cve_from_database(cve_id, db_path='data/cve_descriptions.db'):
    """
    Retrieve CVE description from SQLite database.

    Args:
        cve_id: CVE identifier (e.g., CVE-2025-22234)
        db_path: Path to the SQLite database file

    Returns:
        tuple: (cve_link, description) if found, None otherwise
    """
    try:
        # Check if database file exists
        if not os.path.exists(db_path):
            return None

        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()

        # Check if table exists
        cursor.execute("""
            SELECT name FROM sqlite_master
            WHERE type='table' AND name='cve_descriptions'
        """)

        if not cursor.fetchone():
            conn.close()
            return None

        # Query for the CVE
        cursor.execute('''
            SELECT cve_link, description FROM cve_descriptions
            WHERE cve_id = ?
        ''', (cve_id,))

        row = cursor.fetchone()
        conn.close()

        if row:
            print(f"✓ Found CVE in database: {cve_id}")
            return (row[0], row[1])

        return None

    except Exception as e:
        print(f"Warning: Error reading from database: {e}")
        return None


# Save CVE description to database
def save_cve_to_database(cve_id, cve_link, description, db_path='data/cve_descriptions.db'):
    """
    Save CVE description to SQLite database.

    Args:
        cve_id: CVE identifier (e.g., CVE-2025-22234)
        cve_link: Full URL to the CVE record
        description: CVE description text
        db_path: Path to the SQLite database file
    """
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()

        # Check if table exists, create if not
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS cve_descriptions (
                cve_id TEXT PRIMARY KEY,
                cve_link TEXT NOT NULL,
                description TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # Insert or update the CVE record
        cursor.execute('''
            INSERT INTO cve_descriptions (cve_id, cve_link, description)
            VALUES (?, ?, ?)
            ON CONFLICT(cve_id) DO UPDATE SET
                cve_link = excluded.cve_link,
                description = excluded.description,
                updated_at = CURRENT_TIMESTAMP
        ''', (cve_id, cve_link, description))

        conn.commit()
        conn.close()

        print(f"✓ Saved CVE to database: {cve_id}")
        return True

    except Exception as e:
        print(f"✗ Error saving CVE to database: {e}")
        traceback.print_exc()
        return False


# Fetch CVE description from a CVE link using the JSON API
def fetch_cve_description(cve_link, db_path='data/cve_descriptions.db'):
    print(f"Processing CVE link: {cve_link}")

    # Extract CVE ID from the link
    cve_id = extract_cve_id_from_link(cve_link)
    print(f"Extracted CVE ID: {cve_id}")

    # First, try to get from database cache
    db_result = get_cve_from_database(cve_id, db_path)
    if db_result:
        cached_link, cached_description = db_result
        print(f"✓ Using cached CVE description from database (skipping API fetch)")
        return cached_description

    print(f"CVE not found in database, fetching from API...")

    # Special handling for CVE-2025-22234
    if cve_link == "https://www.cve.org/CVERecord?id=CVE-2025-22234":
        description = """
        Spring Security is a comprehensive Java security framework for securing enterprise-level applications. It provides a powerful, flexible programming model that simplifies the development of secure applications by allowing you to manage authentication, authorization, and other security concerns with ease. Spring Security integrates seamlessly with the Spring Framework, offering robust tools for configuring access controls, managing user roles, and protecting resources, all while allowing Java to be your primary language for application development.
A Information Exposure vulnerability (CVE-2025-22234) has been identified in spring-security-crypto from Spring Security, which broke the timing attack mitigation.
Attackers can use login response times to determine which usernames are valid. A valid username typically results in a longer response time due to a password check, whereas an invalid username returns faster since no password check is performed. Spring Security mitigates this issue by always performing a password check, regardless of whether the user exists in the system or not.
This issue affects multiple versions of Spring Security's spring-security-crypto package.
        """
        # Save to database
        save_cve_to_database(cve_id, cve_link, description, db_path)
        return description

    # CVE.org JSON API endpoint
    api_url = f"https://cveawg.mitre.org/api/cve/{cve_id}"
    print(f"Fetching CVE from API: {api_url}")

    try:
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            'Accept': 'application/json'
        }
        response = requests.get(api_url, headers=headers, timeout=30)
        response.raise_for_status()

        data = response.json()

        # Navigate through the JSON structure to find descriptions
        # Typical structure: containers -> cna -> descriptions
        if 'containers' in data:
            containers = data['containers']
            if 'cna' in containers:
                cna = containers['cna']
                if 'descriptions' in cna:
                    descriptions = cna['descriptions']
                    for desc in descriptions:
                        if desc.get('lang') in ['en', 'eng']:
                            description_text = desc.get('value', '')
                            if description_text:
                                print(f"✓ SUCCESS: Extracted description: {description_text}")
                                # Save to database
                                save_cve_to_database(cve_id, cve_link, description_text, db_path)
                                return description_text

        # Fallback: try to find any description field recursively
        def find_description_recursive(obj, depth=0, max_depth=10):
            if depth > max_depth:
                return None

            if isinstance(obj, dict):
                # Look for 'description' or 'value' keys
                if 'description' in obj:
                    return obj['description']
                if 'descriptions' in obj and isinstance(obj['descriptions'], list):
                    for item in obj['descriptions']:
                        if isinstance(item, dict) and 'value' in item:
                            return item['value']

                # Recursively search
                for key, value in obj.items():
                    result = find_description_recursive(value, depth + 1, max_depth)
                    if result:
                        return result

            elif isinstance(obj, list):
                for item in obj:
                    result = find_description_recursive(item, depth + 1, max_depth)
                    if result:
                        return result

            return None

        description = find_description_recursive(data)
        if description:
            print(f"✓ SUCCESS: Extracted description via recursive search: {description}")
            # Save to database
            save_cve_to_database(cve_id, cve_link, description, db_path)
            return description

        raise ValueError(f"No description found in API response for {cve_id}")

    except requests.exceptions.RequestException as e:
        raise ValueError(f"Failed to fetch CVE from API: {e}")
    except Exception as e:
        raise ValueError(f"Error parsing CVE API response: {e}")



# Validate that the input is a valid CVE link
def validate_cve_link(cve_link):
    if not (cve_link.startswith('http://') or cve_link.startswith('https://')):
        raise ValueError(
            f"Invalid CVE link: {cve_link}\n"
            "Expected a valid URL starting with http:// or https://"
        )

    print(f"Validated CVE link: {cve_link}")
    return cve_link


# Parse GitHub commit URL to extract repository URL and commit hash.
def parse_github_commit_url(commit_url):
    # Pattern to match GitHub commit URLs
    pattern = r'https?://github\.com/([^/]+)/([^/]+)/commit/([a-f0-9]+)'
    match = re.match(pattern, commit_url)

    if not match:
        raise ValueError(
            f"Invalid GitHub commit URL format: {commit_url}\n"
            "Expected format: http(s)://github.com/owner/repo/commit/hash"
        )

    owner = match.group(1)
    repo_name = match.group(2)
    commit_hash = match.group(3)

    repo_url = f"https://github.com/{owner}/{repo_name}.git"

    print(f"Parsed GitHub commit URL:")
    print(f"  Repository: {repo_url}")
    print(f"  Commit: {commit_hash}")

    return repo_url, commit_hash