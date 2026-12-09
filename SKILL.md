---
name: mineru-pdf-reader
description: Use this skill whenever the user asks to read, parse, summarize, translate, extract information from, or analyze one or more local PDF files (.pdf), especially when the document contains figures, charts, tables, formulas, or complex layouts. It converts each PDF via the MinerU API into durable Markdown (<stem>_md/<stem>.md) with sequentially named images (images/img_001.<ext>, ...), reuses existing converted outputs automatically, and guides full multimodal reading of the Markdown and every extracted image.
---

# MinerU PDF Reader

本 Skill 用于将本地 PDF 文件通过 [MinerU](https://mineru.net) 官方 API 转换为结构化的 Markdown 文档与图片，再结合文本与图像完整回答用户问题。

**核心动机与优势 (Core Motivation & Advantage):**
传统的纯文本 PDF 提取容易丢失图表、公式和复杂表格结构。本工作流将 PDF 转换为可长期留存的 `<stem>_md/` 目录（包含 `<stem>.md` 与 `images/`），让 AI Agent 能够**同时读取高质量 Markdown 排版和所有本地图片**，准确理解图表细节与完整版面信息。

## 工作流 (Workflow)

对于用户提供的每一个 `.pdf` 文件，按以下步骤执行：

1. **定位目标 PDF 文件**：确认用户要处理的 `.pdf` 文件路径（例如 `papers/attention.pdf`）。
2. **定位转换脚本**：转换脚本位于本 Skill 目录下的 `scripts/convert_pdf.py`（与此 `SKILL.md` 同级的 `scripts/convert_pdf.py`）。执行命令前，先确定该脚本在当前系统中的绝对路径。
3. **运行转换脚本**：
   - 默认命令（自动输出到 PDF 同级目录的 `<stem>_md/`，若已存在 `<stem>.md` 则自动复用缓存）：
     ```bash
     python3 "<skill_dir>/scripts/convert_pdf.py" "<pdf_path>"
     ```
     （在未提供 `python3` 命令的 Windows 环境下可使用 `python`。）
   - 可选参数：
     - `-o "<output_dir>"` / `--output "<output_dir>"`：指定自定义输出目录。
     - `--force`：当用户明确要求重新解析已转换过的 PDF 时强制重新调用 API。
     - `--insecure`：当用户处于自签名本地代理导致 SSL 校验失败时跳过证书校验。
   - 处理多个 PDF 时，逐个对每个 `.pdf` 文件运行脚本；默认规则会自动为每个文件创建独立的 `<stem>_md/` 目录。
4. **解析脚本输出清单**：脚本退出码为 `0` 后，会在标准输出末尾打印结构化结果清单：
   ```text
   STATUS: converted   # 或 cached
   OUTPUT_DIR: /abs/path/to/<stem>_md
   MARKDOWN: /abs/path/to/<stem>_md/<stem>.md
   IMAGES (N):
   - /abs/path/to/<stem>_md/images/img_001.jpg
   - /abs/path/to/<stem>_md/images/img_002.png
   ```
   如果脚本返回非零退出码，请检查标准错误输出并向用户说明原因（例如缺失 `MINERU_API_TOKEN` 或网络异常），不要继续假设文件已生成。
5. **读取 Markdown 与全部图片（强制视觉）**：转换或命中缓存后，**绝对不能只读取 `<stem>.md`**。你必须：
   - 使用你的文件读取工具读取清单中给出的 `<stem>.md` 文件；
   - 使用你的文件/图片读取工具，**逐一读取清单 `IMAGES` 中列出的每一张图片**（位于 `<output_dir>/images/` 目录下，按文档出现顺序命名为 `img_001.<ext>`、`img_002.<ext>` 等）。如果未看到清单，先列出 `<output_dir>/images/` 目录并读取其中的全部图片文件。
   - 只有显式读取了这些图片文件，你才能真正“看到”图表内容，切勿跳过。
6. **完成用户需求**：综合 `<stem>.md` 的正文、表格结构以及已读取的全部图片内容，准确、完整地回答用户请求。

## 重要指令 (Critical Instructions)

- **不要跳过转换直接用纯文本工具粗读 PDF**：处理本地 `.pdf` 前，必须先运行 `scripts/convert_pdf.py`（若此前已转换过，脚本会自动复用本地 `<stem>_md/` 结果而不会重复消耗额度）。
- **强制多模态读取策略**：无论本次是新转换（`STATUS: converted`）还是复用缓存（`STATUS: cached`），只要 `IMAGES` 数量大于 `0`，你都必须使用文件/图片读取工具主动读取**每一张**提取出的图片。若没有实际读取图片，即违背本 Skill 的核心工作流。
- **零第三方依赖**：`scripts/convert_pdf.py` 仅依赖 Python 3.7+ 标准库，无需安装任何第三方包。首次远程解析需要读取系统环境变量 `MINERU_API_TOKEN`；若脚本提示缺失该环境变量，请提醒用户配置后重试。
