# ClassEval-Pro 三题 Demo

demo 默认选择 ClassEval_124、ClassEval_0、ClassEval_5，覆盖加粗、方法和字段的行内引用，以及代码示例。
默认扰动为 `extra_space_among_words`。原 demo 中的 `synonym_substitution`
在当前 Pro 前三题上触发了内容保护检查，因此未设为默认；可在 `settings.py` 中自行切换。
在 PyCharm 使用项目的 `.venv` 解释器，可依次直接运行：

1. `run_perturbations.py`：准备数据并执行扰动。
2. `validate_reference.py`：检查参考实现（可选，不调用模型）。
3. `run_generation.py`：调用代码生成模型，默认最多 6 次 API 请求。
4. `run_evaluation.py`：执行测试，生成指标 CSV。

也可从项目根目录运行：

```powershell
.\.venv\Scripts\python.exe scripts/classevalpro/run_perturbations.py
.\.venv\Scripts\python.exe scripts/classevalpro/validate_reference.py
.\.venv\Scripts\python.exe scripts/classevalpro/run_generation.py
.\.venv\Scripts\python.exe scripts/classevalpro/run_evaluation.py
```

在各脚本顶部直接修改 `MODE`：`demo` 优先选择上述三题，`full` 表示全部 300 题；
`TASK_LIMIT` 可填写正整数指定前 N 题，demo 超过三题时按数据集顺序补齐；`None` 按 MODE。所有步骤的 MODE、TASK_LIMIT、
RUN_ID 必须一致；自定义任务数应使用单独的 RUN_ID。

在 `run_perturbations.py` 中设置 `PERTURBATORS` 列表，例如
`["keyboard_typo", "extra_space_among_words"]`；`None` 表示所有 31 个自然语言条件和 6 个方法名条件。
`SCOPES` 选择 `["class"]`、`["method"]` 或 `["class", "method"]`。
在生成、评测脚本中分别设置 `CONDITIONS` 列表；新条件可单独生成、评测，
前提是已有相同实验的 original 基线。已有原始数据会核验后复用。

更改数据范围、扰动范围、模型或其他实验设置时使用新的 `RUN_ID`；默认拒绝覆盖已有输出。
如需重跑特定输出，设置对应脚本的 `OVERWRITE = True`。
评测脚本每次会根据已有结果重新生成 `summary.csv`。
demo 数据写入 `artifacts/pro_markdown_demo/`，full 默认写入 `artifacts/pro_classeval_full_300/`，与此前 100 题结果隔离。

同义词扰动需要 `.env` 中的 `NLPERTURBATOR_ROOT` 和相应 NLP 依赖。
生成步骤使用 `.env` 中的 `CODE_LLM_MODEL`、`CODE_LLM_API_KEY`、`CODE_LLM_BASE_URL`。
扰动条件及参数来自 `configs/classeval_pro_nl.yaml`，其两个 LLM 改写条件本身也可能收费。
若有效性检查拒绝扰动，生成步骤会停止；请先检查 JSONL 中的 `validation_errors`。
生成后查看 `metrics/summary.csv`，每个条件一行，包含官方类级、测试类级 Pass@k 和样本计数。旧版评测记录需要重新评测。
