"""
1. 获取 commit.diff 文件
2. 解析 diff 获取变更的 Java 文件列表
3. 下载这些文件的 Raw 内容（after 版本）
4. 使用 git apply -R 对整个 diff 逆向应用，得到 before 版本
"""

import re
import requests
import subprocess
import tempfile
import json
import shutil
from pathlib import Path
from typing import Tuple, List
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def parse_github_commit_url(commit_url: str) -> Tuple[str, str, str]:
    """解析 GitHub commit URL"""
    pattern = r'https?://github\.com/([^/]+)/([^/]+)/commit/([a-f0-9]+)'
    match = re.match(pattern, commit_url)

    if not match:
        raise ValueError(f"Invalid GitHub commit URL: {commit_url}")

    return match.group(1), match.group(2), match.group(3)


def get_commit_diff(commit_url: str) -> str:
    """获取 commit 的 diff 内容"""
    diff_url = f"{commit_url}.diff"
    logger.info(f"Fetching diff from: {diff_url}")

    response = requests.get(diff_url, timeout=30)
    response.raise_for_status()

    return response.text


def parse_changed_java_files(diff_content: str) -> List[dict]:
    """
    从 diff 中提取变更的 Java 文件路径及其状态
    """
    files = []
    lines = diff_content.split('\n')

    i = 0
    while i < len(lines):
        line = lines[i]

        # 匹配 diff --git 行
        diff_match = re.match(r'^diff --git a/(.+) b/(.+)$', line)
        if diff_match:
            old_path = diff_match.group(1)
            new_path = diff_match.group(2)

            # 只处理 Java 文件
            if not (old_path.endswith('.java') or new_path.endswith('.java')):
                i += 1
                continue

            # 默认状态为 Modified
            status = 'M'
            file_path = new_path

            # 向前查找状态标,查找接下来的几行以确定文件状态
            for j in range(i + 1, min(i + 10, len(lines))):
                next_line = lines[j]

                # new file mode 表示新增文件
                if next_line.startswith('new file mode'):
                    status = 'A'
                    break
                # deleted file mode 表示删除文件
                elif next_line.startswith('deleted file mode'):
                    status = 'D'
                    file_path = old_path
                    break
                # rename from/to 表示重命名
                elif next_line.startswith('rename from'):
                    status = 'R'
                    break
                # 如果遇到下一个 diff，停止查找
                elif next_line.startswith('diff --git'):
                    break

            files.append({
                'path': file_path,
                'status': status,
                'old_path': old_path if status == 'R' else None
            })

        i += 1

    logger.info(f"Found {len(files)} changed Java files:")
    for f in files:
        if f['status'] == 'R':
            logger.info(f"  {f['status']}: {f['old_path']} -> {f['path']}")
        else:
            logger.info(f"  {f['status']}: {f['path']}")

    return files


def download_file_from_github(owner: str, repo: str, commit_hash: str, file_path: str) -> str:
    """从 GitHub 下载Raw文件内容"""
    raw_url = f"https://raw.githubusercontent.com/{owner}/{repo}/{commit_hash}/{file_path}"
    logger.debug(f"Downloading: {raw_url}")

    try:
        response = requests.get(raw_url, timeout=30)
        response.raise_for_status()
        return response.text
    except requests.HTTPError as e:
        if e.response.status_code == 404:
            logger.warning(f"File not found (probably deleted): {file_path}")
            return None
        raise


def get_parent_commit(owner: str, repo: str, commit_sha: str) -> str:
    """通过 GitHub API 获取父提交的 SHA"""
    api_url = f"https://api.github.com/repos/{owner}/{repo}/commits/{commit_sha}"

    try:
        response = requests.get(api_url, timeout=30)
        response.raise_for_status()
        commit_data = response.json()

        parents = commit_data.get('parents', [])
        if not parents:
            raise ValueError(f"Commit {commit_sha} has no parent")

        parent_sha = parents[0]['sha']
        logger.info(f"Found parent commit: {parent_sha[:8]}")
        return parent_sha

    except Exception as e:
        raise RuntimeError(f"Failed to get parent commit: {e}")


def download_before_versions_directly(owner: str,repo: str,parent_sha: str,changed_files: List[dict],before_dir: Path) -> None:
    """
    当 git apply -R 失败时的回退方案: 直接从父提交下载 before 版本
    """
    logger.info("Downloading before versions directly from parent commit...")

    for file_info in changed_files:
        file_path = file_info['path']
        status = file_info['status']

        # 新增文件在 before 中不存在，跳过
        if status == 'A':
            logger.debug(f"  Skipping new file (A): {file_path}")
            continue

        # 对于重命名文件，使用 old_path
        download_path = file_info.get('old_path') if status == 'R' else file_path

        logger.info(f"  Downloading [{status}]: {download_path}")

        # 下载 before 版本
        content = download_file_from_github(owner, repo, parent_sha, download_path)

        if content is not None:
            before_file = before_dir / file_path
            before_file.parent.mkdir(parents=True, exist_ok=True)
            before_file.write_text(content, encoding='utf-8')
            logger.debug(f"    ✓ Saved to {before_file}")
        else:
            logger.warning(f"    ✗ Failed to download: {download_path}")


def filter_diff_for_java_files(diff_content: str) -> str:
    """
    过滤 diff 内容，只保留 .java 文件的变更
    """
    lines = diff_content.split('\n')
    filtered_lines = []

    # 保留 commit header（如果有的话）
    header_lines = []
    i = 0
    while i < len(lines) and not lines[i].startswith('diff --git'):
        header_lines.append(lines[i])
        i += 1

    # 如果有 header，添加到输出
    if header_lines:
        filtered_lines.extend(header_lines)

    # 处理文件差异
    in_java_file = False
    is_binary_file = False
    current_file_lines = []

    for idx in range(i, len(lines)):
        line = lines[idx]

        # 检测新文件的开始
        if line.startswith('diff --git'):
            # 如果之前在处理 Java 文件，保存它（除非是二进制文件）
            if in_java_file and current_file_lines and not is_binary_file:
                filtered_lines.extend(current_file_lines)

            # 重置
            current_file_lines = [line]
            is_binary_file = False

            # 检查是否是 Java 文件
            match = re.match(r'diff --git a/(.+) b/(.+)', line)
            if match:
                old_path = match.group(1)
                new_path = match.group(2)
                in_java_file = old_path.endswith('.java') or new_path.endswith('.java')
            else:
                in_java_file = False

        elif in_java_file:
            # 检查是否是二进制文件标记
            if line.startswith('Binary files'):
                logger.debug(f"Skipping binary file in diff: {line}")
                is_binary_file = True
                # 不保存这个文件的diff
                current_file_lines = []
                in_java_file = False  # 跳过这个文件
            else:
                # 如果在 Java 文件中且不是二进制，收集所有行
                current_file_lines.append(line)

    # 最后一个文件（除非是二进制文件）
    if in_java_file and current_file_lines and not is_binary_file:
        filtered_lines.extend(current_file_lines)

    # 合并行并统一行尾符为 LF (避免混合行尾符导致 git apply 失败)
    result = '\n'.join(filtered_lines)

    # 统一转换为 LF：先去掉所有 \r，确保只有 \n
    result = result.replace('\r\n', '\n').replace('\r', '\n')

    # 确保以换行符结尾（patch 格式要求）
    if result and not result.endswith('\n'):
        result += '\n'

    return result


def setup_git_repo(work_dir: Path) -> None:
    """在目录中初始化 git 仓库（用于 git apply）"""
    subprocess.run(['git', 'init'], cwd=work_dir, check=True, capture_output=True)
    subprocess.run(['git', 'config', 'user.email', 'bot@example.com'], cwd=work_dir, capture_output=True)
    subprocess.run(['git', 'config', 'user.name', 'Bot'], cwd=work_dir, capture_output=True)
    subprocess.run(['git', 'add', '.'], cwd=work_dir, check=True, capture_output=True)
    subprocess.run(['git', 'commit', '-m', 'initial'], cwd=work_dir, check=True, capture_output=True)


def checkout_pair_optimized(commit_url: str, workdir: str = None, dataset_dir: str = None, project_index: int = None) -> Tuple[Path, Path, Path]:
    """
    1. 获取 diff
    2. 下载变更文件的 after 版本
    3. 用 git apply -R 得到 before 版本
    """
    # 解析 URL
    owner, repo, fix_sha = parse_github_commit_url(commit_url)
    logger.info(f"Repository: {owner}/{repo}, Commit: {fix_sha}")

    # 获取 diff
    diff_content = get_commit_diff(commit_url)

    # 解析变更的 Java 文件
    changed_files = parse_changed_java_files(diff_content)

    if not changed_files:
        logger.warning("No Java files changed in this commit")

    # 创建目录结构
    if workdir:
        tmp = Path(workdir)
    elif dataset_dir:
        # 使用 dataset 目录，按序号和 owner/repo/commit
        dataset_base = Path(dataset_dir)
        dataset_base.mkdir(parents=True, exist_ok=True)

        # 如果有项目序号，添加到目录名前面
        if project_index is not None:
            dir_name = f"{project_index:03d}_{owner}_{repo}_{fix_sha[:8]}"
        else:
            dir_name = f"{owner}_{repo}_{fix_sha[:8]}"

        tmp = dataset_base / dir_name
        logger.info(f"Using dataset directory: {tmp}")
    else:
        tmp = Path(tempfile.mkdtemp(prefix="rca_optimized_"))

    after_dir = tmp / "after"
    before_dir = tmp / "before"
    after_dir.mkdir(parents=True, exist_ok=True)
    before_dir.mkdir(parents=True, exist_ok=True)

    # 下载所有变更文件的 after 版本
    logger.info("Downloading after versions...")
    for file_info in changed_files:
        file_path = file_info['path']
        status = file_info['status']

        # 删除的文件不需要下载 after 版本
        if status == 'D':
            logger.info(f"  Skipping deleted file: {file_path}")
            continue

        logger.info(f"  Downloading [{status}]: {file_path}")

        # 创建目录
        after_file = after_dir / file_path
        after_file.parent.mkdir(parents=True, exist_ok=True)

        # 下载文件
        content = download_file_from_github(owner, repo, fix_sha, file_path)

        if content is not None:
            after_file.write_text(content, encoding='utf-8')
            logger.debug(f"    ✓ Saved to {after_file}")
        else:
            logger.warning(f"    ✗ Failed to download: {file_path}")

    # 复制after到before
    logger.info("Copying after to before...")
    for file_info in changed_files:
        file_path = file_info['path']
        status = file_info['status']

        after_file = after_dir / file_path
        before_file = before_dir / file_path

        if after_file.exists():
            before_file.parent.mkdir(parents=True, exist_ok=True)
            before_file.write_text(after_file.read_text(encoding='utf-8'), encoding='utf-8')
        elif status == 'A':
            # 对于新增文件，after 目录中应该存在，如果不存在则记录警告
            logger.warning(f"New file {file_path} not found in after directory")

    # 初始化 git 仓库（before 目录）
    logger.info("Setting up git repository...")
    # setup_git_repo(before_dir)

    # 过滤 diff，只保留 Java 文件的部分
    logger.info("Filtering diff to only include Java files...")
    java_diff = filter_diff_for_java_files(diff_content)

    # 保存过滤后的 diff
    patch_file = tmp / "commit.patch"
    patch_file.write_text(java_diff, encoding='utf-8')

    logger.debug(f"Original diff size: {len(diff_content)} bytes")
    logger.debug(f"Filtered diff size: {len(java_diff)} bytes")

    # 使用 git apply -R 逆向应用 patch
    logger.info("Applying patch in reverse to get before version...")
    git_apply_success = False

    try:
        # 使用绝对路径避免相对路径问题
        abs_patch_file = patch_file.absolute()
        cmd = ['git', 'apply', '-R', '--whitespace=nowarn', str(abs_patch_file)]
        result = subprocess.run(cmd, cwd=before_dir, capture_output=True, text=True)

        if result.returncode != 0:
            # git apply 失败，记录错误
            logger.warning(f"⚠ git apply -R failed with return code {result.returncode}")
            logger.warning(f"STDERR: {result.stderr[:200]}")
            logger.warning("Will fallback to direct download method")
            git_apply_success = False
        else:
            logger.info("✓ Successfully generated before version using git apply -R")
            git_apply_success = True

    except Exception as e:
        logger.warning(f"⚠ Unexpected error applying patch: {e}")
        logger.warning("Will fallback to direct download method")
        git_apply_success = False

    # 回退方案: 如果 git apply 失败，直接从父提交下载 before 版本
    if not git_apply_success:
        logger.info("🔄 Fallback: Downloading before versions from parent commit")

        try:
            # 获取父提交 SHA
            parent_sha = get_parent_commit(owner, repo, fix_sha)

            # 清空 before 目录中的内容
            shutil.rmtree(before_dir)
            before_dir.mkdir(parents=True, exist_ok=True)

            # 只下载变更文件列表中的 before 版本（排除新增文件）
            download_before_versions_directly(owner, repo, parent_sha, changed_files, before_dir)

            # 清理 .git 目录，避免下次运行时 batch runner 误判目录完整性
            git_dir = before_dir / '.git'
            if git_dir.exists():
                shutil.rmtree(git_dir)
                logger.debug("Cleaned up .git directory in before/")

            logger.info("✓ Successfully downloaded before versions using fallback method")

        except Exception as e:
            logger.error(f"❌ Fallback also failed: {e}")
            raise RuntimeError(
                f"Both git apply and direct download failed.\n"
                f"git apply error: See logs above\n"
                f"Direct download error: {str(e)}"
            )

    # 保存元数据
    file_list = []
    for file_info in changed_files:
        file_entry = {
            "status": file_info['status'],
            "path": file_info['path']
        }
        # 如果是重命名，保存旧路径
        if file_info['status'] == 'R' and file_info.get('old_path'):
            file_entry['old_path'] = file_info['old_path']
        file_list.append(file_entry)

    metadata = {
        "fix_commit": fix_sha,
        "changed_files": file_list
    }

    (tmp / "shas.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )

    logger.info(f"✓ Optimized checkout complete:")
    logger.info(f"  Before: {before_dir}")
    logger.info(f"  After:  {after_dir}")
    logger.info(f"  Files:  {len(changed_files)} Java files")

    return before_dir, after_dir, tmp