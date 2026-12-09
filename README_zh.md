# mineru-pdf-reader

[**🇺🇸 English**](README.md) | [**🇨🇳 中文**](README_zh.md)

---

这是一个为 Claude Code、Cursor、Gemini CLI、Codex、Antigravity 等 AI Agent 设计的 Skill，用于在阅读用户提供的 PDF 文档时，自动调用 [MinerU](https://github.com/opendatalab/MinerU) 官方 API，将 PDF 转换为既适合人工长期留存阅读、又方便 AI 多模态理解的 Markdown 文档目录（`<stem>_md/<stem>.md` + `images/`）。

通过这个工作流，不仅可以显著减少大模型的上下文 Token 消耗，更重要的是能够让 AI **准确阅读图表、公式和复杂排版结构**，避免传统纯文本 PDF 提取导致的关键信息丢失。

## 特性

- 🚀 自动将 PDF 转换为结构化 Markdown（`<stem>_md/<stem>.md`）
- 🖼️ 自动提取图片至 `images/` 子目录，并按文档出现顺序重命名为 `img_001.<ext>`、`img_002.<ext>`...
- ♻️ 默认自动复用已转换的本地结果（需要重新解析时传入 `--force`）
- 📦 纯 Python 3.7+ 标准库实现，**零第三方依赖**，开箱即用
- 📉 完整保留表格、公式与复杂版面信息
- 🤖 跨平台兼容，输出结构化清单以便 Agent 完整读取全部图片

## 前置条件

1. 拥有 [MinerU](https://mineru.net) 官方 API Token。**注意：Token 用于验证你调用 MinerU API 时的账户身份，有效期 90 天，到期后需重新创建（不支持续期）。**
2. 安装 Python 3.7+（无需执行 `pip install`）。

## 安装

1. 将本项目克隆到 Agent 的 `skills` 目录下，并将目录名对齐为 `mineru-pdf-reader`：

   ```bash
   git clone https://github.com/lilyuan258/PDF2md-by-MinerU-api-skill.git mineru-pdf-reader
   ```

2. 配置环境变量：
   将你的 API Token 设置为环境变量 `MINERU_API_TOKEN`。**请将其配置为系统/用户级的持久环境变量**，这样当 AI Agent 在任何工作目录被唤醒时，都能自动读取到该 Token（注意 Token 90 天到期后需重新申请更新）。

   - **Windows**：在开始菜单搜索“环境变量” -> 编辑系统环境变量 -> 环境变量 -> 新建用户变量，变量名为 `MINERU_API_TOKEN`，变量值为你的 Token。
   - **Linux/macOS**：将以下命令添加到终端配置文件（例如 `~/.bashrc`、`~/.zshrc`）：
     ```bash
     export MINERU_API_TOKEN="your_token_here"
     ```
     然后运行 `source ~/.bashrc` 或 `source ~/.zshrc` 使其生效。

   *（可选）* 如果处于自签名本地代理环境导致 SSL 校验报错，可在手动运行时加 `--insecure`，或配置环境变量 `export MINERU_INSECURE=1`。

## 作为 Agent Skill 使用

将 `mineru-pdf-reader` 文件夹放入或软链接到你的 Agent 的 `skills` 目录中。当你要求 Agent 阅读、总结或分析 `.pdf` 文件时，Agent 会自动按 `SKILL.md` 指引运行 `scripts/convert_pdf.py`，读取生成的 `<stem>.md` 与 `images/` 中的全部图片。

> **注意**：完整的转换与多模态读取流程定义在 `SKILL.md` 中。
>
> 💡 **使用技巧**：在复杂论文分析场景下，适当提示 Agent“调用 mineru-pdf-reader 并查看全部图表”，可进一步确保所有图片都被充分解读。

## 手动运行脚本

您也可以独立运行转换脚本：

```bash
python3 scripts/convert_pdf.py <pdf_path> [-o <output_dir>] [--force] [--insecure]
```

示例：

```bash
# 默认输出到 PDF 同级目录：./sample_md/sample.md 及 ./sample_md/images/img_001.jpg ...
python3 scripts/convert_pdf.py ./sample.pdf

# 指定自定义输出目录
python3 scripts/convert_pdf.py ./sample.pdf -o ./custom_output

# 忽略已有缓存，强制重新解析
python3 scripts/convert_pdf.py ./sample.pdf --force
```

### 输出目录结构

```text
<pdf_dir>/
├── sample.pdf
└── sample_md/
    ├── sample.md
    └── images/
        ├── img_001.jpg
        └── img_002.png
```

## 许可证

MIT License.
