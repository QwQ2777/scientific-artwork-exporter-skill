# 科研绘图·规范导出与文件检查 Skill 提交说明

**Skill 名称**：`scientific-artwork-exporter`（S06：科研绘图｜规范导出与文件检查）

---

## 一、好任务（问题定义、场景边界与科研价值）

期刊投稿与出版交付阶段，科研图即使在作图环境中预览正常，也极易在导出环节触发退修或印刷故障：

1. **精确物理尺寸与边缘裁切的两难矛盾**：盲目使用 `bbox_inches="tight"` 会破坏期刊规定的精确物理版面尺寸（如单栏 85 mm / 双栏 170 mm），而不做边距校正又容易导致边缘坐标轴标签、总标题或外部图例被裁切。
2. **格式特定规范陷阱**：TIFF 需严格满足原生 DPI、RGB/CMYK/灰度色彩空间、LZW/Deflate 压缩与去透明通道；矢量 PDF/EPS 需保证 TrueType 字体嵌入（`fonttype=42` 而非 Type 3 点阵字）、矢量图元保留、极细线宽（含刻度线 `markeredgewidth`）不低于印刷下限，且 EPS 及部分印刷 PDF 严禁残留半透明对象。
3. **虚假预检与分辨率造假风险**：部分流程仅凭导出参数“默认成功”填写报告，或通过改写 DPI 文件头/插值放大低分辨率内嵌位图冒充高分辨率，无法满足科研出版的真实性与可追溯性要求。

**能力边界**：本 Skill 从已有提供 `make_figure()` 的 Python 作图脚本和技术要求 JSON 进入，负责按规范导出 TIFF/PDF/EPS 并对磁盘真实文件逐项预检；**不新增科研数据分析、不修改原始科学数据、不伪造外部商业软件兼容性测试、亦不以改写 DPI 头或插值放大冒充恢复原生高分辨率细节**。

---

## 二、好作品（Skill 架构、脚本分工与核验规则）

本提交包全部为纯 UTF-8 文本文件，完整覆盖从输入盘点、规范导出到独立真实性验真的全链路：

1. **6 阶段执行规范（`SKILL.md`）与技术细则（`references/export_preflight_spec.md`）**：
   - 明确 64 请求 / 900 秒预算下的执行步骤、异常处理矩阵与真实性披露规范，并提供 `requirements_template.json`、`preflight_template.json` 与 `result_contract_template.json` 三套可复用模板及最小合成示例（`examples/synthetic_export_case/`）。
2. **三大核心脚本（`scripts/`）**：
   - `scripts/inspect_export_case.py`：只读快照 `/input/` 并计算 SHA-256，解析 `case.json`、`output_contract`、技术要求 JSON 与暴露 `make_figure()` 的作图脚本，并探测容器内的 Python 库与系统 CLI 工具（`PIL`、`matplotlib`、`gs`、`pdftoppm` 等）。
   - `scripts/export_artwork.py`（严格遵循题面契约 `export_artwork.py <要求.json> <作图脚本.py> <输出目录>`）：
     - **多规范配置兼容解析**：统一解析 `mm`/`cm`/`in` 尺寸、DPI、色彩空间、TIFF 压缩、字体嵌入、矢量保留、透明度、最小线宽与文件大小上限。
     - **精确物理尺寸 + 零边缘裁切回流**：锁定 `fig.set_size_inches(w, h)`，导出前用 `fig.get_tightbbox(renderer)` 实测溢出并在不改变画布物理尺寸的前提下依次通过 `tight_layout` 与多轮坐标轴仿射内缩消除边缘裁切。
     - **全图元线宽提升与矢量保真透明度压平**：通过 `fig.findobj()` 遍历全图所有 Artist（含图例色块、误差棒、脊线及刻度 `Line2D` 的 `markeredgewidth`），将低于下限的细线提升至 `min_linewidth_pt`，并在禁止透明时将 `alpha < 1` 按背景色代数混色压平为不透明纯矢量（保留平滑视觉过渡且彻底消除 PDF `/ca`/`/CA`/`/SMask` 与 EPS 透明警告）。
     - **真实磁盘文件回读预检（`preflight.json`）**：
       - **TIFF**：用 Pillow 重新打开并完整解码像素，实读 TIFF 标签 `256/257/282/283/296/259` 计算真实 DPI、物理毫米尺寸、颜色模式、压缩方式、透明通道及非空白像素方差；若图内含 `AxesImage` 位图，实测其原生有效 PPI 并如实报告。
       - **PDF**：直接解析二进制 `%PDF-`/`%%EOF`、`/MediaBox` 物理尺寸、`/BaseFont`/`/Subtype`/`/FontFile*` 字体嵌入状态，并解压 FlateDecode 内容流实测矢量绘图指令数、线宽 `w` 最小值、色彩算子与透明度对象。
       - **EPS**：直接解析 `%!PS-Adobe ... EPSF` 头与尾、`%%HiResBoundingBox`/`%%BoundingBox` 物理尺寸、嵌入字体声明、矢量算子及 `setlinewidth` 最小值。
       - 报告逐项输出 `required`、`measured`、`pass`、`method` 与汇总 `all_pass`，并附 `honesty_disclosure` 明确列出实际执行过的工具及**未在容器内测试的外部商业软件**。
   - `scripts/preflight_check.py`：独立 10 项不变量（`E1`–`E10`）审核器，重新读取磁盘导出文件并与 `preflight.json` 的实测值及 SHA-256 交叉比对（拦截伪造或过期预检报告），同时校验 `result.json` 与 `case.json -> output_contract`。

---

## 三、好效果（离线合成自测验证与已知限制）

> **诚实说明**：以下验证全部基于提交前在隔离临时目录中运行的**本地离线合成自测**（`scripts/run_self_test.py` + `examples/synthetic_export_case/`），不代表官方在线评测集成绩。

运行 `python3 -B scripts/run_self_test.py` 全部 6 组自测通过：

1. **TIFF RGB 300 DPI LZW 规范导出（Test 1 — PASS）**：精确导出 `120 × 62 mm`、`300 DPI`、RGB、LZW 压缩、无透明通道、线宽 `>= 0.5 pt` 的 TIFF 及合规 `result.json`，`preflight.json` `all_pass=True` 且 `preflight_check.py` **10/10 PASS**。
2. **TIFF CMYK 600 DPI Deflate 规范导出（Test 2 — PASS）**：精确导出 `85 × 55 mm`、`600 DPI`、4 通道 CMYK、Deflate 压缩 TIFF，实读 TIFF 标签验证 **10/10 PASS**。
3. **矢量 PDF 导出与内容流实测（Test 3 — PASS）**：精确导出 `170 × 75 mm` 矢量 PDF，二进制与 FlateDecode 内容流实测确认 1553 个矢量操作、Type 42（`CIDFontType2`/`Type0`）字体嵌入、无 Type 3 点阵字、透明度对象 `has_transparency=False`、流内实测最小线宽 `>= 0.5 pt`，**10/10 PASS**。
4. **矢量 EPS 导出与 PostScript 实测（Test 4 — PASS）**：精确导出 `140 × 68 mm` 矢量 EPS，自动代数压平 12 处半透明对象且无 PostScript 透明告警，实测 `%%HiResBoundingBox`、Type 42 字体嵌入与 `setlinewidth >= 0.6 pt`，**10/10 PASS**。
5. **低分辨率内嵌位图诚实告警验证（Test 5 — PASS）**：构造包含 `48×48` 低分辨率 `imshow()` 的作图脚本在 300 DPI 下导出，脚本未伪造高分细节，准确计算并标记 `embedded_raster_native_ppi` `pass=False` 与 `all_pass=False`。
6. **对抗性伪造 `preflight.json` 检出（Test 6 — PASS）**：人工篡改 `preflight.json` 中的 `file_sha256` 与 `physical_size_mm` 后，`preflight_check.py --strict` 准确在 `E8`（`preflight_json_schema_and_truthfulness`）拦截报错。
7. **测试驱动发现并修复的实际缺陷**：离线实测先后暴露并修复了三处真实工程细节——图例句柄色块透明度遗漏（改用 `fig.findobj()` 全树压平）、刻度线宽存储在 `Line2D.markeredgewidth` 而非 `linewidth`（已同步提升）、以及 Matplotlib 3.11 EPS 以 `end\nshowpage` 结尾而非 `%%EOF`（已兼容解析）；同时对导出的 3 组视觉预览图完成人工检查，确认无边缘裁切、科学符号（`μM`、`± SD`、`ΔT = 37 °C`）完整清晰。
8. **已知限制**：当测试要求为 **PDF/EPS 输出 CMYK 色彩空间** 且运行容器未安装 Ghostscript（`gs`）时，Matplotlib 原生 PDF/EPS 后端无法直接写入 `DeviceCMYK`，此时本 Skill 会在 `preflight.json` 中如实报告 `color_mode` 未通过并说明环境缺少 `gs`，绝不谎报通过；此外容器内未运行 Adobe Illustrator / Acrobat 等外部商业软件，报告对此作显式披露。
