# ClassEval-Pro Markdown 扰动迁移

这是独立、显式启用的扩展。原 `classeval-perturbator` 命令、ClassEval 配置与已有实现保持不变。
新入口为 `python -m classeval_perturbator.pro`，复用既有扰动算法、模型客户端和测试子进程。

## 数据与输出

- 固定上游提交：`6ec785c7068e0e7d36374e2890ebf473f88dd306`。
- 数据：`data/classeval_pro/raw/data.json`，300 条；同目录保存来源、SHA256、MIT 许可证。
- 如需重新获取：`.\.venv\Scripts\python.exe scripts/fetch_classeval_pro.py`。
- 默认配置 `configs/classeval_pro.yaml`：前三题、本地确定性空格条件，不需要外部扰动库或模型 API。
- 全量配置 `configs/classeval_pro_full.yaml`：默认前 100 题、原项目 31 个自然语言条件。
- 默认输出 `artifacts/pro_demo/`；full 默认输出 `artifacts/pro_full_100/`。
- `--limit N` 会追加 `_limitN` 到 run_id，避免覆盖另一规模的结果；0 表示全部。

在项目根目录运行以下命令。`prepare`、`perturb`、`validate-reference` 不调用代码生成模型；
但全量配置的 `rephrasing_sentence`、`declarative_to_interrogative` 扰动本身会调用付费 API。

## 不调用 API 的入门验证

```powershell
.\.venv\Scripts\python.exe -m classeval_perturbator.pro prepare
.\.venv\Scripts\python.exe -m classeval_perturbator.pro perturb
.\.venv\Scripts\python.exe -m classeval_perturbator.pro validate-reference
```

检查完整 300 题的 Markdown 适配（仍然只使用本地空格操作）：

```powershell
.\.venv\Scripts\python.exe -m classeval_perturbator.pro --limit 0 prepare
.\.venv\Scripts\python.exe -m classeval_perturbator.pro --limit 0 perturb
.\.venv\Scripts\python.exe -m classeval_perturbator.pro --limit 0 validate-reference
```

`pro_whitespace_smoke` 仅验证适配与链路，不等同于 NLPerturbator 的正式空格变换。

## 复用正式扰动算法

沿用已有 `.env` 中的 `NLPERTURBATOR_ROOT` / `NLAUGMENTER_ROOT`。
先选单个无需模型 API 的条件验证，再扩展条件：

```powershell
.\.venv\Scripts\python.exe -m classeval_perturbator.pro --config configs/classeval_pro_full.yaml prepare
.\.venv\Scripts\python.exe -m classeval_perturbator.pro --config configs/classeval_pro_full.yaml perturb --names extra_space_among_words
```

仅需要部分算子时可复制独立配置，或使用 `--names name1,name2`。
支持六种 recode_func_rename_* 条件。生成前会用原参考实现与原测试、改名后的参考实现与对应测试进行验证。失败记录标记 invalid，需检查 validation_errors。

## 代码生成与评测

生成阶段沿用 `CODE_LLM_MODEL`、`CODE_LLM_API_KEY`、`CODE_LLM_BASE_URL`。
下列命令会进行真实模型调用；本次迁移验证没有运行真实模型生成。

```powershell
.\.venv\Scripts\python.exe -m classeval_perturbator.pro generate --condition original,pro_whitespace_smoke
.\.venv\Scripts\python.exe -m classeval_perturbator.pro evaluate --condition original,pro_whitespace_smoke
.\.venv\Scripts\python.exe -m classeval_perturbator.pro metrics
```

全量正式条件则在每条命令中指定 `--config configs/classeval_pro_full.yaml`，
将条件改为已生成的名称，如 `original,extra_space_among_words`。
同一 run 不要改变数据版本、模型或采样参数；改变实验设置时使用新的 run_id。
原始和扰动样本使用相同提示模板，只传 skeleton，不传测试或参考答案。
这是本项目统一的 Holistic 提示，不是逐字复现上游官方提示。

## 扰动规则

1. 仅识别类级 `# Purpose` 正文、`# Methods` 中方法级 `- **Purpose**:` 正文。
2. `scopes: [class, method]` 可改为仅类或仅方法。
3. 使用原文字符偏移回填，不重新渲染 Markdown；签名、Fields、Parameters、Returns、
   Implementation Notes、代码围栏和示例保持原文。
4. 局部字符、空格、重复等算子通过分段保留 Markdown 标记，允许行内代码文字发生扰动；同义词、词形、语法及时态改写使用分段保护行内代码。
5. LLM 改写按原片段提示并检查受保护内容和 Markdown 标记；同义词 ReCode 使用占位符核验。回译直接使用模型输出，不做保护内容或 Markdown 完整性检查，记录变化以供审查。
6. 每个 Purpose 片段独立处理。某片段失败时保留其原文，其他成功片段仍保留；partial、failed_segments 和 skipped_fragments 记录部分成功及无候选片段。无成功修改且存在失败的任务标记 invalid。

结构与词法保护不是语义等价证明。同义词替换、回译及 LLM 改写的正式实验仍需抽样审核。
参考实现只参与离线测试；提取器不读取参考代码来补充提示。

## 结果与指标

- `manifest.json`：数据版本、哈希、配置、条件及识别覆盖率。
- `description.json`：原文片段、偏移、类/方法归属，便于审核。
- `datasets/perturbed/*.jsonl`：原始/扰动 Markdown、valid/applicable/changed、错误与逐片段差异。
- `evaluation/reference.json`：参考实现执行报告；任一失败会使验证命令返回非零状态。
- `evaluation/<condition>.json`：生成代码的测试执行结果。
- `metrics/summary.csv`：每个条件一行，按官方口径计算类级和测试类级的 success、partial success Pass@1/3/5 和平均 Pass@1。partial success 包含完全成功。
- `data_count`、`evaluated_count`、`perturbation_success_count` 等列说明样本数量。
- `protected_change_observed_count` 表示有变化观测元数据的任务数量，`protected_unchanged_count` 表示其中保护词和字面量计数未变。它不是保护策略成功率，不能证明语义未变。原始数据和旧格式缺少观测时不计入。
- 每题样本不足时对应 Pass@k 留空；函数级指标按官方代码对测试类聚合，不是生成类的逐方法正确率。旧版评测记录必须重新评测。

正式采集前先检查参考验证结果。不要将原始参考实现也无法通过的任务失败解释为模型错误。
本实现不会修改原始测试来追求全通过，也不会自动删除失败任务；筛选需要独立记录。
执行环境沿用项目现有子进程隔离及超时机制，不构成完整安全沙箱。

Pro 回译按完整 Purpose 执行，不因 360 字符阈值跳过。英→德及德→英生成长度上限由 `configs/classeval_pro_nl.yaml` 的 `max_length` 控制，默认为 1024 token。超过模型输入位置上限会记录错误。原 ClassEval 继续使用原有上游规则。

## 开发验证

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check src/classeval_perturbator/pro.py src/classeval_perturbator/pro_markdown.py tests/test_pro.py scripts/fetch_classeval_pro.py
```

新增测试覆盖原文往返、保护区、代码围栏、非法改写回退、随机状态、成对统计以及
模拟模型响应到真实 unittest 执行的完整链路。
