# Step 3 VALIDATE 详细

> 静态校验(含 ECharts 离线内联门禁) + runtime 真渲染 + assistant_message 规则 + 数据嵌入 + JS 库白名单


```bash
# 先内联 ECharts: 把 <head> 的 <!--__ECHARTS_INLINE__--> 占位替换为本地 vendor 库 assets/echarts.min.js
# (离线执行, sha256 校验, 原子写, 幂等; 已内联过再跑不会重复写入; 已有 CDN 标签会直接报错)
python scripts/html_report.py --embed-echarts <output.html>
# 再校验: 默认 runtime=best-effort:静态 + 无头浏览器真渲染(检测到可用的 Chrome/Chromium 时自动跑,约 +7s)
# 不可用时自动降级为纯静态;可用 --runtime off / required 显式控制
python scripts/html_report.py --validate-html <output.html>
```

静态校验项:

| 检查 | 报错时怎么修 |
|---|---|
| `html` | 补 DOCTYPE / `</html>` / charset |
| `json` | 嵌入 JSON 不可解析或有 NaN/Infinity → 用 `df.replace([np.inf,-np.inf], np.nan).fillna(0)` 后再 `json.dumps` |
| `js` | `<script>` 块语法错 → 看报错位置单点修(常见: 多余 `]` / 末尾少 `)`) |
| `echarts` | 用了 echarts.* 但缺内联 vendor 块 / 有 CDN 外链 / 占位符 `<!--__ECHARTS_INLINE__-->` 残留 / vendor 块被篡改或伪造或晚于 init → 按报错跑 `--embed-echarts` 重新内联、删除 CDN 标签、把 vendor 块放到 init 之前 |
| `dom_ids` | `echarts.init(getElementById('X'))` 用的 X 没对应 div → 加 `<div id="X">` 或改 init 的 id |
| `fstring` | HTML 含 `{var:.2f}` / `${var}` 残留 → 改 `.replace("__PLACEHOLDER__", value)`,不要 f-string 拼含 `{}` 的 JS/CSS |
| `numeric_literal` | HTML 文本有 `Infinity` / 裸 `NaN` → `df.replace([np.inf,-np.inf], np.nan).fillna(0)` 或显示 "—" |
| `echarts_empty_data` | ECharts `series.data=[]/null/undefined` → 数据准备失败,补数据或改用合理默认值 |

runtime 真渲染信号(无头浏览器真打开 HTML 跑):

| 信号 | 报错时怎么修 |
|---|---|
| `[pageerror]` | JS 运行时错(如 `ReferenceError: X is not defined`) → X 是哪里来的,检查模板变量是否真渲染到 HTML;Sankey DAG cycle → 数据里去掉循环路径 |
| `[console.error]` | 资源加载失败 → 报告必须完全自包含: ECharts 用 `--embed-echarts` 内联, 数据 inline 嵌入, 删除一切外链资源 |
| `chart 容器尺寸 0x0` | CSS 让 chart div 高度为 0 → 给 `.chart-container` 设 `height: 400px`(或具体值) |
| `series.data=[]/null` | 真渲染下 ECharts 数据为空 → 数据查不出来,看 pandas 输出 |
| **`orphan_chart_div: N 个 chart 容器未渲染: [chart-X1, chart-X2, ...]`** | **HTML 写了 div 但没 init 它 → 给报错列出的每个 id 都补 `echarts.init(document.getElementById('<id>')).setOption({...})`**,不能保留空 div |
| **warnings**(不阻塞 ok) | `[no-chart-lib]` 用了 matplotlib png 替代 ECharts → 改用 ECharts;`[console.warn]` 版本过期类 → 多数可忽略 |

失败时输出详细错误(含位置)。**单点修就行,不要重写整张 HTML**(重写丢精确定位,易引入新错)。

### 交付时 assistant_message 怎么写

回复是给用户看的,**全中文,不要泄露开发术语**(禁止出现 `[SPOT CHECK]` / `pandas=` / `raw_stats=` / `data_traps` / `kpis['xxx']` / `fstring` 等内部标记或变量名)。

**原则(硬性)**:回复里的每个数字必须能在前面脚本 print 输出中找到同值,确保 HTML 与回复完全一致。

#### 实现方式(任选)

**方式 A:结构化模板(数字多 / 弱模型推荐)**

```
报告已生成:output/<path>.html

📊 核心数字
- 总销售额:¥13,650(同比 +12%)
- 销售冠军:华东区,贡献 ¥3,276,占比 24%
- (其他 KPI...)

🔍 关键洞察
- 华东 Q3 新开 12 家门店 + 618 促销转化率 18%,推动总盘增长
- (其他 2-3 条)

⚠️ 数据说明
- 已识别 1 处合并表头,按多级表头方式读取
- 12 行公式错误值(#DIV/0!)已剔除,不计入聚合
```

**方式 B:自由叙述(数字少 / 高级模型可用)**

```
2024 年总销售额 ¥13,650,华东区贡献 ¥3,276 排名第一(占 24%)。
增长主要来自 Q3 新开门店与 618 促销。
(其他 prose 叙述)

数据说明:已规避 1 处合并表头陷阱;12 行公式错误值已剔除。
```

> **自检(内部用,不出现在最终回复)**:回复里每个数字必须能在前面 transcript 的 print 输出中 grep 到同值。grep 不到 = 凭印象写 = 重做。
>
> **三处一致**:报告 HTML 顶部、报告中间表格、本回复,同一指标的取值必须完全一致(允许格式差异如千分位/小数位,值不能差)。

### 数据 inline 嵌入(硬要求)

数据**必须 inline 嵌入** HTML(如 `<script>const data = {...};</script>`),用户双击即可查看。**禁止** `fetch('data.json')` —— file:// 协议加载外部文件会失败。

### JS 库白名单(只允许 ECharts, 且必须本地内联)

**唯一允许**:**ECharts** — 且只允许本地 vendor 内联(ECharts 5.5.0, `assets/echarts.min.js`, Apache-2.0, 来源与 sha256 见 `assets/echarts-5.5.0.json`)。`--validate-html` 校验 ① 存在且仅存在一个完整、sha 匹配的内联 vendor 块且位于首个 `echarts.init` 之前 ② 无 CDN/外链 `<script src>` 形式的 ECharts ③ 无 `<!--__ECHARTS_INLINE__-->` 占位残留 ④ DOM id 一致 ⑤ 数据无裸 NaN/Infinity。内联用 `html_report.py --embed-echarts <output.html>`(离线, 原子写, 幂等)。

**禁用**:

| ❌ 禁 | 原因 |
|---|---|
| Chart.js / D3 / Plotly / Highcharts / Vega / Apexcharts | skill 没校验,出问题没 fallback |
| JSX / TypeScript / Vue SFC / Svelte | `node --check` 过不了 |
| React / Vue / Angular | hydration 复杂,validate 难校验 |
| 自定义 / 小众 / 私有 CDN | 沙箱内常加载失败,用户看到空白页 |
| 任何需要 `npm install` / build step 的 | 沙箱无构建链 |

ECharts option 模板片段见 `references/chart-reference.md`。

