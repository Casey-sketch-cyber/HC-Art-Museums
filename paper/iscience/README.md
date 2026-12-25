# iScience 投稿稿件（`paper/iscience/`）

中英文各一版，逐段对应。用的是 Cell Press 官方 LaTeX 模板 v1.10（文档类、页边距、作者格式、行号和参考文献样式都照模板），只加了表格和网址换行的宏包；中文版另加 `xeCJK`。

| 文件 | 内容 |
|---|---|
| `main.tex` / `main_zh.tex` | 正文：摘要、引言、结果、讨论、资源可用性、图注、主表、STAR 方法、参考文献 |
| `supplement.tex` / `supplement_zh.tex` | 补充材料 Document S1：图 S1–S3、表 S1–S20 |
| `highlights.txt` / `highlights_zh.txt` | 4 条要点 |
| `figures/{en,zh}/` | 主图 1–8、补充图 S1–S3、图形摘要（SVG 入库；PDF 和 PNG 由脚本导出，不入库） |
| `figures/src/` | 图 1 和图形摘要的可编辑 SVG 模板和中英文标签 |
| `tables/{en,zh}/` | 全部表格，由脚本生成，不要手改 |
| `references.bib` | 104 条核验过的文献，正文引用 48 条 |
| `numbered.bst`、`numcompress.sty` | 官方模板自带的参考文献样式 |

## 重新生成

在仓库根目录运行：

```bash
python scripts/v2/paper/paper_data.py          # 从 results_summary/ 汇总出 results_summary/S5.3/paper_numbers.json
python scripts/v2/paper/make_tables.py         # 全部表格
python scripts/v2/paper/make_figures.py        # 图 2-8 和 S1-S3
python scripts/v2/paper/build_diagrams.py      # 图 1 和图形摘要，需要 Edge 或 Chrome
python scripts/v2/paper/claims.py              # docs/CLAIMS.md
python scripts/v2/paper/check_manuscript.py --report   # 数字、引用、中英文对应和可读性检查

cd paper/iscience
tectonic main.tex && tectonic supplement.tex && tectonic main_zh.tex && tectonic supplement_zh.tex
```

中文版用 XeTeX 类引擎编译（Tectonic 或 `xelatex`），需要系统里有微软雅黑和楷体。用 `xelatex` 时，参考文献要另跑一次 `bibtex`。

## 投稿前要补的内容

稿件里用方括号标出，都要由作者提供：作者姓名和单位、主要联系人、基金和致谢、作者贡献、利益声明、AI 使用声明的确认、数据和代码的存档 DOI。仓库还需要选一个许可证。

期刊要求见 `docs/ISCIENCE_REQUIREMENTS.md`，故事和术语见 `docs/PAPER_STORY.md`，数字出处见 `docs/CLAIMS.md`。
