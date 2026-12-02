# 图谱与查询数据规范

本规范是内部推荐模式；原案例 `output_contract` 始终优先。所有 JSON 使用 UTF-8。以下标识与内容均为**合成接口示例**，不得复制为正式案例结果。

## 1. `source-index.json`

由 `kg_tool.py index` 生成：

```json
{
  "schema_version": "1.0",
  "sources": [{"source_id": "paper_a", "path": "/input/a.json", "paragraph_count": 1}],
  "paragraphs": [
    {"source_id": "paper_a", "paragraph_id": "p1", "section": "Methods", "text": "Exact source text."}
  ]
}
```

`paragraph_id` 是组织方 JATS 段落标识，不是 PDF 页码。索引只是定位工具，科研语义仍需回到实际正文判断。

## 2. `graph.json`

顶层字段：

| 字段 | 类型 | 要求 |
|---|---|---|
| `schema_version` | string | 推荐 `1.0` |
| `case_id` | string | 与输入案例完全一致 |
| `status` | string | `success`、`partial` 或 `failed`，与原合约枚举冲突时遵循原合约 |
| `sources` | array | 至少两篇独立论文的来源记录 |
| `nodes` | array | 规范科研实体；每节点至少一条证据 |
| `edges` | array | 单论文、单关系断言；每边至少一条证据 |
| `entity_resolution` | array | 合并、拒绝合并和不确定决策 |
| `conflicts` | array | 源内或跨篇冲突；无冲突为空数组 |
| `uncertainties` | array | 未报告、解析限制、歧义与无结果边界 |
| `change_records` | array | 增量新增、保留、合并、拒绝与冲突记录 |

### 2.1 来源

```json
{
  "source_id": "paper_a",
  "doi": null,
  "title": "Synthetic paper A",
  "authors": [],
  "content_hash": null,
  "license": null,
  "material_path": "/input/a.json"
}
```

DOI、题名、作者、哈希和许可证只能来自该篇论文的实际元数据。未知值用 `null` 或空数组，并加入不确定性；不得从根级第一篇元数据或另一篇论文复制。

### 2.2 证据

```json
{
  "source_id": "paper_a",
  "paragraph_id": "p1",
  "quote": "Exact source text.",
  "locator_type": "jats_paragraph",
  "section": "Methods"
}
```

`quote` 必须是对应段落经 Unicode 与空白规范化后的连续子串，不得拼接不相邻句子。元数据节点确有必要时可用 `locator_type: "metadata_field"`、`field` 和原始字段短引，此时 `paragraph_id` 为 `null`；科研实体和关系不得借此规避正文证据。

### 2.3 节点

```json
{
  "id": "n_0001",
  "label": "Method A",
  "entity_type": "method",
  "aliases": ["MA"],
  "scope": "general_concept",
  "description": "Source-bounded description, not external knowledge.",
  "evidence": [
    {"source_id": "paper_a", "paragraph_id": "p1", "quote": "Method A (MA)", "locator_type": "jats_paragraph"}
  ]
}
```

推荐 `entity_type`：`researcher`、`material`、`method`、`task`、`metric`、`conclusion`、`sample`、`model`、`dataset`、`condition`、`paper`、`other`。可依据原任务扩展，但类型语义须一致。

推荐 `scope`：

- `general_concept`：可跨篇对齐的通用方法、材料、任务或指标概念；
- `physical_sample`：特定物理样品；
- `model_instance`：特定训练或配置的模型实例；
- `dataset_instance`：特定数据集或划分实例；
- `experimental_condition`：特定实验条件组合；
- `paper_specific`：仅在单篇论文语境成立的结论或其他对象。

跨篇通用概念合并后，节点 `evidence` 应包含双方来源。论文特定对象不得因名称相同而升级为通用概念。

### 2.4 边

```json
{
  "id": "e_0001",
  "subject": "n_0001",
  "predicate": "uses",
  "object": "n_0002",
  "context": {"condition": "As stated in the source", "metric": null, "value": null, "unit": null},
  "assertion_mode": "author_direct",
  "evidence_strength": "direct",
  "evidence": [
    {"source_id": "paper_a", "paragraph_id": "p2", "quote": "Method A uses Material B.", "locator_type": "jats_paragraph"}
  ]
}
```

一条边的全部证据只能来自一个 `source_id`。多篇论文支持相似关系时建立多条边，并保留各自上下文。若同篇多个段落共同支持一条断言，可保留同来源多条证据，但每条均须真实必要。

推荐谓词：`uses`、`evaluates`、`measures`、`reports`、`compares`、`outperforms`、`supports`、`contradicts`、`has_condition`、`has_value`、`derived_from`、`related_to`。`related_to` 仅在原任务允许且有明确关系证据时使用，不能代替更具体谓词。

`assertion_mode` 推荐值：

- `author_direct`：作者在本研究报告的直接观察或计算；
- `author_interpretation`：作者对本研究结果的解释；
- `cited`：对他人工作的转述；
- `hypothesized`：假设、可能性或未来工作；
- `inferred`：原文明示的推断，不能表示 Agent 自行推断；
- `not_reported`：仅用于不确定性记录，通常不建边。

`evidence_strength` 推荐 `direct`、`interpretive`、`secondary`、`speculative`。强度描述证据类型，不是对论文质量的评分。

### 2.5 实体对齐

```json
{
  "candidate_id": "er_0001",
  "left": {"source_id": "paper_a", "text": "Method A", "paragraph_id": "p1"},
  "right": {"source_id": "paper_b", "text": "method a", "paragraph_id": "p9"},
  "decision": "merged",
  "basis": "exact_concept_name",
  "object_scope": "general_concept",
  "canonical_node_id": "n_0001",
  "rationale": "Both passages define the same general method name; no instance merge is implied.",
  "evidence": [
    {"source_id": "paper_a", "paragraph_id": "p1", "quote": "Method A", "locator_type": "jats_paragraph"},
    {"source_id": "paper_b", "paragraph_id": "p9", "quote": "method a", "locator_type": "jats_paragraph"}
  ]
}
```

`decision` 为 `merged`、`rejected` 或 `uncertain`。`basis` 推荐 `explicit_alias`、`explicit_same_instance`、`exact_concept_name`、`curated_synonym`、`normalized_name_only`、`conflicting_identity`、`insufficient_evidence`。

约束：

- 跨篇 `normalized_name_only` 不足以直接合并；需原文定义、兼容类型和语境形成 `exact_concept_name` 或明确同义依据。
- `physical_sample`、`model_instance`、`dataset_instance`、`experimental_condition` 只有原文明确指认同一个体时才能以 `explicit_same_instance` 跨篇合并。
- `merged` 必须指向存在的 `canonical_node_id`；`rejected/uncertain` 不得借合并节点隐式合并。
- 被拒绝或不确定的候选也须保留理由与双方证据。

### 2.6 冲突、不确定性和变更

```json
{
  "conflicts": [
    {"conflict_id": "c_0001", "edge_ids": ["e_0001", "e_0002"], "description": "Different reported direction under different conditions.", "resolution": "unresolved"}
  ],
  "uncertainties": [
    {"uncertainty_id": "u_0001", "kind": "not_reported", "description": "The second paper does not report the requested unit.", "affected_node_ids": [], "affected_edge_ids": ["e_0002"]}
  ],
  "change_records": [
    {"change_id": "ch_0001", "action": "add", "target_ids": ["n_0003"], "source_id": "paper_b", "reason": "Added while reading the second paper."},
    {"change_id": "ch_0002", "action": "retain", "target_ids": ["n_0001"], "source_id": null, "reason": "Existing identifier retained during incremental update."}
  ]
}
```

`action` 推荐 `add`、`retain`、`merge`、`reject_merge`、`conflict`、`update`。变更记录针对真实处理过程，不伪造时间、评分或平台状态。

## 3. 查询接口

`query-spec.json`：

```json
{
  "queries": [
    {"query_id": "q_0001", "question": "Which nodes mention Method A?", "type": "find", "parameters": {"text": "Method A", "entity_type": "method"}},
    {"query_id": "q_0002", "question": "What does Method A use?", "type": "neighbors", "parameters": {"node_id": "n_0001", "direction": "out", "predicate": "uses"}},
    {"query_id": "q_0003", "question": "What evidence supports this relation?", "type": "evidence", "parameters": {"node_ids": [], "edge_ids": ["e_0001"]}}
  ]
}
```

支持类型：

- `find`：`text` 对规范名和别名执行不区分大小写的子串查找，可加 `entity_type`；
- `neighbors`：`node_id`，可选 `direction: in/out/both` 与 `predicate`；
- `paths`：`start_node_id`、`end_node_id`，可选 `max_depth`（默认 4）、`directed`（默认 true）与 `max_paths`（默认 20）；
- `filter_edges`：可选 `subject`、`object`、`predicate`、`source_id`、`assertion_mode`，至少提供一个筛选条件；
- `evidence`：`node_ids` 与/或 `edge_ids`，返回完整记录和证据。

实际生成的 `queries.json` 含 `queries` 数组。每项含 `engine: "kg_tool.py"`、`execution_status: "success" | "no_results"`、请求参数、匹配 ID、`subgraph.nodes`、`subgraph.edges` 和 `uncertainties`。子图节点和边保留完整证据，不只返回名称。`no_results` 必须同时具有空匹配 ID 数组和空子图，不保留种子节点充作结果。

GraphML 的图级字段分别保存 `sources`、`entity_resolution`、`conflicts`、`uncertainties`、`change_records`，`complete_graph_json` 保存完整原始 JSON，以避免只导出节点和边而丢失来源及变更语义。节点别名、描述和边证据强度也分别导出。

## 4. 最小结果检查

成功交付前应同时满足：

1. 两篇独立来源均有实质证据覆盖，且未混用根级元数据；
2. 所有节点/边 ID 唯一，端点存在，每条边只有一个来源；
3. 所有 JATS 短引通过对应段落的连续子串校验；
4. 合并决策有依据，实例未因通用术语相同而合并；
5. 至少三个查询由脚本实际执行并返回完整证据子图；
6. 冲突、未报告项、解析限制与变更记录未丢失；
7. `result.json` 保留原 `output_contract` 的全部字段与真实 `case_id`，文件路径指向实际存在的产物。
