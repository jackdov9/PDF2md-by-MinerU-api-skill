# mineru-pdf-reader

[**🇨🇳 中文**](README_zh.md) | [**🇺🇸 English**](README.md)

---

A Skill designed for AI Agents (such as Claude Code, Cursor, Gemini CLI, Codex, and Antigravity) to automatically call the official API of [MinerU](https://github.com/opendatalab/MinerU) when reading user-provided PDF documents. It converts PDFs into clean, durable Markdown directories (`<stem>_md/<stem>.md` + `images/`) ready for both human reading and multimodal AI inspection.

Through this workflow, LLM context token consumption is significantly reduced, and the agent can **accurately read charts, tables, and complex layouts** instead of losing visual information as with plain-text PDF extractors.

## Features

- 🚀 Automatically convert PDF to structured Markdown (`<stem>_md/<stem>.md`)
- 🖼️ Extract images into `images/` and sequentially rename them (`img_001.<ext>`, `img_002.<ext>`, ...) in document order
- ♻️ Reuse existing local conversions automatically (pass `--force` to re-parse)
- 📦 Zero third-party Python dependencies (Python 3.7+ standard library only)
- 📉 Retain tables, formulas, and complex layout information
- 🤖 Seamless integration into cross-platform Agent workflows with structured stdout manifests

## Prerequisites

1. A MinerU API Token from [mineru.net](https://mineru.net). **Note: The token is used to authenticate your account with the MinerU API. It is valid for 90 days, after which a new token must be created (renewal is not supported).**
2. Python 3.7+ installed (no `pip install` required).

## Installation

1. Clone this repository into your Agent's `skills` directory using the matching Skill folder name `mineru-pdf-reader`:

   ```bash
   git clone https://github.com/lilyuan258/PDF2md-by-MinerU-api-skill.git mineru-pdf-reader
   ```

2. Configure the environment variable `MINERU_API_TOKEN` as a **persistent system/user environment variable** so your AI Agent can read it from any working directory:

   - **Windows**: Search for "Environment Variables" in the Start menu -> Edit the system environment variables -> Environment Variables -> Add a new User variable named `MINERU_API_TOKEN` with your token.
   - **Linux/macOS**: Add the following line to your shell profile (e.g., `~/.bashrc`, `~/.zshrc`):
     ```bash
     export MINERU_API_TOKEN="your_token_here"
     ```
     Then run `source ~/.bashrc` or `source ~/.zshrc` to apply the changes.

   *(Optional)* If you run behind a local proxy with a self-signed TLS certificate, you can pass `--insecure` to the script or set `export MINERU_INSECURE=1`.

## Using as an Agent Skill

Place or symlink the `mineru-pdf-reader` folder in your Agent's `skills` directory. When you ask the Agent to read, summarize, or analyze a `.pdf` file, it will automatically follow `SKILL.md` to run `scripts/convert_pdf.py`, read `<stem>.md`, and inspect every extracted image under `images/`.

> **Note**: The complete workflow is defined in `SKILL.md`.
>
> 💡 **Pro Tip**: Explicitly mentioning the skill or asking the agent to inspect all figures helps guarantee full multimodal image reading on complex papers.

## Running Manually

You can also run the converter script standalone:

```bash
python3 scripts/convert_pdf.py <pdf_path> [-o <output_dir>] [--force] [--insecure]
```

Examples:

```bash
# Default output: ./sample_md/sample.md + ./sample_md/images/img_001.jpg ...
python3 scripts/convert_pdf.py ./sample.pdf

# Custom output directory
python3 scripts/convert_pdf.py ./sample.pdf -o ./custom_output

# Force re-conversion even if ./sample_md/sample.md already exists
python3 scripts/convert_pdf.py ./sample.pdf --force
```

### Output Layout

```text
<pdf_dir>/
├── sample.pdf
└── sample_md/
    ├── sample.md
    └── images/
        ├── img_001.jpg
        └── img_002.png
```

## License

MIT License.
