#!/usr/bin/env python3
"""Convert a PDF file to Markdown and sequentially named images via MinerU API.

Uses only the Python standard library (zero third-party dependencies).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import ssl
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

API_BASE = "https://mineru.net/api/v4"
CDN_HOST = "cdn-mineru.openxlab.org.cn"
OSS_HOST = "mineru.oss-cn-shanghai.aliyuncs.com"

REQUEST_TIMEOUT = 60
UPLOAD_TIMEOUT = 300
DOWNLOAD_TIMEOUT = 60
DOWNLOAD_RETRIES = 5
POLL_INTERVAL = 5
POLL_TIMEOUT = 1800

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg"}

# Matches either Markdown image links ![alt](target "optional title")
# or HTML <img ... src="target"> tags in order of appearance.
IMAGE_REF_PATTERN = re.compile(
    r"(?P<md_prefix>!\[[^\]]*\]\(\s*)(?P<md_target><[^>]+>|[^\s)]+)(?P<md_suffix>[^)]*\))"
    r"|(?P<html_prefix><img\b[^>]*?\bsrc\s*=\s*)(?P<html_quote>[\"'])(?P<html_target>[^\"']+)(?P=html_quote)",
    re.IGNORECASE,
)


def is_insecure_enabled(cli_flag: bool) -> bool:
    if cli_flag:
        return True
    env_val = os.environ.get("MINERU_INSECURE", "").strip().lower()
    return env_val in {"1", "true", "yes"}


def build_ssl_context(insecure: bool) -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    if insecure:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _is_ssl_error(exc: BaseException) -> bool:
    if isinstance(exc, ssl.SSLError):
        return True
    reason = getattr(exc, "reason", None)
    return isinstance(reason, ssl.SSLError)


def _format_network_error(prefix: str, exc: BaseException, insecure: bool) -> str:
    msg = f"{prefix}: {exc}"
    if not insecure and _is_ssl_error(exc):
        msg += " (提示: 若处于自签名本地代理环境，可尝试添加 --insecure 或设置 MINERU_INSECURE=1)"
    return msg


def api_request_json(
    url: str,
    headers: Dict[str, str],
    ssl_ctx: ssl.SSLContext,
    payload: Optional[Dict] = None,
    timeout: int = REQUEST_TIMEOUT,
) -> Dict:
    data = None
    method = "GET"
    req_headers = dict(headers)
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        req_headers["Content-Type"] = "application/json"
        method = "POST"

    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    with urllib.request.urlopen(req, context=ssl_ctx, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
    return json.loads(raw)


def upload_pdf_file(
    upload_url: str,
    pdf_file: Path,
    ssl_ctx: ssl.SSLContext,
    timeout: int = UPLOAD_TIMEOUT,
) -> int:
    file_size = pdf_file.stat().st_size
    with open(pdf_file, "rb") as f:
        # Set an empty Content-Type explicitly so urllib.request does not auto-inject
        # "application/x-www-form-urlencoded", which breaks OSS presigned PUT signatures.
        req = urllib.request.Request(
            upload_url,
            data=f,
            headers={
                "Content-Length": str(file_size),
                "Content-Type": "",
            },
            method="PUT",
        )
        with urllib.request.urlopen(req, context=ssl_ctx, timeout=timeout) as resp:
            return resp.getcode()


def download_file_with_retry(
    url: str,
    dest_path: Path,
    ssl_ctx: ssl.SSLContext,
    retries: int = DOWNLOAD_RETRIES,
    timeout: int = DOWNLOAD_TIMEOUT,
) -> bool:
    # Prefer OSS mirror when CDN host is present to avoid common local proxy failures,
    # falling back to the original URL if mirror attempts fail.
    candidate_urls: List[str] = []
    if CDN_HOST in url:
        candidate_urls.append(url.replace(CDN_HOST, OSS_HOST))
    candidate_urls.append(url)

    for candidate in candidate_urls:
        for attempt in range(1, retries + 1):
            try:
                req = urllib.request.Request(
                    candidate,
                    headers={"User-Agent": "Mozilla/5.0"},
                )
                with urllib.request.urlopen(req, context=ssl_ctx, timeout=timeout) as resp:
                    with open(dest_path, "wb") as out_f:
                        shutil.copyfileobj(resp, out_f)
                return True
            except Exception as exc:
                print(
                    f"下载重试 {attempt}/{retries} 失败 ({candidate}): {exc}",
                    file=sys.stderr,
                )
                if attempt < retries:
                    time.sleep(2)
    return False


def _normalize_zip_path(path_str: str) -> str:
    cleaned = path_str.strip()
    if cleaned.startswith("<") and cleaned.endswith(">"):
        cleaned = cleaned[1:-1].strip()
    cleaned = cleaned.replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned


def _resolve_zip_member(raw_target: str, image_entries: List[str]) -> Optional[str]:
    norm = _normalize_zip_path(raw_target)
    if not norm or norm.startswith(("http://", "https://", "data:", "#")):
        return None

    # 1. Exact path match
    for entry in image_entries:
        if _normalize_zip_path(entry) == norm:
            return entry

    # 2. Path suffix match on directory boundary (e.g. auto/images/a.jpg vs images/a.jpg)
    suffix = "/" + norm
    for entry in image_entries:
        if _normalize_zip_path(entry).endswith(suffix):
            return entry

    # 3. Basename match
    target_name = Path(norm).name
    if target_name:
        for entry in image_entries:
            if Path(entry).name == target_name:
                return entry

    return None


def extract_and_rewrite_archive(
    zip_path: Path,
    output_dir: Path,
    pdf_stem: str,
) -> Tuple[Path, List[Path]]:
    """Extract Markdown and valid images from a MinerU ZIP archive.

    Writes `<output_dir>/<pdf_stem>.md` and sequentially renamed images under
    `<output_dir>/images/img_NNN.<ext>` ordered by first appearance in Markdown.
    """
    with zipfile.ZipFile(zip_path) as zf:
        valid_infos = [
            info
            for info in zf.infolist()
            if not info.is_dir() and not info.filename.startswith("__MACOSX/")
        ]

        md_entry = next(
            (info.filename for info in valid_infos if info.filename.lower().endswith(".md")),
            None,
        )
        if not md_entry:
            raise ValueError("解析结果归档中未找到 Markdown (.md) 文件。")

        image_entries = [
            info.filename
            for info in valid_infos
            if Path(info.filename).suffix.lower() in IMAGE_EXTENSIONS
        ]

        md_content = zf.read(md_entry).decode("utf-8")

        assigned: Dict[str, str] = {}
        ordered_members: List[Tuple[str, str]] = []

        def assign_name(member: str) -> str:
            if member not in assigned:
                idx = len(ordered_members) + 1
                ext = Path(member).suffix.lower()
                rel_path = f"images/img_{idx:03d}{ext}"
                assigned[member] = rel_path
                ordered_members.append((member, rel_path))
            return assigned[member]

        def replace_ref(match: re.Match) -> str:
            if match.group("md_target") is not None:
                raw_target = match.group("md_target")
                member = _resolve_zip_member(raw_target, image_entries)
                if not member:
                    return match.group(0)
                new_rel = assign_name(member)
                return f"{match.group('md_prefix')}{new_rel}{match.group('md_suffix')}"

            raw_target = match.group("html_target")
            member = _resolve_zip_member(raw_target, image_entries)
            if not member:
                return match.group(0)
            new_rel = assign_name(member)
            quote = match.group("html_quote")
            return f"{match.group('html_prefix')}{quote}{new_rel}{quote}"

        rewritten_md = IMAGE_REF_PATTERN.sub(replace_ref, md_content)

        # Append any remaining unreferenced image files in deterministic sorted order.
        for member in sorted(image_entries):
            if member not in assigned:
                assign_name(member)

        output_dir.mkdir(parents=True, exist_ok=True)
        images_dir = output_dir / "images"
        if images_dir.exists():
            shutil.rmtree(images_dir)

        saved_images: List[Path] = []
        if ordered_members:
            images_dir.mkdir(parents=True, exist_ok=True)
            for member, rel_path in ordered_members:
                dest = output_dir / rel_path
                with open(dest, "wb") as img_f:
                    img_f.write(zf.read(member))
                saved_images.append(dest.resolve())

        md_path = (output_dir / f"{pdf_stem}.md").resolve()
        with open(md_path, "w", encoding="utf-8") as md_f:
            md_f.write(rewritten_md)

    return md_path, saved_images


def collect_existing_images(output_dir: Path) -> List[Path]:
    images_dir = output_dir / "images"
    if not images_dir.is_dir():
        return []
    return sorted(
        p.resolve()
        for p in images_dir.iterdir()
        if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS
    )


def print_manifest(
    status: str,
    output_dir: Path,
    md_path: Path,
    image_paths: List[Path],
) -> None:
    print(f"STATUS: {status}")
    print(f"OUTPUT_DIR: {output_dir.resolve()}")
    print(f"MARKDOWN: {md_path.resolve()}")
    print(f"IMAGES ({len(image_paths)}):")
    for img_path in image_paths:
        print(f"- {img_path.resolve()}")


def resolve_output_dir(pdf_file: Path, output_arg: Optional[str]) -> Path:
    if output_arg:
        return Path(output_arg).expanduser().resolve()
    return (pdf_file.parent / f"{pdf_file.stem}_md").resolve()


def convert_pdf_to_markdown(
    pdf_path: str,
    output_dir: Optional[str] = None,
    force: bool = False,
    insecure: bool = False,
) -> bool:
    pdf_file = Path(pdf_path).expanduser().resolve()
    if not pdf_file.is_file():
        print(f"错误: PDF 文件不存在: {pdf_path}", file=sys.stderr)
        return False

    resolved_out = resolve_output_dir(pdf_file, output_dir)
    md_path = (resolved_out / f"{pdf_file.stem}.md").resolve()

    if md_path.is_file() and not force:
        existing_images = collect_existing_images(resolved_out)
        print_manifest("cached", resolved_out, md_path, existing_images)
        return True

    token = os.environ.get("MINERU_API_TOKEN", "").strip()
    if not token:
        print(
            "错误: 环境变量 MINERU_API_TOKEN 未设置。请在系统中配置您的 MinerU API Token。",
            file=sys.stderr,
        )
        return False

    use_insecure = is_insecure_enabled(insecure)
    ssl_ctx = build_ssl_context(use_insecure)
    headers = {"Authorization": f"Bearer {token}"}

    print(f"1. 正在获取上传链接: {pdf_file.name} ...")
    try:
        res_data = api_request_json(
            f"{API_BASE}/file-urls/batch",
            headers=headers,
            ssl_ctx=ssl_ctx,
            payload={
                "files": [{"name": pdf_file.name, "data_id": "pdf_task"}],
                "model_version": "vlm",
            },
        )
        if "data" not in res_data or not res_data["data"].get("file_urls"):
            print(f"错误: 获取上传链接失败: {res_data}", file=sys.stderr)
            return False

        batch_id = res_data["data"]["batch_id"]
        upload_url = res_data["data"]["file_urls"][0]
    except Exception as exc:
        print(_format_network_error("错误: 获取上传链接失败", exc, use_insecure), file=sys.stderr)
        return False

    print("2. 正在上传 PDF 到云端 ...")
    try:
        status_code = upload_pdf_file(upload_url, pdf_file, ssl_ctx)
        if status_code not in (200, 201):
            print(f"错误: 上传失败，状态码: {status_code}", file=sys.stderr)
            return False
    except Exception as exc:
        print(_format_network_error("错误: 上传文件失败", exc, use_insecure), file=sys.stderr)
        return False

    print("3. 正在云端进行解析 (这可能需要几分钟，请耐心等待) ...")
    poll_start = time.monotonic()
    full_zip_url: Optional[str] = None
    try:
        while True:
            res_data = api_request_json(
                f"{API_BASE}/extract-results/batch/{batch_id}",
                headers=headers,
                ssl_ctx=ssl_ctx,
            )
            results = res_data.get("data", {}).get("extract_result")
            if not results:
                print(f"错误: 查询状态异常: {res_data}", file=sys.stderr)
                return False

            task_info = results[0]
            state = task_info.get("state")

            if state == "done":
                full_zip_url = task_info.get("full_zip_url")
                if not full_zip_url:
                    print("错误: 解析完成，但未找到结果下载链接。", file=sys.stderr)
                    return False
                break

            if state == "failed":
                err_msg = task_info.get("err_msg") or "未知原因"
                print(f"错误: 云端解析任务失败 ({err_msg})。", file=sys.stderr)
                return False

            elapsed = time.monotonic() - poll_start
            if elapsed >= POLL_TIMEOUT:
                print(
                    f"错误: 云端解析等待超时 (已超过 {POLL_TIMEOUT} 秒，当前状态: {state})。",
                    file=sys.stderr,
                )
                return False

            print(f"当前状态: {state}，等待 {POLL_INTERVAL} 秒后重试...")
            time.sleep(POLL_INTERVAL)
    except Exception as exc:
        print(_format_network_error("错误: 查询解析状态失败", exc, use_insecure), file=sys.stderr)
        return False

    print("4. 解析完成，正在下载并提取结果 ...")
    try:
        with tempfile.TemporaryDirectory(prefix="mineru_pdf_") as tmp_dir:
            zip_path = Path(tmp_dir) / "result.zip"
            if not download_file_with_retry(full_zip_url, zip_path, ssl_ctx):
                print("错误: 下载解析结果失败。", file=sys.stderr)
                return False

            saved_md, saved_images = extract_and_rewrite_archive(
                zip_path, resolved_out, pdf_file.stem
            )
    except Exception as exc:
        print(f"错误: 提取解析结果失败: {exc}", file=sys.stderr)
        return False

    print_manifest("converted", resolved_out, saved_md, saved_images)
    return True


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Convert a PDF file to Markdown and images using the MinerU API (stdlib only)."
    )
    parser.add_argument("pdf_path", help="Path to the input PDF file.")
    parser.add_argument(
        "-o",
        "--output",
        dest="output_dir",
        default=None,
        help="Output directory path (default: <pdf_dir>/<pdf_stem>_md).",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Force re-conversion even if the output Markdown already exists.",
    )
    parser.add_argument(
        "--insecure",
        action="store_true",
        help="Disable SSL certificate verification (for self-signed local proxies).",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    ok = convert_pdf_to_markdown(
        pdf_path=args.pdf_path,
        output_dir=args.output_dir,
        force=args.force,
        insecure=args.insecure,
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
