# iScience 投稿稿件目录（`paper/iscience/`）

按 2026-11-12 核对的 iScience 作者须知（见 `docs/ISCIENCE_REQUIREMENTS.md`）和 `paperwrite` 写作流程（见 `docs/PAPER_STORY.md`）组织。官方 Word 和 LaTeX 模板见 <https://www.cell.com/information-for-authors/article-templates>；接收后由期刊排版流程转换。

- `main.tex`：完整 iScience 正文稿件（标题 113 字符 $\le 145$、Summary 138 词 $\le 150$、Introduction、7 节论断式 Results、Discussion、Resource Availability、Limitations of the Study、Acknowledgments、Author Contributions、Declaration of Interests、Generative AI 声明、主图 1–7 图注与图形摘要规格、主表 1–4、STAR Methods 含 Key Resources Table 在首部、补充材料标题与图注、References）。
- `supplement.tex`：配套补充材料（Tables S1–S7 均由 `results_summary/` JSON 程序化提取生成，零手工抄数；附 Figures S1–S6 图注）。
- `highlights.txt`：4 条无缩写 Highlights（79 / 82 / 80 / 83 字符，均 $\le 85$ 字符含空格）。
- `references.bib`：104 条逐条核验文献（正文引用 70 条；全部通过 `tests/test_references_bib.py` 与 `paper/refcheck/verification_log.md` 核验）。
- **图形摘要**：尚未绘制终稿文件；规格为精确 1200×1200 像素、300 dpi 正方形（TIFF、PDF 或 JPG），须用矢量/程序绘图制作，不得使用通用生成式图像工具。
- **结论溯源表**：见 `docs/CLAIMS.md`（每条结论与数字均映射至 `results_summary/` 或 `configs/` 文件路径、精确 JSON 键及 Git 提交号）。

旧稿归档于 `paper/main.tex` 和 `paper/rineng/`，本目录未沿用旧稿任何句子或旧数据。
