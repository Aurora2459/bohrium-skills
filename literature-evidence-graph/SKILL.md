---
name: literature-evidence-graph
description: >-
  从一篇或多篇论文、PDF、JATS XML 或结构化段落构建可查询且证据可追溯的文献知识图谱；适用于科研实体关系抽取、跨篇别名归一、来源绑定、冲突保留、增量更新、GraphML 导出和实际图查询。尤其适用于给定 /input/case.json、task.md、corpus-manifest.json、primary-material.json 与 secondary-material.json 的双论文图谱任务。不要用于仅需单篇总结、普通文献综述或没有图谱、证据回溯和查询要求的问答。
---

# 文献证据图谱

## 目标与边界

把实际论文内容转换为可验证的节点、单来源关系断言和查询结果。语义抽取由 Agent 完成；随附脚本负责段落索引、结构/引文校验、真实查询和导出，不得把脚本输出描述为自动语义标注。

优先保证准确性与可回溯性，不以节点或边的数量为目标。不得使用常识补全论文未报告的实体、数值、样品、实验条件或因果关系。不得提交预制答案或将同篇论文的不同文件格式伪装成两篇论文。

## 执行流程

### 1. 读取合约并保存部分结果

1. 先完整读取 `/input/task.md`、`/input/case.json` 和实际输入清单，再读取 `references/graph-schema.md`。以原任务的 `output_contract` 为最高优先级；记录其全部必需字段、字段类型和嵌套要求，不用本 Skill 的推荐字段替代或删除原字段。
2. 在 `/app/work` 保存中间结果，在 `/app/output` 保存最终可编辑产物。尽早写入 `/app/output/result.json`：包含原始 `case_id`、全部 `output_contract` 必需字段和诚实的 `partial` 状态；尚无结果的字段使用合约允许的空值或空数组，并说明限制。随后增量完善，避免运行超时导致无交付。
3. 输入路径或文件名与上述默认不同时，以实际文件为准。缺少任务说明或材料时分别记录，不猜测内容。

### 2. 建立独立论文来源登记

1. 读取 `corpus-manifest.json`、`material.json`、逐篇 material JSON 及可用 XML。`material.json` 是汇总索引，不是第三篇论文；根级 `DOI/title/authors` 仅属于第一篇论文，不得回退填给第二篇。
2. 为每篇独立论文建立 `sources` 记录，采用 manifest 中各自的 `source_id`、DOI、题名、作者、来源哈希和许可证。通过 DOI、题名/作者及内容哈希交叉核对，排除“同一论文 JSON + Markdown/XML”造成的伪跨篇证据。元数据未提供时保留 `null` 并加入不确定性，不从其他论文复制。
3. 正文以逐篇 material 文件为主，汇总索引用于完整性核对；行内公式、上下标或线性化文本存疑时核对对应 publisher XML。没有 PDF 页码、图像像素、补充附件或底层数据时，不得推断或编造相应定位与数值。

### 3. 生成可核验的段落索引

将 `<skill-dir>` 替换为当前已加载 Skill 的实际目录，脚本路径始终相对于该目录解析，而非当前工作目录：

```bash
python <skill-dir>/scripts/kg_tool.py index \
  --source primary=/input/primary-material.json \
  --source secondary=/input/secondary-material.json \
  --output /app/work/source-index.json
```

`primary`、`secondary` 仅为示例；实际调用必须使用 manifest 的独立 `source_id`。可按实际文件增加 `--source`，XML 与 JSON 均可输入。同一论文多种格式只能作为同一 `source_id` 的核对来源，不得建立两个独立来源。

若索引脚本报“未找到段落”，检查真实 JSON 键名和 XML 结构，修复输入映射或采用可用解析工具；不得虚构 `paragraph_id`。索引失败但仍可部分完成时，明确哪些引文尚未通过脚本核验。

### 4. 阅读全文并构建图谱

1. 逐段阅读两篇正文，先处理第一篇并保存 `/app/work/primary-graph.json`，再加入第二篇形成最终 `/app/output/graph.json`。新增论文不得重排既有节点/边 ID；在 `change_records` 记录新增、保留、合并、拒绝合并和冲突。
2. 按 `references/graph-schema.md` 编写 `sources`、`nodes`、`edges`、`entity_resolution`、`conflicts`、`uncertainties` 和 `change_records`。图谱必须同时有两篇论文的实质节点/关系证据；若某篇确实没有任务相关结果，保留其已阅读来源与未提取原因，并将总体状态降为部分完成。
3. 每个实质节点与边均绑定 `evidence`。每条证据只能指向一个独立 `source_id`，JATS 正文证据必须含真实 `paragraph_id` 和原文连续短引。短引应足以支持该节点或关系，不做释义替换，不跨段拼接；合并节点可有多篇证据。
4. 节点名称保留论文表述，规范名与别名分开。区分通用概念与物理样品、模型实例、数据集实例、实验条件；后者默认论文内作用域。

### 5. 实体对齐与关系约束

1. **可合并**：同篇明确定义的全称/缩写、大小写或排版差异，以及有逐篇证据支持的同一通用概念。跨篇合并记录 `entity_resolution` 的双方表述、证据、依据和 `canonical_node_id`。
2. **不得合并**：仅字符串相似但对象、类型或作用域不同者；通用方法/材料术语相同的物理样品、模型实例、数据集或实验条件；同名不同对象。记录为 `rejected`；证据不足时为 `uncertain`，不得强迫每个别名合并。
3. **关系断言**：只建立原文明确支持且方向正确的关系。共现、引用、综述转述、提出假设和作者直接实验结果必须分别标为 `cooccurrence`（通常不建边）、`cited`、`hypothesized` 等，不得升级为直接验证。
4. **单边单来源**：一条边只承载一篇论文的一个关系断言及其条件；同一关系在另一篇论文出现时另建边。不得把不同论文的样本、条件和数值合成一条结论。
5. **比较与数值**：明确主体、比较对象、指标、方向、条件与单位，保持原文数值和限定词。`outperforms` 方向不得反转；未明确比较基线时不得推断。
6. **冲突**：相同或不同论文的结果不一致时保留各自边，建立 `conflicts` 记录并关联 `edge_ids`；除非原文明确解决，否则 `resolution` 为 `unresolved`。源内冲突也须保留。

### 6. 至少执行三个真实查询

先在 `/app/work/query-spec.json` 编写至少三个与实际图内容相关的查询，再运行：

```bash
python <skill-dir>/scripts/kg_tool.py query \
  --graph /app/output/graph.json \
  --spec /app/work/query-spec.json \
  --output /app/output/queries.json
```

查询应覆盖不同问题，例如跨篇概念查找、节点邻域/证据回溯、有向路径或按来源/谓词筛选关系。不得把计划查询冒充已执行查询。`queries.json` 必须由脚本实际生成，包含请求、执行状态、匹配节点/边、结果子图、完整证据及相关不确定性。无结果应保留为 `no_results` 并解释其含义，不得为显得成功而改造图数据。

### 7. 校验并修复

```bash
python <skill-dir>/scripts/kg_tool.py validate \
  --graph /app/output/graph.json \
  --source-index /app/work/source-index.json \
  --queries /app/output/queries.json \
  --output /app/output/validation.json
```

校验会检查 ID/端点、两篇来源覆盖、逐边单来源、实体合并约束、冲突与不确定性字段、至少三个执行结果，以及短引是否为对应 JATS 段落的连续子串。出现错误时修复图或证据后重新执行查询和校验；不得仅把错误从报告中删除。

### 8. 导出和最终交付

```bash
python <skill-dir>/scripts/kg_tool.py export \
  --graph /app/output/graph.json \
  --graphml /app/output/graph.graphml \
  --svg /app/output/graph.svg \
  --png /app/output/graph.png
```

GraphML 保留完整图谱：来源、对齐、冲突、不确定性与变更记录写入图级字段，`complete_graph_json` 另存完整序列化副本；SVG 为可编辑预览，PNG 为真实渲染预览。若 Matplotlib 不可用，仍交付 GraphML 与 JSON，记录预览未生成的原因并尝试运行环境已有的渲染工具，不声称文件已生成。

最终 `result.json` 必须满足原始 `output_contract`，并至少能定位 `graph.json`、`queries.json`、`validation.json`、GraphML 与实际生成的预览。状态、来源、不确定性及变更记录应反映真实运行。只有两篇来源均已处理、三个查询已执行、引文通过核验且合约字段齐全时才标记成功；否则标记部分完成或失败，并给出可人工接管的具体位置。

## 异常处理

- **材料缺失**：列出缺失文件及受影响输出，保留可用论文的部分图谱。
- **解析失败**：区分文件不存在、无文本层、结构不受支持和公式存疑；不得把失败文件当作无科研内容。
- **同名或别名歧义**：保留独立节点及 `rejected/uncertain` 决策，不按字符串强行合并。
- **证据冲突**：保留双方及来源，不删除不利结果，不擅自裁决。
- **查询无结果**：返回空子图和解释；区分“图中没有”与“论文明确否定”。
- **校验失败**：保留机器可读 `validation.json`，修复后重跑；无法修复时交付部分结果。

## 最小调用示例

以下为**合成接口示例，不是正式案例答案**：输入为两篇含 JATS 段落的 JSON，先执行上述 `index`，再按规范写入 `graph.json`，用包含 `find`、`neighbors`、`evidence` 三项的 `query-spec.json` 执行查询，最后执行 `validate` 与 `export`。示意输出应包含 `case_id`、`status`、`graph.json`、`queries.json`、`validation.json`、`sources`、`uncertainties`、`change_records`；真实运行必须采用原案例的字段名与内容。
