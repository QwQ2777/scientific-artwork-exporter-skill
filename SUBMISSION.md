# 科研绘图·规范导出与文件检查 Skill 提交说明

**Skill 名称**：`scientific-artwork-exporter`（S06：科研绘图｜规范导出与文件检查）

---

## 一、好任务（问题定义、场景边界与科研价值）

期刊投稿与出版交付阶段，科研图即使在作图环境中预览正常，也极易在导出环节触发退修或印刷故障：

1. **精确物理尺寸与边缘裁切的两难矛盾**：盲目使用 `bbox_inches="tight"` 会破坏期刊规定的精确物理版面尺寸（如单栏 85/89 mm、双栏 170/183 mm 或仅给 `width_mm + max_height_mm` 的比例约束），而不做边距校正又容易导致边缘坐标轴标签、总标题或图例被裁切。
2. **格式与字体/符号特定规范陷阱**：TIFF 需严格满足原生 DPI、RGB/CMYK/灰度色彩空间、LZW/Deflate 压缩与去透明通道；矢量 PDF/EPS 需保证 TrueType 字体嵌入（`fonttype=42` 而非 Type 3 点阵字，且不能被作图脚本里的 `plt.style.use()` 覆盖还原）、特殊符号与中文字符无缺字（无 `□□□`）、矢量图元保留、极细线宽（含刻度线 `markeredgewidth`）不低于印刷下限，且 EPS 及部分印刷 PDF 严禁残留半透明对象（含数组 alpha 散点与半透明图例框）。
3. **虚假预检与分辨率造假风险**：部分流程仅凭导出参数“默认成功”填写报告，或通过改写 DPI 文件头/插值放大低分辨率内嵌位图冒充高分辨率，无法满足科研出版的真实性与可追溯性要求。

**能力边界**：本 Skill 从已有提供 `make_figure()` 的 Python 作图脚本和技术要求 JSON 进入，负责按规范导出 TIFF/PDF/EPS 并对磁盘真实文件逐项预检；**不新增科研数据分析、不修改原始科学数据、不伪造外部商业软件兼容性测试、亦不以改写 DPI 头或插值放大冒充恢复原生高分辨率细节**。

---

## 二、好作品（Skill 架构、脚本分工与核验规则）

本提交包全部为纯 UTF-8 文本文件，完整覆盖从输入盘点、规范导出到独立真实性验真的全链路：

1. **5 阶段执行规范（`SKILL.md`）与技术细则（`references/export_preflight_spec.md`）**：
   - 明确动态解析 `SKILL_DIR`、优先核查 `case.json`/`task.md`/`output_contract`（含按需向交付目录复制独立 `export_artwork.py` 及多目标批量导出处理）、64 请求 / 900 秒预算下的执行步骤、异常处理矩阵与真实性披露规范，并附三套可复用模板及最小合成示例。
2. **根目录独立导出引擎 + 辅助脚本分工**：
   - `export_artwork.py`（直接置于 Skill 根目录，同时由 `scripts/export_artwork.py` 兼容转发，严格遵循题面契约 `export_artwork.py <要求.json> <作图脚本.py> <输出目录>`）：
     - **多规范配置兼容解析**：统一解析 snake_case/camelCase、嵌套对象（`fonts`、`color`、`dimensions_mm`、`limits` 等）、字符串布尔（`"false"`/`"forbidden"`/`"flatten"`）及带单位数值（`"89mm"`/`"0.5pt"`/`"5 MB"`），支持仅给定 `width_mm` + `max_height_mm` 时的等比缩放。
     - **作图脚本健壮加载与样式防覆盖**：支持 pyplot 与面向对象 `Figure()`（自动挂载 `FigureCanvasAgg`）、临时切换至作图脚本目录以兼容相对路径数据读取，并在 `make_figure()` 执行后及 `savefig()` 前强制重新锁回 `pdf.fonttype=42` / `ps.fonttype=42`（防止 `plt.style.use()` 回退为 Type 3）。
     - **真实字形表缺字检测与符号保全**：利用 Matplotlib 内置 `FT2Font.get_charmap()` 扫描全部可见 `Text` 对象，对希腊字母/数学符号/上下标（`α β μ Δ ± °C CO₂ ≤ →`）与中文自动绑定覆盖 100% 字形的 `.ttf` 字体（PDF/EPS Type 42 严格避开 `.ttc` 集合）。
     - **精确物理尺寸 + 布局引擎感知零裁切回流**：锁定目标物理尺寸，若 `fig.get_tightbbox(renderer)` 存在溢出，按需解绑 `constrained_layout` 并对坐标轴、总标题与图注执行仿射内缩，同时保持画布物理尺寸精确不变。
     - **全图元线宽提升、数组 alpha 透明度压平与矢量灰度/CMYK**：`fig.canvas.draw()` 前后双轮提升线宽与刻度 `markeredgewidth`；支持标量及数组 `alpha`（安全清除 `_alpha` 数组避免 Matplotlib `ValueError`）代数压平；支持矢量 PDF/EPS Rec.709 灰度转换及 Ghostscript（若容器可用）CMYK 转换；未锁定压缩方式且超体积上限时自动尝试无损 TIFF Deflate 优化。
     - **真实磁盘文件回读预检（`preflight.json`）**：对 TIFF（Pillow 实读像素与标签 `259/282/283/296`）、PDF（二进制头尾、`/MediaBox`、`FlateDecode` 流、`/DeviceCMYK` 与 `pypdf`/`pdffonts`/`pdftoppm` 交叉校验）和 EPS（`%!PS-Adobe ... EPSF`、`%%HiResBoundingBox`、字体与 `setlinewidth` 实测）逐项输出简洁准确的 `required`/`measured`/`pass`/`method` 与汇总 `all_pass`，并对真实照片/显微内嵌位图实测原生有效 PPI（同时避免误判小型 2D 数值相关性热图），附显式 `honesty_disclosure`。
   - `scripts/inspect_export_case.py`：Phase 0 只读快照 `/input/` 并计算 SHA-256，识别嵌套/camelCase/内联配置与 `make_figure()` 脚本，探测容器库与 CLI 工具。
   - `scripts/preflight_check.py`：独立 10 项不变量（`E1`–`E10`）审核器，重新读取磁盘导出文件并与 `preflight.json` 实测值及 SHA-256 交叉比对，校验 `result.json` 与 `output_contract`。

---

## 三、好效果（离线合成自测验证与已知限制）

> **诚实说明**：以下验证全部基于提交前在隔离临时目录中运行的**本地离线合成自测**（`scripts/run_self_test.py` + `examples/synthetic_export_case/`），不代表官方在线评测集成绩。

运行 `python3 -B scripts/run_self_test.py` 全部 **10 组自测通过**：

1. **Test 1 — PASS**：根目录 `export_artwork.py` 导出 TIFF（RGB、300 DPI、LZW、`120 × 62 mm`、线宽 `>= 0.5 pt`）+ `result.json`，`preflight.json` `all_pass=True` 且 `preflight_check.py` **10/10 PASS**。
2. **Test 2 — PASS**：兼容入口 `scripts/export_artwork.py` 导出 TIFF（CMYK、600 DPI、Deflate、`85 × 55 mm`），实读标签验证 **10/10 PASS**。
3. **Test 3 — PASS**：矢量 PDF（`170 × 75 mm`、Type 42 嵌入字体、无 Type 3、透明度压平、矢量流与最小线宽实测），**10/10 PASS**。
4. **Test 4 — PASS**：矢量 EPS（`140 × 68 mm`、自动透明度压平、Type 42 字体、实测 `setlinewidth >= 0.6 pt`），**10/10 PASS**。
5. **Test 5 — PASS（复杂配置 + 样式重置 + constrained_layout）**：使用 camelCase、带单位字符串（`"89mm"`/`"0.5pt"`/`"5 MB"`）、字符串布尔 `"transparency": "forbidden"`、嵌套 `"fonts"`、仅给定 `widthMm + maxHeightMm`，且 `make_figure()` 内部调用 `plt.style.use('default')` 与 `constrained_layout=True`，成功保留 Type 42 字体嵌入、等比缩放高度（`<= 50 mm`）、零透明与零误判裁切，**10/10 PASS**。
6. **Test 6 — PASS（OOP `Figure()` + 数组 alpha + 特殊科学符号）**：不经 `pyplot` 直接构造 `Figure()`，绘制逐点数组 `alpha` 散点及 `α → β`、`°C`、`ΔT ± 0.5`、`CO₂`、`μmol·m⁻²·s⁻¹`、`p ≤ 0.01` 标签，自动挂载 `FigureCanvasAgg`、安全压平数组 alpha 且 `glyph_coverage` **100% PASS**（`10/10 PASS`）。
7. **Test 7 — PASS（矢量灰度 PDF）**：指定 `color_mode: "grayscale"` 导出矢量 PDF，实测内容流零 RGB 色彩算子，**10/10 PASS**。
8. **Test 8 — PASS（小型数值热图防误判）**：10×10 相关性矩阵热图（`imshow(..., interpolation='nearest')`）以 300 DPI TIFF 正常通过（`all_pass=True`），不会被误判为低分辨率照片。
9. **Test 9 — PASS（低分辨率内嵌显微图诚实告警）**：包含 `48×48×3` 低分辨率位图的脚本在 300 DPI 导出时未谎称高分细节，准确报告 `embedded_raster_native_ppi` `pass=False` 与 `all_pass=False`。
10. **Test 10 — PASS（对抗性伪造报告拦截）**：篡改 `preflight.json` 的 `file_sha256` 与 `physical_size_mm` 后，`preflight_check.py --strict` 准确在 `E8` 拦截报错。
11. **测试驱动发现并修复的实际缺陷**：本轮 10 组测试直接捕获并修复了 Matplotlib 在数组 `alpha` 的 `Collection` 上调用 `artist.set_alpha(1.0)` 触发 `ValueError: The truth value of an array with more than one element is ambiguous` 的底层缺陷（先安全重置 `artist._alpha = None` 后再置为 `1.0`），并修复了 `plt.style.use()` 重置 `pdf.fonttype`、OOP `Figure()` 缺少 Agg 画布、`constrained_layout` 忽略 `set_position` 及字符串布尔参数误判等问题。
12. **已知限制**：当测试要求为 **PDF/EPS 输出 CMYK 色彩空间** 且运行容器未安装 Ghostscript（`gs`）时，Matplotlib 原生 PDF/EPS 后端无法直接写入 `DeviceCMYK`，此时本 Skill 会在 `preflight.json` 中如实报告 `color_mode` 未通过并说明环境缺少 `gs`，绝不谎报通过；此外容器内未运行 Adobe Illustrator / Acrobat 等外部商业软件，报告对此作显式披露。
